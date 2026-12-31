import io
import time as _reloj
from datetime import date, datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AsignacionSemanal, CodigoDia, CodigoVerificacion, SolicitudVacaciones, Configuracion, DiaLibre, Empleado, Horario, Importacion, Marcaje
from .services import codigos, dahua
from .services.jornada import horario_de, jornadas, resumen_bonos

User = get_user_model()
LUNES = date(2026, 11, 23)  # semana de referencia sembrada por la migración


def aw(d, h, m=0, s=0):
    return timezone.make_aware(datetime.combine(d, time(h, m, s)))


class Base(TestCase):
    def setUp(self):
        from .models import VentanaDescanso

        self.cfg = Configuracion.get()
        # Las pruebas de siempre usan el modo completo (todo desde la computadora) y la regla general de descansos;
        # el modo «solo descansos y baño» y los horarios fijos tienen sus propias pruebas.
        self.cfg.pc_solo_descansos = False
        self.cfg.descanso_cuenta_retardo = False
        self.cfg.save()
        VentanaDescanso.objects.all().delete()
        self.h9 = Horario.objects.get(nombre="Turno 9")
        self.h11 = Horario.objects.get(nombre="Turno 11")
        self.u = User.objects.create_user("ana@cruceros.com", "ana@cruceros.com", "secreta123")
        self.ana = Empleado.objects.create(numero="7", nombre="Ana", email="ana@cruceros.com", usuario=self.u,
                                           grupo_rotacion=1, fecha_alta=date(2026, 1, 1))
        self.beto = Empleado.objects.create(numero="8", nombre="Beto", email="beto@cruceros.com", grupo_rotacion=2,
                                            fecha_alta=date(2026, 1, 1))

    def marca(self, emp, dt, tipo=Marcaje.CHECADA, origen=Marcaje.DAHUA, nota=""):
        return Marcaje.objects.create(empleado=emp, fecha_hora=dt, tipo=tipo, origen=origen, nota=nota)

    def jornada(self, emp, d, ahora=None):
        return jornadas([emp], d, d, ahora or aw(d + timedelta(days=1), 12))[0]


class RotacionTests(Base):
    def test_alterna_por_semana_y_grupo(self):
        self.assertEqual(horario_de(self.ana, LUNES), self.h9)
        self.assertEqual(horario_de(self.beto, LUNES), self.h11)
        self.assertEqual(horario_de(self.ana, LUNES + timedelta(days=9)), self.h11)
        self.assertEqual(horario_de(self.beto, LUNES + timedelta(days=9)), self.h9)
        self.assertEqual(horario_de(self.ana, LUNES - timedelta(days=7)), self.h11)

    def test_fijo_y_asignacion_manual(self):
        self.beto.tipo_horario = Empleado.FIJO
        self.beto.horario_fijo = self.h9
        self.beto.save()
        self.assertEqual(horario_de(self.beto, LUNES + timedelta(days=7)), self.h9)
        AsignacionSemanal.objects.create(empleado=self.beto, semana=LUNES + timedelta(days=9), horario=self.h11)
        self.assertEqual(horario_de(self.beto, LUNES + timedelta(days=10)), self.h11)


class RetardosTests(Base):
    def test_limites_de_tolerancia(self):
        d = LUNES
        self.marca(self.ana, aw(d, 9, 10, 59))
        self.assertFalse(self.jornada(self.ana, d).retardo)
        d2 = d + timedelta(days=1)  # ana sigue en turno 9 esa semana
        self.marca(self.ana, aw(d2, 9, 11, 0))
        j = self.jornada(self.ana, d2)
        self.assertTrue(j.retardo)
        self.assertEqual(j.minutos_tarde, 11)
        self.assertFalse(j.retardo_grave)

    def test_retardo_grave(self):
        d = LUNES
        self.marca(self.ana, aw(d, 9, 26))
        j = self.jornada(self.ana, d)
        self.assertTrue(j.retardo_grave)
        self.marca(self.beto, aw(d, 11, 25, 30))  # 25 min exactos no es mayor a 25
        self.assertFalse(self.jornada(self.beto, d).retardo_grave)

    def test_primera_entrada_ultima_salida_y_doble_checada(self):
        d = LUNES
        self.marca(self.ana, aw(d, 8, 55))
        self.marca(self.ana, aw(d, 8, 56))  # doble checada al llegar
        j = self.jornada(self.ana, d, ahora=aw(d, 10))
        self.assertEqual(j.entrada, aw(d, 8, 55))
        self.assertIsNone(j.salida)
        self.marca(self.ana, aw(d, 13, 2))
        self.marca(self.ana, aw(d, 18, 3))
        j = self.jornada(self.ana, d)
        self.assertEqual(j.salida, aw(d, 18, 3))

    def test_falta_y_dia_libre(self):
        d = LUNES
        self.assertTrue(self.jornada(self.ana, d).falta)
        sab = LUNES + timedelta(days=5)
        DiaLibre.objects.create(empleado=self.ana, fecha=sab)
        j = self.jornada(self.ana, sab)
        self.assertFalse(j.falta)
        self.assertFalse(j.laborable)
        self.assertFalse(self.jornada(self.ana, LUNES + timedelta(days=6)).laborable)  # domingo

    def test_pausas_y_excesos(self):
        d = LUNES
        self.marca(self.ana, aw(d, 9), Marcaje.ENTRADA, Marcaje.WEB)
        self.marca(self.ana, aw(d, 11), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 11, 20), Marcaje.DESC1_FIN, Marcaje.WEB)
        self.marca(self.ana, aw(d, 13, 5), Marcaje.COMIDA_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 14, 0), Marcaje.COMIDA_FIN, Marcaje.WEB)
        self.marca(self.ana, aw(d, 16), Marcaje.DESC2_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 18), Marcaje.SALIDA, Marcaje.WEB)
        j = self.jornada(self.ana, d)
        self.assertEqual(j.desc1.duracion_min, 20)
        self.assertEqual(j.desc1.exceso_min, 5)
        self.assertEqual(j.comida.duracion_min, 55)
        self.assertEqual(j.comida.exceso_min, 0)
        self.assertEqual(j.comida.programada, aw(d, 13))
        self.assertTrue(j.desc2.sin_regreso)
        self.assertEqual(j.minutos_trabajados, 9 * 60 - 75)

    def test_pausa_en_curso(self):
        d = LUNES
        self.marca(self.ana, aw(d, 9), Marcaje.ENTRADA, Marcaje.WEB)
        self.marca(self.ana, aw(d, 13), Marcaje.COMIDA_INI, Marcaje.WEB)
        j = self.jornada(self.ana, d, ahora=aw(d, 14, 10))
        self.assertTrue(j.comida.en_curso)
        self.assertEqual(j.comida.exceso_min, 10)
        self.assertEqual(j.estado, "pausa_comida")


class BonosTests(Base):
    def test_reglas(self):
        # Ana: 4 retardos leves -> pierde puntualidad, conserva despensa
        for i in range(4):
            self.marca(self.ana, aw(LUNES + timedelta(days=i), 9, 15))
        # Beto: 1 retardo de 30 min -> pierde puntualidad; 6 retardos -> pierde despensa (el sábado se trabajó por producción)
        from .models import CodigoDia
        CodigoDia.objects.create(empleado=self.beto, fecha=LUNES + timedelta(days=5), codigo="LAB")
        for i in range(6):
            self.marca(self.beto, aw(LUNES + timedelta(days=i), 10 if i == 5 else 11, 30 if i == 0 else 12))  # sábado: entrada 10:00
        r = {x.empleado.numero: x for x in resumen_bonos([self.ana, self.beto], LUNES, LUNES + timedelta(days=5),
                                                          ahora=aw(LUNES + timedelta(days=7), 9))}
        self.assertEqual(r["7"].retardos, 4)
        self.assertTrue(r["7"].pierde_puntualidad)
        self.assertEqual(r["7"].faltas, 1)  # el viernes; el sábado es descanso
        self.assertTrue(r["7"].pierde_despensa)  # una falta quita la despensa
        self.assertEqual(r["8"].retardos_graves, 1)
        self.assertTrue(r["8"].pierde_puntualidad)
        self.assertTrue(r["8"].pierde_despensa)

    def test_tres_retardos_conserva(self):
        for i in range(3):
            self.marca(self.ana, aw(LUNES + timedelta(days=i), 9, 20))
        r = resumen_bonos([self.ana], LUNES, LUNES + timedelta(days=2), ahora=aw(LUNES + timedelta(days=7), 9))[0]
        self.assertFalse(r.pierde_puntualidad)


class CodigoTests(Base):
    def _codigo_del_correo(self):
        return mail.outbox[-1].subject.split()[0]

    def test_flujo_completo_registra_hora_del_boton(self):
        boton = aw(LUNES, 9, 5)
        cv = codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "10.0.0.5", ahora=boton)
        self.assertEqual(mail.outbox[-1].to, ["ana@cruceros.com"])
        cod = self._codigo_del_correo()
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.confirmar_codigo(cv, "000000" if cod != "000000" else "111111", "10.0.0.5", ahora=boton + timedelta(minutes=1))
        m = codigos.confirmar_codigo(cv, cod, "10.0.0.5", ahora=boton + timedelta(minutes=3))
        self.assertEqual(m.fecha_hora, boton)
        self.assertEqual(m.tipo, Marcaje.ENTRADA)
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.confirmar_codigo(cv, cod, "10.0.0.5", ahora=boton + timedelta(minutes=3))
        self.assertEqual(
            codigos.acciones_disponibles(self.ana, ahora=boton + timedelta(minutes=5)),
            [Marcaje.DESC1_INI, Marcaje.COMIDA_INI, Marcaje.BANO_INI, Marcaje.SALIDA],
        )

    def test_vencido_e_intentos(self):
        t = aw(LUNES, 9)
        cv = codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, None, ahora=t)
        cod = self._codigo_del_correo()
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.confirmar_codigo(cv, cod, None, ahora=t + timedelta(minutes=11))
        cv = codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, None, ahora=t)
        for _ in range(5):
            with self.assertRaises(codigos.ErrorMarcaje):
                codigos.confirmar_codigo(cv, "abc", None, ahora=t)
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "Demasiados"):
            codigos.confirmar_codigo(cv, self._codigo_del_correo(), None, ahora=t)

    def test_codigo_anterior_se_invalida(self):
        t = aw(LUNES, 9)
        cv1 = codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, None, ahora=t)
        c1 = self._codigo_del_correo()
        codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, None, ahora=t)
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "reemplazado"):
            codigos.confirmar_codigo(cv1, c1, None, ahora=t)

    def test_red_permitida(self):
        self.cfg.ips_permitidas = "192.168.1.0/24"
        self.cfg.save()
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "8.8.8.8", ahora=aw(LUNES, 9))
        codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "192.168.1.40", ahora=aw(LUNES, 9))

    def test_secuencia_de_botones(self):
        t = aw(LUNES, 9)
        self.marca(self.ana, t)  # entrada por Dahua
        self.assertNotIn(Marcaje.ENTRADA, codigos.acciones_disponibles(self.ana, ahora=t))
        self.marca(self.ana, aw(LUNES, 11), Marcaje.DESC1_INI, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, ahora=aw(LUNES, 11, 5)), [Marcaje.DESC1_FIN])
        self.marca(self.ana, aw(LUNES, 11, 14), Marcaje.DESC1_FIN, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, ahora=aw(LUNES, 12)),
                         [Marcaje.COMIDA_INI, Marcaje.DESC2_INI, Marcaje.BANO_INI, Marcaje.SALIDA])


def _xlsx(filas):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for f in filas:
        ws.append(f)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


class DahuaTests(Base):
    def test_xlsx_estilo_dahua(self):
        contenido = _xlsx([
            ["Attendance Record"],
            ["No.", "Person ID", "Name", "Department", "Time", "Attendance Status", "Verify Mode"],
            [1, "0007", "Ana", "Ventas", "2026-11-23 08:58:01", "Check In", "Face"],
            [2, "0007", "Ana", "Ventas", "2026-11-23 18:04:10", "Check Out", "Face"],
            [3, "8", "Beto", "Ventas", "23/11/2026 11:13:00", "Check In", "Face"],
            [4, "99", "Desconocido", "X", "2026-11-23 09:00:00", "Check In", "Face"],
            [5, "8", "Beto", "Ventas", "fecha mala", "Check In", "Face"],
        ])
        imp = Importacion.objects.create(nombre_archivo="reg.xlsx", contenido=contenido)
        an = dahua.analizar(imp.nombre_archivo, contenido)
        self.assertEqual(len(an.validas), 3)
        self.assertEqual(an.sin_empleado[0]["id"], "99")
        dahua.aplicar(imp)
        self.assertEqual(imp.importados, 3)
        # Reimportar el mismo archivo no duplica
        imp2 = Importacion.objects.create(nombre_archivo="reg.xlsx", contenido=contenido)
        dahua.aplicar(imp2)
        self.assertEqual(imp2.importados, 0)
        self.assertEqual(imp2.duplicados, 3)
        j = self.jornada(self.ana, LUNES)
        self.assertEqual(j.entrada, aw(LUNES, 8, 58, 1))
        self.assertEqual(j.salida, aw(LUNES, 18, 4, 10))
        jb = self.jornada(self.beto, LUNES)
        self.assertTrue(jb.retardo)
        self.assertEqual(jb.minutos_tarde, 13)

    def test_csv_fecha_y_hora_separadas_en_espanol(self):
        csv_txt = "ID de Usuario;Nombre;Fecha;Hora\n7;Ana;24/11/2026;09:02:00\n7;Ana;24/11/2026;18:00:00\n"
        an = dahua.analizar("r.csv", csv_txt.encode("cp1252"))
        self.assertEqual(len(an.validas), 2)
        self.assertEqual(an.validas[0].fecha_hora, aw(date(2026, 11, 24), 9, 2))

    def test_datetime_nativo_de_excel(self):
        contenido = _xlsx([["User ID", "Name", "Date Time"], [7, "Ana", datetime(2026, 11, 25, 9, 1)]])
        an = dahua.analizar("r.xlsx", contenido)
        self.assertEqual(an.validas[0].fecha_hora, aw(date(2026, 11, 25), 9, 1))

    def test_archivo_sin_columnas(self):
        an = dahua.analizar("r.xlsx", _xlsx([["a", "b"], [1, 2]]))
        self.assertTrue(an.errores)


class VistasTests(Base):
    def setUp(self):
        super().setUp()
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "secreta123", is_staff=True, is_superuser=True)

    def test_paginas_rh(self):
        self.client.force_login(self.rh)
        hoy = timezone.localdate()
        for nombre, args in [
            ("tablero", []), ("empleados", []), ("empleado_nuevo", []), ("empleado_editar", [self.ana.pk]),
            ("empleado_baja", [self.ana.pk]), ("empleado_dia", [self.ana.pk, hoy.isoformat()]),
            ("horarios_semanales", []), ("horarios_catalogo", []), ("dias_libres", []), ("importar", []),
            ("configuracion", []), ("reporte_detalle", []), ("reporte_bonos", []),
            ("vacaciones_rh", []), ("vacaciones_empleado", [self.ana.pk]),
        ]:
            r = self.client.get(reverse(nombre, args=args))
            self.assertEqual(r.status_code, 200, nombre)
        r = self.client.get(reverse("reporte_bonos") + "?desde=2026-11-01&hasta=2026-11-30&excel=1")
        self.assertEqual(r["Content-Type"][:30], "application/vnd.openxmlformats")
        r = self.client.get(reverse("reporte_detalle") + "?desde=2026-11-01&hasta=2026-11-30&excel=1")
        self.assertEqual(r.status_code, 200)

    def test_alta_y_baja(self):
        self.client.force_login(self.rh)
        r = self.client.post(reverse("empleado_nuevo"), {
            "numero": "15", "nombre": "Carla", "nombre_completo": "Carla Ruiz Pérez", "email": "Carla@Cruceros.com", "tipo_horario": "ROTATIVO",
            "grupo_rotacion": "2", "marca_web": "on", "fecha_alta": "2026-11-23",
        })
        self.assertEqual(r.status_code, 302)
        c = Empleado.objects.get(numero="15")
        self.assertEqual(c.usuario.username, "carla@cruceros.com")
        self.client.post(reverse("empleado_baja", args=[c.pk]), {"fecha_baja": "2026-11-30", "motivo_baja": "Renuncia"})
        c.refresh_from_db()
        self.assertFalse(c.activo)
        self.assertFalse(c.usuario.is_active)

    def test_empleado_no_entra_a_rh_y_marca(self):
        self.client.force_login(self.u)
        self.assertRedirects(self.client.get(reverse("tablero")), reverse("inicio"), target_status_code=302)
        self.assertEqual(self.client.get(reverse("mi_jornada")).status_code, 200)
        self.assertEqual(self.client.get(reverse("mis_registros")).status_code, 200)

    def test_flujo_web(self):
        self.client.force_login(self.u)
        r = self.client.post(reverse("marcar"), {"accion": "ENTRADA"})
        cv = CodigoVerificacion.objects.get()
        self.assertRedirects(r, reverse("confirmar", args=[cv.pk]))
        cod = mail.outbox[-1].subject.split()[0]
        r = self.client.post(reverse("confirmar", args=[cv.pk]), {"codigo": cod})
        self.assertRedirects(r, reverse("mi_jornada"))
        self.assertEqual(Marcaje.objects.filter(tipo="ENTRADA", origen="WEB").count(), 1)
        # Otro empleado no puede usar el código ajeno
        otro = User.objects.create_user("beto@cruceros.com", password="secreta123")
        self.beto.usuario = otro
        self.beto.save()
        self.client.force_login(otro)
        self.assertEqual(self.client.get(reverse("confirmar", args=[cv.pk])).status_code, 403)

    def test_pagina_instalar_publica(self):
        r = self.client.get(reverse("instalar"))
        self.assertContains(r, "Instalar SIGO")
        self.assertContains(r, 'rel="manifest"')

    def test_celular_no_registra_asistencia(self):
        self.client.force_login(self.u)
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
        android = "Mozilla/5.0 (Linux; Android 14; SM-A546E) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"
        r = self.client.get(reverse("mi_jornada"), HTTP_USER_AGENT=iphone)
        self.assertContains(r, "Desde el celular no se registra asistencia")
        self.assertNotContains(r, 'value="ENTRADA"')
        for ua in (iphone, android):
            self.client.post(reverse("marcar"), {"accion": "ENTRADA"}, HTTP_USER_AGENT=ua)
        # «modo escritorio» del celular: la pista de la pantalla lo delata; y la pista Sec-CH-UA-Mobile
        self.client.post(reverse("marcar"), {"accion": "ENTRADA", "disp": "cel"})
        self.client.post(reverse("marcar"), {"accion": "ENTRADA"}, HTTP_SEC_CH_UA_MOBILE="?1")
        self.assertFalse(CodigoVerificacion.objects.exists())
        # Un código pedido en la computadora tampoco se puede confirmar desde el celular
        self.client.post(reverse("marcar"), {"accion": "ENTRADA", "disp": "pc"})
        cv = CodigoVerificacion.objects.get()
        cod = mail.outbox[-1].subject.split()[0]
        self.client.post(reverse("confirmar", args=[cv.pk]), {"codigo": cod}, HTTP_USER_AGENT=android)
        self.assertFalse(Marcaje.objects.exists())
        # Lo demás sí funciona desde el celular
        self.assertEqual(self.client.get(reverse("mis_registros"), HTTP_USER_AGENT=iphone).status_code, 200)
        # Una tablet Android (sin «Mobile») no es celular
        tablet = "Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        self.client.post(reverse("confirmar", args=[cv.pk]), {"codigo": cod}, HTTP_USER_AGENT=tablet)
        self.assertEqual(Marcaje.objects.filter(tipo="ENTRADA").count(), 1)
        # Excepción por empleado (Florencio): sí puede desde el celular
        self.ana.marca_celular = True
        self.ana.save()
        r = self.client.get(reverse("mi_jornada"), HTTP_USER_AGENT=iphone)
        self.assertNotContains(r, "Desde el celular no se registra asistencia")
        r = self.client.post(reverse("marcar"), {"accion": "SALIDA", "confirmo_antes": "1"}, HTTP_USER_AGENT=iphone)
        self.assertEqual(CodigoVerificacion.objects.filter(accion="SALIDA").count(), 1)

    def test_remoto_elige(self):
        self.ana.tipo_horario = Empleado.REMOTO
        self.ana.save()
        self.client.force_login(self.u)
        sig = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        r = self.client.post(reverse("mi_horario"), {f"semana_{sig.isoformat()}": str(self.h11.id)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(horario_de(self.ana, sig + timedelta(days=2)), self.h11)

    def test_importar_por_pantalla(self):
        self.client.force_login(self.rh)
        f = io.BytesIO(_xlsx([["Person ID", "Name", "Time"], ["7", "Ana", "2026-11-23 09:00:00"]]))
        f.name = "dahua.xlsx"
        r = self.client.post(reverse("importar"), {"archivo": f})
        imp = Importacion.objects.get()
        self.assertRedirects(r, reverse("importar_revisar", args=[imp.pk]))
        self.assertContains(self.client.get(r.url), "Importar 1 checadas")
        r = self.client.post(r.url)
        self.assertEqual(Marcaje.objects.filter(origen="DAHUA").count(), 1)


class LoginTests(Base):
    def test_correo_sin_importar_mayusculas(self):
        r = self.client.post(reverse("login"), {"username": "  ANA@Cruceros.com ", "password": "secreta123"})
        self.assertEqual(r.status_code, 302)


class GraphTests(Base):
    @override_settings(MS_TENANT_ID="t", MS_CLIENT_ID="c", MS_CLIENT_SECRET="s", MS_REMITENTE="asistencia@cruceros.com",
                       EMAIL_BACKEND="asistencia.correo_graph.GraphEmailBackend")
    def test_envia_por_graph(self):
        from . import correo_graph
        llamadas = []

        def falso_post(url, data, headers):
            llamadas.append((url, data, headers))
            if "oauth2" in url:
                return 200, {"access_token": "TOK", "expires_in": 3600}
            return 202, {}

        correo_graph._token.update(valor=None, expira=0)
        with mock.patch.object(correo_graph, "_post", falso_post):
            codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, None, ahora=aw(LUNES, 9))
        self.assertIn("login.microsoftonline.com/t/oauth2", llamadas[0][0])
        self.assertIn("/users/asistencia%40cruceros.com/sendMail", llamadas[1][0])
        self.assertEqual(llamadas[1][2]["Authorization"], "Bearer TOK")
        self.assertIn(b"ana@cruceros.com", llamadas[1][1])


class VacacionesTests(Base):
    def setUp(self):
        super().setUp()
        from .services import vacaciones as vac
        self.vac = vac
        self.ana.fecha_alta = date(2026, 1, 10)
        self.ana.save()
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def test_dias_en_aniversario_y_adelanto_de_la_mitad(self):
        s = self.vac.saldo
        a = s(self.ana, date(2026, 7, 9))
        self.assertEqual((a.disponibles, a.limite_adelanto, a.puede_pedir), (0, 0, 0))
        self.assertEqual((a.proximo_adelanto.fecha, a.proximo_adelanto.dias), (date(2026, 7, 10), 6))
        a = s(self.ana, date(2026, 7, 10))  # 6 meses: puede adelantar 6 de los 12
        self.assertEqual((a.disponibles, a.limite_adelanto, a.puede_pedir), (0, 6, 6))
        a = s(self.ana, date(2027, 1, 10))  # 1 año: +12 completos
        self.assertEqual((a.disponibles, a.corresponden, a.puede_pedir), (12, 12, 12))
        self.assertEqual(a.proximo_adelanto.fecha, date(2027, 7, 10))
        a = s(self.ana, date(2027, 7, 10))  # 18 meses: puede adelantar 7 de los 14
        self.assertEqual((a.disponibles, a.limite_adelanto, a.puede_pedir), (12, 7, 19))
        self.assertEqual(s(self.ana, date(2028, 1, 10)).acumulado, 26)  # al cumplir 2 años: +14
        self.assertEqual(s(self.ana, date(2028, 1, 10)).corresponden, 14)
        cfg = Configuracion.get()
        cfg.vacaciones_en_dos_partes = False
        cfg.save()
        self.assertEqual(s(self.ana, date(2026, 12, 31)).puede_pedir, 0)
        self.assertEqual(s(self.ana, date(2027, 1, 10)).puede_pedir, 12)

    def test_dias_laborables_excluye_domingo(self):
        # lun 7 dic 2026 a lun 14 dic 2026: 6 laborables (sábado y domingo son descanso)
        self.assertEqual(len(self.vac.dias_laborables(date(2026, 12, 7), date(2026, 12, 14))), 6)

    @mock.patch("asistencia.services.vacaciones.timezone.localdate", return_value=date(2026, 8, 1))
    def test_solicitar_aprobar_y_saldo(self, _):
        v = self.vac
        with self.assertRaisesMessage(v.ErrorVacaciones, "podrá pedir 6"):
            v.solicitar(self.ana, date(2026, 8, 3), date(2026, 8, 11), "", self.u)  # 8 días
        sol = v.solicitar(self.ana, date(2026, 8, 3), date(2026, 8, 6), "Viaje", self.u)  # lun-jue = 4
        self.assertEqual(sol.dias, 4)
        s = v.saldo(self.ana, date(2026, 8, 1))
        self.assertEqual((s.pendientes, s.disponibles, s.puede_pedir), (4, -4, 2))
        with self.assertRaisesMessage(v.ErrorVacaciones, "se cruza"):
            v.solicitar(self.ana, date(2026, 8, 6), date(2026, 8, 6), "", self.u)
        v.resolver(sol, True, "Ok", self.rh)
        self.assertEqual(DiaLibre.objects.filter(empleado=self.ana, tipo="VACACIONES").count(), 4)
        s = v.saldo(self.ana, date(2026, 8, 1))
        self.assertEqual((s.tomados, s.pendientes, s.disponibles, s.adelanto), (4, 0, -4, 4))
        j = jornadas([self.ana], date(2026, 8, 4), date(2026, 8, 4), ahora=aw(date(2026, 8, 10), 9))[0]
        self.assertFalse(j.falta)
        v.cancelar(sol, self.rh, por_rh=True)
        self.assertEqual(DiaLibre.objects.filter(empleado=self.ana, tipo="VACACIONES").count(), 0)
        self.assertEqual(v.saldo(self.ana, date(2026, 8, 1)).puede_pedir, 6)

    @mock.patch("asistencia.services.vacaciones.timezone.localdate", return_value=date(2026, 8, 1))
    def test_rechazo_y_cancelacion_empleado(self, _):
        v = self.vac
        sol = v.solicitar(self.ana, date(2026, 8, 3), date(2026, 8, 3), "", self.u)
        v.resolver(sol, False, "Hay cierre de mes", self.rh)
        self.assertEqual(v.saldo(self.ana, date(2026, 8, 1)).puede_pedir, 6)
        with self.assertRaises(v.ErrorVacaciones):
            v.cancelar(sol, self.u)
        sol2 = v.solicitar(self.ana, date(2026, 8, 3), date(2026, 8, 3), "", self.u)
        v.cancelar(sol2, self.u)
        self.assertEqual(SolicitudVacaciones.objects.get(pk=sol2.pk).estado, "CANCELADA")
        with self.assertRaisesMessage(v.ErrorVacaciones, "a partir de hoy"):
            v.solicitar(self.ana, date(2026, 7, 30), date(2026, 7, 31), "", self.u)

    def test_ajuste_y_registro_rh(self):
        self.ana.ajuste_vacaciones = -2
        self.ana.save()
        self.assertEqual(self.vac.saldo(self.ana, date(2026, 7, 20)).puede_pedir, 4)
        with self.assertRaisesMessage(self.vac.ErrorVacaciones, "Autorizar"):
            self.vac.registrar_por_rh(self.ana, date(2026, 7, 20), date(2026, 7, 25), "", self.rh)
        sol = self.vac.registrar_por_rh(self.ana, date(2026, 7, 20), date(2026, 7, 21), "Ya los tomó", self.rh)
        self.assertEqual(sol.estado, "APROBADA")
        self.assertEqual(self.vac.saldo(self.ana, date(2026, 7, 22)).disponibles, -4)

    def test_pantalla_empleado(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("mis_vacaciones"))
        self.assertContains(r, "Vacaciones")
        r = self.client.get(reverse("contar_dias") + "?desde=2026-12-07&hasta=2026-12-14")
        self.assertEqual(r.json()["dias"], 6)


class VacacionesPeriodoTests(Base):
    def setUp(self):
        super().setUp()
        from .services import vacaciones as vac
        self.vac = vac
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def test_empleado_antiguo_con_dias_usados(self):
        # Ingresó 05/06/2023; al 23/11/2026 tiene 3 años -> periodo 3º año = 16 días (LFT). Usó 10.
        self.ana.fecha_alta = date(2023, 6, 5)
        self.ana.vac_corte = date(2026, 11, 23)
        self.ana.vac_usados_corte = 10
        self.ana.save()
        s = self.vac.saldo(self.ana, date(2026, 11, 23))
        self.assertEqual((s.periodo.anio, s.base, s.disponibles), (3, 16, 6))
        # No hay días nuevos hasta el aniversario
        self.assertEqual(self.vac.saldo(self.ana, date(2027, 6, 4)).disponibles, 6)
        self.assertEqual(self.vac.saldo(self.ana, date(2027, 6, 5)).disponibles, 6 + 18)
        self.assertEqual(s.proxima.fecha, date(2027, 6, 5))

    def test_primer_anio_seis_y_seis_con_corte(self):
        self.ana.fecha_alta = date(2026, 3, 1)
        self.ana.vac_corte = date(2026, 11, 23)  # 8 meses: ya adelantó 2 de los 6 posibles
        self.ana.vac_usados_corte = 2
        self.ana.save()
        s = self.vac.saldo(self.ana, date(2026, 11, 23))
        self.assertEqual((s.disponibles, s.puede_pedir), (-2, 4))
        self.assertEqual(self.vac.saldo(self.ana, date(2027, 3, 1)).disponibles, 10)  # +12 al año, menos el adelanto

    def test_adelanto_por_acuerdo(self):
        self.ana.fecha_alta = date(2026, 11, 1)
        self.ana.save()
        sol = self.vac.registrar_por_rh(self.ana, date(2026, 11, 24), date(2026, 11, 25), "Acuerdo", self.rh, adelanto=True)
        self.assertEqual(self.vac.saldo(self.ana, date(2026, 11, 26)).disponibles, -2)
        self.assertEqual(sol.estado, "APROBADA")

    def test_negativo_se_compensa_en_aniversario(self):
        # 3 años el 15/12/2026 (16 días); el 2/12 le quedan 2 y se le adelantan 5 días en diciembre
        self.ana.fecha_alta = date(2023, 12, 15)
        self.ana.vac_corte, self.ana.vac_quedan_corte = date(2026, 12, 2), 2
        self.ana.save()
        self.vac.registrar_por_rh(self.ana, date(2026, 12, 7), date(2026, 12, 11), "Plan dic", self.rh, adelanto=True)
        s = self.vac.saldo(self.ana, date(2026, 12, 12))
        self.assertEqual((s.disponibles, s.adelanto, s.tras_proxima), (-3, 3, -3 + 16))
        self.assertEqual(self.vac.saldo(self.ana, date(2026, 12, 14)).disponibles, -3)
        self.assertEqual(self.vac.saldo(self.ana, date(2026, 12, 15)).disponibles, -3 + 16)

    def test_ajuste_manual_con_motivo(self):
        from .models import AjusteVacaciones

        self.ana.fecha_alta = date(2023, 12, 15)
        self.ana.save()
        hoy = timezone.localdate()
        self.client.force_login(self.rh)
        url = reverse("vacaciones_empleado", args=[self.ana.pk])
        antes = self.vac.quedan_sin_solicitudes(self.ana, hoy)
        r = self.client.post(url, {"modo": "sumar", "cantidad": "-4", "motivo": "Corrección"})
        self.assertEqual(r.status_code, 302)
        self.ana.refresh_from_db()
        self.assertEqual(self.vac.quedan_sin_solicitudes(self.ana, hoy), antes - 4)
        r = self.client.post(url, {"modo": "fijar", "cantidad": "-2", "motivo": "Adelanto acordado"})
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.vac_quedan_corte, -2)
        a = AjusteVacaciones.objects.filter(empleado=self.ana).first()
        self.assertEqual((a.antes, a.despues, a.motivo), (antes - 4, -2, "Adelanto acordado"))
        # Sin motivo no se guarda
        self.client.post(url, {"modo": "fijar", "cantidad": "5", "motivo": ""})
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.vac_quedan_corte, -2)
        r = self.client.get(url)
        self.assertContains(r, "Adelanto acordado")
        self.assertContains(r, "días adelantados")

    def test_alta_correo_automatico_y_corte(self):
        self.client.force_login(self.rh)
        r = self.client.post(reverse("empleado_nuevo"), {
            "numero": "30", "nombre": "José Luis", "nombre_completo": "José Luis Canul May", "email": "",
            "tipo_horario": "ROTATIVO", "grupo_rotacion": "1", "marca_web": "on", "fecha_alta": "2024-02-10",
            "vac_quedan": "3",
        })
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        e = Empleado.objects.get(numero="30")
        self.assertEqual(e.email, "jose.luis@cruceros.com")
        self.assertEqual(e.vac_corte, timezone.localdate())
        s = self.vac.saldo(e)
        self.assertEqual(s.disponibles, 3)  # RH capturó los días que le quedan
        # Editar sin cambiar el número no mueve el saldo
        from .forms import EmpleadoForm

        f = EmpleadoForm(instance=e)
        self.assertEqual(f.fields["vac_quedan"].initial, 3)


class CargaEmpleadosTests(Base):
    def setUp(self):
        super().setUp()
        from .services import empleados_excel as ee
        self.ee = ee
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def _xlsx_desde_plantilla(self, filas):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(self.ee.plantilla()))
        ws = wb["Empleados"]
        for r in range(2, 5):
            for c in range(1, 13):
                ws.cell(row=r, column=c).value = None
        for i, f in enumerate(filas, start=2):
            for j, v in enumerate(f, start=1):
                ws.cell(row=i, column=j).value = v
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def test_plantilla_con_ejemplos_se_lee(self):
        an = self.ee.analizar("p.xlsx", self.ee.plantilla())
        self.assertFalse(an.errores)
        self.assertEqual(len(an.nuevas), 3)
        self.assertEqual(an.filas[0].datos["email"], "maria@cruceros.com")
        self.assertEqual(an.filas[2].datos["horario_fijo"].nombre, "Turno 9")

    def test_errores_y_actualizacion(self):
        datos = self._xlsx_desde_plantilla([
            ["7", "", "Ana", "Ana Pech Can", "15/01/2024", "", "", "Rotativo", 2, "", "Sí", 3],  # existente -> actualiza
            ["200", "", "Pepe", "José Pérez", "fecha", "", "", "", "", "", "", ""],
            ["201", "", "Luz", "", date(2025, 5, 1), "", "", "Fijo", "", "", "", ""],
            ["202", "", "Luz", "Luz Mar", date(2025, 5, 1), "", "", "Remoto", "", "", "No", "x"],
            ["202", "", "Otra", "Otra Persona", date(2025, 5, 1), "", "", "", "", "", "", ""],
            ["203", "", "Beto", "Roberto Díaz", date(2025, 5, 1), "", "", "", "", "", "", ""],  # correo de Beto (8) ya existe
        ])
        an = self.ee.analizar("e.xlsx", datos)
        acc = {f.datos["numero"] + "-" + str(f.fila): f for f in an.filas}
        self.assertEqual(acc["7-2"].accion, "actualizar")
        self.assertIn("Fecha de ingreso inválida o vacía", acc["200-3"].errores)
        self.assertTrue(any("nombre real" in e for e in acc["201-4"].errores))
        self.assertTrue(any("fijos necesitan" in e for e in acc["201-4"].errores))
        self.assertTrue(any("entre 0 y 200" in e for e in acc["202-5"].errores))
        self.assertTrue(any("ID repetido" in e for e in acc["202-6"].errores))
        self.assertTrue(any("beto@cruceros.com" in e for e in acc["203-7"].errores))
        cred = self.ee.aplicar(an, self.rh)
        self.assertEqual(cred, [])
        self.ana.refresh_from_db()
        self.assertEqual((self.ana.nombre_completo, self.ana.grupo_rotacion, self.ana.vac_quedan_corte), ("Ana Pech Can", 2, 3))
        from .services.vacaciones import saldo
        self.assertEqual(saldo(self.ana).disponibles, 3)
        self.assertEqual(self.ana.vac_corte, timezone.localdate())
        self.assertTrue(self.ana.usuario.check_password("secreta123"))

    def test_flujo_en_pantalla(self):
        self.client.force_login(self.rh)
        r = self.client.get(reverse("plantilla_empleados"))
        self.assertEqual(r["Content-Type"][:30], "application/vnd.openxmlformats")
        datos = self._xlsx_desde_plantilla([["300", "", "Karla", "Karla Uc Poot", date(2024, 3, 1), "", "Ventas", "Rotativo", 1, "", "Sí", 2]])
        f = io.BytesIO(datos)
        f.name = "empleados.xlsx"
        r = self.client.post(reverse("empleados_cargar"), {"archivo": f})
        imp = Importacion.objects.get(tipo="EMPLEADOS")
        self.assertRedirects(r, reverse("empleados_cargar_revisar", args=[imp.pk]))
        self.assertContains(self.client.get(r.url), "Guardar 1 empleado")
        r = self.client.post(r.url)
        self.assertRedirects(r, reverse("empleados_cargar_resultado"))
        k = Empleado.objects.get(numero="300")
        self.assertEqual(k.email, "karla@cruceros.com")
        r = self.client.get(reverse("empleados_cargar_resultado"))
        pw = r.context["cred"][0]["password"]
        self.assertTrue(k.usuario.check_password(pw))
        r = self.client.get(reverse("empleados_cargar_resultado") + "?excel=1")
        self.assertEqual(r.status_code, 200)
        self.client.post(reverse("empleados_cargar_resultado"))
        self.assertEqual(self.client.get(reverse("empleados_cargar_resultado")).context["cred"], [])


class ComedorTests(Base):
    def setUp(self):
        super().setUp()
        from .services import comedor as com
        from .models import MenuDia, PedidoComida
        self.com, self.Menu, self.Pedido = com, MenuDia, PedidoComida
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)
        for i in range(6):
            MenuDia.objects.create(fecha=LUNES + timedelta(days=i), platillo_1=f"Platillo {i}", guarnicion_1="Arroz", guarnicion_2="Frijoles")

    def test_limite_dia_habil_anterior(self):
        c = self.com
        VIE = LUNES - timedelta(days=3)  # viernes 20
        self.assertEqual(c.limite(LUNES), aw(VIE, 13))  # la del lunes se pide el viernes
        self.assertEqual(c.limite(LUNES + timedelta(days=1)), aw(LUNES, 13))  # la del martes, el lunes
        p = c.pedir(self.ana, LUNES, self.u, ahora=aw(VIE, 12, 59))
        self.assertEqual(p.precio, 45)
        with self.assertRaisesMessage(c.ErrorComedor, "Ya cerró"):
            c.pedir(self.beto, LUNES, None, ahora=aw(VIE, 13, 0))
        with self.assertRaisesMessage(c.ErrorComedor, "Ya cerró"):
            c.pedir(self.beto, LUNES, None, ahora=aw(LUNES, 9))  # el mismo día ya no
        with self.assertRaisesMessage(c.ErrorComedor, "no se puede cancelar"):
            c.cancelar(p, self.u, ahora=aw(VIE, 13, 1))
        c.cancelar(p, self.rh, ahora=aw(LUNES, 15), por_rh=True)  # el administrador sí puede
        c.pedir(self.ana, LUNES + timedelta(days=1), self.u, ahora=aw(LUNES, 12))
        with self.assertRaisesMessage(c.ErrorComedor, "lunes a viernes"):
            c.pedir(self.ana, LUNES + timedelta(days=5), self.u, ahora=aw(LUNES, 9))  # sábado

    def test_una_por_dia_y_extra_solo_admin(self):
        c = self.com
        VIE = LUNES - timedelta(days=3)
        p1 = c.pedir(self.ana, LUNES, self.u, ahora=aw(VIE, 10))
        p2 = c.pedir(self.ana, LUNES, self.u, ahora=aw(VIE, 10, 5))  # pedir otra vez = cambiar elección
        self.assertEqual(p1.pk, p2.pk)
        with self.assertRaisesMessage(c.ErrorComedor, "administrador"):
            c.pedir(self.ana, LUNES, self.u, ahora=aw(VIE, 10, 5), extra=True)
        e1 = c.pedir(self.ana, LUNES, self.rh, por_rh=True, extra=True, nota="Pidió doble", ahora=aw(VIE, 11))
        e2 = c.pedir(self.ana, LUNES, self.rh, por_rh=True, extra=True, ahora=aw(VIE, 11))
        self.assertEqual((e1.precio, e2.precio), (95, 95))
        with self.assertRaisesMessage(c.ErrorComedor, "menú"):
            c.pedir(self.ana, LUNES + timedelta(days=7), self.u, ahora=aw(LUNES, 9))

    def test_quincena_y_total(self):
        c = self.com
        self.assertEqual(c.quincena(date(2026, 11, 23)), (date(2026, 11, 16), date(2026, 11, 30)))
        self.assertEqual(c.quincena(date(2026, 2, 3)), (date(2026, 2, 1), date(2026, 2, 15)))
        self.assertEqual(c.quincena_anterior(date(2026, 12, 3)), (date(2026, 11, 16), date(2026, 11, 30)))
        VIE = LUNES - timedelta(days=3)
        for i in range(4):
            c.pedir(self.ana, LUNES + timedelta(days=i), self.u, ahora=aw(VIE, 8))
        c.pedir(self.ana, LUNES, self.rh, por_rh=True, extra=True, ahora=aw(VIE, 8))
        p = c.pedir(self.beto, LUNES, None, ahora=aw(VIE, 8))
        c.cancelar(p, None, ahora=aw(VIE, 9))
        lineas = {l.empleado.numero: l for l in c.resumen_nomina(date(2026, 11, 16), date(2026, 11, 30))}
        l = lineas["7"]
        self.assertEqual((l.comidas, l.subsidiadas, l.extras, l.total_subsidiadas, l.total_extras, l.total),
                         (5, 4, 1, 180, 95, 275))
        pedidos, total = c.mis_pedidos(self.ana, *c.quincena(LUNES))
        self.assertEqual((len(pedidos), total), (5, 275))
        self.assertNotIn("8", lineas)

    def test_pantallas(self):
        self.ana.numero_nomina = "5001"
        self.ana.save()
        self.client.force_login(self.u)
        for ver in ("dia", "semana", "quincena", "mes"):
            self.assertEqual(self.client.get(reverse("mi_comida") + f"?ver={ver}").status_code, 200)
        self.client.force_login(self.rh)
        for n in ("pedidos_dia", "menu_semanal", "comedor_nomina"):
            self.assertEqual(self.client.get(reverse(n)).status_code, 200, n)
        r = self.client.post(reverse("menu_semanal"), {
            "semana": "2026-11-30", "platillo_1_2026-11-30": "", "platillo_2_2026-11-30": "Cochinita",
            "platillo_3_2026-11-30": "Tostadas", "guarnicion_1_2026-11-30": "Arroz", "guarnicion_3_2026-11-30": "Papa",
        })
        m = self.Menu.objects.get(fecha=date(2026, 11, 30))
        self.assertEqual((m.platillos, m.guarniciones), (["Cochinita", "Tostadas"], ["Arroz", "Papa"]))
        self.client.post(reverse("pedidos_dia"), {"fecha": "2026-11-30", "empleado": self.ana.pk,
                                                  "platillo": "Tostadas", "guarnicion1": "Papa", "guarnicion2": "Papa"})
        p = self.Pedido.objects.get(empleado=self.ana, fecha=date(2026, 11, 30))
        self.assertEqual((p.platillo, p.guarnicion1, p.guarnicion2), ("Tostadas", "Papa", "Papa"))
        for tipo in ("dia", "semana", "quincena", "mes"):
            r = self.client.get(reverse("reporte_comedor") + f"?tipo={tipo}&fecha=2026-11-30")
            self.assertEqual(r.status_code, 200, tipo)
        self.assertContains(self.client.get(reverse("reporte_comedor") + "?tipo=dia&fecha=2026-11-30"), "Tostadas")
        r = self.client.get(reverse("reporte_comedor") + "?tipo=dia&fecha=2026-11-30&pdf=1")
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertIn("comidas_2026-11-30.pdf", r["Content-Disposition"])
        r = self.client.get(reverse("comedor_nomina") + "?desde=2026-11-16&hasta=2026-11-30&excel=1")
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb["Descuentos"]["A2"].value, "5001")
        self.assertEqual(wb["Descuentos"]["F2"].value, 45)


class ComedorOpcionesTests(Base):
    def setUp(self):
        super().setUp()
        from .services import comedor as com
        from .models import MenuDia, PedidoComida
        self.com, self.Pedido = com, PedidoComida
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)
        MenuDia.objects.create(fecha=LUNES, platillo_1="Pollo", platillo_2="Tostadas", platillo_3="Hamburguesa",
                               guarnicion_1="Papa", guarnicion_2="Arroz", guarnicion_3="Ensalada")

    def test_eleccion_y_cambio(self):
        c = self.com
        with self.assertRaisesMessage(c.ErrorComedor, "platillos"):
            c.pedir(self.ana, LUNES, self.u, ahora=aw(LUNES - timedelta(days=3), 9))  # hay 3 opciones: debe elegir
        with self.assertRaisesMessage(c.ErrorComedor, "guarniciones"):
            c.pedir(self.ana, LUNES, self.u, "Pollo", "Frijoles", "", ahora=aw(LUNES - timedelta(days=3), 9))
        p = c.pedir(self.ana, LUNES, self.u, "Pollo", "Papa", "Arroz", ahora=aw(LUNES - timedelta(days=3), 9))
        p2 = c.pedir(self.ana, LUNES, self.u, "Tostadas", "Papa", "Papa", ahora=aw(LUNES - timedelta(days=3), 12))
        self.assertEqual(p.pk, p2.pk)
        self.assertEqual(self.Pedido.objects.filter(empleado=self.ana).count(), 1)
        with self.assertRaisesMessage(c.ErrorComedor, "cerró"):
            c.pedir(self.ana, LUNES, self.u, "Pollo", "", "", ahora=aw(LUNES - timedelta(days=3), 13, 5))
        p.refresh_from_db()
        self.assertEqual((p.platillo, p.guarnicion1, p.guarnicion2), ("Tostadas", "Papa", "Papa"))

    def test_reporte_y_excel(self):
        import openpyxl
        c = self.com
        c.pedir(self.ana, LUNES, self.u, "Pollo", "Papa", "Arroz", ahora=aw(LUNES - timedelta(days=3), 9))
        c.pedir(self.ana, LUNES, self.rh, "Hamburguesa", "Papa", "", por_rh=True, extra=True, ahora=aw(LUNES - timedelta(days=3), 10))
        rep = c.reporte(LUNES, LUNES)
        etiquetas = [f[0] for f in rep.filas]
        self.assertEqual(etiquetas, ["Ana", "Ana (extra)", "Beto"])
        self.assertEqual(rep.conteos[LUNES]["platillos"], {"Pollo": 1, "Hamburguesa": 1})
        self.assertEqual(rep.conteos[LUNES]["guarniciones"], {"Papa": 2, "Arroz": 1})
        wb = openpyxl.load_workbook(io.BytesIO(c.excel_reporte(rep)))
        ws = wb.worksheets[0]
        self.assertEqual(ws["B1"].value, "LUNES")
        self.assertEqual([ws.cell(row=4, column=i).value for i in range(1, 5)], ["Ana", "Pollo", "Papa", "Arroz"])
        self.assertEqual(ws.cell(row=6, column=1).value, "Beto")
        self.assertIsNone(ws.cell(row=6, column=2).value)
        self.assertEqual(c.rango_periodo("semana", date(2026, 11, 26)), (LUNES, LUNES + timedelta(days=6)))
        self.assertEqual(c.rango_periodo("mes", date(2026, 2, 10)), (date(2026, 2, 1), date(2026, 2, 28)))


class ComedorSemanaTests(Base):
    def setUp(self):
        super().setUp()
        from .services import comedor as com
        from .models import MenuDia
        self.com = com
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)
        for i in range(5):
            MenuDia.objects.create(fecha=LUNES + timedelta(days=i), platillo_1="Pollo", platillo_2="Tostadas",
                                   guarnicion_1="Papa", guarnicion_2="Arroz")

    def test_anotar_dos_comidas_desde_el_viernes(self):
        c = self.com
        VIE = LUNES - timedelta(days=3)
        nuevos = c.agregar_comidas(self.ana, LUNES, 2, self.rh, "Pollo", "Papa", "", ahora=aw(VIE, 9))
        self.assertEqual([(p.extra, p.precio) for p in nuevos], [(False, 45), (True, 95)])
        mas = c.agregar_comidas(self.ana, LUNES + timedelta(days=3), 1, self.rh, "Tostadas", "", "", ahora=aw(VIE, 9))
        self.assertEqual(mas[0].precio, 45)
        # Fuera de horario: el administrador, Contabilidad o Dirección sí pueden anotar extra
        self.assertTrue(c.pedir(self.ana, LUNES, self.rh, "Pollo", por_rh=True, extra=True, ahora=aw(VIE, 13, 30)).extra)

    def test_pantalla(self):
        self.client.force_login(self.rh)
        r = self.client.get(reverse("pedidos_semana") + f"?semana={LUNES.isoformat()}&empleado={self.ana.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Pollo")


class EditarComidaTests(ComedorSemanaTests):
    def test_editar_platillo_guarnicion_y_extra(self):
        from .models import MenuDia, PedidoComida

        VIE = LUNES - timedelta(days=3)
        normal, extra = self.com.agregar_comidas(self.ana, LUNES, 2, self.rh, "Pollo", "", "", ahora=aw(VIE, 9))
        url = reverse("editar_comida_rh", args=[normal.pk])
        self.client.force_login(self.u)
        self.client.post(url, {"platillo": "Tostadas"})  # el agente no puede
        normal.refresh_from_db()
        self.assertEqual(normal.platillo, "Pollo")
        self.client.force_login(self.rh)
        r = self.client.get(reverse("pedidos_dia") + f"?fecha={LUNES.isoformat()}&editar={normal.pk}")
        self.assertContains(r, "Editar pedido de")
        r = self.client.post(url, {"platillo": "Pollo", "guarnicion1": "Papa", "guarnicion2": "Arroz"}, follow=True)
        self.assertContains(r, "actualizado: Pollo, Papa, Arroz")
        self.client.post(reverse("editar_comida_rh", args=[extra.pk]), {"platillo": "Tostadas", "guarnicion1": "Arroz"})
        normal.refresh_from_db()
        extra.refresh_from_db()
        self.assertEqual((normal.guarnicion1, normal.guarnicion2, normal.precio), ("Papa", "Arroz", 45))
        self.assertEqual((extra.platillo, extra.guarnicion1, extra.extra, extra.precio), ("Tostadas", "Arroz", True, 95))
        self.assertEqual(PedidoComida.objects.count(), 2)
        self.client.post(url, {"platillo": "Pizza"})  # no está en el menú
        MenuDia.objects.filter(fecha=LUNES).update(platillo_1="Sopa")
        self.client.post(url, {"platillo": "Pollo", "guarnicion1": "Arroz"})  # conserva lo que ya tenía
        normal.refresh_from_db()
        self.assertEqual((normal.platillo, normal.guarnicion1, normal.guarnicion2), ("Pollo", "Arroz", ""))
        self.com.cancelar(normal, self.rh, por_rh=True)
        self.assertContains(self.client.post(url, {"platillo": "Pollo"}, follow=True), "está cancelado")


class ImagenesTiffTests(Base):
    def test_tiff_no_se_acepta(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        from .services import fotos, gastos

        def archivo(formato):
            b = io.BytesIO()
            Image.new("RGB", (40, 40), "red").save(b, formato)
            return SimpleUploadedFile("a.jpg", b.getvalue())

        fotos.preparar(archivo("PNG"))
        gastos.preparar_comprobante(archivo("JPEG"))
        with self.assertRaises(fotos.ErrorFoto):
            fotos.preparar(archivo("TIFF"))
        with self.assertRaises(gastos.ErrorGasto):
            gastos.preparar_comprobante(archivo("TIFF"))


class MensualTests(Base):
    def setUp(self):
        super().setUp()
        from .services import asistencia_mensual as am
        from .models import CodigoDia
        self.am, self.CodigoDia = am, CodigoDia
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def _fila(self, emp, desde, hasta):
        f = [x for x in self.am.matriz(desde, hasta, ahora=aw(date(2026, 12, 1), 9)) if x.empleado == emp][0]
        return {c.fecha: c for c in f.celdas}, f.resumen

    def test_codigos_automaticos(self):
        M = LUNES
        self.marca(self.ana, aw(M, 8, 58))
        self.marca(self.ana, aw(M + timedelta(days=1), 9, 15))
        self.marca(self.ana, aw(M + timedelta(days=2), 9, 40))
        DiaLibre.objects.create(empleado=self.ana, fecha=M + timedelta(days=3), tipo=DiaLibre.VACACIONES)
        self.marca(self.ana, aw(M + timedelta(days=6), 10, 0))  # domingo
        celdas, r = self._fila(self.ana, M, M + timedelta(days=6))
        cods = [celdas[M + timedelta(days=i)].codigo for i in range(7)]
        self.assertEqual(cods, ["A", "AB", "ABC", "V", "AUS", "R", "RW"])
        self.assertEqual(celdas[M].hora, "08:58")
        self.assertTrue(celdas[M + timedelta(days=6)].domingo_trabajado)
        self.assertEqual(celdas[M + timedelta(days=6)].fondo, self.am.NARANJA_DOMINGO)
        self.assertEqual((r.ret_leves, r.ret_graves, r.faltas), (1, 1, 1))
        self.assertTrue(r.pierde_puntualidad and r.pierde_despensa)

    def test_justificar_y_suspender(self):
        M = LUNES
        self.marca(self.ana, aw(M, 9, 40))  # ABC
        self.am.poner_codigo([self.ana], M, M, "A", "Cita IMSS", self.rh)  # justificado
        self.am.poner_codigo([self.ana], M + timedelta(days=1), M + timedelta(days=3), "SUSP", "Suspensión", self.rh)
        self.am.poner_codigo([self.ana], M + timedelta(days=4), M + timedelta(days=4), "ABPP", "", self.rh)
        celdas, r = self._fila(self.ana, M, M + timedelta(days=4))
        self.assertEqual([celdas[M + timedelta(days=i)].codigo for i in range(5)], ["A", "SUSP", "SUSP", "SUSP", "ABPP"])
        self.assertTrue(celdas[M].manual)
        self.assertEqual(celdas[M].hora, "09:40")
        self.assertEqual((r.total_ret, r.faltas, r.pierde_puntualidad, r.pierde_despensa), (0, 0, False, False))
        self.am.poner_codigo([self.ana], M, M, "AUTO", "", self.rh)
        celdas, r = self._fila(self.ana, M, M)
        self.assertEqual(celdas[M].codigo, "ABC")

    def test_sabado_laborable_por_produccion(self):
        S = LUNES + timedelta(days=5)
        self.am.poner_codigo([self.ana, self.beto], S, S, "LAB", "Producción", self.rh)
        self.marca(self.ana, aw(S, 9, 0))
        ca, _ = self._fila(self.ana, S, S)
        cb, rb = self._fila(self.beto, S, S)
        self.assertEqual((ca[S].codigo, cb[S].codigo, rb.faltas), ("A", "AUS", 1))

    def test_festivo_trabajado(self):
        self.am.poner_codigo([self.ana, self.beto], LUNES, LUNES, "OH", "Festivo", self.rh)
        self.marca(self.ana, aw(LUNES, 9, 0))
        ca, ra = self._fila(self.ana, LUNES, LUNES)
        cb, rb = self._fila(self.beto, LUNES, LUNES)
        self.assertEqual((ca[LUNES].codigo, cb[LUNES].codigo, rb.faltas), ("OHW", "OH", 0))

    def test_pantalla_y_excel(self):
        import openpyxl
        self.client.force_login(self.rh)
        for t in ("mes", "quincena"):
            r = self.client.get(reverse("asistencia_mensual") + f"?tipo={t}&fecha=2026-11-23")
            self.assertEqual(r.status_code, 200, t)
        r = self.client.post(reverse("asistencia_mensual"), {"accion": "celda", "tipo": "mes", "ref": "2026-11-23",
                                                            "empleado": self.ana.pk, "fecha": "2026-11-24", "codigo": "I", "nota": "IMSS"})
        self.assertEqual(self.CodigoDia.objects.get(empleado=self.ana).codigo, "I")
        r = self.client.post(reverse("asistencia_mensual"), {"accion": "rango", "tipo": "mes", "ref": "2026-11-23",
                                                            "empleados": [self.ana.pk, self.beto.pk], "desde": "2026-11-25",
                                                            "hasta": "2026-11-26", "codigo": "SUSP", "nota": ""})
        self.assertEqual(self.CodigoDia.objects.filter(codigo="SUSP").count(), 4)
        r = self.client.get(reverse("asistencia_mensual") + "?tipo=mes&fecha=2026-11-23&excel=1")
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        ws = wb.active
        self.assertEqual(ws["A1"].value, "Nick")
        self.assertEqual(ws.cell(row=1, column=3 + 15).value, "COMEDOR 1-15")


class FinDeSemanaTests(Base):
    def setUp(self):
        super().setUp()
        from .services import asistencia_mensual as am
        self.am = am
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def _cod(self, emp, d):
        f = [x for x in self.am.matriz(d, d, ahora=aw(date(2026, 12, 1), 9)) if x.empleado == emp][0]
        return f.celdas[0]

    def test_entrada_10_en_fin_de_semana_y_festivo(self):
        SAB, DOM = LUNES + timedelta(days=5), LUNES + timedelta(days=6)
        # Sábado laborable por producción: 10:10 a tiempo, 10:11 retardo
        self.am.poner_codigo([self.ana, self.beto], SAB, SAB, "LAB", "Producción", self.rh)
        self.marca(self.ana, aw(SAB, 10, 10, 59))
        self.marca(self.beto, aw(SAB, 10, 11))
        self.assertEqual(self._cod(self.ana, SAB).codigo, "A")
        self.assertEqual(self._cod(self.beto, SAB).codigo, "AB")
        # Domingo sin estar programado: a tiempo RW, 10:26 ABC; ambos en naranja
        self.marca(self.ana, aw(DOM, 9, 55))
        self.marca(self.beto, aw(DOM, 10, 26))
        ca, cb = self._cod(self.ana, DOM), self._cod(self.beto, DOM)
        self.assertEqual((ca.codigo, cb.codigo), ("RW", "ABC"))
        self.assertTrue(ca.domingo_trabajado and cb.domingo_trabajado)
        # Festivo entre semana: la entrada también es a las 10:00 (aunque su turno sea a las 9)
        self.am.poner_codigo([self.ana, self.beto], LUNES, LUNES, "OH", "Festivo", self.rh)
        self.marca(self.ana, aw(LUNES, 10, 5))
        self.marca(self.beto, aw(LUNES, 10, 20))
        self.assertEqual((self._cod(self.ana, LUNES).codigo, self._cod(self.beto, LUNES).codigo), ("OHW", "AB"))
        # Cuentan para los bonos
        f = [x for x in self.am.matriz(LUNES, DOM, ahora=aw(date(2026, 12, 1), 9)) if x.empleado == self.beto][0]
        self.assertEqual((f.resumen.ret_leves, f.resumen.ret_graves), (2, 1))


class DahuaFormatoClienteTests(Base):
    """Formato real del lector de cruceros.com: Nombre (nombre interno), ID del Usuario, Hora (fecha y hora)."""

    def test_columnas_nombre_id_del_usuario_hora(self):
        contenido = _xlsx([
            ["Nombre", "ID del Usuario", "Hora"],
            ["Ana", "7", "2026-11-23 08:57:13"],
            ["Ana", "7", "2026-11-23 18:02:40"],
            ["Beto", "8", "24/11/2026 11:14:05"],
            ["Beto", "8", datetime(2026, 11, 24, 20, 1, 0)],
        ])
        an = dahua.analizar("registros.xlsx", contenido)
        self.assertFalse(an.errores)
        self.assertEqual(an.nombres_distintos, [])
        an2 = dahua.analizar("x.xlsx", _xlsx([["Nombre", "ID del Usuario", "Hora"], ["Carlos", "7", "2026-11-23 09:00:00"]]))
        self.assertEqual(an2.nombres_distintos, [{"id": "7", "en_archivo": "Carlos", "empleado": "Ana"}])
        m = an.mapeo
        self.assertEqual((m.encabezados[m.col_id], m.encabezados[m.col_nombre], m.encabezados[m.col_fechahora]),
                         ("ID del Usuario", "Nombre", "Hora"))
        self.assertEqual(len(an.validas), 4)
        imp = Importacion.objects.create(nombre_archivo="registros.xlsx", contenido=contenido)
        dahua.aplicar(imp)
        j = self.jornada(self.beto, date(2026, 11, 24))
        self.assertEqual((j.entrada, j.salida), (aw(date(2026, 11, 24), 11, 14, 5), aw(date(2026, 11, 24), 20, 1)))

    def test_fecha_y_hora_separadas_siguen_funcionando(self):
        an = dahua.analizar("r.csv", "ID de Usuario;Nombre;Fecha;Hora\n7;Ana;24/11/2026;09:02:00\n".encode())
        self.assertEqual(an.validas[0].fecha_hora, aw(date(2026, 11, 24), 9, 2))


class CargaHojaYVinculoTests(Base):
    def setUp(self):
        super().setUp()
        from .services import asistencia_mensual as am
        from .models import CodigoDia
        self.am, self.CodigoDia = am, CodigoDia
        self.rh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "x", is_staff=True)

    def test_cargar_hoja_de_rh(self):
        csv = ("Nick,Nombre,01-nov,02-nov,03-nov,08-nov,16-nov\n"
               "Ana,ANA PECH,R,AB 09:14,ABC,A*,OH\n"
               "Beto,BETO,,A,AUS,R,OHW\n"
               "Nadie,X,A,A,A,A,A\n"
               "Ana,ANA,,,,,\n")
        r = self.am.cargar_codigos("hoja.csv", csv.encode(), 2026, self.rh)
        self.assertEqual(r.puestos, 9)
        self.assertTrue(any("Nadie" in e for e in r.errores))
        f = {x.empleado.numero: x for x in self.am.matriz(date(2026, 11, 1), date(2026, 11, 16), ahora=aw(date(2026, 12, 1), 9))}
        ana = {c.fecha.day: c for c in f["7"].celdas}
        self.assertEqual([ana[d].codigo for d in (1, 2, 3, 8, 16)], ["R", "AB", "ABC", "A", "OH"])
        self.assertTrue(ana[8].domingo_trabajado)  # domingo con A capturado a mano: naranja
        self.assertEqual((f["7"].resumen.ret_leves, f["7"].resumen.ret_graves), (1, 1))
        beto = {c.fecha.day: c for c in f["8"].celdas}
        self.assertEqual([beto[d].codigo for d in (2, 3, 8, 16)], ["A", "AUS", "R", "OHW"])

    def test_vincular_id_por_nombre_interno(self):
        Empleado.objects.create(numero="TMP-05", nombre="david c", nombre_completo="QUIJANO CRESPO CARLOS DAVID",
                                email="david.c@cruceros.com", fecha_alta=date(2026, 1, 1))
        contenido = _xlsx([["Nombre", "ID del Usuario", "Hora"],
                           ["david c", "23", "2026-11-23 09:14:00"], ["david c", "23", "2026-11-23 18:05:00"]])
        an = dahua.analizar("d.xlsx", contenido)
        self.assertEqual(len(an.validas), 2)
        self.assertEqual(an.vinculos[0]["id"], "23")
        imp = Importacion.objects.create(nombre_archivo="d.xlsx", contenido=contenido)
        dahua.aplicar(imp)
        e = Empleado.objects.get(nombre="david c")
        self.assertEqual(e.numero, "23")
        self.assertEqual(Marcaje.objects.filter(empleado=e).count(), 2)
        # Un empleado con ID real no se re-asigna por nombre
        an2 = dahua.analizar("x.xlsx", _xlsx([["Nombre", "ID del Usuario", "Hora"], ["Ana", "99", "2026-11-23 09:00:00"]]))
        self.assertEqual(an2.sin_empleado[0]["id"], "99")

    def test_formulario_en_pantalla(self):
        self.client.force_login(self.rh)
        f = io.BytesIO(b"Nick,01-nov\nAna,V\n")
        f.name = "h.csv"
        self.client.post(reverse("asistencia_mensual"), {"accion": "archivo", "tipo": "mes", "ref": "2026-11-05", "archivo": f})
        self.assertEqual(self.CodigoDia.objects.get(empleado=self.ana, fecha=date(2026, 11, 1)).codigo, "V")


class SalidasYOrdenTests(Base):
    def test_salida_antes_y_despues(self):
        d = LUNES  # ana: turno 9 (09:00-18:00)
        self.marca(self.ana, aw(d, 9, 0))
        self.marca(self.ana, aw(d, 17, 40))
        j = self.jornada(self.ana, d)
        self.assertTrue(j.salida_anticipada)
        self.assertEqual(j.salida_antes_min, 20)
        d2 = d + timedelta(days=1)
        self.marca(self.ana, aw(d2, 9, 0))
        self.marca(self.ana, aw(d2, 18, 20))
        j = self.jornada(self.ana, d2)
        self.assertFalse(j.salida_anticipada)
        self.assertEqual(j.salida_despues_min, 20)
        self.assertTrue(j.salida_tardia)  # pasa del minuto 10 después de su salida
        d3 = d + timedelta(days=2)
        self.marca(self.ana, aw(d3, 9, 0))
        self.marca(self.ana, aw(d3, 19, 0))
        self.assertTrue(self.jornada(self.ana, d3).salida_tardia)

    def test_no_evalua_salida_del_dia_en_curso_con_lector(self):
        d = LUNES
        self.marca(self.ana, aw(d, 9, 0))
        self.marca(self.ana, aw(d, 13, 0))  # checada de mediodía, el día no ha terminado
        j = self.jornada(self.ana, d, ahora=aw(d, 14))
        self.assertFalse(j.salida_anticipada)

    def test_orden_en_lista(self):
        Empleado.objects.create(numero="9", nombre="Caro", email="caro@cruceros.com", fecha_alta=date(2020, 1, 1))
        self.beto.orden = 1
        self.beto.save()
        self.assertEqual([e.nombre for e in Empleado.objects.filter(checa_asistencia=True)], ["Beto", "Caro", "Ana"])


class FinDeSemanaSalidaComidaTests(Base):
    def test_sabado_salida_19_y_comida_en_rango(self):
        sab = LUNES - timedelta(days=2)  # sábado 21-nov
        self.marca(self.ana, aw(sab, 10, 0))
        self.marca(self.ana, aw(sab, 14, 0), tipo=Marcaje.COMIDA_INI, origen=Marcaje.WEB)
        self.marca(self.ana, aw(sab, 15, 0), tipo=Marcaje.COMIDA_FIN, origen=Marcaje.WEB)
        self.marca(self.ana, aw(sab, 18, 30))
        j = self.jornada(self.ana, sab)
        self.assertEqual(j.salida_programada, aw(sab, 19, 0))
        self.assertTrue(j.salida_anticipada)
        self.assertEqual(j.salida_antes_min, 30)
        self.assertFalse(j.comida.fuera_de_rango)
        self.assertEqual(j.comida.exceso_min, 0)

    def test_comida_fuera_de_rango_y_exceso(self):
        dom = LUNES - timedelta(days=1)
        self.marca(self.ana, aw(dom, 10, 0))
        self.marca(self.ana, aw(dom, 15, 20), tipo=Marcaje.COMIDA_INI, origen=Marcaje.WEB)
        self.marca(self.ana, aw(dom, 16, 30), tipo=Marcaje.COMIDA_FIN, origen=Marcaje.WEB)
        j = self.jornada(self.ana, dom)
        self.assertTrue(j.comida.fuera_de_rango)
        self.assertEqual(j.comida.exceso_min, 10)


def _excel_planeacion(filas_nombres, dias):
    """dias: lista de (fecha, [valor o ('Y',) amarillo o ('R',) rojo …])"""
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "NOVIEMBRE2026"
    ws.append([None] + list(range(1, len(filas_nombres) + 1)))
    ws.append(["FECHA DE ENTRADA"])
    ws.append(["NOMBRE CRUISELINE"] + filas_nombres)
    for r, (f, vals) in enumerate(dias, start=4):
        ws.cell(r, 1, datetime.combine(f, time()))
        for ci, v in enumerate(vals, start=2):
            c = ws.cell(r, ci)
            if isinstance(v, tuple):
                c.fill = PatternFill("solid", fgColor={"Y": "FFFFC000", "R": "FFFF0000"}[v[0]])
            else:
                c.value = v
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class PlaneacionTests(Base):
    def setUp(self):
        super().setUp()
        from .models import PlanDia

        self.PlanDia = PlanDia
        self.h3 = Horario.objects.get(clave_plan="3")
        self.carlos = Empleado.objects.create(numero="9", nombre="carlos x", email="cx@cruceros.com",
                                              fecha_alta=date(2026, 1, 1), alias_planeacion="CARLOS X.")
        sab = LUNES - timedelta(days=2)
        self.xlsx = _excel_planeacion(
            ["ANA", "BETO 13", "CARLOS X.", "ROX"],
            [
                (sab, [3, ("Y",), ("Y",), ("Y",)]),
                (LUNES, [2, "VAC", 1, ("Y",)]),
                (LUNES + timedelta(days=1), [("Y",), "SUSP", 1, ("Y",)]),
                (LUNES + timedelta(days=2), [("R",), ("R",), ("R",), ("R",)]),
            ],
        )

    def test_claves_de_turno(self):
        self.assertEqual(Horario.objects.get(nombre="Turno 9").clave_plan, "1")
        self.assertEqual(Horario.objects.get(nombre="Turno 11").clave_plan, "2")

    def test_analizar_y_aplicar(self):
        from .services import planeacion as pl

        an = pl.analizar(self.xlsx, hoy=LUNES)
        self.assertEqual(an.errores, [])
        nombres = {c.nombre: c.empleado for c in an.reconocidas}
        self.assertEqual(nombres["ANA"], self.ana)
        self.assertEqual(nombres["BETO 13"], self.beto)
        self.assertEqual(nombres["CARLOS X."], self.carlos)
        self.assertEqual(an.sin_empleado, [])  # ROX solo trae descansos: se ignora
        pl.aplicar(an, {c.clave for c in an.reconocidas}, {})
        P = self.PlanDia.objects
        self.assertEqual(P.get(empleado=self.ana, fecha=LUNES).horario, self.h11)
        self.assertEqual(P.get(empleado=self.beto, fecha=LUNES).codigo, "V")
        self.assertEqual(P.get(empleado=self.beto, fecha=LUNES + timedelta(days=1)).codigo, "SUSP")
        self.assertEqual(P.get(empleado=self.ana, fecha=LUNES + timedelta(days=1)).codigo, "R")
        self.assertEqual(P.get(empleado=self.ana, fecha=LUNES + timedelta(days=2)).codigo, "OH")

    def test_planeacion_manda_en_horario_y_codigos(self):
        from .services import planeacion as pl
        from .services.asistencia_mensual import matriz

        pl.aplicar(pl.analizar(self.xlsx, hoy=LUNES), {"col2", "col3", "col4"}, {})
        sab = LUNES - timedelta(days=2)
        # Ana (grupo 1 → 9:00 por rotación) ese lunes tiene turno 2 por planeación
        self.marca(self.ana, aw(LUNES, 11, 5))
        j = self.jornada(self.ana, LUNES)
        self.assertEqual(j.horario, self.h11)
        self.assertFalse(j.retardo)
        # El sábado le toca turno 3: es laborable, si no viene es falta
        j = self.jornada(self.ana, sab)
        self.assertTrue(j.laborable)
        self.assertTrue(j.falta)
        # El martes descansa por planeación: no es falta
        self.assertFalse(self.jornada(self.ana, LUNES + timedelta(days=1)).falta)
        fila = {f.empleado.id: f for f in matriz(sab, LUNES + timedelta(days=2), ahora=aw(LUNES + timedelta(days=7), 9))}
        cod = lambda e, i: fila[e.id].celdas[i].codigo
        self.assertEqual(cod(self.ana, 0), "AUS")
        self.assertEqual(cod(self.beto, 2), "V")
        self.assertEqual(cod(self.beto, 3), "SUSP")
        self.assertEqual(cod(self.ana, 4), "OH")
        self.assertEqual(fila[self.ana.id].celdas[2].plan, "2")

    def test_codigo_manual_manda_sobre_planeacion(self):
        from .models import CodigoDia
        from .services import planeacion as pl
        from .services.asistencia_mensual import matriz

        pl.aplicar(pl.analizar(self.xlsx, hoy=LUNES), {"col2", "col3", "col4"}, {})
        CodigoDia.objects.create(empleado=self.beto, fecha=LUNES, codigo="I")
        f = [x for x in matriz(LUNES, LUNES, ahora=aw(LUNES + timedelta(days=7), 9)) if x.empleado == self.beto][0]
        self.assertEqual(f.celdas[0].codigo, "I")

    def test_fijo_conserva_su_hora(self):
        from .services import planeacion as pl

        self.ana.tipo_horario, self.ana.horario_fijo = Empleado.FIJO, self.h9
        self.ana.save()
        pl.aplicar(pl.analizar(self.xlsx, hoy=LUNES), {"col2"}, {})
        self.assertEqual(self.jornada(self.ana, LUNES).horario, self.h9)
        self.assertFalse(self.jornada(self.ana, LUNES + timedelta(days=1)).laborable)

    def test_vistas(self):
        rh = User.objects.create_user("rh2", "rh2@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        f = io.BytesIO(self.xlsx)
        f.name = "PLANNING.xlsx"
        r = self.client.post(reverse("planeacion"), {"accion": "archivo", "archivo": f})
        self.assertEqual(r.status_code, 302)
        r = self.client.get(r["Location"])
        self.assertContains(r, "BETO 13")
        pk = Importacion.objects.latest("creado").pk
        r = self.client.post(reverse("planeacion_revisar", args=[pk]), {"accion": "aplicar", "hoja": "NOVIEMBRE2026", "incluir": ["col2", "col3", "col4"]})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.PlanDia.objects.count(), 12)
        r = self.client.get(reverse("planeacion") + "?mes=2026-11")
        self.assertContains(r, "Planeación mensual")
        r = self.client.post(reverse("planeacion"), {"accion": "celda", "mes": "2026-11", "empleado": self.ana.pk,
                                                     "fecha": LUNES.isoformat(), "valor": f"h:{self.h3.pk}"})
        self.assertEqual(self.PlanDia.objects.get(empleado=self.ana, fecha=LUNES).horario, self.h3)


class PuntosTests(Base):
    def setUp(self):
        super().setUp()
        from .models import RegistroPuntos

        self.R = RegistroPuntos
        self.hoy = date(2026, 11, 25)
        for e in (self.ana, self.beto):
            e.captura_puntos = True
            e.save()
        self.u_ana = self.u
        self.sup = Empleado.objects.create(numero="70", nombre="azu", email="azu@cruceros.com", fecha_alta=date(2020, 1, 1),
                                           es_supervisora=True)
        self.u_sup = User.objects.create_user("azu@cruceros.com", "azu@cruceros.com", "x")
        self.sup.usuario = self.u_sup
        self.sup.save()
        self.admin = User.objects.create_user("adm", "adm@cruceros.com", "x", is_staff=True)

    def test_permisos(self):
        from .services import puntos as pt

        d, ant = date(2026, 11, 3), date(2026, 10, 30)
        self.assertTrue(pt.puede_editar(self.u_ana, self.ana, d, self.hoy))
        self.assertFalse(pt.puede_editar(self.u_ana, self.ana, ant, self.hoy))  # mes anterior
        self.assertFalse(pt.puede_editar(self.u_ana, self.ana, date(2026, 11, 26), self.hoy))  # futuro
        self.assertFalse(pt.puede_editar(self.u_ana, self.beto, d, self.hoy))  # de otro
        self.assertFalse(pt.puede_editar(self.u_ana, None, d, self.hoy))  # RESA
        self.assertTrue(pt.puede_editar(self.u_sup, None, d, self.hoy))
        self.assertTrue(pt.puede_editar(self.u_sup, self.ana, d, self.hoy))  # supervisora corrige a los agentes
        self.assertFalse(pt.puede_editar(self.u_sup, None, ant, self.hoy))
        self.assertTrue(pt.puede_editar(self.admin, self.ana, ant, self.hoy))
        self.assertTrue(pt.puede_editar(self.admin, None, ant, self.hoy))

    def test_contratos_con_decimales(self):
        from decimal import Decimal

        from .services import cierre
        from .services import puntos as pt

        d = date(2026, 11, 4)
        pt.guardar(self.u_ana, self.ana, d, {"contratos": "1,5", "etapa4": "1"}, self.hoy)
        pt.guardar(self.admin, self.beto, d, {"contratos": "0.25"}, self.hoy)
        self.assertEqual(self.R.objects.get(empleado=self.ana, fecha=d).contratos, Decimal("1.50"))
        self.assertEqual(cierre.calcular(d)["bk"], Decimal("2.75"))
        pt.guardar(self.u_ana, self.ana, d, {"cabinas": "1.5", "ad": "0,5"}, self.hoy)
        self.assertEqual(cierre.calcular(d)["reports_ad"], Decimal("0.50"))

    def test_guardar_y_totales(self):
        from .services import puntos as pt

        d = date(2026, 11, 3)
        pt.guardar(self.u_ana, self.ana, d, {"contratos": "2", "cabinas": "3", "puntos_contrato": "1,38"}, self.hoy)
        pt.guardar(self.admin, self.beto, d, {"contratos": "1", "puntos_contrato": "0.31"}, self.hoy)
        pt.guardar(self.u_sup, None, d, {"contratos": "1", "puntos_contrato": "0.27"}, self.hoy)
        dias, mes = pt.bloques(date(2026, 11, 1), date(2026, 11, 30))
        b = [x for x in dias if x.fecha == d][0]
        self.assertEqual(b.total["contratos"], 4)
        self.assertEqual(str(b.total["puntos_contrato"]), "1.96")
        self.assertEqual(b.resa["contratos"], 1)
        self.assertEqual(mes.valores[self.ana.id]["cabinas"], 3)
        with self.assertRaises(pt.ErrorPuntos):
            pt.guardar(self.u_ana, self.ana, d, {"cabinas": "-1"}, self.hoy)
        with self.assertRaises(pt.ErrorPuntos):
            pt.guardar(self.u_ana, self.beto, d, {"contratos": "1"}, self.hoy)
        # Poner todo en cero borra el registro
        pt.guardar(self.admin, self.beto, d, {c: "0" for c in pt.CAMPOS}, self.hoy)
        self.assertFalse(self.R.objects.filter(empleado=self.beto).exists())
        self.assertTrue(pt.excel(date(2026, 11, 1), date(2026, 11, 30))[:2] == b"PK")

    def test_puntos_deshabilitado_para_agentes(self):
        self.client.force_login(self.u_ana)
        self.assertFalse(Configuracion.get().puntos_agentes)
        r = self.client.get(reverse("mi_jornada"))
        self.assertNotContains(r, reverse("mis_puntos"))
        self.assertRedirects(self.client.get(reverse("mis_puntos")), reverse("inicio"), fetch_redirect_response=False)
        Configuracion.objects.update(puntos_agentes=True)
        self.assertContains(self.client.get(reverse("mi_jornada")), reverse("mis_puntos"))

    def test_vistas(self):
        Configuracion.objects.update(puntos_agentes=True)
        from unittest import mock

        with mock.patch("django.utils.timezone.localdate", return_value=self.hoy):
            self.client.force_login(self.u_ana)
            r = self.client.get(reverse("mis_puntos"))
            self.assertContains(r, "Puntos ·")
            self.client.post(reverse("mis_puntos"), {"mes": "2026-11", "d20261104-contratos": "1", "d20261104-puntos_contrato": "1.1",
                                                     "d20261020-contratos": "9"})
            self.assertEqual(self.R.objects.get(empleado=self.ana, fecha=date(2026, 11, 4)).contratos, 1)
            self.assertEqual(self.client.get(reverse("puntos_equipo")).status_code, 302)  # agente no ve equipo
            self.client.force_login(self.u_sup)
            r = self.client.get(reverse("puntos_equipo") + "?mes=2026-11&dia=2026-11-04")
            self.assertContains(r, 'name="resa-contratos"')
            self.assertContains(r, f'name="e{self.ana.id}-contratos"')
            self.client.post(reverse("puntos_equipo"), {"mes": "2026-11", "dia": "2026-11-04", "resa-contratos": "2",
                                                         f"e{self.ana.id}-contratos": "7"})
            self.assertEqual(self.R.objects.get(empleado=None, fecha=date(2026, 11, 4)).contratos, 2)
            self.assertEqual(self.R.objects.get(empleado=self.ana, fecha=date(2026, 11, 4)).contratos, 7)  # la supervisora la corrigió
            self.client.force_login(self.admin)
            r = self.client.get(reverse("puntos_equipo") + "?mes=2026-11&dia=2026-11-04")
            self.assertContains(r, f'name="e{self.ana.id}-contratos"')
            self.assertEqual(self.client.get(reverse("puntos_equipo") + "?mes=2026-11&excel=1").status_code, 200)
            self.assertContains(self.client.get(reverse("puntos_equipo") + "?mes=2026-11&vista=mes"), "Total de")


class EquiposYPlanningTests(PlaneacionTests):
    def test_familia_color(self):
        from .services.planeacion import familia_color

        self.assertEqual(familia_color("FFFF00"), "amarillo")
        self.assertEqual(familia_color("#00B0F0"), "azul")
        self.assertEqual(familia_color("0F9ED5"), "azul")
        self.assertEqual(familia_color("A6A6A6"), "")

    def test_importa_equipo_por_color(self):
        from openpyxl import load_workbook
        from openpyxl.styles import PatternFill

        from .services import planeacion as pl

        nat = Empleado.objects.create(numero="80", nombre="nat", email="nat@cruceros.com", fecha_alta=date(2020, 1, 1),
                                      es_supervisora=True, color_equipo="#FFFF00")
        wb = load_workbook(io.BytesIO(self.xlsx))
        wb.active.cell(3, 2).fill = PatternFill("solid", fgColor="FFFFFF00")  # ANA en amarillo
        buf = io.BytesIO()
        wb.save(buf)
        an = pl.analizar(buf.getvalue(), hoy=LUNES)
        pl.aplicar(an, {c.clave for c in an.reconocidas}, {})
        self.ana.refresh_from_db()
        self.beto.refresh_from_db()
        self.assertEqual(self.ana.supervisora, nat)
        self.assertIsNone(self.beto.supervisora)

    def test_planning_del_agente(self):
        from .services import planeacion as pl

        pl.aplicar(pl.analizar(self.xlsx, hoy=LUNES), {"col2", "col3", "col4"}, {})
        self.client.force_login(self.u)
        r = self.client.get(reverse("planning") + f"?mes={LUNES:%Y-%m}")
        self.assertContains(r, "Tus semanas")
        self.assertContains(r, "BETO")  # ve a los compañeros
        self.assertContains(r, "Descansas")
        self.assertContains(r, "Entras <b>11:00</b>")


class RegistrosAgenteTests(Base):
    def test_registros_del_mes_con_excesos(self):
        from unittest import mock

        d = LUNES  # ana turno 9: 09:00–18:00, comida 13:00
        self.marca(self.ana, aw(d, 9, 20))
        self.marca(self.ana, aw(d, 11, 0), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 11, 25), Marcaje.DESC1_FIN, Marcaje.WEB)  # +10
        self.marca(self.ana, aw(d, 13, 0), Marcaje.COMIDA_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 14, 5), Marcaje.COMIDA_FIN, Marcaje.WEB)  # +5
        self.marca(self.ana, aw(d, 18, 40))  # 40 min después
        with mock.patch("django.utils.timezone.localdate", return_value=d + timedelta(days=2)):
            self.client.force_login(self.u)
            r = self.client.get(reverse("mis_registros"))
        self.assertEqual(r.status_code, 200)
        t = r.context["t"]
        self.assertEqual(t.tarde_min, 20)
        self.assertEqual(t.desc_min, 10)
        self.assertEqual(t.comida_min, 5)
        self.assertEqual(t.excedidos, 35)
        self.assertEqual(t.extra_min, 40)
        self.assertContains(r, "Sal a la hora de tu horario")
        self.assertContains(r, "Cumple con tu horario para dar el máximo, respeta tus descansos.")
        dias = [f["j"].fecha for f in r.context["filas"]]
        self.assertEqual(dias[0].day, 1)  # el mes completo desde el día 1 (domingo de descanso)
        self.assertEqual(r.context["filas"][0]["cel"].codigo, "R")

    def test_salida_antes_pide_confirmacion(self):
        from unittest import mock

        self.ana.marca_web = True
        self.ana.save()
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        self.client.force_login(self.u)
        with mock.patch("django.utils.timezone.now", return_value=aw(LUNES, 17, 30)), \
                mock.patch("django.utils.timezone.localdate", return_value=LUNES):
            r = self.client.post(reverse("marcar"), {"accion": "SALIDA"})
            self.assertIn("salida_antes=1", r["Location"])
            r = self.client.get(r["Location"])
            self.assertContains(r, "Salir de todos modos")
            r = self.client.post(reverse("marcar"), {"accion": "SALIDA", "confirmo_antes": "1"})
            self.assertIn("/confirmar/", r["Location"])


class VentanasDescansoTests(Base):
    def setUp(self):
        super().setUp()
        from .services import codigos

        self.cod = codigos
        self.ana.marca_web = True
        self.ana.save()
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)

    def _pedir(self, accion, h, m):
        from unittest import mock

        with mock.patch.object(self.cod, "_enviar"):
            return self.cod.solicitar_codigo(self.ana, accion, None, ahora=aw(LUNES, h, m))

    def test_plan_del_dia(self):
        from .services.jornada import jornada_hoy, plan_del_dia

        pd = plan_del_dia(jornada_hoy(self.ana, aw(LUNES, 9, 5)))
        self.assertEqual((pd.desc1[0], pd.desc1[1]), (aw(LUNES, 11), aw(LUNES, 12)))
        self.assertEqual((pd.desc2[0], pd.desc2[1]), (aw(LUNES, 16), aw(LUNES, 17)))
        self.assertIn("descanso 1 de 11:00 a 12:00", pd.texto())
        self.assertIn("comida a partir de las 13:00 (sal antes de las 14:00", pd.texto())
        self.assertIn("salida a las 18:00", pd.texto())

    def test_descanso_1_fuera_de_horario(self):
        with self.assertRaisesMessage(self.cod.ErrorMarcaje, "No es horario de descanso 1: todavía no es tu horario. Puedes tomarlo de 11:00 a 12:00."):
            self._pedir(Marcaje.DESC1_INI, 10, 30)
        with self.assertRaisesMessage(self.cod.ErrorMarcaje, "ya pasó tu horario"):
            self._pedir(Marcaje.DESC1_INI, 12, 10)
        self.assertTrue(self._pedir(Marcaje.DESC1_INI, 11, 15).pk)

    def test_comida_solo_desde_su_hora(self):
        with self.assertRaisesMessage(self.cod.ErrorMarcaje, "todavía no es tu hora de comida. Puedes salir a comer de 13:00 a antes de las 14:00"):
            self._pedir(Marcaje.COMIDA_INI, 12, 55)
        with self.assertRaisesMessage(self.cod.ErrorMarcaje, "ya pasó tu horario para salir a comer"):
            self._pedir(Marcaje.COMIDA_INI, 14, 0)
        self.assertTrue(self._pedir(Marcaje.COMIDA_INI, 13, 45).pk)

    def test_comida_antes_de_hora_es_incidencia(self):
        from .services.jornada import jornada_hoy

        self.marca(self.ana, aw(LUNES, 12, 40), Marcaje.COMIDA_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 13, 40), Marcaje.COMIDA_FIN, Marcaje.WEB)
        j = jornada_hoy(self.ana, aw(LUNES, 15, 0))
        self.assertTrue(j.comida.fuera_de_rango)
        self.assertIn("Comida: salió a las 12:40, antes de su hora (13:00)", j.incidencias)

    def test_descanso_2_depende_del_regreso_de_comida(self):
        self.marca(self.ana, aw(LUNES, 11, 10), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 11, 25), Marcaje.DESC1_FIN, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 13, 20), Marcaje.COMIDA_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 14, 20), Marcaje.COMIDA_FIN, Marcaje.WEB)
        with self.assertRaisesMessage(self.cod.ErrorMarcaje, "Puedes tomarlo de 16:20 a 17:00"):
            self._pedir(Marcaje.DESC2_INI, 16, 0)
        self.assertTrue(self._pedir(Marcaje.DESC2_INI, 16, 30).pk)

    def test_descanso_2_disponible_si_paso_el_1(self):
        self.marca(self.ana, aw(LUNES, 13, 0), Marcaje.COMIDA_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 14, 0), Marcaje.COMIDA_FIN, Marcaje.WEB)
        self.assertIn(Marcaje.DESC2_INI, self.cod.acciones_disponibles(self.ana, aw(LUNES, 16, 10)))

    def test_jornada_muestra_tu_dia(self):
        from unittest import mock

        self.client.force_login(self.u)
        with mock.patch("django.utils.timezone.now", return_value=aw(LUNES, 9, 30)), \
                mock.patch("django.utils.timezone.localdate", return_value=LUNES):
            r = self.client.get(reverse("mi_jornada"))
        self.assertContains(r, "Tu día")
        self.assertContains(r, "11:00 – 12:00")


class VentanasFinDeSemanaTests(Base):
    def test_sabado_comida_flexible(self):
        from .services.jornada import jornadas, plan_del_dia

        sab = LUNES - timedelta(days=2)
        j = jornadas([self.ana], sab, sab, aw(sab, 10, 30))[0]
        pd = plan_del_dia(j)
        self.assertEqual((pd.desc1[0], pd.desc1[1]), (aw(sab, 12), aw(sab, 14)))
        self.assertIn("comida de 1 hora, entre 13:00 y 15:00", pd.texto())
        self.assertIn("salida a las 19:00", pd.texto())


class HistorialEmpleadoTests(Base):
    def test_historial_con_rango_y_excel(self):
        rh = User.objects.create_user("rh9", "rh9@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        d = LUNES
        self.marca(self.ana, aw(d, 9, 20))
        self.marca(self.ana, aw(d, 11, 10), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(d, 11, 30), Marcaje.DESC1_FIN, Marcaje.WEB)  # +5
        self.marca(self.ana, aw(d, 18, 5))
        self.marca(self.ana, aw(d + timedelta(days=1), 9, 0))
        self.marca(self.ana, aw(d + timedelta(days=1), 17, 30))
        self.ana.nombre_completo = "Ana Pech Can"
        self.ana.save()
        q = {"empleado": self.ana.pk, "desde": d.isoformat(), "hasta": (d + timedelta(days=2)).isoformat()}
        from unittest import mock

        with mock.patch("django.utils.timezone.localdate", return_value=d + timedelta(days=3)):
            r = self.client.get(reverse("historial_empleado"), q)
            t = r.context["t"]
            self.assertContains(r, "Ana Pech Can")
            self.assertEqual(t.retardos, 1)
            self.assertEqual(t.tarde_min, 20)
            self.assertEqual(t.desc1_tomados, 1)
            self.assertEqual(t.desc1_no, 1)
            self.assertEqual(t.desc2_no, 2)
            self.assertEqual(t.comida_no, 2)
            self.assertEqual(t.desc_min, 5)
            self.assertEqual(t.antes_dias, 1)
            self.assertEqual(t.faltas, 1)  # miércoles sin registros
            r = self.client.get(reverse("historial_empleado"), {**q, "excel": "1"})
            self.assertEqual(r.status_code, 200)
            # Sin empleado: pide elegir
            r = self.client.get(reverse("historial_empleado"))
            self.assertContains(r, "Elige un empleado")
            # Rango largo permitido (hasta 1 año)
            r = self.client.get(reverse("historial_empleado"), {**q, "desde": "2026-01-01", "hasta": "2026-11-30"})
            self.assertTrue(r.context["form"].is_valid())


class ContabilidadYDatosNominaTests(Base):
    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import Group

        self.ana.numero, self.ana.numero_nomina = "54", "CRUV0177"
        self.ana.save()
        self.beto.numero_nomina = "CRUV00112"
        self.beto.save()
        self.conta = User.objects.create_user("conta@cruceros.com", "conta@cruceros.com", "x")
        self.conta.groups.add(Group.objects.get_or_create(name="Contabilidad")[0])
        self.admin = User.objects.create_user("adm2", "adm2@cruceros.com", "x", is_staff=True)

    def test_consecutivos(self):
        from .forms import siguiente_id, siguiente_nomina

        self.assertEqual(siguiente_id(), "55")
        self.assertEqual(siguiente_nomina(), "CRUV0178")

    def _datos_alta(self, **extra):
        d = {"numero": "55", "numero_nomina": "CRUV0178", "nombre": "carlos r", "fecha_alta": "2026-11-09",
             "tipo_horario": "ROTATIVO", "grupo_rotacion": "1", "marca_web": "on",
             "apellido_paterno": "Alvarado", "apellido_materno": "Franco", "nombres": "Carlos Rodrigo",
             "rfc": "aafc900720496", "curp": "AAFC900720HDFLRR09", "nss": "28129001518", "fecha_nacimiento": "1990-07-20",
             "infonavit": "NO", "tipo_beneficios": "Ley", "prest_vacaciones": "12", "prima_vacacional": "0.25",
             "aguinaldo_dias": "15", "correo_personal": "franco.carlosr90@gmail.com", "periodicidad_pago": "Quincenal",
             "sueldo_diario": "$333.33", "sueldo_mensual": "$10,000.00", "tipo_empleado": "CONFIANZA",
             "tipo_contrato": "Contrato de trabajo con capacitación inicial", "tipo_jornada": "Mixta",
             "regimen_pago": "Sueldos", "sindicalizado": "No Sindicalizado"}
        d.update(extra)
        return d

    def test_contabilidad_da_de_alta_con_datos_de_nomina(self):
        self.client.force_login(self.conta)
        r = self.client.get(reverse("empleado_nuevo"))
        self.assertContains(r, 'value="55"')
        self.assertContains(r, 'value="CRUV0178"')
        self.assertNotContains(r, "Rol Contabilidad")  # solo el admin asigna roles
        r = self.client.post(reverse("empleado_nuevo"), self._datos_alta())
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        e = Empleado.objects.get(numero="55")
        self.assertEqual(e.nombre_completo, "ALVARADO FRANCO CARLOS RODRIGO")
        self.assertEqual(e.rfc, "AAFC900720496")
        self.assertEqual(str(e.sueldo_mensual), "10000.00")
        self.assertEqual(e.fecha_nacimiento, date(1990, 7, 20))

    def test_validaciones(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("empleado_nuevo"), self._datos_alta(rfc="XX", curp="ABC", nss="123"))
        f = r.context["form"]
        self.assertIn("rfc", f.errors)
        self.assertIn("curp", f.errors)
        self.assertIn("nss", f.errors)

    def test_contabilidad_solo_ve_la_ficha(self):
        self.client.force_login(self.conta)
        r = self.client.get(reverse("empleado_editar", args=[self.ana.pk]))
        self.assertContains(r, "Solo consulta")
        self.assertNotContains(r, ">Guardar<")
        self.client.post(reverse("empleado_editar", args=[self.ana.pk]), {"nombre": "otra"})
        self.ana.refresh_from_db()
        self.assertNotEqual(self.ana.nombre, "otra")

    def test_permisos_de_contabilidad(self):
        self.client.force_login(self.conta)
        for nombre in ("asistencia_mensual", "reporte_detalle", "empleados", "vacaciones_rh",
                       "pedidos_dia", "menu_semanal", "comedor_nomina", "reporte_comedor"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 200, nombre)
        self.assertEqual(self.client.get(reverse("asistencia_mensual") + "?excel=1").status_code, 200)
        for nombre in ("tablero", "puntos_equipo", "cierre_diario", "configuracion", "importar", "horarios_semanales", "reporte_bonos", "historial_empleado",
                       "planeacion", "dias_libres"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 302, nombre)
        self.assertEqual(self.client.get(reverse("empleado_baja", args=[self.ana.pk])).status_code, 302)
        # No cambia códigos de asistencia ni registra vacaciones
        self.client.post(reverse("asistencia_mensual"), {"accion": "celda", "empleado": self.ana.pk,
                                                         "fecha": LUNES.isoformat(), "codigo": "V"})
        from .models import CodigoDia

        self.assertFalse(CodigoDia.objects.exists())
        r = self.client.get(reverse("vacaciones_rh"))
        self.assertNotContains(r, ">Aprobar<")
        self.assertNotContains(r, "Puntos de venta")

    def test_admin_asigna_rol(self):
        self.client.force_login(self.admin)
        u = User.objects.create_user("beto@cruceros.com", "beto@cruceros.com", "x")
        self.beto.usuario = u
        self.beto.nombre_completo = "BETO UC"
        self.beto.save()
        r = self.client.get(reverse("empleado_editar", args=[self.beto.pk]))
        self.assertContains(r, "Rol Contabilidad")
        from .forms import EmpleadoForm

        f = EmpleadoForm(instance=self.beto)
        post = {}
        for name, field in f.fields.items():
            v = f[name].value()
            if v is None or v is False:
                continue
            post[name] = "on" if v is True else (v.isoformat() if hasattr(v, "isoformat") else v)
        post["rol_contabilidad"] = "on"
        r = self.client.post(reverse("empleado_editar", args=[self.beto.pk]), post)
        self.assertEqual(r.status_code, 302, r.context and r.context["form"].errors)
        self.assertTrue(u.groups.filter(name="Contabilidad").exists())

    def test_carga_con_encabezados_de_contabilidad(self):
        from openpyxl import Workbook

        from .services import empleados_excel as ex

        wb = Workbook()
        ws = wb.active
        ws.append(["NO. DE EMPLEADO", "Nombre interno", "APELLIDO PATERNO", "APELLIDO MATERNO", "NOMBRE DEL EMPLEADO",
                   "RFC", "CURP", "NUMERO DE SEGURO SOCIAL", "FECHA DE NACIMIENTO", "FECHA DE INICIO", "SUELDO DIARIO",
                   "SUELDO MENSUAL", "PERIODICIDAD DEL PAGO", "CORREO ELECTRONICO", "Fecha de ingreso"])
        ws.append(["", "raul2", "ALVARADO", "FRANCO", "CARLOS RODRIGO", "AAFC900720496", "AAFC900720HDFLRR09",
                   "28129001518", "20-jul.-1990", "", " $333.33 ", " $10,000.00 ", "Quincenal ",
                   "franco.carlosr90@gmail.com", "09/11/2026"])
        buf = io.BytesIO()
        wb.save(buf)
        an = ex.analizar("x.xlsx", buf.getvalue())
        self.assertEqual(an.errores, [])
        f = an.filas[0]
        self.assertEqual(f.errores, [])
        self.assertEqual(f.datos["numero"], "55")
        self.assertEqual(f.datos["numero_nomina"], "CRUV0178")
        self.assertEqual(f.datos["nombre_completo"], "ALVARADO FRANCO CARLOS RODRIGO")
        self.assertEqual(f.datos["fecha_nacimiento"], date(1990, 7, 20))
        self.assertEqual(str(f.datos["sueldo_mensual"]), "10000.00")


class DepurarTests(Base):
    def test_borra_noviembre_y_conserva_vacaciones(self):
        from .models import CodigoDia, DiaLibre

        self.marca(self.ana, aw(date(2026, 11, 30), 9, 0))
        self.marca(self.ana, aw(date(2026, 12, 1), 9, 0))
        CodigoDia.objects.create(empleado=self.ana, fecha=date(2026, 11, 3), codigo="AB")
        CodigoDia.objects.create(empleado=self.ana, fecha=date(2026, 11, 4), codigo="V")
        CodigoDia.objects.create(empleado=self.ana, fecha=date(2026, 12, 2), codigo="I")
        DiaLibre.objects.create(empleado=self.beto, fecha=date(2026, 11, 10), tipo=DiaLibre.VACACIONES)
        admin = User.objects.create_user("adm3", "adm3@cruceros.com", "x", is_staff=True)
        self.client.force_login(admin)
        url = reverse("depurar_registros") + "?hasta=2026-11-30"
        r = self.client.get(url)
        self.assertContains(r, "Borrar 2 registros")
        self.assertEqual(self.client.get(url + "&respaldo=1").status_code, 200)
        self.client.post(reverse("depurar_registros"), {"hasta": "2026-11-30", "confirmar": "no"})
        self.assertEqual(Marcaje.objects.count(), 2)  # sin confirmar no borra
        self.client.post(reverse("depurar_registros"), {"hasta": "2026-11-30", "confirmar": "borrar"})
        self.assertEqual(Marcaje.objects.count(), 1)
        self.assertEqual(sorted(CodigoDia.objects.values_list("codigo", flat=True)), ["I", "V"])
        self.assertEqual(DiaLibre.objects.count(), 1)



class MetasPuntosTests(Base):
    def test_grupos_por_antiguedad_regla_del_10(self):
        from .services import puntos as pt

        dic = date(2026, 12, 1)
        casos = [(date(2026, 6, 5), pt.GRUPO_SEMESTRE), (date(2026, 6, 10), pt.GRUPO_SEMESTRE),
                 (date(2026, 6, 15), pt.GRUPO_NUEVO), (date(2025, 12, 10), pt.GRUPO_ANIO),
                 (date(2025, 12, 11), pt.GRUPO_SEMESTRE), (date(2026, 11, 9), pt.GRUPO_NUEVO)]
        for alta, esperado in casos:
            self.ana.fecha_alta = alta
            self.assertEqual(pt.grupo(self.ana, dic), esperado, alta)
        self.ana.fecha_alta = date(2026, 6, 15)
        self.assertEqual(pt.mes_que_cambia(self.ana, dic), date(2027, 1, 1))

    def test_avance_y_edicion_de_metas(self):
        Configuracion.objects.update(puntos_agentes=True)
        from decimal import Decimal

        from .models import RegistroPuntos
        from .services import puntos as pt

        hoy = date(2026, 12, 15)
        self.ana.captura_puntos = True
        self.ana.fecha_alta = date(2024, 1, 1)
        self.ana.save()
        RegistroPuntos.objects.create(empleado=self.ana, fecha=date(2026, 12, 2), contratos=2, puntos_contrato=Decimal("10"),
                                      puntos_ad=Decimal("1.5"), puntos_e4=Decimal("0.5"))
        a = pt.avance(date(2026, 12, 1), [self.ana])[0]
        self.assertEqual((a.meta, a.puntos, a.porcentaje), (Decimal("22"), Decimal("12.00"), 54))
        sup = Empleado.objects.create(numero="71", nombre="nat", email="nat2@cruceros.com", fecha_alta=date(2020, 1, 1),
                                      es_supervisora=True)
        u = User.objects.create_user("nat2@cruceros.com", "nat2@cruceros.com", "x")
        sup.usuario = u
        sup.save()
        pt.guardar_metas(u, date(2026, 12, 1), "20", "15", hoy)
        self.assertEqual(pt.metas_del_mes(date(2027, 1, 1))[:2], (Decimal("20.00"), Decimal("15.00")))  # se hereda
        with self.assertRaises(pt.ErrorPuntos):
            pt.guardar_metas(u, date(2026, 11, 1), "1", "1", hoy)  # mes pasado: solo administrador
        with self.assertRaises(pt.ErrorPuntos):
            pt.guardar_metas(self.u, date(2026, 12, 1), "1", "1", hoy)  # agente no
        from unittest import mock

        with mock.patch("django.utils.timezone.localdate", return_value=hoy):
            self.client.force_login(u)
            r = self.client.get(reverse("puntos_equipo") + "?mes=2026-12&vista=metas")
            self.assertContains(r, "Más de 1 año")
            self.assertContains(r, 'name="meta_anio"')
            self.client.force_login(self.u)
            r = self.client.get(reverse("mis_puntos"))
            self.assertContains(r, "<b>20 puntos</b>")  # solo la meta; el avance está oculto
            self.assertNotContains(r, "12 de 20 puntos")


class AdministradoresTests(Base):
    def test_jorge_y_enviar_acceso(self):
        from django.core import mail

        jorge = User.objects.get(username="jorgeramirez@cruiseline.eu")
        self.assertTrue(jorge.is_staff)
        self.assertFalse(jorge.has_usable_password())
        self.assertFalse(Empleado.objects.get(usuario=jorge).checa_asistencia)  # solo pide comida; no checa
        admin = User.objects.create_user("adm4", "adm4@cruceros.com", "x", is_staff=True)
        self.client.force_login(admin)
        r = self.client.get(reverse("configuracion"))
        self.assertContains(r, "Jorge Ramírez")
        self.assertContains(r, "No checa")
        self.client.post(reverse("admin_enviar_acceso", args=[jorge.pk]))
        jorge.refresh_from_db()
        self.assertTrue(jorge.has_usable_password())
        self.assertEqual(mail.outbox[-1].to, ["jorgeramirez@cruiseline.eu"])
        self.assertIn("Contraseña temporal", mail.outbox[-1].body)


class MetaGlobalTests(Base):
    def test_meta_global_diciembre_y_permisos(self):
        Configuracion.objects.update(puntos_agentes=True)
        from decimal import Decimal
        from unittest import mock

        from .models import RegistroPuntos
        from .services import puntos as pt

        dic = date(2026, 12, 1)
        self.assertEqual(pt.meta_global(dic), Decimal("500"))
        self.assertEqual(pt.meta_global(date(2027, 1, 1)), Decimal("500"))  # se hereda
        self.ana.captura_puntos = True
        self.ana.save()
        RegistroPuntos.objects.create(empleado=self.ana, fecha=dic, puntos_contrato=Decimal("40"), puntos_e4=Decimal("10"))
        RegistroPuntos.objects.create(empleado=None, fecha=dic, puntos_contrato=Decimal("50"))  # RESA también suma
        g = pt.avance_global(dic)
        self.assertEqual((g.puntos, g.porcentaje, g.faltan, g.agentes_con_puntos), (Decimal("100.00"), 20, Decimal("400.00"), 1))
        hoy = date(2026, 12, 15)
        with self.assertRaises(pt.ErrorPuntos):
            pt.guardar_metas(self.u, dic, "22", "18", hoy, "1")  # un agente no puede
        admin = User.objects.create_user("adm5", "adm5@cruceros.com", "x", is_staff=True)
        pt.guardar_metas(admin, dic, "22", "18", hoy, "600")
        self.assertEqual(pt.meta_global(dic), Decimal("600.00"))
        with mock.patch("django.utils.timezone.localdate", return_value=hoy):
            self.client.force_login(self.u)
            r = self.client.get(reverse("mis_puntos"))
            self.assertContains(r, "Meta del equipo")
            self.assertContains(r, "<b>600 puntos</b>")
            self.assertNotContains(r, "100 de 600 puntos")
            self.assertNotContains(r, "RESA y total del equipo")


class VacacionDesdeAsistenciaTests(Base):
    def test_v_en_asistencia_resta_y_sale_en_calendario_y_planning(self):
        from unittest import mock

        from .models import CodigoDia, DiaLibre, SolicitudVacaciones
        from .services import asistencia_mensual as am
        from .services import vacaciones as vac

        rh = User.objects.create_user("rh7", "rh7@cruceros.com", "x", is_staff=True)
        hoy = date(2026, 12, 1)
        self.ana.fecha_alta = date(2024, 1, 1)
        self.ana.vac_quedan_corte, self.ana.vac_corte = 10, date(2026, 11, 30)
        self.ana.save()
        with mock.patch("django.utils.timezone.localdate", return_value=hoy):
            antes = vac.saldo(self.ana, hoy).disponibles
            am.poner_codigo([self.ana], hoy, hoy, "V", "", rh)
            self.assertEqual(vac.saldo(self.ana, hoy).disponibles, antes - 1)
            sol = SolicitudVacaciones.objects.get(empleado=self.ana, desde=hoy)
            self.assertEqual((sol.estado, sol.dias), ("APROBADA", 1))
            self.assertTrue(DiaLibre.objects.filter(empleado=self.ana, fecha=hoy, tipo=DiaLibre.VACACIONES).exists())
            # Calendario de vacaciones (RH)
            self.client.force_login(rh)
            r = self.client.get(reverse("vacaciones_rh") + "?mes=2026-12")
            self.assertContains(r, self.ana.nombre)
            # Planning del agente
            self.client.force_login(self.u)
            r = self.client.get(reverse("planning") + "?mes=2026-12")
            self.assertContains(r, "Vacaciones (registrado en Asistencia)")
            # Repetir la V no duplica; quitarla devuelve el día
            am.poner_codigo([self.ana], hoy, hoy, "V", "", rh)
            self.assertEqual(SolicitudVacaciones.objects.filter(empleado=self.ana, estado="APROBADA").count(), 1)
            am.poner_codigo([self.ana], hoy, hoy, "AUTO", "", rh)
            self.assertEqual(vac.saldo(self.ana, hoy).disponibles, antes)
            self.assertFalse(DiaLibre.objects.filter(empleado=self.ana, fecha=hoy).exists())
            # Cancelar en Vacaciones quita la V de Asistencia
            am.poner_codigo([self.ana], hoy, hoy, "V", "", rh)
            sol = SolicitudVacaciones.objects.get(empleado=self.ana, desde=hoy, estado="APROBADA")
            vac.cancelar(sol, rh, por_rh=True)
            self.assertFalse(CodigoDia.objects.filter(empleado=self.ana, fecha=hoy).exists())


class CierreDiarioTests(Base):
    def test_guardar_y_enviar(self):
        from django.core import mail
        from django.contrib.auth.models import User
        from .models import CierreDiario, Configuracion

        sup = Empleado.objects.create(numero="990", nombre="natali", email="natali@cruceros.com", es_supervisora=True,
                                      usuario=User.objects.create_user("natali", password="x"))
        self.client.force_login(sup.usuario)
        r = self.client.post(reverse("cierre_diario"), {
            "fecha": "2026-11-30", "agents": "22", "bk": "31", "reports_ad": "13", "points_bk": "19.66",
            "points_report_ad": "5.76", "total_points": "", "destinatarios": "jefe@cruiseline.eu, otro@cruceros.com",
            "accion": "enviar"})
        self.assertEqual(r.status_code, 302)
        c = CierreDiario.objects.get(fecha=date(2026, 11, 30))
        self.assertEqual(str(c.total_points), "25.42")
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["jefe@cruiseline.eu", "otro@cruceros.com"])
        self.assertEqual(m.cc, ["natali@cruceros.com"])
        self.assertEqual(m.reply_to, ["natali@cruceros.com"])
        self.assertIn("Cierre del día", m.from_email)
        self.assertIn("25.42", m.alternatives[0][0])
        self.assertIn("jefe@cruiseline.eu", Configuracion.get().cierre_destinatarios)
        r = self.client.get(reverse("cierre_diario") + "?fecha=2026-11-30")
        self.assertContains(r, "jefe@cruiseline.eu")
        from .models import CierreEnvio
        self.assertEqual(CierreEnvio.objects.get().total_points, c.total_points)
        self.assertContains(r, "Cierres enviados")
        self.assertContains(r, "<b>25.42</b>")

    def test_agente_no_entra(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("cierre_diario"))
        self.assertEqual(r.status_code, 302)


class CierreAutomaticoTests(Base):
    def test_envio_una_vez_despues_de_la_hora(self):
        from django.core import mail
        from .models import CierreDiario
        from .services import cierre as ci

        cfg = Configuracion.get()
        cfg.cierre_auto_correos = "natali@cruceros.com"
        cfg.save()
        self.assertIsNone(ci.envio_automatico(aw(LUNES, 20, 59)))
        CierreDiario.objects.create(fecha=LUNES, agents=22, bk=31, reports_ad=13, points_bk="19.66",
                                    points_report_ad="5.76", total_points="25.42")
        self.assertIn("natali@cruceros.com", ci.envio_automatico(aw(LUNES, 21, 0)))
        self.assertIsNone(ci.envio_automatico(aw(LUNES, 21, 5)))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["natali@cruceros.com"])
        self.assertIn("25.42", mail.outbox[0].alternatives[0][0])
        from .models import CierreEnvio
        self.assertEqual(CierreEnvio.objects.get().tipo, "AUTO")

    def test_sin_capturar_avisa(self):
        from django.core import mail
        from .services import cierre as ci

        cfg = Configuracion.get()
        cfg.cierre_auto_correos = "natali@cruceros.com"
        cfg.save()
        from .models import RegistroPuntos

        self.ana.captura_puntos = True
        self.ana.save()
        RegistroPuntos.objects.create(empleado=self.ana, fecha=LUNES, contratos=2, etapa4=1, ad=3,
                                      puntos_contrato="1.50", puntos_e4="0.25", puntos_ad="0.10")
        RegistroPuntos.objects.create(empleado=None, fecha=LUNES, contratos=1, puntos_contrato="1.00")
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        c = ci.calcular(LUNES)
        self.assertEqual((c["agents"], c["bk"], c["reports_ad"]), (1, 4, 3))
        self.assertEqual((str(c["points_bk"]), str(c["points_report_ad"]), str(c["total_points"])), ("2.75", "0.10", "2.85"))
        ci.envio_automatico(aw(LUNES, 21, 30))
        self.assertIn("2.85", mail.outbox[0].alternatives[0][0])


class CodigoAdminEnHoyTests(Base):
    def test_a_quita_retardo_y_marca_trabajando(self):
        from .models import CodigoDia
        from .services.jornada import jornada_hoy

        self.marca(self.ana, aw(LUNES, 10, 0), Marcaje.ENTRADA, Marcaje.WEB)
        j = jornada_hoy(self.ana, aw(LUNES, 11, 0))
        self.assertTrue(j.retardo)
        CodigoDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="A")
        j = jornada_hoy(self.ana, aw(LUNES, 11, 0))
        self.assertFalse(j.retardo)
        self.assertEqual(j.minutos_tarde, 0)
        self.assertEqual(j.tarde_justificado_min, 60)
        self.assertFalse(any(i.startswith("Retardo") for i in j.incidencias))

    def test_remoto_con_a_aparece_trabajando(self):
        from unittest import mock
        from .models import CodigoDia

        from django.contrib.auth.models import User

        adm = User.objects.create_user("adm2", "adm2@cruceros.com", "x", is_staff=True)
        CodigoDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="A", actualizado_por=adm)
        self.client.force_login(adm)
        with mock.patch("django.utils.timezone.now", return_value=aw(LUNES, 11, 0)), \
                mock.patch("django.utils.timezone.localdate", return_value=LUNES):
            r = self.client.get(reverse("tablero"))
        self.assertContains(r, "Asistencia puesta por el administrador")
        self.assertContains(r, "Trabajando")


class SoloEntradaSalidaTests(Base):
    def test_sin_pausas(self):
        from .services import codigos
        from .services.jornada import jornada_hoy, plan_del_dia

        self.ana.solo_entrada_salida = True
        self.ana.marca_web = True
        self.ana.save()
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 13, 0)), [Marcaje.SALIDA])
        j = jornada_hoy(self.ana, aw(LUNES, 13, 0))
        self.assertNotIn("comida", plan_del_dia(j).texto())
        self.assertIn("salida a las 18:00", plan_del_dia(j).texto())


class TurnoPlanningTests(TestCase):
    def test_turno_por_hora_de_entrada(self):
        from types import SimpleNamespace as N
        from .views_planeacion import turno_txt

        lunes, sabado, domingo = date(2026, 12, 7), date(2026, 12, 5), date(2026, 12, 6)
        self.assertEqual(turno_txt(N(entrada=time(9, 0)), lunes), "1")
        self.assertEqual(turno_txt(N(entrada=time(10, 0)), lunes), "3")
        self.assertEqual(turno_txt(N(entrada=time(12, 0)), lunes), "2")
        self.assertEqual(turno_txt(N(entrada=time(11, 0)), lunes), "2")
        self.assertEqual(turno_txt(N(entrada=time(9, 0)), sabado), "3")
        self.assertEqual(turno_txt(N(entrada=time(12, 0)), domingo), "3")


class DireccionYPlanningTests(Base):
    def test_solo_superusuario_da_de_baja(self):
        from django.contrib.auth.models import User

        adm = User.objects.create_user("rh1", "rh1@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        self.assertEqual(self.client.get(reverse("empleado_baja", args=[self.ana.pk])).status_code, 302)
        adm.is_superuser = True
        adm.save()
        self.assertEqual(self.client.get(reverse("empleado_baja", args=[self.ana.pk])).status_code, 200)

    def test_mes_visible_agente(self):
        from .views_planeacion import mes_visible_agente

        self.assertEqual(mes_visible_agente(date(2026, 12, 1)), date(2026, 12, 1))
        self.assertEqual(mes_visible_agente(date(2026, 12, 23)), date(2026, 12, 1))
        self.assertEqual(mes_visible_agente(date(2026, 12, 24)), date(2027, 1, 1))

    def test_directivo_no_aparece_en_hoy_y_pide_comida(self):
        from django.contrib.auth.models import User
        from .services.jornada import jornada_hoy

        self.ana.checa_asistencia = False
        self.ana.save()
        self.assertFalse(jornada_hoy(self.ana, aw(LUNES, 11, 0)).laborable)
        adm = User.objects.create_user("rh2", "rh2@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        r = self.client.get(reverse("tablero"))
        self.assertNotContains(r, self.ana.nombre_completo or "ZZZ-no")


class CambioHorarioTests(Base):
    def test_intercambio_quita_retardo_y_ajusta_plan(self):
        from .services import cambios
        from .services.jornada import horario_de, jornada_hoy, plan_del_dia

        # Ana 9:00, Beto 11:00 → cambian: Ana a las 11 y Beto a las 9
        self.marca(self.ana, aw(LUNES, 11, 0), Marcaje.ENTRADA, Marcaje.WEB)
        self.assertTrue(jornada_hoy(self.ana, aw(LUNES, 12, 0)).retardo)
        cambios.intercambiar(LUNES, self.ana, self.beto)
        self.assertEqual(horario_de(self.ana, LUNES), self.h11)
        self.assertEqual(horario_de(self.beto, LUNES), self.h9)
        j = jornada_hoy(self.ana, aw(LUNES, 12, 0))
        self.assertFalse(j.retardo)
        self.assertEqual(j.cambio.con, self.beto)
        self.assertIn(f"comida a partir de las {self.h11.comida_inicio:%H:%M}", plan_del_dia(j).texto())
        # Deshacer: vuelve cada quien a su horario
        cambios.deshacer(j.cambio)
        self.assertEqual(horario_de(self.ana, LUNES), self.h9)
        self.assertEqual(horario_de(self.beto, LUNES), self.h11)

    def test_retardo_compartido_en_cambio_de_turno(self):
        from .models import CodigoDia
        from .services import cambios
        from .services.jornada import jornada_hoy, jornadas

        cambios.intercambiar(LUNES, self.ana, self.beto)  # Ana entra a las 11, Beto a las 9
        self.marca(self.ana, aw(LUNES, 10, 55), Marcaje.ENTRADA, Marcaje.WEB)  # Ana llega bien
        self.marca(self.beto, aw(LUNES, 9, 30), Marcaje.ENTRADA, Marcaje.WEB)  # Beto llega 30 min tarde
        b = jornada_hoy(self.beto, aw(LUNES, 12, 0))
        a = jornada_hoy(self.ana, aw(LUNES, 12, 0))
        self.assertTrue(b.retardo)
        self.assertIsNone(b.retardo_de)
        self.assertTrue(a.retardo)
        self.assertEqual((a.retardo_de, a.minutos_tarde), (self.beto, b.minutos_tarde))
        self.assertTrue(any("compartido" in i for i in a.incidencias))
        self.assertEqual(b.retardo_comparte_con, self.ana)  # Beto sabe que su retardo también le cuenta a Ana
        self.client.force_login(self.u)
        from unittest import mock

        from django.utils import timezone as tz

        with mock.patch.object(tz, "now", return_value=aw(LUNES, 12, 0)):
            r = self.client.get(reverse("mi_jornada"))
        self.assertContains(r, "tienes un retardo por tu compañero")
        # juntos en el mismo cálculo da lo mismo
        js = {j.empleado.id: j for j in jornadas([self.ana, self.beto], LUNES, LUNES, aw(LUNES, 12, 0))}
        self.assertTrue(js[self.ana.id].retardo and js[self.beto.id].retardo)
        # Con «A» del administrador a Ana, ella queda sin retardo
        CodigoDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="A")
        self.assertFalse(jornada_hoy(self.ana, aw(LUNES, 12, 0)).retardo)

    def test_sin_retardo_de_nadie_no_se_comparte(self):
        from .services import cambios
        from .services.jornada import jornada_hoy

        cambios.intercambiar(LUNES, self.ana, self.beto)
        self.marca(self.ana, aw(LUNES, 11, 0), Marcaje.ENTRADA, Marcaje.WEB)
        self.marca(self.beto, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        self.assertFalse(jornada_hoy(self.ana, aw(LUNES, 12, 0)).retardo)
        self.assertFalse(jornada_hoy(self.beto, aw(LUNES, 12, 0)).retardo)

    def test_vista(self):
        from django.contrib.auth.models import User

        adm = User.objects.create_user("adm3", "adm3@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        r = self.client.post(reverse("cambio_horario"), {"fecha": LUNES.isoformat(), "empleado": self.ana.pk, "con": self.beto.pk})
        self.assertEqual(r.status_code, 302)
        r = self.client.get(reverse("cambio_horario") + f"?fecha={LUNES}")
        self.assertContains(r, "Deshacer")
        r = self.client.get(reverse("tablero") + f"?fecha={LUNES}")
        self.assertContains(r, "Cambió horario con Beto")


class VacacionesSinRegistrosTests(Base):
    def test_de_vacaciones_no_registra(self):
        from .models import CodigoDia
        from .services import codigos
        from .services.jornada import jornada_hoy

        CodigoDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="V")
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 9, 0)), [])
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.CHECADA, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 13, 0)), [])
        self.assertEqual(jornada_hoy(self.ana, aw(LUNES, 13, 0)).estado, "vacaciones")
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "Hoy estás de vacaciones"):
            codigos.solicitar_codigo(self.ana, Marcaje.SALIDA, None, aw(LUNES, 18, 0))


class CambioIndividualTests(Base):
    def test_cambio_solo_con_horario_a_la_medida(self):
        from django.contrib.auth.models import User
        from .services.jornada import horario_de, jornada_hoy

        adm = User.objects.create_user("adm4", "adm4@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        r = self.client.post(reverse("cambio_horario"), {"modo": "solo", "fecha": LUNES.isoformat(), "empleado": self.ana.pk,
                                                         "horario": "otro", "entrada": "12:30", "salida": "21:30",
                                                         "comida": "16:00", "motivo": "Asunto personal"})
        self.assertEqual(r.status_code, 302)
        h = horario_de(self.ana, LUNES)
        self.assertEqual(f"{h.entrada:%H:%M}", "12:30")
        self.assertEqual(horario_de(self.beto, LUNES), self.h11)  # nadie más cambia
        self.marca(self.ana, aw(LUNES, 12, 30), Marcaje.ENTRADA, Marcaje.WEB)
        self.assertFalse(jornada_hoy(self.ana, aw(LUNES, 13, 0)).retardo)
        r = self.client.get(reverse("tablero") + f"?fecha={LUNES}")
        self.assertContains(r, "Asunto personal")
        r = self.client.post(reverse("cambio_horario"), {"modo": "solo", "fecha": LUNES.isoformat(), "empleado": self.beto.pk,
                                                         "horario": self.h9.pk})
        self.assertEqual(horario_de(self.beto, LUNES), self.h9)


class ImportarPuntosTests(Base):
    def test_importar_formato_diario(self):
        import io
        import openpyxl
        from django.contrib.auth.models import User
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import RegistroPuntos

        wb = openpyxl.Workbook()
        ws = wb.active
        filas = [["1-Dec", "ANA", "BETO", "DESCONOCIDO", "RESA", "TOTAL"], ["CONTRATOS", 1, 2, 5, 1, 9],
                 ["CABINAS", 1, 3, 0, 1, 5], ["PUNTOS/CONTRATO", 3.35, 1.5, 0, 0.5, 5.35], ["AD", 0, 1, 0, 0, 1],
                 ["PUNTOS AD", 0, 0.11, 0, 0, 0.11], ["ETAPA 4", 0, 0, 0, 0, 0], ["PUNTOS E4", 0, 0, 0, 0, 0]]
        for f in filas:
            ws.append(f)
        buf = io.BytesIO()
        wb.save(buf)
        adm = User.objects.create_user("adm5", "adm5@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        r = self.client.post(reverse("importar_puntos"), {"anio": "2026", "archivo": SimpleUploadedFile("p.xlsx", buf.getvalue())})
        self.assertContains(r, "DESCONOCIDO")
        self.assertContains(r, "Guardar puntos")
        r = self.client.post(reverse("importar_puntos"), {"anio": "2026", "accion": "guardar"})
        self.assertEqual(r.status_code, 302)
        ana = RegistroPuntos.objects.get(empleado=self.ana, fecha=date(2026, 12, 1))
        self.assertEqual(str(ana.puntos_contrato), "3.35")
        self.assertEqual(RegistroPuntos.objects.get(empleado=None, fecha=date(2026, 12, 1)).contratos, 1)


class RondinTests(Base):
    def test_rondin(self):
        from unittest import mock
        from django.contrib.auth.models import User
        from .models import RondinComedor

        adm = User.objects.create_user("adm6", "adm6@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        r = self.client.post(reverse("rondin_semana"), {"semana": LUNES.isoformat(), f"d{LUNES:%Y%m%d}": self.ana.pk,
                                                         "instrucciones": "Revisar refrigerador"})
        self.assertEqual(r.status_code, 302)
        ron = RondinComedor.objects.get(fecha=LUNES)
        self.client.force_login(self.u)
        with mock.patch("django.utils.timezone.localdate", return_value=LUNES), \
                mock.patch("django.utils.timezone.now", return_value=aw(LUNES, 12, 35)):
            r = self.client.get(reverse("mi_jornada"))
            self.assertContains(r, "Hoy te toca el rondín del comedor")
            self.assertContains(r, "Revisar refrigerador")
            self.client.post(reverse("rondin_hecho", args=[ron.pk]), {"cual": "1"})
        ron.refresh_from_db()
        self.assertIsNotNone(ron.hecho_1)
        self.assertIsNone(ron.hecho_2)


class RondinAdminTests(Base):
    def test_admin_marca_y_quita(self):
        from django.contrib.auth.models import User
        from .models import RondinComedor

        adm = User.objects.create_user("adm7", "adm7@cruceros.com", "x", is_staff=True)
        ron = RondinComedor.objects.create(fecha=LUNES, empleado=self.ana)
        self.client.force_login(adm)
        self.client.post(reverse("rondin_semana"), {"semana": LUNES.isoformat(), "marcar": f"{ron.pk}-2"})
        ron.refresh_from_db()
        self.assertIsNotNone(ron.hecho_2)
        self.assertEqual(ron.hecho_2_por, adm)
        r = self.client.get(reverse("rondin_semana") + f"?semana={LUNES}")
        self.assertContains(r, "marcado por")
        self.client.post(reverse("rondin_semana"), {"semana": LUNES.isoformat(), "marcar": f"quitar-{ron.pk}-2"})
        ron.refresh_from_db()
        self.assertIsNone(ron.hecho_2)


class IpProxyTests(TestCase):
    def test_no_se_puede_falsificar_x_forwarded_for(self):
        from django.test import RequestFactory, override_settings
        from .utils import ip_cliente

        rf = RequestFactory()
        with override_settings(TRUST_PROXY=True, PROXY_SALTOS=1):
            # el navegador manda «192.168.1.10» falso; Traefik agrega la IP real al final
            r = rf.get("/", HTTP_X_FORWARDED_FOR="192.168.1.10, 201.141.5.7", REMOTE_ADDR="10.0.1.2")
            self.assertEqual(ip_cliente(r), "201.141.5.7")
            r = rf.get("/", HTTP_X_FORWARDED_FOR="201.141.5.7", REMOTE_ADDR="10.0.1.2")
            self.assertEqual(ip_cliente(r), "201.141.5.7")
        with override_settings(TRUST_PROXY=False):
            r = rf.get("/", HTTP_X_FORWARDED_FOR="192.168.1.10", REMOTE_ADDR="10.0.1.2")
            self.assertEqual(ip_cliente(r), "10.0.1.2")


class SeguridadSesionTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from django.core.cache import cache

        cache.clear()
        self.u = User.objects.create_user("ana@cruceros.com", "ana@cruceros.com", "secreta-123", is_staff=True)

    def test_bloqueo_por_intentos(self):
        for _ in range(5):
            r = self.client.post(reverse("login"), {"username": "ana@cruceros.com", "password": "mala"})
            self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("login"), {"username": "ana@cruceros.com", "password": "secreta-123"})
        self.assertContains(r, "Demasiados intentos")

    def test_panel_tecnico_solo_superusuario_y_encabezados(self):
        from django.conf import settings

        self.client.force_login(self.u)
        r = self.client.get(f"/{settings.ADMIN_URL}")
        self.assertNotEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/admin/").status_code, 404)
        r = self.client.get(reverse("salud"))
        self.assertEqual(r.content, b"ok")
        self.assertIn("default-src 'self'", r["Content-Security-Policy"])
        self.u.is_superuser = True
        self.u.save()
        self.assertEqual(self.client.get(f"/{settings.ADMIN_URL}").status_code, 200)


class BitacoraTests(Base):
    def test_registra_cambio_de_codigo(self):
        from django.contrib.auth.models import User
        from .models import Bitacora

        adm = User.objects.create_user("adm8", "adm8@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        m = Marcaje.objects.get(empleado=self.ana)
        r = self.client.post(reverse("marcaje_anular", args=[m.pk]))
        b = Bitacora.objects.filter(modelo__icontains="marcaje", accion="CAMBIAR").first()
        self.assertIsNotNone(b)
        self.assertEqual(b.usuario, adm)
        self.assertEqual(b.despues["anulado"], True)
        r = self.client.get(reverse("bitacora"))
        self.assertContains(r, "anulado")

    def test_no_se_borra_empleado_con_checadas(self):
        from django.db.models.deletion import ProtectedError

        self.marca(self.ana, aw(LUNES, 9, 0), Marcaje.ENTRADA, Marcaje.WEB)
        with self.assertRaises(ProtectedError):
            self.ana.delete()


class CifradoTests(Base):
    def test_rfc_y_clabe_cifrados_en_la_base(self):
        from django.db import connection

        self.ana.rfc = "abcd800101xy1"
        self.ana.numero_cuenta = "012345678901234567"
        self.ana.save()
        with connection.cursor() as c:
            c.execute("SELECT rfc, numero_cuenta FROM asistencia_empleado WHERE id = %s", [self.ana.pk])
            rfc_db, cta_db = c.fetchone()
        self.assertTrue(rfc_db.startswith("enc1:"))
        self.assertNotIn("0123456789", cta_db)
        e = Empleado.objects.get(pk=self.ana.pk)
        self.assertEqual((e.rfc, e.numero_cuenta), ("ABCD800101XY1", "012345678901234567"))


class AceptacionTests(Base):
    def test_pide_aceptar_y_registra(self):
        from .models import AceptacionDocumento

        cfg = Configuracion.get()
        cfg.aviso_privacidad, cfg.terminos_uso, cfg.pedir_aceptacion = "Aviso X", "Términos Y", True
        cfg.save()
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/aceptar/", r["Location"])
        r = self.client.get(r["Location"])
        self.assertContains(r, "Aviso X")
        r = self.client.post(reverse("aceptar_documentos"), {"acepto": "1", "biometria": "1", "next": "/mi-jornada/"})
        self.assertEqual(r["Location"], "/mi-jornada/")
        self.assertTrue(AceptacionDocumento.objects.get(usuario=self.u).acepta_biometria)
        self.assertEqual(self.client.get(reverse("mi_jornada")).status_code, 200)
        cfg.documentos_version = 2
        cfg.save()
        self.assertEqual(self.client.get(reverse("mi_jornada")).status_code, 302)

    def test_respaldos_solo_direccion(self):
        import tempfile, pathlib
        from django.contrib.auth.models import User
        from django.test import override_settings

        d = tempfile.mkdtemp()
        pathlib.Path(d, "sici-2026-12-02.sql.gz").write_bytes(b"x")
        adm = User.objects.create_user("adm9", "adm9@cruceros.com", "x", is_staff=True)
        self.client.force_login(adm)
        with override_settings(RESPALDOS_DIR=d):
            self.assertEqual(self.client.get(reverse("respaldos")).status_code, 302)
            adm.is_superuser = True
            adm.save()
            self.assertContains(self.client.get(reverse("respaldos")), "sici-2026-12-02.sql.gz")
            r = self.client.get(reverse("respaldos") + "?descargar=sici-2026-12-02.sql.gz")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.client.get(reverse("respaldos") + "?descargar=../../etc/passwd").status_code, 404)


class AcumuladosRegistrosTests(Base):
    def test_tolerancia_no_suma_y_pausas_desde_minuto_1(self):
        from .services.historial import historial

        mar = LUNES + timedelta(days=1)
        # Lunes: 5 min tarde (tolerancia), descanso de 16 min (1 de exceso), sale 10 min antes
        self.marca(self.ana, aw(LUNES, 9, 5), Marcaje.ENTRADA, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 11, 0), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 11, 16), Marcaje.DESC1_FIN, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 17, 50), Marcaje.SALIDA, Marcaje.WEB)
        # Martes: 15 min tarde (retardo), sale 20 min después
        self.marca(self.ana, aw(mar, 9, 15), Marcaje.ENTRADA, Marcaje.WEB)
        self.marca(self.ana, aw(mar, 18, 20), Marcaje.SALIDA, Marcaje.WEB)
        t = historial(self.ana, LUNES, mar, mar + timedelta(days=1)).t
        self.assertEqual((t.tarde_min, t.tarde_dias, t.tolerancia_dias), (15, 1, 1))
        self.assertEqual(t.desc_min, 1)
        self.assertEqual((t.antes_min, t.antes_dias), (10, 1))
        self.assertEqual((t.extra_min, t.extra_dias), (20, 1))


class BonosAgenteTests(Base):
    def test_agente_ve_bonos(self):
        from unittest import mock

        self.marca(self.ana, aw(LUNES, 9, 40), Marcaje.ENTRADA, Marcaje.WEB)  # retardo grave
        self.client.force_login(self.u)
        with mock.patch("django.utils.timezone.localdate", return_value=LUNES + timedelta(days=1)), \
                mock.patch("django.utils.timezone.now", return_value=aw(LUNES + timedelta(days=1), 12)):
            r = self.client.get(reverse("mis_registros") + f"?mes={LUNES:%Y-%m}")
        self.assertContains(r, "Bono de puntualidad")
        self.assertContains(r, "Perdido")
        self.assertContains(r, "de más de 25 min")


class ContrasenaAgenteTests(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()

    def test_agente_no_cambia_contrasena_y_pide_nueva(self):
        from django.core import mail

        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("password_change")).status_code, 302)
        self.client.logout()
        self.u.email = self.ana.email
        self.u.save()
        antes = self.u.password
        r = self.client.post(reverse("contrasena_nueva"), {"email": self.ana.email.upper()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        self.u.refresh_from_db()
        self.assertEqual(self.u.password, antes)  # no cambia hasta abrir el enlace
        enlace = [l for l in mail.outbox[0].body.splitlines() if "/contrasena/nueva/" in l][0].strip()
        ruta = enlace.split("testserver")[1]
        self.assertContains(self.client.get(ruta), "Enviarme mi contraseña nueva")
        self.u.refresh_from_db()
        self.assertEqual(self.u.password, antes)  # abrirlo (GET) tampoco la cambia
        self.client.post(ruta)
        nueva = mail.outbox[1].body.split("Contraseña: ")[1].split("\n")[0]
        self.u.refresh_from_db()
        self.assertTrue(self.u.check_password(nueva))
        r = self.client.post(ruta, follow=True)  # el enlace ya no sirve
        self.assertContains(r, "ya se usó o venció")
        self.assertEqual(len(mail.outbox), 2)
        # segundo intento inmediato: no se reenvía (límite), y un correo inexistente responde igual
        self.client.post(reverse("contrasena_nueva"), {"email": self.ana.email})
        r = self.client.post(reverse("contrasena_nueva"), {"email": "nadie@cruceros.com"}, follow=True)
        self.assertEqual(len(mail.outbox), 2)
        self.assertContains(r, "Si el correo está registrado")


class RondinAvisosTests(Base):
    def test_recordatorio_y_aviso_de_faltantes(self):
        from django.core import mail

        from .models import EnvioProgramado, RondinComedor
        from .services import rondin

        jueves = date(2026, 12, 3)
        RondinComedor.objects.create(fecha=jueves, empleado=self.ana)
        RondinComedor.objects.create(fecha=date(2026, 12, 4), empleado=self.beto)
        # Antes de la hora no manda nada
        self.assertEqual(rondin.envio_automatico(aw(jueves, 8, 30)), [])
        self.assertEqual(len(rondin.envio_automatico(aw(jueves, 9, 1))), 1)  # 9:00: solo el aviso de faltantes
        self.assertEqual(rondin.envio_automatico(aw(jueves, 12, 24)), [])
        self.assertEqual(len(rondin.envio_automatico(aw(jueves, 12, 25))), 1)  # 12:25: recordatorio
        self.assertEqual(len(mail.outbox), 2)
        b, a = mail.outbox
        self.assertEqual(a.to, ["ana@cruceros.com"])
        self.assertIn("12:30", a.body)
        self.assertEqual(b.to, ["f.balderas@cruiseline.eu"])
        self.assertIn("Sábado 05/12: sin asignar", b.body)
        self.assertNotIn("Viernes", b.body)
        # Una vez al día
        self.assertEqual(rondin.envio_automatico(aw(jueves, 13, 0)), [])
        self.assertEqual(EnvioProgramado.objects.filter(tipo__startswith="rondin").count(), 2)

    def test_vacaciones_y_domingo(self):
        from django.core import mail

        from .models import RondinComedor, SolicitudVacaciones
        from .services import rondin

        sab = date(2026, 12, 5)
        RondinComedor.objects.create(fecha=sab, empleado=self.ana)
        SolicitudVacaciones.objects.create(empleado=self.ana, desde=sab, hasta=sab, dias=1, estado="APROBADA")
        rondin.envio_automatico(aw(sab, 12, 30))
        self.assertEqual(len(mail.outbox), 1)  # a ella no; a Florencio sí
        self.assertIn("Ana está de vacaciones", mail.outbox[0].body)
        self.assertIn("hoy no hay nadie", mail.outbox[0].subject)
        self.assertIn("Lunes 07/12: sin asignar", mail.outbox[0].body)  # el sábado revisa la semana siguiente
        self.assertEqual(rondin.envio_automatico(aw(date(2026, 12, 6), 12, 30)), [])


class VacacionVerbalTests(Base):
    def test_registrada_por_rh_cuenta_en_todos_lados(self):
        from unittest import mock

        from .models import DiaLibre
        from .services import asistencia_mensual as am
        from .services import vacaciones as vac

        rh = User.objects.create_user("rh8", "rh8@cruceros.com", "x", is_staff=True)
        hoy, dia = date(2026, 12, 4), date(2026, 12, 8)
        self.ana.fecha_alta = date(2024, 1, 1)
        self.ana.vac_quedan_corte, self.ana.vac_corte = 10, date(2026, 12, 1)
        self.ana.save()
        with mock.patch("django.utils.timezone.localdate", return_value=hoy):
            self.client.force_login(rh)
            r = self.client.post(reverse("vacaciones_rh"), {
                "empleado": self.ana.pk, "desde": "2026-12-08", "hasta": "2026-12-08", "comentario": "Pedido verbal"})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(vac.saldo(self.ana, hoy).disponibles, 9)
            r = self.client.get(reverse("asistencia_mensual") + "?mes=2026-12")
            self.assertEqual(r.status_code, 200)
            self.client.force_login(self.u)
            r = self.client.get(reverse("planning") + "?mes=2026-12")
            self.assertContains(r, "Vacaciones")
        self.assertTrue(DiaLibre.objects.filter(empleado=self.ana, fecha=dia, tipo=DiaLibre.VACACIONES).exists())
        self.assertEqual(am.CODIGO_LIBRE[DiaLibre.VACACIONES] if hasattr(am, "CODIGO_LIBRE") else "V", "V")


class NuevoDisenoTests(Base):
    def test_menu_admin_lateral_e_inferior(self):
        rh = User.objects.create_user("rh9", "rh9@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("tablero"))
        self.assertEqual(r.status_code, 200)
        abajo = [i["txt"] for i in r.context["nav_menu"]["abajo"]]
        self.assertEqual(abajo, ["Hoy", "Operación", "Reportes", "Personal", "Más"])
        for txt in ("Horarios y planning", "Cambios de horario", "Días libres", "Puntos de venta", "Rondín del comedor",
                    "Importar Dahua", "Configuración", "Respaldos", "Bitácora"):
            self.assertContains(r, txt)
        self.assertContains(r, 'class="abajo"')
        self.assertContains(r, "Línea del día")
        r = self.client.get(reverse("configuracion"))
        self.assertTrue(r.context["nav_menu"]["abajo"][-1]["on"])  # una página fuera del menú inferior marca «Más»

    def test_menu_agente_y_mas(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"))
        abajo = [i["txt"] for i in r.context["nav_menu"]["abajo"]]
        self.assertEqual(abajo[0], "Jornada")
        self.assertIn("Planning", abajo)
        self.assertEqual(abajo[-1], "Más")
        self.assertNotContains(r, "Configuración")
        r = self.client.get(reverse("mas"))
        self.assertContains(r, "Vacaciones")
        self.assertContains(r, "Registros")
        r = self.client.get(reverse("cuenta"))
        self.assertContains(r, "Salir del sistema")
        self.assertContains(r, reverse("mi_foto"))
        self.assertFalse(any(i["on"] for i in r.context["nav_menu"]["abajo"]))
        self.assertContains(self.client.get(reverse("seccion", args=["operacion"])), "no está en tu menú")

    def test_menu_movil_de_supervisora(self):
        self.ana.es_supervisora = True
        self.ana.save()
        self.client.force_login(self.u)
        r = self.client.get(reverse("puntos_equipo"))
        abajo = r.context["nav_menu"]["abajo"]
        self.assertEqual([i["txt"] for i in abajo], ["Jornada", "Mi equipo", "Planning", "Comida", "Más"])
        self.assertEqual([i["txt"] for i in abajo if i["on"]], ["Mi equipo"])
        r = self.client.get(reverse("seccion", args=["mi-equipo"]))
        self.assertContains(r, "<b>Puntos de venta</b>")
        self.assertContains(r, "<b>Pausas</b>")
        r = self.client.get(reverse("mas"))
        for t in ("Bonos", "Registros", "Vacaciones"):
            self.assertContains(r, f"<b>{t}</b>")
        self.assertNotContains(r, "<b>Planning</b>")  # ya tiene botón abajo

    def test_menu_movil_de_direccion(self):
        self.u.is_staff = True
        self.u.save()
        self.ana.vista_direccion = True
        self.ana.save()
        self.client.force_login(self.u)
        r = self.client.get(reverse("gastos"))
        abajo = r.context["nav_menu"]["abajo"]
        self.assertEqual([i["txt"] for i in abajo], ["Dirección", "Reportes", "Personal", "Gastos", "Más"])
        self.assertEqual([i["txt"] for i in abajo if i["on"]], ["Gastos"])
        self.assertContains(self.client.get(reverse("seccion", args=["reportes"])), "<b>Asistencia del mes</b>")
        r = self.client.get(reverse("mas"))
        for t in ("Hoy", "Puntos de venta", "Vacaciones", "Días libres", "Respaldos"):
            self.assertContains(r, f"<b>{t}</b>")
        for t in ("Gastos", "Empleados", "Incidencias"):
            self.assertNotContains(r, f"<b>{t}</b>")

    def test_menu_movil_del_admin_que_tambien_checa(self):
        self.u.is_staff = True
        self.u.save()
        self.client.force_login(self.u)
        r = self.client.get(reverse("gastos"))
        abajo = r.context["nav_menu"]["abajo"]
        self.assertEqual([i["txt"] for i in abajo], ["Hoy", "Operación", "Mi día", "Personal", "Más"])
        self.assertEqual([i["txt"] for i in abajo if i["on"]], ["Operación"])
        for clave, pagina in (("operacion", "Puntos de venta"), ("mi-dia", "Jornada"), ("personal", "Horarios y planning")):
            r = self.client.get(reverse("seccion", args=[clave]))
            self.assertContains(r, f"<b>{pagina}</b>")
            self.assertEqual([i.get("clave") for i in r.context["nav_menu"]["abajo"] if i["on"]], [clave])
        r = self.client.get(reverse("mas"))
        for g in ("Reportes", "Permisos", "Ajustes"):
            self.assertContains(r, f'<h2 class="titulo-seccion">{g}</h2>')
        self.assertNotContains(r, '<h2 class="titulo-seccion">Operación</h2>')

    def test_avisos_de_hoy(self):

        from .models import SolicitudVacaciones

        rh = User.objects.create_user("rh10", "rh10@cruceros.com", "x", is_staff=True)
        hoy = timezone.localdate()
        SolicitudVacaciones.objects.create(empleado=self.ana, desde=hoy + timedelta(days=20), hasta=hoy + timedelta(days=20), dias=1)
        self.client.force_login(rh)
        r = self.client.get(reverse("tablero"))
        self.assertContains(r, "1 solicitud de vacaciones")


class VacacionesSinChecarTests(Base):
    def test_vacaciones_del_planning_no_checa_y_mensaje_con_regreso(self):
        from .models import PlanDia

        hoy = timezone.localdate()
        for i in range(3):
            PlanDia.objects.update_or_create(empleado=self.ana, fecha=hoy + timedelta(days=i), defaults={"codigo": "V"})
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"))
        self.assertContains(r, "Disfruta tus vacaciones")
        self.assertContains(r, "Vacaciones hasta")
        self.ana.nombre_completo, self.ana.nombres = "BERMUDEZ CANO KRISHNA", ""
        self.ana.save()
        self.assertContains(self.client.get(reverse("mi_jornada")), "Disfruta tus vacaciones, Krishna!")
        self.assertNotContains(r, 'name="accion"')
        self.client.post(reverse("marcar"), {"accion": "ENTRADA", "disp": "pc"})
        self.assertFalse(CodigoVerificacion.objects.exists())

    def test_checada_dahua_en_vacaciones_no_cuenta_y_avisa(self):
        from .models import DiaLibre, Marcaje

        hoy = timezone.localdate()
        DiaLibre.objects.create(empleado=self.ana, fecha=hoy, tipo=DiaLibre.VACACIONES)
        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(hoy, 9, 2), tipo=Marcaje.CHECADA, origen=Marcaje.DAHUA)
        j = jornadas([self.ana], hoy, hoy)[0]
        self.assertTrue(j.de_vacaciones)
        self.assertIsNone(j.entrada)
        self.assertEqual(len(j.marcajes_ignorados), 1)
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"))
        self.assertContains(r, "Disfruta tus vacaciones")
        self.assertContains(r, "Avisa a tu administrador")
        self.assertNotContains(r, 'name="accion"')
        rh = User.objects.create_user("rh11", "rh11@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("tablero"))
        self.assertContains(r, "Ana checó pero está de vacaciones")
        # Al quitar las vacaciones, la checada vuelve a contar
        DiaLibre.objects.filter(empleado=self.ana, fecha=hoy).delete()
        self.assertIsNotNone(jornadas([self.ana], hoy, hoy)[0].entrada)


class PlaneacionPlantillaTests(Base):
    def test_totales_solo_agentes_orden_y_baja(self):
        import io

        from openpyxl import load_workbook

        from .models import PlanDia
        from .services import planeacion as pl

        self.ana.captura_puntos = True
        self.ana.orden = 2
        self.ana.save()
        self.beto.captura_puntos = False
        self.beto.es_supervisora = True
        self.beto.orden = 1
        self.beto.save()
        carla = Empleado.objects.create(numero="9", nombre="Carla", email="carla@cruceros.com", captura_puntos=True,
                                        orden=3, fecha_alta=date(2025, 1, 1), fecha_baja=date(2027, 1, 5), activo=False)
        self.h9.clave_plan = "1"
        self.h9.save()
        for d in (date(2027, 1, 4), date(2027, 1, 5)):
            for e in (self.ana, self.beto, carla):
                PlanDia.objects.create(empleado=e, fecha=d, horario=self.h9, origen="EXCEL")
        rh = User.objects.create_user("rh12", "rh12@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("planeacion") + "?mes=2027-01")
        self.assertEqual([e.nombre for e, _ in r.context["filas"]][:3], ["Beto", "Ana"])  # orden de siempre; Carla (baja) no sale
        self.assertNotContains(r, "Supervisión, administración e IT")
        tot = dict(r.context["totales"])[self.h9]
        self.assertEqual(tot[3], 1)  # 4 de enero: Ana (Beto es supervisora; Carla está de baja)
        r = self.client.get(reverse("planeacion_plantilla") + "?mes=2027-01")
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.content))["ENERO2027"]
        self.assertEqual([ws.cell(4, c).value for c in (2, 3, 4)], ["BETO", "ANA", None])
        self.assertEqual([ws.cell(2, c).value for c in (2, 3)], ["NO", "SI"])
        self.assertEqual(ws.cell(8, 3).value, 1)  # fila 8 = 4 de enero, Ana
        an = pl.analizar(r.content, "ENERO2027", hoy=date(2027, 1, 1))
        self.assertFalse(an.errores)
        celda = next(c for c in next(c for c in an.columnas if c.empleado == self.ana).celdas if c.fecha == date(2027, 1, 4))
        self.assertEqual(celda.horario, self.h9)


class PlaneacionSinSoloEntradaTests(Base):
    def test_solo_entrada_salida_fuera_y_ceros(self):
        self.beto.solo_entrada_salida = True
        self.beto.save()
        rh = User.objects.create_user("rh13", "rh13@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("planeacion") + "?mes=2027-01")
        self.assertNotIn("Beto", [e.nombre for e, _ in r.context["filas"]])
        self.assertContains(r, '<td class="res"><b>0</b></td>')


class EntradaFraseTests(TestCase):
    def test_entrada_con_frase_sin_olvidaste(self):
        from .frases import FRASES

        r = self.client.get(reverse("login"))
        self.assertNotContains(r, "Olvidaste tu contraseña")
        self.assertNotContains(r, "<title>Entrar")
        self.assertContains(r, 'class="frase-dia"')
        self.assertTrue(any(autor in r.content.decode() for _, autor in FRASES))


class FraseJornadaTests(Base):
    def test_frase_en_jornada(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"))
        self.assertContains(r, 'class="frase-jornada"')


class AppInstalableTests(TestCase):
    def test_manifiesto_y_service_worker(self):
        import json

        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r.status_code, 200)
        m = json.loads(r.content)
        self.assertEqual(m["short_name"], "SIGO")
        self.assertEqual(m["display"], "standalone")
        self.assertTrue(any(i["sizes"] == "512x512" for i in m["icons"]))
        r = self.client.get("/sw.js")
        self.assertEqual(r["Content-Type"], "application/javascript")
        self.assertIn("sin-conexion", r.content.decode())
        self.assertEqual(self.client.get("/sin-conexion/").status_code, 200)
        self.assertContains(self.client.get(reverse("login")), 'rel="manifest"')


class DireccionTests(Base):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.uj = User.objects.create_user("jorge@cruceros.com", "jorge@cruceros.com", "secreta-123", is_staff=True)
        self.jorge = Empleado.objects.create(numero="90", nombre="jorge", email="jorge@cruceros.com", usuario=self.uj,
                                             checa_asistencia=False, vista_direccion=True, puesto="Director general")
        self.urh = User.objects.create_user("rh@cruceros.com", "rh@cruceros.com", "secreta-123", is_staff=True)

    def test_jorge_entra_a_su_panel_con_menu_simplificado(self):
        self.client.force_login(self.uj)
        r = self.client.get(reverse("inicio"))
        self.assertRedirects(r, reverse("direccion"))
        r = self.client.get(reverse("direccion"))
        self.assertContains(r, "Ventas de")
        self.assertContains(r, "Cumplimiento de la jornada")
        self.assertContains(r, "Cobertura de la semana")
        self.assertContains(r, "Línea del día")
        self.assertContains(r, "Detalle del día")
        self.assertNotContains(r, "Importar Dahua")
        self.assertNotContains(r, "Rondín del comedor")
        self.assertNotContains(r, "<span>Mi negocio</span>")
        for t in ("Cambios de horario", "Respaldos", "Bitácora", "Documentos"):
            self.assertContains(r, f"<span>{t}</span>")
        self.assertRedirects(self.client.get(reverse("negocio")), reverse("direccion"))
        # Lo técnico sigue disponible por su dirección
        self.assertEqual(self.client.get(reverse("tablero")).status_code, 200)

    def test_rh_sigue_en_hoy_con_menu_completo(self):
        self.client.force_login(self.urh)
        self.assertRedirects(self.client.get(reverse("inicio")), reverse("tablero"))
        self.assertContains(self.client.get(reverse("tablero")), "Importar Dahua")

    def test_tope_semanal_y_semanas_excedidas(self):
        from types import SimpleNamespace

        from .services import direccion as d

        self.assertEqual(d.tope_semanal(date(2026, 12, 31)), 48)
        self.assertEqual(d.tope_semanal(date(2027, 1, 2)), 46)
        self.assertEqual(d.tope_semanal(date(2028, 3, 1)), 44)
        self.assertEqual(d.tope_semanal(date(2031, 1, 1)), 40)
        tz = timezone.get_current_timezone()

        def dia(f, h1=10, h2=19):
            return SimpleNamespace(empleado=self.ana, fecha=f, laborable=True, dia_libre=None, de_vacaciones=False,
                                   entrada_programada=datetime(f.year, f.month, f.day, h1, tzinfo=tz),
                                   salida_programada=datetime(f.year, f.month, f.day, h2, tzinfo=tz))
        # 6 días de 8 h efectivas (9 h con 1 h de comida libre) = 48 h
        sem26 = [dia(date(2026, 12, 7) + timedelta(days=i)) for i in range(6)]
        sem27 = [dia(date(2027, 1, 4) + timedelta(days=i)) for i in range(6)]
        self.assertEqual(d.semanas_excedidas(sem26, 60), [])
        exc = d.semanas_excedidas(sem27, 60)
        self.assertEqual(len(exc), 1)
        self.assertEqual(exc[0].tope, 46)
        self.assertEqual(exc[0].minutos, 48 * 60)
        # Con sábado de 6 h (10 a 17 con 1 h de comida) la semana queda en 46 h: cumple
        sem27[-1] = dia(date(2027, 1, 9), 10, 17)
        self.assertEqual(d.semanas_excedidas(sem27, 60), [])

    def test_sin_pedir_comida_en_su_menu_pero_rh_le_pide(self):
        from .models import MenuDia, PedidoComida
        self.client.force_login(self.uj)
        self.assertNotContains(self.client.get(reverse("direccion")), "Pedir comida")
        # RH (o el contador) le registra el pedido en Comedor → Pedidos del día
        d = date(2026, 11, 30)
        MenuDia.objects.create(fecha=d, platillo_1="Pollo", guarnicion_1="Arroz", guarnicion_2="Ensalada")
        self.client.force_login(self.urh)
        self.client.post(reverse("pedidos_dia"), {"fecha": d.isoformat(), "empleado": self.jorge.pk, "platillo": "Pollo",
                                                  "guarnicion1": "Arroz", "guarnicion2": "Ensalada"})
        self.assertTrue(PedidoComida.objects.filter(empleado=self.jorge, fecha=d, estado=PedidoComida.ACTIVO).exists())

    def test_resumen_no_se_envia_solo(self):
        from django.core.management import call_command

        call_command("programador", "--una-vez", stdout=io.StringIO())
        self.assertFalse([m for m in mail.outbox if "Resumen" in m.subject])

    def test_boton_enviarme_el_resumen(self):
        self.client.force_login(self.uj)
        r = self.client.post(reverse("direccion_correo_prueba"))
        self.assertRedirects(r, reverse("direccion"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("jorge@cruceros.com", mail.outbox[0].to)


class MiNegocioTests(Base):
    def setUp(self):
        super().setUp()
        self.adm = get_user_model().objects.create_user("rh2@cruceros.com", "rh2@cruceros.com", "secreta-123", is_staff=True)
        self.client.force_login(self.adm)

    def _png(self, w=900, h=300):
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        b = io.BytesIO()
        Image.new("RGBA", (w, h), (32, 74, 146, 255)).save(b, "PNG")
        return SimpleUploadedFile("logo.png", b.getvalue(), content_type="image/png")

    def test_datos_de_la_constancia_cargados(self):
        cfg = Configuracion.get()
        self.assertEqual((cfg.rfc_empresa, cfg.razon_social), ("CME221011ER0", "CRUISELINE MEXICO"))
        self.assertIn("Av. Tulum #318", cfg.domicilio_fiscal)

    def test_pagina_y_datos(self):
        r = self.client.get(reverse("negocio"))
        self.assertContains(r, "Datos del negocio")
        self.assertContains(r, "Logo, colores e íconos")
        self.assertContains(r, "Faltan:")
        r = self.client.post(reverse("negocio"), {"seccion": "datos", "d-nombre_empresa": "cruceros.com",
                                                   "d-razon_social": "Cruiseline México SA de CV", "d-rfc_empresa": "abc",
                                                   "d-correo_contacto": "", "d-sitio_web": ""})
        self.assertContains(r, "El RFC no tiene el formato correcto")
        r = self.client.post(reverse("negocio"), {"seccion": "datos", "d-nombre_empresa": "cruceros.com",
                                                   "d-razon_social": "Cruiseline México SA de CV", "d-rfc_empresa": "cme010101ab1",
                                                   "d-correo_contacto": "", "d-sitio_web": ""})
        self.assertRedirects(r, reverse("negocio"))
        cfg = Configuracion.get()
        self.assertEqual((cfg.razon_social, cfg.rfc_empresa), ("Cruiseline México SA de CV", "CME010101AB1"))

    def test_colores_paleta_personalizado_y_contraste(self):
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros", "estilo_iconos": "recuadro"})
        cfg = Configuracion.get()
        self.assertEqual((cfg.color_principal, cfg.color_acento, cfg.color_fondo, cfg.color_texto, cfg.estilo_iconos),
                         ("#201D48", "#204A92", "#F5F8F9", "#1B1A33", "recuadro"))
        r = self.client.get(reverse("tablero"))
        self.assertContains(r, "--navy:#201D48")
        self.assertContains(r, "--fondo:#F5F8F9")
        self.assertContains(r, "--vivo:#204A92")
        self.assertContains(r, "iconos-recuadro")
        from .services import tema

        self.assertGreaterEqual(tema.contraste_con_blanco(tema.legible("#204A92")), 4.5)  # botones legibles
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros", "estilo_iconos": "inventado"})
        self.assertEqual(Configuracion.get().estilo_iconos, "recuadro")
        # Un color claro no se acepta: el texto blanco no se leería
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "personalizado",
                                               "color_principal": "#F0F0F0", "color_acento": "#204A92"})
        self.assertEqual(Configuracion.get().color_principal, "#201D48")
        # La paleta de SIGO Laboral es la del sistema: no agrega variables
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "sigo"})
        self.assertNotContains(self.client.get(reverse("tablero")), "--navy:")
        # La de cruceros.com sigue disponible como opción
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros"})
        self.assertContains(self.client.get(reverse("tablero")), "--navy:#201D48")

    def test_logo_se_ajusta_y_es_publico(self):
        from PIL import Image

        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros", "logo": self._png()})
        cfg = Configuracion.get()
        self.assertTrue(cfg.logo)
        self.assertLessEqual(Image.open(io.BytesIO(bytes(cfg.logo))).size[0], 640)
        self.client.logout()
        r = self.client.get(reverse("logo_negocio"))
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        # La entrada muestra el logotipo de SIGO Laboral y, abajo, el nombre de la empresa en texto
        login = self.client.get(reverse("login"))
        self.assertContains(login, "asistencia/sigo-logo-lema.png")
        self.assertContains(login, 'class="login-empresa"')
        self.assertNotContains(login, "/negocio/logo.png")
        # Ya dentro, el logotipo de la empresa acompaña al de SIGO en el menú
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.adm)
        tablero = self.client.get(reverse("tablero"))
        self.assertContains(tablero, "asistencia/sigo-logo.png")
        self.assertContains(tablero, "/negocio/logo.png?v=1")
        # Un archivo que no es imagen se rechaza
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros",
                                               "logo": SimpleUploadedFile("x.png", b"<svg onload=alert(1)>", content_type="image/png")})
        self.assertEqual(Configuracion.get().logo_version, 1)
        self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros", "quitar_logo": "1"})
        self.assertEqual(self.client.get(reverse("logo_negocio")).status_code, 404)

    def test_inicio_de_sesion(self):
        self.client.post(reverse("negocio"), {"seccion": "entrada", "e-mensaje_login": "¿Problemas? Escribe a rh@cruceros.com"})
        self.client.logout()
        r = self.client.get(reverse("login"))
        self.assertContains(r, "¿Problemas?")
        self.assertNotContains(r, "frase-dia")

    def test_solo_administradores(self):
        self.client.force_login(self.u)
        self.assertNotEqual(self.client.get(reverse("negocio")).status_code, 200)



class AusenciasFinDelDiaTests(Base):
    def _dia_laborable(self):
        from .services.festivos import ley

        d = timezone.localdate() - timedelta(days=1)
        while d.weekday() >= 5 or d in ley(d.year):
            d -= timedelta(days=1)
        return d

    def test_aus_si_no_checo_y_se_quita_al_llegar_la_checada(self):
        from .models import Marcaje, PlanDia
        from .services import ausencias

        d = self._dia_laborable()
        marcados = ausencias.marcar(d)
        self.assertIn(self.ana, marcados)
        p = PlanDia.objects.get(empleado=self.ana, fecha=d)
        self.assertEqual((p.codigo, p.aus_automatico), ("AUS", True))
        self.assertEqual(ausencias.marcar(d), [])  # no lo repite
        # Aparece su checada (p. ej. del Dahua): se quita el AUS
        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(d, 9, 3), tipo=Marcaje.CHECADA, origen=Marcaje.DAHUA)
        self.assertEqual(ausencias.revisar(d, d), 1)
        self.assertFalse(PlanDia.objects.filter(empleado=self.ana, fecha=d).exists())

    def test_respeta_turno_del_planning_y_no_toca_vacaciones_ni_descanso(self):
        from .models import Horario, PlanDia
        from .services import ausencias

        d = self._dia_laborable()
        h = Horario.objects.first()
        PlanDia.objects.create(empleado=self.ana, fecha=d, horario=h)
        ausencias.marcar(d)
        p = PlanDia.objects.get(empleado=self.ana, fecha=d)
        self.assertEqual(p.codigo, "AUS")
        p.refresh_from_db()
        # Al quitarlo regresa a su turno
        from .models import Marcaje

        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(d, 9, 3), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        ausencias.revisar(d, d)
        p.refresh_from_db()
        self.assertEqual((p.codigo, p.horario_id, p.aus_automatico), ("", h.id, False))
        # Vacaciones y descanso no se marcan
        d2 = d - timedelta(days=7)
        PlanDia.objects.create(empleado=self.ana, fecha=d2, codigo="V")
        ausencias.marcar(d2)
        self.assertEqual(PlanDia.objects.get(empleado=self.ana, fecha=d2).codigo, "V")

    def test_cambio_manual_del_admin_no_se_revierte(self):
        from .models import Marcaje, PlanDia
        from .services import ausencias

        d = self._dia_laborable()
        ausencias.marcar(d)
        rh = get_user_model().objects.create_user("rh-aus@cruceros.com", "rh-aus@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.client.post(reverse("planeacion"), {"accion": "celda", "empleado": self.ana.pk, "fecha": d.isoformat(),
                                                 "valor": "AUS"})
        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(d, 9, 3), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        self.assertEqual(ausencias.revisar(d, d), 0)
        self.assertEqual(PlanDia.objects.get(empleado=self.ana, fecha=d).codigo, "AUS")

    def test_aus_automatico_sale_al_poner_asistencia_y_en_el_repaso(self):
        from .models import CodigoDia, Horario, PlanDia
        from .services import ausencias
        from .services.asistencia_mensual import poner_codigo

        d, h = self._dia_laborable(), Horario.objects.first()
        p = PlanDia.objects.create(empleado=self.ana, fecha=d, horario=h)
        ausencias.marcar(d)
        poner_codigo([self.ana], d, d, "AUS", "", None)  # sigue ausente: no se quita
        p.refresh_from_db()
        self.assertEqual(p.codigo, "AUS")
        poner_codigo([self.ana], d, d, "A", "", None)
        p.refresh_from_db()
        self.assertEqual((p.codigo, p.horario_id, p.aus_automatico), ("", h.id, False))
        # Repaso diario: uno de hace más de 7 días que ya tenía asistencia; el escrito a mano se respeta
        viejo = PlanDia.objects.create(empleado=self.ana, fecha=d - timedelta(days=14), horario=h, codigo="AUS",
                                       aus_automatico=True)
        mano = PlanDia.objects.create(empleado=self.ana, fecha=d - timedelta(days=21), horario=h, codigo="AUS")
        for x in (viejo, mano):
            CodigoDia.objects.create(empleado=self.ana, fecha=x.fecha, codigo="A")
        self.assertIn("1 AUS", ausencias.repaso())
        self.assertIsNone(ausencias.repaso())
        viejo.refresh_from_db()
        mano.refresh_from_db()
        self.assertEqual((viejo.codigo, mano.codigo), ("", "AUS"))

    def test_entrada_en_la_computadora_quita_el_aus(self):
        from .models import CodigoVerificacion, PlanDia
        from .services import codigos

        hoy = timezone.localdate()
        PlanDia.objects.create(empleado=self.ana, fecha=hoy, horario=Horario.objects.first(), codigo="AUS",
                               aus_automatico=True)
        m = Marcaje.objects.create(empleado=self.ana, fecha_hora=timezone.now(), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        with mock.patch.object(codigos, "_confirmar_en_transaccion", return_value=(m, None)):
            codigos.confirmar_codigo(CodigoVerificacion(), "1", None)
        self.assertEqual(PlanDia.objects.get(empleado=self.ana, fecha=hoy).codigo, "")

    def test_programador_una_vez_al_dia_a_su_hora(self):
        from .services import ausencias

        d = self._dia_laborable()
        temprano = timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=20))
        tarde = temprano.replace(hour=22)
        self.assertIsNone(ausencias.automatico(temprano))
        self.assertIn("ana", ausencias.automatico(tarde).lower())
        self.assertIsNone(ausencias.automatico(tarde))


class TiemposDelMesTests(Base):
    def test_tiempos_de_mas_de_menos_y_no_tomados(self):
        from .models import Marcaje
        from .views_reportes import tiempos_del_periodo

        d = LUNES  # Ana: turno 9 (9:00 a 18:00)
        for h, m, t in ((9, 12, Marcaje.ENTRADA), (11, 0, Marcaje.DESC1_INI), (11, 20, Marcaje.DESC1_FIN),
                        (14, 0, Marcaje.COMIDA_INI), (14, 50, Marcaje.COMIDA_FIN), (17, 45, Marcaje.SALIDA)):
            Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(d, h, m), tipo=t, origen=Marcaje.WEB)
        r = next(x for x in tiempos_del_periodo([self.ana], d, d) if x.empleado == self.ana)
        self.assertEqual((r.tarde, r.desc_mas, r.desc_no, r.com_menos, r.sal_antes), (12, 5, 1, 10, 15))
        self.assertEqual(r.excedido, 2 + 5 + 15)  # tarde: solo lo que pasa del minuto 10
        # Entradas: a tiempo hasta el minuto 10; el tiempo tarde cuenta solo lo que pasa del minuto 10
        self.assertEqual((r.a_tiempo, r.retardos, r.graves, r.tarde_tol), (0, 1, 0, 2))

    def test_paginas_y_excel(self):
        from .models import Marcaje

        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(LUNES, 9, 12), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(LUNES, 17, 45), tipo=Marcaje.SALIDA, origen=Marcaje.WEB)
        rh = get_user_model().objects.create_user("rh-t@cruceros.com", "rh-t@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        p = {"desde": LUNES.isoformat(), "hasta": LUNES.isoformat()}
        r = self.client.get(reverse("reporte_tiempos"), {**p, "empleado": self.ana.pk})
        self.assertContains(r, "Tiempo excedido del mes")
        self.assertContains(r, '<b class="exceso">2 m</b>')
        self.assertNotContains(r, "Tiempo excedido del periodo")
        # Menú lateral de Reportes: solo Asistencia del mes, Tiempos del mes, Bonos y Comedor
        for t in ("Asistencia del mes", "Tiempos del mes", "Bonos", "Comedor"):
            self.assertContains(r, f"<span>{t}</span>")
        for t in ("Entradas", "Descansos", "Comidas", "Salidas"):
            self.assertNotContains(r, f"<span>{t}</span>")
        self.assertContains(r, f'href="{reverse("comedor_nomina")}"')
        r = self.client.get(reverse("reporte_tiempos"), p)
        self.assertContains(r, "Tiempos del mes · todos")
        self.assertContains(r, f"&empleado={self.ana.pk}\">{self.ana.nombre}</a>")
        r = self.client.get(reverse("reporte_tiempos"), {**p, "excel": 1})
        self.assertEqual(r.status_code, 200)
        # Solo quienes llegaron tarde: Ana llegó 9:12 (2 min después del 10)
        r = self.client.get(reverse("reporte_tiempos"), {**p, "solo": "1"})
        self.assertContains(r, "Solo quienes llegaron tarde")
        self.assertContains(r, f">{self.ana.nombre}</a>")
        r = self.client.get(reverse("reporte_tiempos"), {**p, "empleado": self.ana.pk, "excel": 1})
        self.assertEqual(r["Content-Type"].split(";")[0], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


class OrdenMenuTests(Base):
    def test_orden_del_menu_lateral_de_administrador(self):
        rh = get_user_model().objects.create_user("rh-m@cruceros.com", "rh-m@cruceros.com", "x", is_staff=True)
        Empleado.objects.create(numero="77", nombre="rhm", email="rh-m@cruceros.com", usuario=rh, fecha_alta=date(2020, 1, 1))
        self.client.force_login(rh)
        html = self.client.get(reverse("tablero")).content.decode()
        lateral = html[html.index('<aside class="lateral"'):html.index("</aside>")]
        pos = [lateral.index(t) for t in ("<span>Hoy</span>", ">Mi día<", ">Reportes<", ">Operación<", ">Personal<",
                                          ">Permisos<", ">Ajustes<")]
        self.assertEqual(pos, sorted(pos))


class BonosSoloPierdenTests(Base):
    def test_casilla_solo_quienes_pierden(self):
        from .models import Marcaje

        # Ana: retardo de 40 min (grave) → pierde puntualidad; Beto llega a tiempo
        Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(LUNES, 9, 40), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        Marcaje.objects.create(empleado=self.beto, fecha_hora=aw(LUNES, 11, 0), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
        rh = get_user_model().objects.create_user("rh-b@cruceros.com", "rh-b@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        p = {"desde": LUNES.isoformat(), "hasta": LUNES.isoformat()}
        r = self.client.get(reverse("reporte_bonos"), p)
        self.assertContains(r, f">{self.beto.nombre}</a>")
        html = r.content.decode()
        # primero «Pierden bono(s)» (Ana) y después «Conservan bono(s)» (Beto)
        orden = [html.index(x) for x in ("Pierden bono(s)", f">{self.ana.nombre}</a>", "Conservan bono(s)", f">{self.beto.nombre}</a>")]
        self.assertEqual(orden, sorted(orden))
        self.assertEqual([x.empleado for x in r.context["pierden"]], [self.ana])
        # por defecto: mes actual, y los accesos rápidos en el orden pedido
        r0 = self.client.get(reverse("reporte_bonos"))
        hoy = timezone.localdate()
        self.assertEqual(r0.context["form"].cleaned_data["desde"], hoy.replace(day=1))
        self.assertEqual([x[0] for x in r0.context["rapidos"]],
                         ["Mes actual", "Mes anterior", "Quincena actual", "Quincena anterior", "Esta semana"])
        r = self.client.get(reverse("reporte_bonos"), {**p, "solo": "1"})
        self.assertContains(r, "Solo quienes pierden algún bono")
        self.assertContains(r, f">{self.ana.nombre}</a>")
        self.assertNotContains(r, f">{self.beto.nombre}</a>")
        self.assertEqual(self.client.get(reverse("reporte_bonos"), {**p, "solo": "1", "excel": "1"}).status_code, 200)
        self.assertContains(r, "Retardos<br><small>más de 25 min")
        self.assertContains(r, "en comida")
        self.assertNotContains(r, "Días lab.")


class OrdenHoyTests(Base):
    def test_hoy_en_el_orden_del_planning(self):
        rh = get_user_model().objects.create_user("rh-h@cruceros.com", "rh-h@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("tablero"), {"fecha": LUNES.isoformat()})
        orden = [j.empleado for j in r.context["jornadas"]]
        self.assertEqual(orden, sorted(orden, key=lambda e: (e.solo_entrada_salida, e.clave_orden)))


class DahuaSinDuplicarTests(Base):
    def _subir(self, filas):
        rh = get_user_model().objects.create_user("rh-d@cruceros.com", "rh-d@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        f = io.BytesIO(_xlsx([["Person ID", "Name", "Time"]] + filas))
        f.name = "d.xlsx"
        r = self.client.post(reverse("importar"), {"archivo": f})
        return r.url

    def test_pregunta_cual_dejar_y_no_duplica(self):
        from .models import Marcaje

        d = LUNES
        for h, m, t in ((9, 0, Marcaje.ENTRADA), (14, 0, Marcaje.COMIDA_INI), (15, 0, Marcaje.COMIDA_FIN), (18, 0, Marcaje.SALIDA)):
            Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(d, h, m), tipo=t, origen=Marcaje.WEB)
        n = self.ana.numero
        url = self._subir([[n, "Ana", "2026-11-23 09:02:00"], [n, "Ana", "2026-11-23 14:01:00"],
                           [n, "Ana", "2026-11-23 18:03:00"], [self.beto.numero, "Beto", "2026-11-23 11:00:00"]])
        r = self.client.get(url)
        self.assertContains(r, "Registros repetidos")
        choques = r.context["choques"]
        self.assertEqual([c.evento for c in choques], ["Entrada", "Sale a comer", "Salida"])
        # Sin elegir no importa nada
        r = self.client.post(url)
        self.assertContains(r, "Falta elegir")
        self.assertFalse(Marcaje.objects.filter(origen=Marcaje.DAHUA).exists())
        # Entrada: Dahua; salida y comida: computadora
        datos = {f"c_{c.clave}": ("dahua" if c.evento == "Entrada" else "pc") for c in choques}
        self.client.post(url, datos)
        self.assertTrue(Marcaje.objects.get(empleado=self.ana, fecha_hora=aw(d, 9, 0)).anulado)
        self.assertEqual(Marcaje.objects.get(empleado=self.ana, origen=Marcaje.DAHUA).tipo, Marcaje.ENTRADA)
        self.assertFalse(Marcaje.objects.get(empleado=self.ana, fecha_hora=aw(d, 18, 0)).anulado)
        self.assertEqual(Marcaje.objects.filter(empleado=self.ana, origen=Marcaje.DAHUA).count(), 1)
        self.assertTrue(Marcaje.objects.filter(empleado=self.beto, origen=Marcaje.DAHUA).exists())  # sin choque
        j = jornadas([self.ana], d, d)[0]
        self.assertEqual((timezone.localtime(j.entrada).strftime("%H:%M"), timezone.localtime(j.salida).strftime("%H:%M")),
                         ("09:02", "18:00"))
        self.assertEqual(j.comida.duracion_min, 60)


class ExpedienteTests(Base):
    def setUp(self):
        super().setUp()
        self.rh = get_user_model().objects.create_user("rh-x@cruceros.com", "rh-x@cruceros.com", "x", is_staff=True)
        self.client.force_login(self.rh)

    def _archivo(self, nombre, datos, tipo):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(nombre, datos, content_type=tipo)

    def test_subir_ver_y_quitar(self):
        from PIL import Image

        from .models import Bitacora, DocumentoEmpleado

        url = reverse("expediente", args=[self.ana.pk])
        r = self.client.get(url)
        self.assertContains(r, "Identificación oficial")
        self.assertContains(r, "Falta")
        pdf = b"%PDF-1.4\n%prueba\n"
        self.client.post(url, {"tipo": "CONTRATO", "archivo": self._archivo("contrato.pdf", pdf, "application/pdf")})
        b = io.BytesIO()
        Image.new("RGB", (40, 30), "white").save(b, "JPEG")
        self.client.post(url, {"tipo": "INE", "archivo": [self._archivo("ine_frente.jpg", b.getvalue(), "image/jpeg"),
                                                          self._archivo("ine_vuelta.jpg", b.getvalue(), "image/jpeg")]})
        # Otro tipo de archivo no se acepta
        self.client.post(url, {"tipo": "OTRO", "archivo": self._archivo("x.html", b"<script>alert(1)</script>", "text/html")})
        self.assertEqual(DocumentoEmpleado.objects.filter(empleado=self.ana).count(), 3)
        doc = DocumentoEmpleado.objects.get(tipo="CONTRATO")
        self.assertNotIn(b"%PDF", bytes(doc.archivo))  # cifrado en la base
        r = self.client.get(reverse("documento_ver", args=[doc.pk]))
        self.assertEqual((r["Content-Type"], r.content), ("application/pdf", pdf))
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertTrue(Bitacora.objects.filter(modelo__icontains="documento", accion="CREAR").exists())
        self.client.post(reverse("documento_borrar", args=[doc.pk]))
        self.assertFalse(DocumentoEmpleado.objects.filter(pk=doc.pk).exists())
        self.assertTrue(Bitacora.objects.filter(modelo__icontains="documento", accion="BORRAR").exists())

    def test_agente_no_ve_expedientes(self):
        self.client.force_login(self.u)
        self.assertNotEqual(self.client.get(reverse("expediente", args=[self.ana.pk])).status_code, 200)


class HistorialPersonalTests(Base):
    def test_agrega_como_baja_sin_tocar_existentes(self):
        from datetime import datetime as dt

        from .models import Importacion

        self.ana.nombre_completo = "PEREZ LOPEZ ANA"
        self.ana.save()
        enc = ["NO. DE EMPLEADO", "APELLIDO PATERNO", "APELLIDO MATERNO", "NOMBRE DEL EMPLEADO", "PUESTO", "RFC", "CURP",
               "NUMERO DE SEGURO SOCIAL", "FECHA DE INICIO", "CORREO ELECTRONICO", "SUELDO DIARIO"]
        filas = [enc,
                 ["CRUV0001", "PEREZ", "LOPEZ", "ANA", "Agente", "", "", "", dt(2024, 1, 2), "", 300],
                 ["CRUV0002", "RAMOS", "DIAZ", "LUIS", "Agente", "RADL900101AB1", "RADL900101HQRMZS01", "12345678901",
                  "17/11/25", "luis@gmail.com", 333.33]]
        rh = get_user_model().objects.create_user("rh-hi@cruceros.com", "rh-hi@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        f = io.BytesIO(_xlsx(filas))
        f.name = "altas.xlsx"
        r = self.client.post(reverse("empleados_historial"), {"archivo": f})
        r = self.client.get(r.url)
        self.assertEqual(len(r.context["existentes"]), 1)
        self.assertEqual(len(r.context["nuevos"]), 1)
        antes = Empleado.objects.get(pk=self.ana.pk)
        self.client.post(r.request["PATH_INFO"], {"fila": [str(x.numero_fila) for x in r.context["nuevos"]]})
        luis = Empleado.objects.get(numero_nomina="CRUV0002")
        self.assertEqual((luis.activo, luis.checa_asistencia, luis.fecha_alta, luis.curp), (False, False, date(2025, 11, 17), "RADL900101HQRMZS01"))
        self.assertIsNone(luis.usuario)
        self.assertEqual(Empleado.objects.get(pk=self.ana.pk).activo, antes.activo)
        self.assertEqual(Importacion.objects.get(tipo="HISTORIAL").estado, Importacion.APLICADA)


class SesionInactivaTests(Base):
    def _entrar(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["ultima_actividad"] = int(_reloj.time()) - 31 * 60
        s.save()

    def test_admin_contabilidad_y_supervisora_se_cierran(self):
        from django.contrib.auth.models import Group

        from .utils import GRUPO_CONTABILIDAD

        rh = User.objects.create_user("rh-s@cruceros.com", "rh-s@cruceros.com", "x", is_staff=True)
        conta = User.objects.create_user("conta-s@cruceros.com", "conta-s@cruceros.com", "x")
        conta.groups.add(Group.objects.get_or_create(name=GRUPO_CONTABILIDAD)[0])
        sup = User.objects.create_user("sup-s@cruceros.com", "sup-s@cruceros.com", "x")
        Empleado.objects.create(numero="990", nombre="supi", email="sup-s@cruceros.com", usuario=sup, es_supervisora=True,
                                fecha_alta=date(2024, 1, 1))
        for u in (rh, conta, sup):
            self._entrar(u)
            r = self.client.get(reverse("inicio"))
            self.assertEqual(r.status_code, 302, u)
            self.assertIn("/entrar/", r.url)
            self.assertNotIn("_auth_user_id", self.client.session)

    def test_activo_reciente_sigue_y_agente_no_se_cierra(self):
        rh = User.objects.create_user("rh-t@cruceros.com", "rh-t@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.client.get(reverse("inicio"))
        self.assertIn("_auth_user_id", self.client.session)
        self._entrar(self.u)  # agente: conserva su sesión de 12 horas
        self.client.get(reverse("inicio"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_recarga_automatica_no_cuenta(self):
        rh = User.objects.create_user("rh-u@cruceros.com", "rh-u@cruceros.com", "x", is_staff=True)
        self._entrar(rh)
        s = self.client.session
        s["ultima_actividad"] = int(_reloj.time()) - 29 * 60
        s.save()
        self.client.cookies["sigo_auto"] = "1"
        self.client.get(reverse("inicio"))
        self.assertLess(self.client.session["ultima_actividad"], int(_reloj.time()) - 28 * 60)


class IncidenciasTests(Base):
    def setUp(self):
        super().setUp()
        self.ana.fecha_alta = date(2026, 1, 5)
        self.ana.save()
        self.rh = User.objects.create_user("rh-inc@cruceros.com", "rh-inc@cruceros.com", "x", is_staff=True)
        self.client.force_login(self.rh)

    def _aus(self, *dias):
        # Los demás días vino a trabajar (en las pruebas no hay checadas)
        d = date(2026, 11, 1)
        while d <= date(2026, 12, 8):
            CodigoDia.objects.create(empleado=self.ana, fecha=d, codigo="AUS" if d in dias else "A")
            d += timedelta(days=1)

    @mock.patch("asistencia.services.incidencias.timezone.localdate", return_value=date(2026, 12, 8))
    def test_conteo_art47_y_justificacion_con_documento(self, _):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .models import DocumentoEmpleado
        from .services import incidencias as inc

        # 4 faltas sin justificar dentro de 30 días (lunes a viernes)
        self._aus(date(2026, 11, 16), date(2026, 11, 20), date(2026, 11, 25), date(2026, 12, 2))
        r = inc.calcular(date(2026, 12, 8), "mes", date(2026, 12, 8))
        fila = next(f for f in r["filas"] if f.empleado == self.ana)
        self.assertEqual((len(fila.faltas_30), fila.nivel_47), (4, "causal"))
        # Se justifica una con incapacidad y su documento desde Asistencia del mes
        pdf = SimpleUploadedFile("incapacidad.pdf", b"%PDF-1.4\n%x\n", content_type="application/pdf")
        self.client.post(reverse("asistencia_mensual"), {
            "accion": "celda", "tipo": "mes", "ref": "2026-11-01", "empleado": self.ana.pk, "fecha": "2026-11-25",
            "codigo": "I", "nota": "Incapacidad IMSS", "justificante": pdf})
        doc = DocumentoEmpleado.objects.get(empleado=self.ana)
        self.assertEqual((doc.tipo, doc.desde, doc.hasta), ("INCAPACIDAD", date(2026, 11, 25), date(2026, 11, 25)))
        r = inc.calcular(date(2026, 11, 25), "mes", date(2026, 12, 8))
        fila = next(f for f in r["filas"] if f.empleado == self.ana)
        self.assertEqual((len(fila.faltas_30), fila.nivel_47), (3, "riesgo"))
        self.assertEqual((fila.mes.faltas, fila.mes.justificadas, fila.anio.faltas, fila.anio.por_codigo), (2, 1, 3, {"I": 1}))
        dia = next(d for d in fila.detalle if d.codigo == "I")
        self.assertEqual(dia.documentos, [doc])
        self.assertEqual(fila.sin_documento, 0)

    def test_pantalla_y_excel(self):
        self._aus(date(2026, 11, 16))
        r = self.client.get(reverse("reporte_incidencias") + "?ver=anio&fecha=2026-11-20")
        self.assertContains(r, "Incidencias")
        self.assertContains(r, "art. 47")
        r = self.client.get(reverse("reporte_incidencias") + "?ver=mes&fecha=2026-11-20&excel=1")
        self.assertEqual(r.status_code, 200)

    def test_justificante_en_rango_solo_una_persona(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        pdf = SimpleUploadedFile("j.pdf", b"%PDF-1.4\n", content_type="application/pdf")
        otro = Empleado.objects.create(numero="991", nombre="otro", email="otro@cruceros.com", fecha_alta=date(2025, 1, 1))
        r = self.client.post(reverse("asistencia_mensual"), {
            "accion": "rango", "tipo": "mes", "ref": "2026-11-01", "desde": "2026-11-16", "hasta": "2026-11-18",
            "codigo": "I", "empleados": [self.ana.pk, otro.pk], "justificante": pdf}, follow=True)
        self.assertContains(r, "una sola persona")
        self.assertFalse(CodigoDia.objects.filter(codigo="I").exists())


class MisBonosTests(Base):
    def _codigos(self, codigos):
        for d, c in codigos.items():
            CodigoDia.objects.create(empleado=self.ana, fecha=d, codigo=c)

    def _estado(self):
        from .services.mis_bonos import estado

        return estado(self.ana, date(2026, 11, 1), date(2026, 11, 30), date(2026, 12, 8))

    def setUp(self):
        super().setUp()
        self.ana.fecha_alta = date(2025, 1, 1)
        self.ana.save()
        d = date(2026, 11, 1)
        while d <= date(2026, 11, 30):  # todo el mes asistió
            CodigoDia.objects.create(empleado=self.ana, fecha=d, codigo="A")
            d += timedelta(days=1)

    def _retardos(self, n, codigo="AB"):
        for i in range(n):
            CodigoDia.objects.filter(empleado=self.ana, fecha=date(2026, 11, 2 + i)).update(codigo=codigo)

    def test_avisos_por_numero_de_retardos(self):
        esperado = {2: ("conserva", "conserva"), 3: ("riesgo", "conserva"), 4: ("pierde", "conserva"),
                    5: ("pierde", "riesgo"), 6: ("pierde", "pierde")}
        for n, (p, d) in esperado.items():
            self._retardos(n)
            e = self._estado()
            self.assertEqual((e.retardos, e.puntualidad.estado, e.despensa.estado), (n, p, d), n)

    def test_grave_quita_puntualidad_y_falta_quita_despensa(self):
        self._retardos(1, "ABC")
        CodigoDia.objects.filter(empleado=self.ana, fecha=date(2026, 11, 10)).update(codigo="AUS")
        e = self._estado()
        self.assertEqual((e.puntualidad.estado, e.despensa.estado), ("pierde", "pierde"))
        self.assertIn("más de 25 min", e.puntualidad.mensaje)
        self.assertIn("10/11", e.despensa.mensaje)

    def test_pantalla(self):
        self._retardos(3)
        self.client.force_login(self.u)
        r = self.client.get(reverse("mis_bonos") + "?mes=2026-11")
        self.assertContains(r, "A punto de perderlo")
        self.assertContains(r, "estás a punto de perderlo")


class BajasOcultasTests(Base):
    def test_baja_no_sale_en_asistencia_ni_planning_pero_si_en_incidencias(self):
        self.beto.activo = False
        self.beto.save()
        rh = User.objects.create_user("rh-b@cruceros.com", "rh-b@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("asistencia_mensual") + "?tipo=mes&fecha=2026-11-10")
        self.assertNotIn(self.beto, [t["f"].empleado for t in r.context["tabla"]])
        r = self.client.get(reverse("planeacion") + "?mes=2026-11")
        self.assertNotIn(self.beto, [e for e, _ in r.context["filas"]])
        from .services import incidencias as inc

        self.assertIn(self.beto, [f.empleado for f in inc.calcular(date(2026, 11, 10), "mes", date(2026, 12, 8))["filas"]])


class IconosTests(Base):
    def test_un_solo_juego_de_iconos(self):
        from .iconos import ICONOS

        admin = User.objects.create_superuser("adm-ic@cruceros.com", "adm-ic@cruceros.com", "x")
        self.client.force_login(admin)
        r = self.client.post(reverse("negocio"), {"seccion": "imagen", "paleta": "cruceros", "estilo_iconos": "marcado"}, follow=True)
        self.assertEqual(Configuracion.get().estilo_iconos, "marcado")
        self.assertContains(r, "Contorno")
        self.assertNotContains(r, "familia_iconos")
        self.assertNotContains(r, "Representante legal")
        menu = r.context["nav_menu"]
        for i in [x for g in menu["grupos"] for x in g["items"]] + menu["abajo"]:
            self.assertIn(i["icono"], ICONOS)  # ninguna opción del menú se queda sin ícono
        self.assertContains(r, ICONOS["hoy"])

    def test_direccion_ve_gastos(self):
        jorge = User.objects.create_user("jorge-g@cruceros.com", "jorge-g@cruceros.com", "x", is_staff=True)
        self.ana.usuario, self.ana.vista_direccion = jorge, True
        self.ana.save()
        self.client.force_login(jorge)
        r = self.client.get(reverse("direccion"))
        self.assertContains(r, reverse("gastos"))
        self.assertEqual(self.client.get(reverse("gastos")).status_code, 200)


class SoloDescansosYBanoTests(Base):
    def setUp(self):
        from .models import VentanaDescanso

        super().setUp()
        self.cfg.pc_solo_descansos = True
        self.cfg.descanso_cuenta_retardo = True
        self.cfg.save()
        VentanaDescanso.objects.create(dias="LV", hora_entrada=time(9), desc1_desde=time(11), desc1_hasta=time(12, 30),
                                       desc2_desde=time(16, 15), desc2_hasta=time(17, 30))
        self.ana.marca_web = True
        self.ana.save()

    def test_en_la_computadora_solo_descansos_y_bano(self):
        from .services import codigos

        # Sin entrada visible todavía (el Dahua se importa después): igual puede tomar descanso o ir al baño
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 10, 30)), [Marcaje.DESC1_INI, Marcaje.BANO_INI])
        for accion in (Marcaje.ENTRADA, Marcaje.COMIDA_INI, Marcaje.SALIDA):
            with self.assertRaisesMessage(codigos.ErrorMarcaje, "reconocimiento facial"):
                codigos.solicitar_codigo(self.ana, accion, "127.0.0.1", aw(LUNES, 11, 5))
        # Descanso 1 solo de 11:00 a 12:30
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "de 11:00 a 12:30"):
            codigos.solicitar_codigo(self.ana, Marcaje.DESC1_INI, "127.0.0.1", aw(LUNES, 10, 50))
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "ya pasó"):
            codigos.solicitar_codigo(self.ana, Marcaje.DESC1_INI, "127.0.0.1", aw(LUNES, 12, 31))
        codigos.solicitar_codigo(self.ana, Marcaje.DESC1_INI, "127.0.0.1", aw(LUNES, 12, 30))
        # Quien trabaja en remoto sí registra todo en la computadora
        self.ana.tipo_horario = Empleado.REMOTO
        self.ana.save()
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 8, 55)), [Marcaje.ENTRADA])

    def test_ventana_del_turno_de_las_11(self):
        from .models import VentanaDescanso
        from .services.jornada import jornada_hoy, plan_del_dia

        VentanaDescanso.objects.create(dias="LV", hora_entrada=time(11), desc1_desde=time(13), desc1_hasta=time(14, 30),
                                       desc2_desde=time(18), desc2_hasta=time(19, 15))
        j = jornada_hoy(self.beto, aw(LUNES, 12))  # Beto entra a las 11
        pd = plan_del_dia(j)
        self.assertEqual((pd.desc1, pd.desc2), ((aw(LUNES, 13), aw(LUNES, 14, 30)), (aw(LUNES, 18), aw(LUNES, 19, 15))))
        sabado = LUNES + timedelta(days=5)  # sin ventana de sábado: regla general
        self.assertNotEqual(plan_del_dia(jornada_hoy(self.beto, aw(sabado, 12))).desc1, (aw(sabado, 13), aw(sabado, 14, 30)))

    def test_bano_solo_dentro_del_horario(self):
        from .services import codigos

        # Ana: lunes de 9:00 a 18:00
        self.assertNotIn(Marcaje.BANO_INI, codigos.acciones_disponibles(self.ana, aw(LUNES, 18, 0)))
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "ya es tu hora de salida"):
            codigos.solicitar_codigo(self.ana, Marcaje.BANO_INI, "127.0.0.1", aw(LUNES, 18, 5))
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "todavía no empieza"):
            codigos.solicitar_codigo(self.ana, Marcaje.BANO_INI, "127.0.0.1", aw(LUNES, 8, 50))
        codigos.solicitar_codigo(self.ana, Marcaje.BANO_INI, "127.0.0.1", aw(LUNES, 17, 59), motivo="WC")
        # Si salió al baño antes de su hora, sí puede registrar el regreso después
        self.marca(self.ana, aw(LUNES, 17, 55), Marcaje.BANO_INI, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 18, 2)), [Marcaje.BANO_FIN])

    def test_bano_sin_limite_y_acumulado(self):
        from .services import codigos

        self.marca(self.ana, aw(LUNES, 10, 0), Marcaje.BANO_INI, Marcaje.WEB)
        self.assertEqual(codigos.acciones_disponibles(self.ana, aw(LUNES, 10, 3)), [Marcaje.BANO_FIN])
        self.marca(self.ana, aw(LUNES, 10, 7), Marcaje.BANO_FIN, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 15, 0), Marcaje.BANO_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 15, 25), Marcaje.BANO_FIN, Marcaje.WEB)
        j = self.jornada(self.ana, LUNES)
        self.assertEqual((len(j.banos), j.bano_min), (2, 32))
        self.assertFalse(any("Baño" in i for i in j.incidencias))  # sin límite: no es incidencia

    def test_comida_del_dahua_y_descanso_excedido_es_retardo(self):
        from .services.asistencia_mensual import matriz

        for h, m in ((8, 58), (14, 0), (15, 6), (18, 2)):
            self.marca(self.ana, aw(LUNES, h, m))
        self.marca(self.ana, aw(LUNES, 11, 0), Marcaje.DESC1_INI, Marcaje.WEB)
        self.marca(self.ana, aw(LUNES, 11, 16), Marcaje.DESC1_FIN, Marcaje.WEB)  # 15 min + 1
        j = self.jornada(self.ana, LUNES)
        self.assertEqual((j.entrada, j.salida), (aw(LUNES, 8, 58), aw(LUNES, 18, 2)))
        self.assertEqual((j.comida.inicio, j.comida.fin, j.comida.duracion_min), (aw(LUNES, 14), aw(LUNES, 15, 6), 66))
        self.assertEqual(j.desc1.exceso_min, 1)
        r = matriz(LUNES, LUNES, [self.ana], aw(LUNES + timedelta(days=1), 9)).pop().resumen
        self.assertEqual((r.ret_descansos, r.total_ret), (1, 1))

    def test_pantalla_muestra_aviso_del_checador(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("mi_jornada"), HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0)")
        self.assertContains(r, "reconocimiento facial en el checador")
        self.assertNotContains(r, "Registrar entrada")


class PausasTests(Base):
    def test_motivo_de_la_pausa(self):
        from .services import codigos

        self.assertEqual(codigos.motivo_pausa("WC"), "WC")
        self.assertEqual(codigos.motivo_pausa("Otro", "  trámite   en el banco "), "Otro: trámite en el banco")
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "Escribe la razón"):
            codigos.motivo_pausa("Otro", " ")
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "Elige el motivo"):
            codigos.motivo_pausa("")
        self.marca(self.ana, aw(LUNES, 8, 58))
        with self.assertRaisesMessage(codigos.ErrorMarcaje, "Elige el motivo"):
            codigos.solicitar_codigo(self.ana, Marcaje.BANO_INI, "127.0.0.1", aw(LUNES, 10))
        cv = codigos.solicitar_codigo(self.ana, Marcaje.BANO_INI, "127.0.0.1", aw(LUNES, 10), motivo="Llamada personal")
        self.assertEqual(cv.motivo, "Llamada personal")

    def test_tablero_supervision_sin_tiempos_y_direccion_con_tiempos(self):
        from .views_descansos import estado_equipo

        self.marca(self.ana, aw(LUNES, 8, 58))
        self.marca(self.ana, aw(LUNES, 10, 0), Marcaje.BANO_INI, Marcaje.WEB, nota="Otro: paquetería")
        self.marca(self.beto, aw(LUNES, 11, 0))
        self.marca(self.beto, aw(LUNES, 13, 5), Marcaje.DESC1_INI, Marcaje.WEB)
        e = estado_equipo(aw(LUNES, 13, 10))
        self.assertEqual([(x["e"], x["motivo"], x["min"]) for x in e["pausa"]], [(self.ana, "Otro: paquetería", 190)])
        self.assertEqual([x["e"] for x in e["desc1"]], [self.beto])
        # Fin de jornada por horario: Ana sale a las 18:00; a las 18:01 ya aparece (aunque no se vea su salida)
        Marcaje.objects.filter(empleado=self.ana, tipo=Marcaje.BANO_INI).delete()
        self.assertNotIn(self.ana, [x["e"] for x in estado_equipo(aw(LUNES, 17, 59))["fin"]])
        self.assertIn(self.ana, [x["e"] for x in estado_equipo(aw(LUNES, 18, 1))["fin"]])
        self.marca(self.ana, aw(LUNES, 10, 0), Marcaje.BANO_INI, Marcaje.WEB, nota="Otro: paquetería")
        # Supervisora: ve el tablero pero no tiempos ni el acumulado
        sup = User.objects.create_user("sup-p@cruceros.com", "sup-p@cruceros.com", "x")
        Empleado.objects.create(numero="96", nombre="supi", email="sup-p@cruceros.com", usuario=sup, es_supervisora=True,
                                fecha_alta=date(2024, 1, 1))
        self.client.force_login(sup)
        r = self.client.get(reverse("pausas"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.context["con_tiempos"])
        self.assertNotContains(r, "Tiempo en pausa")
        # Administrador: tiempos y acumulado con motivos
        admin = User.objects.create_superuser("adm-p@cruceros.com", "adm-p@cruceros.com", "x")
        self.client.force_login(admin)
        self.marca(self.ana, aw(LUNES, 10, 9), Marcaje.BANO_FIN, Marcaje.WEB)
        r = self.client.get(reverse("pausas") + f"?ver=semana&fecha={LUNES}")
        self.assertContains(r, "Tiempo en pausa")
        self.assertEqual([(f["e"], f["salidas"], f["min"], f["motivos"]["Otro"]) for f in r.context["filas"]],
                         [(self.ana, 1, 9, 1)])
        # RH sin Dirección y agentes: no
        rh = User.objects.create_user("rh-p@cruceros.com", "rh-p@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.assertEqual(self.client.get(reverse("pausas")).status_code, 403)
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(reverse("pausas")).status_code, 403)


class ReporteBanoYHorariosDescansoTests(Base):
    def test_capturar_horarios_de_descanso(self):
        from .models import VentanaDescanso

        rh = User.objects.create_user("rh-hd@cruceros.com", "rh-hd@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        url = reverse("horarios_descanso")
        self.client.post(url, {"id": [""], "dias": ["S"], "hora_entrada": ["10:00"], "desc1_desde": ["12:00"],
                               "desc1_hasta": ["13:00"], "desc2_desde": [""], "desc2_hasta": [""]})
        v = VentanaDescanso.objects.get(dias="S")
        self.assertEqual((v.hora_entrada, v.desc1_desde, v.desc2_desde), (time(10), time(12), None))
        r = self.client.post(url, {"id": [str(v.pk)], "dias": ["S"], "hora_entrada": ["10:00"], "desc1_desde": ["13:00"],
                                   "desc1_hasta": ["12:00"], "desc2_desde": [""], "desc2_hasta": [""]}, follow=True)
        self.assertContains(r, "debe terminar después")
        self.assertContains(self.client.get(url), "Horarios de descanso")


class PlantillaPuntosTests(Base):
    def test_plantilla_del_mes_se_llena_e_importa(self):
        import openpyxl

        from .models import RegistroPuntos
        from .services import puntos_excel as px

        self.ana.captura_puntos = True
        self.ana.save()
        from decimal import Decimal

        RegistroPuntos.objects.create(empleado=self.ana, fecha=date(2026, 11, 2), contratos=2, puntos_contrato=Decimal("3.5"))
        admin = User.objects.create_superuser("adm-pp@cruceros.com", "adm-pp@cruceros.com", "x")
        self.client.force_login(admin)
        r = self.client.get(reverse("plantilla_puntos") + "?mes=2026-11")
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        ws = wb.worksheets[0]
        self.assertEqual([ws.cell(1, c).value for c in (2, 3, 4)], ["ANA", "RESA", "TOTAL"])
        self.assertEqual((ws.cell(11, 2).value, ws.cell(12, 2).value), (2, None))  # 2 de nov: contratos = 2
        self.assertEqual(ws.cell(13, 2).value, 3.5)
        # Se llena el 3 de noviembre (bloque 3: filas 19 a 26; contratos en la 20) y se importa; el resto del mes en blanco no se toca
        ws.cell(20, 2, 4)  # contratos de Ana
        ws.cell(20, 3, 1)  # RESA
        out = io.BytesIO()
        wb.save(out)
        an = px.analizar(out.getvalue(), 2026)
        self.assertEqual(sorted((f.fecha.day, f.nombre) for f in an.filas), [(2, "ANA"), (3, "ANA"), (3, "RESA")])
        n, errores = px.aplicar(an, admin, date(2026, 12, 8))
        self.assertEqual(errores, [])
        self.assertEqual(RegistroPuntos.objects.get(empleado=self.ana, fecha=date(2026, 11, 3)).contratos, 4)
        self.assertEqual(RegistroPuntos.objects.get(empleado=None, fecha=date(2026, 11, 3)).contratos, 1)
        self.assertEqual(RegistroPuntos.objects.get(empleado=self.ana, fecha=date(2026, 11, 2)).contratos, 2)


class RestaurarRespaldoTests(Base):
    def test_solo_superusuario_en_instancia_nueva_y_archivo_valido(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        url = reverse("restaurar_respaldo")
        rh = User.objects.create_user("rh-r@cruceros.com", "rh-r@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.assertRedirects(self.client.get(url), reverse("configuracion"), fetch_redirect_response=False)
        admin = User.objects.create_superuser("adm-r@cruceros.com", "adm-r@cruceros.com", "x")
        self.client.force_login(admin)
        self.assertContains(self.client.get(url), "Restaurar un respaldo")
        r = self.client.post(url, {"confirmar": "RESTAURAR",
                                   "archivo": SimpleUploadedFile("x.sql.gz", b"no es un respaldo")}, follow=True)
        self.assertContains(r, "no es un respaldo")
        # Con checadas ya no se permite (salvo PERMITIR_RESTAURAR=1)
        self.marca(self.ana, aw(LUNES, 9))
        self.assertRedirects(self.client.get(url), reverse("respaldos"), fetch_redirect_response=False)
        with mock.patch.dict("os.environ", {"PERMITIR_RESTAURAR": "1"}):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_avance_sin_sesion_y_token_valido(self):
        self.assertEqual(self.client.get("/restaurar/no-valido/").status_code, 404)
        r = self.client.get("/restaurar/" + "a" * 22 + "/?json=1")
        self.assertEqual(r.json()["fase"], "restaurando")



class DocumentosLegalesTests(Base):
    """El aviso y los términos se presentan como documentos de la empresa (responsable), no del proveedor del software."""

    def test_aceptar_muestra_emisor_y_licencia(self):
        self.cfg.razon_social = "CRUISELINE MEXICO"
        self.cfg.save()
        self.client.force_login(self.u)
        r = self.client.get(reverse("aceptar_documentos"))
        self.assertContains(r, "Documentos emitidos por <b>CRUISELINE MEXICO</b>")
        self.assertContains(r, "bajo licencia de Florencio Balderas Rosas")


class ComidasSemanaExcelTests(Base):
    """Descarga semanal con el formato de la hoja COMIDAS: menú, días, PLATO/GUARNICIONES y una fila por persona."""

    def test_descarga_con_formato(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from .models import MenuDia, PedidoComida, lunes_de

        lunes = lunes_de(date(2026, 12, 14))
        MenuDia.objects.create(fecha=lunes, platillo_1="Bistec", platillo_2="Pasta", guarnicion_1="Arroz", guarnicion_2="Frijoles")
        PedidoComida.objects.create(empleado=self.ana, fecha=lunes, precio=40, platillo="Bistec",
                                    guarnicion1="Arroz", guarnicion2="Frijoles")
        rh = User.objects.create_user("rh2@cruceros.com", "rh2@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("comidas_semana_excel") + f"?semana={lunes.isoformat()}")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(BytesIO(r.content))
        ws = wb.worksheets[0]
        self.assertEqual(ws["B3"].value, "LUNES")
        self.assertEqual(ws["N3"].value, "VIERNES")
        self.assertEqual([ws.cell(5, c).value for c in (2, 3, 4)], ["PLATO", "GUARNICION 1", "GUARNICION 2"])
        self.assertIn("Bistec", ws["B1"].value)
        fila = next(r for r in range(6, ws.max_row + 1) if ws.cell(r, 1).value == self.ana.nombre)
        self.assertEqual([ws.cell(fila, c).value for c in (2, 3, 4)], ["Bistec", "Arroz", "Frijoles"])
        self.assertTrue(ws.data_validations.dataValidation)
        self.assertIn("Resumen", wb.sheetnames)

    def test_solo_rh_o_contabilidad(self):
        self.client.force_login(self.u)
        r = self.client.get(reverse("comidas_semana_excel"))
        self.assertNotEqual(r.status_code, 200)


class RondinDisponibilidadTests(Base):
    """No se puede asignar el rondín a quien descansa, está de vacaciones, con permiso o incapacidad ese día."""

    def setUp(self):
        super().setUp()
        self.adm = User.objects.create_user("adm8", "adm8@cruceros.com", "x", is_staff=True)
        self.client.force_login(self.adm)

    def _guardar(self, fecha, emp):
        return self.client.post(reverse("rondin_semana"), {"semana": fecha.isoformat(), f"d{fecha:%Y%m%d}": emp.pk},
                                follow=True)

    def test_descanso_en_planeacion(self):
        from .models import PlanDia, RondinComedor

        PlanDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="R", valor="D")
        r = self._guardar(LUNES, self.ana)
        self.assertContains(r, "No es posible asignar el rondín")
        self.assertContains(r, "descansa")
        self.assertFalse(RondinComedor.objects.filter(fecha=LUNES).exists())
        # Otra persona que sí trabaja ese día se guarda
        self._guardar(LUNES, self.beto)
        self.assertEqual(RondinComedor.objects.get(fecha=LUNES).empleado, self.beto)

    def test_vacaciones_aprobadas(self):
        from .models import RondinComedor, SolicitudVacaciones

        SolicitudVacaciones.objects.create(empleado=self.ana, desde=LUNES, hasta=LUNES + timedelta(days=2),
                                           dias=3, estado=SolicitudVacaciones.APROBADA)
        r = self._guardar(LUNES + timedelta(days=1), self.ana)
        self.assertContains(r, "está de vacaciones")
        self.assertFalse(RondinComedor.objects.exists())

    def test_lista_marca_no_disponibles(self):
        from .models import PlanDia

        PlanDia.objects.create(empleado=self.ana, fecha=LUNES, codigo="I", valor="I")
        r = self.client.get(reverse("rondin_semana") + f"?semana={LUNES}")
        self.assertContains(r, f'<option value="{self.ana.pk}" disabled>{self.ana.nombre} — tiene incapacidad</option>', html=False)


class JornadaCompletaPCTests(Base):
    """Opción por persona (remoto): registra entrada, comida y salida en la computadora desde cualquier red."""

    def setUp(self):
        super().setUp()
        self.cfg.pc_solo_descansos = True
        self.cfg.ips_permitidas = "192.168.1.0/24"
        self.cfg.save()

    def test_sin_la_opcion_solo_descansos_y_red_de_oficina(self):
        self.assertTrue(codigos.solo_descansos(self.ana, self.cfg))
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "192.168.1.40", ahora=aw(LUNES, 9))
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "8.8.8.8", ahora=aw(LUNES, 9))

    def test_con_la_opcion_registra_entrada_desde_casa(self):
        self.ana.marca_jornada_pc = True
        self.ana.save()
        self.assertFalse(codigos.solo_descansos(self.ana, self.cfg))
        self.assertIn(Marcaje.ENTRADA, codigos.acciones_disponibles(self.ana, aw(LUNES, 9)))
        cv = codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "8.8.8.8", ahora=aw(LUNES, 9))
        cod = mail.outbox[-1].subject.split()[0]
        m = codigos.confirmar_codigo(cv, cod, "8.8.8.8", ahora=aw(LUNES, 9, 1))
        self.assertEqual(m.tipo, Marcaje.ENTRADA)
        # Los demás siguen igual
        self.assertTrue(codigos.solo_descansos(self.beto, self.cfg))

    def test_al_desactivar_vuelve_al_dahua(self):
        self.ana.marca_jornada_pc = True
        self.ana.save()
        self.ana.marca_jornada_pc = False
        self.ana.save()
        self.assertTrue(codigos.solo_descansos(self.ana, self.cfg))
        with self.assertRaises(codigos.ErrorMarcaje):
            codigos.solicitar_codigo(self.ana, Marcaje.ENTRADA, "8.8.8.8", ahora=aw(LUNES, 9))


class RegistrosPendientesTests(Base):
    """En Jornada se avisa de días anteriores sin entrada o salida, una vez que ya se subió el Excel del Dahua."""

    def _importacion(self, hasta):
        from .models import Importacion
        Importacion.objects.create(nombre_archivo="salidas.xlsx", contenido=b"", estado=Importacion.APLICADA,
                                   fecha_min=hasta, fecha_max=hasta)

    def test_sin_salida_ayer_se_muestra_tras_subir_el_excel(self):
        from .services.historial import registros_pendientes

        martes = LUNES + timedelta(days=1)
        self.marca(self.ana, aw(LUNES, 9, 0))  # solo una checada: entrada sin salida
        # Antes de subir el Excel del lunes no se avisa (la salida puede venir en el archivo)
        self.assertEqual(registros_pendientes(self.ana, martes), [])
        self._importacion(LUNES)
        r = registros_pendientes(self.ana, martes)
        self.assertEqual([(p.fecha, p.falta) for p in r], [(LUNES, "salida")])
        self.client.force_login(self.u)
        with mock.patch("django.utils.timezone.localdate", return_value=martes), \
                mock.patch("django.utils.timezone.now", return_value=aw(martes, 9, 30)):
            resp = self.client.get(reverse("mi_jornada"))
        self.assertContains(resp, "Registros pendientes de días anteriores")
        self.assertContains(resp, "No registraste tu salida.")

    def test_dia_completo_o_justificado_no_aparece(self):
        from .models import DocumentoEmpleado
        from .services.historial import registros_pendientes

        martes, miercoles = LUNES + timedelta(days=1), LUNES + timedelta(days=2)
        self.marca(self.ana, aw(LUNES, 9, 0))
        self.marca(self.ana, aw(LUNES, 18, 0))
        DocumentoEmpleado.objects.create(empleado=self.ana, tipo="JUSTIFICANTE", archivo=b"", nombre_archivo="j.pdf",
                                         mime="application/pdf", desde=martes, hasta=martes)
        self._importacion(martes)
        self.assertEqual(registros_pendientes(self.ana, miercoles), [])

    def test_sin_entrada_ni_salida_es_falta(self):
        from .services.historial import registros_pendientes

        self._importacion(LUNES)
        r = registros_pendientes(self.ana, LUNES + timedelta(days=1))
        self.assertTrue(r and r[0].es_falta and r[0].falta == "entrada y salida")


class GastosTests(Base):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("adm-gastos@cruceros.com", "adm-gastos@cruceros.com", "x")
        self.client.force_login(self.admin)

    def _png(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (800, 1200), "white").save(buf, "PNG")
        buf.seek(0)
        buf.name = "ticket.png"
        return buf

    def test_periodo_gastos_saldo_e_informes(self):
        from decimal import Decimal

        from .models import Gasto, PeriodoGasto

        r = self.client.get(reverse("gastos"))
        self.assertEqual(r.status_code, 200)
        p = PeriodoGasto.objects.get()
        self.assertEqual(p.asignado, Decimal("4000"))
        self.client.post(reverse("periodo_guardar"), {"pk": p.pk, "nombre": "Noviembre 2026", "desde": "2026-11-01",
                                                      "hasta": "2026-11-30", "asignado": "4,000.00"})
        p.refresh_from_db()
        self.assertEqual((p.desde, p.asignado), (date(2026, 11, 1), Decimal("4000.00")))
        self.client.post(reverse("gasto_guardar"), {"concepto": "Garrafones de agua", "fecha": "2026-11-18",
                                                    "monto": "405", "comprobante": self._png()})
        self.client.post(reverse("gasto_guardar"), {"concepto": "garrafones de agua", "fecha": "2026-11-25",
                                                    "monto": "495.00"})
        g = Gasto.objects.get(fecha=date(2026, 11, 18))
        self.assertEqual(g.comprobante_tipo, "image/jpeg")
        r = self.client.get(reverse("gastos") + f"?periodo={p.pk}")
        self.assertContains(r, "3,100.00")  # saldo
        self.assertEqual(self.client.get(reverse("gasto_comprobante", args=[g.pk]))["Content-Type"], "image/jpeg")
        inf = __import__("asistencia.services.gastos", fromlist=["x"]).informe(p.desde, p.hasta)
        self.assertEqual((inf.inicio, inf.gastado, inf.saldo), (Decimal("4000.00"), Decimal("900.00"), Decimal("3100.00")))
        self.assertEqual(inf.titulo, "NOVIEMBRE 2026")
        semana = [s for s in inf.semanas if s.total][0]
        self.assertEqual(len(semana.filas), 1)
        q = "?desde=2026-11-01&hasta=2026-11-30"
        for extra, ct in (("", "application/pdf"), ("&tipo=comprobantes", "application/pdf"),
                          ("&formato=excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")):
            r = self.client.get(reverse("gastos_informe") + q + extra)
            self.assertEqual(r["Content-Type"], ct, extra)
        # editar y borrar
        self.client.post(reverse("gasto_guardar"), {"pk": g.pk, "concepto": "Agua", "fecha": "2026-11-17", "monto": "400"})
        g.refresh_from_db()
        self.assertEqual((g.concepto, g.fecha, g.monto), ("Agua", date(2026, 11, 17), Decimal("400.00")))
        self.assertTrue(g.comprobante)  # se conserva si no se sube otro
        self.client.post(reverse("gasto_borrar", args=[g.pk]))
        self.assertFalse(Gasto.objects.filter(pk=g.pk).exists())

    def test_periodos_no_se_cruzan_y_solo_rh(self):
        from .models import PeriodoGasto

        PeriodoGasto.objects.create(nombre="Dic", desde=date(2026, 12, 1), hasta=date(2026, 12, 31))
        self.client.post(reverse("periodo_guardar"), {"nombre": "X", "desde": "2026-12-15", "hasta": "2027-01-15",
                                                      "asignado": "100"})
        self.assertEqual(PeriodoGasto.objects.count(), 1)
        self.client.force_login(self.u)
        self.assertRedirects(self.client.get(reverse("gastos")), reverse("inicio"), fetch_redirect_response=False)


class ErrorCsrfTests(Base):
    def test_pagina_amable_y_script(self):
        from django.test import Client

        c = Client(enforce_csrf_checks=True)
        r = c.post(reverse("login"), {"username": "x", "password": "y"}, HTTP_REFERER="http://testserver/entrar/")
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "La página estaba desactualizada", status_code=403)
        self.assertContains(r, 'href="http://testserver/entrar/"', status_code=403)
        r = c.post(reverse("login"), {}, HTTP_REFERER="https://otro-sitio.com/")
        self.assertContains(r, 'href="/"', status_code=403)
        self.assertContains(self.client.get(reverse("login")), "asistencia/csrf.js")


class CalidadV1Tests(Base):
    def test_pagina_404_amable(self):
        r = self.client.get("/no-existe-esta-pagina/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "No encontramos esa página", status_code=404)

    def test_datos_inesperados_no_tiran_el_sistema(self):
        from django.contrib.auth.models import User

        adm = User.objects.create_superuser("adm-v1@cruceros.com", "adm-v1@cruceros.com", "x")
        self.client.force_login(adm)
        self.assertEqual(self.client.post(reverse("pedidos_dia"), {"empleado": "abc"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("pedidos_semana"), {"empleado": "abc"}).status_code, 200)
        r = self.client.post(reverse("cambio_horario"), {"modo": "intercambio", "fecha": "2026-12-16", "empleado": "",
                                                         "con": "x"})
        self.assertIn(r.status_code, (302, 404))
        self.assertEqual(self.client.post(reverse("importar_puntos"), {"anio": "dos mil"}).status_code, 302)

    def test_utilidades(self):
        from django.http import Http404

        from .models import Empleado
        from .utils import entero, objeto_o_404

        self.assertEqual((entero("12"), entero(" 7 "), entero("x", 3), entero(None)), (12, 7, 3, None))
        self.assertEqual(objeto_o_404(Empleado, str(self.ana.pk)), self.ana)
        with self.assertRaises(Http404):
            objeto_o_404(Empleado, "1; drop table")


class PuntosCsvTests(Base):
    CSV = (",,,,\n01-dic,ANA,BETO,RESA,TOTAL\nCONTRATOS,1,0.5,0,1.5\nCABINAS,2,1,0,3\nPUNTOS/CONTRATO,3.35,1,0,4.35\n"
           "AD,0,0,1,1\nPUNTOS AD,0,0,0.5,0.5\nETAPA 4,0,0,0,0\nPUNTOS E4,0,0,0,0\n,,,,\n"
           "31-dic,ANA,BETO,RESA,TOTAL\nCONTRATOS,0,0,0,0\nCABINAS,0,0,0,0\nPUNTOS/CONTRATO,0,0,0,0\nAD,0,0,0,0\n"
           "PUNTOS AD,0,0,0,0\nETAPA 4,0,0,0,0\nPUNTOS E4,0,0,0,0\n,,,,\n,ANA,BETO,RESA,TOTAL\nCONTRATOS,15,4,0,19\n")

    def test_csv_y_pegado(self):
        from decimal import Decimal

        from django.contrib.auth.models import User

        from .models import RegistroPuntos
        from .services import puntos_excel as px

        for e, n in ((self.ana, "Ana"), (self.beto, "Beto")):
            e.nombre = n
            e.save()
        for contenido in (self.CSV.encode("cp1252"), self.CSV.replace(",", "\t").encode()):
            an = px.analizar(contenido, 2026)
            self.assertFalse(an.desconocidos)
            self.assertEqual(an.fechas[0], date(2026, 12, 1))
        adm = User.objects.create_superuser("adm-csv@cruceros.com", "adm-csv@cruceros.com", "x")
        n, err = px.aplicar(px.analizar(self.CSV.encode(), 2026), adm, date(2026, 12, 16))
        self.assertEqual(err, [])
        self.assertEqual(RegistroPuntos.objects.get(empleado=self.beto, fecha=date(2026, 12, 1)).contratos, Decimal("0.50"))
        self.assertFalse(RegistroPuntos.objects.filter(fecha=date(2026, 12, 31)).exists())  # días en 0 no se guardan
        self.assertEqual(RegistroPuntos.objects.filter(fecha__month=12).count(), 3)  # Ana, Beto y RESA del 1
        self.client.force_login(adm)
        r = self.client.post(reverse("importar_puntos"), {"pegado": self.CSV.replace(",", "\t"), "anio": "2026"})
        self.assertContains(r, "Vista previa")


class ComedorMinimoTests(Base):
    def setUp(self):
        super().setUp()
        from .models import Configuracion, MenuDia

        cfg = Configuracion.get()
        cfg.comida_minimo, cfg.comida_minimo_desde = 3, None
        cfg.save()
        self.dia = date(2026, 12, 18)  # viernes; límite: jueves 17 a la hora límite
        MenuDia.objects.create(fecha=self.dia, platillo_1="Pollo")

    def _pedir(self, emp):
        from .services import comedor as com

        return com.pedir(emp, self.dia, emp.usuario, "Pollo", por_rh=True)

    def test_no_junta_minimo_se_cancela_y_no_se_descuenta(self):
        from .models import PedidoComida
        from .services import comedor as com

        self._pedir(self.ana)
        self._pedir(self.beto)
        antes = aw(date(2026, 12, 17), 9, 0)
        mn = com.minimos([self.dia], antes)[self.dia]
        self.assertEqual((mn.pedidas, mn.faltan, mn.alcanzado, mn.abierto), (2, 1, False, True))
        self.assertEqual(com.cerrar_sin_minimo(antes), [])  # aún abierto: no se toca
        despues = aw(date(2026, 12, 17), 18, 0)
        self.assertEqual(com.cerrar_sin_minimo(despues), [(self.dia, 2)])
        self.assertFalse(PedidoComida.objects.filter(fecha=self.dia, estado=PedidoComida.ACTIVO).exists())
        self.assertEqual(com.resumen_nomina(date(2026, 12, 16), date(2026, 12, 31)), [])
        self.assertTrue(com.minimos([self.dia], despues)[self.dia].cancelado)
        self.assertEqual(com.cerrar_sin_minimo(despues), [])  # idempotente

    def test_con_minimo_se_respeta_y_fecha_desde(self):
        from .models import Configuracion, PedidoComida
        from .services import comedor as com

        self._pedir(self.ana)
        self._pedir(self.beto)
        com.pedir(self.ana, self.dia, self.ana.usuario, "Pollo", por_rh=True, extra=True)  # las extra cuentan
        despues = aw(date(2026, 12, 17), 18, 0)
        self.assertEqual(com.cerrar_sin_minimo(despues), [])
        self.assertEqual(PedidoComida.objects.filter(fecha=self.dia, estado=PedidoComida.ACTIVO).count(), 3)
        # días antes de «desde» no se tocan aunque no junten el mínimo
        cfg = Configuracion.get()
        cfg.comida_minimo, cfg.comida_minimo_desde = 10, date(2026, 12, 21)
        cfg.save()
        self.assertEqual(com.cerrar_sin_minimo(despues), [])
        self.assertFalse(com.minimos([self.dia], despues)[self.dia].aplica)

    def test_admin_pide_despues_del_cierre_y_no_se_cancela(self):
        from .models import PedidoComida
        from .services import comedor as com

        self._pedir(self.ana)
        despues = aw(date(2026, 12, 17), 18, 0)
        self.assertEqual(com.cerrar_sin_minimo(despues), [(self.dia, 1)])  # a la hora límite: solo 1 → se cancela
        self._pedir(self.beto)  # el administrador la registra fuera de horario
        com.pedir(self.beto, self.dia, self.beto.usuario, "Pollo", por_rh=True, extra=True)  # y una extra también
        self.assertEqual(com.cerrar_sin_minimo(aw(date(2026, 12, 17), 19, 0)), [])  # ya no se vuelve a cancelar
        self.assertEqual(PedidoComida.objects.filter(fecha=self.dia, estado=PedidoComida.ACTIVO).count(), 2)
        # reactivar los que se cancelaron solos
        self.assertEqual(com.reactivar_dia(self.dia, None), 1)
        self.assertEqual(PedidoComida.objects.filter(fecha=self.dia, estado=PedidoComida.ACTIVO).count(), 3)
        self.assertEqual(len(com.resumen_nomina(date(2026, 12, 16), date(2026, 12, 31))), 2)

    def test_agente_no_pide_fuera_de_horario(self):
        from .services import comedor as com

        with self.assertRaises(com.ErrorComedor):
            com.pedir(self.ana, self.dia, self.ana.usuario, "Pollo", ahora=aw(date(2026, 12, 17), 18, 0))

    def test_agente_ve_cuantos_van(self):
        from unittest import mock

        from django.utils import timezone as tz

        self._pedir(self.beto)
        self.client.force_login(self.u)
        with mock.patch.object(tz, "now", return_value=aw(date(2026, 12, 17), 9, 0)):
            r = self.client.get(reverse("mi_comida"))
        self.assertContains(r, "1 de 3")
        self.assertContains(r, "Aún no se puede pedir al comedor")


class FotoEmpleadoTests(Base):
    def _img(self, nombre="yo.png", w=900, h=600):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (w, h), "#3366aa").save(buf, "PNG")
        return SimpleUploadedFile(nombre, buf.getvalue(), content_type="image/png")

    def test_rh_toma_foto_y_el_trabajador_sube_la_suya(self):
        from PIL import Image

        from .models import FotoEmpleado

        rh = User.objects.create_user("rh-foto@cruceros.com", "rh-foto@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("empleado_editar", args=[self.ana.pk]))
        self.assertContains(r, "Tomar foto")
        self.assertContains(r, "avatar.svg")  # sin foto: ícono
        self.client.post(reverse("empleado_foto", args=[self.ana.pk]), {"foto_cam": self._img()})
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.tiene_foto)
        img = Image.open(io.BytesIO(bytes(FotoEmpleado.objects.get(empleado=self.ana).imagen)))
        self.assertEqual(img.size, (320, 320))
        r = self.client.get(reverse("foto_empleado", args=[self.ana.pk]))
        self.assertEqual(r["Content-Type"], "image/jpeg")
        # El trabajador (Ana) cambia su foto; otro agente no puede ver la de Ana
        self.client.force_login(self.u)
        self.assertContains(self.client.get(reverse("mi_jornada")), "mi-foto")
        v = self.ana.foto_version
        self.client.post(reverse("mi_foto"), {"foto": self._img("fav.jpg", 500, 800)})
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.foto_version, v + 1)
        self.assertEqual(self.client.get(reverse("foto_empleado", args=[self.ana.pk])).status_code, 200)
        r = self.client.post(reverse("mi_foto"), {"foto": self._img("x.txt")}, follow=True)
        self.client.post(reverse("mi_foto"), {"quitar": "1"})
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.tiene_foto)
        self.assertFalse(FotoEmpleado.objects.filter(empleado=self.ana).exists())

    def test_archivo_que_no_es_imagen(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.u)
        r = self.client.post(reverse("mi_foto"), {"foto": SimpleUploadedFile("a.png", b"no soy imagen")}, follow=True)
        self.assertContains(r, "No se reconoce la imagen")


class LineaDiaColoresTests(Base):
    def test_clases_de_cada_tramo(self):
        from .models import Marcaje
        from .services.jornada import jornada_hoy
        from .views_rh import _linea_del_dia

        for h, m, t in ((9, 40, Marcaje.ENTRADA), (11, 0, Marcaje.DESC1_INI), (11, 15, Marcaje.DESC1_FIN),
                        (14, 0, Marcaje.COMIDA_INI), (15, 0, Marcaje.COMIDA_FIN), (16, 0, Marcaje.BANO_INI),
                        (16, 5, Marcaje.BANO_FIN)):
            Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(LUNES, h, m), tipo=t, origen=Marcaje.WEB)
        j = jornada_hoy(self.ana, aw(LUNES, 17, 0))
        clases = {s["clase"] for s in _linea_del_dia([j], aw(LUNES, 17, 0))["filas"][0]["segs"]}
        self.assertEqual(clases, {"tarde-grave", "trabajo", "descanso", "comida", "pausa"})


class BuscadorTests(Base):
    def test_rh_encuentra_paginas_y_empleados_sin_acentos(self):
        rh = User.objects.create_user("rh-b@cruceros.com", "rh-b@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.ana.nombre_completo = "García Pérez Ana"
        self.ana.save()
        d = self.client.get(reverse("buscar"), {"q": "garcia"}).json()
        self.assertEqual([e["nombre"] for e in d["empleados"]], [self.ana.nombre])
        self.assertIn("/rh/vacaciones/empleado/", d["empleados"][0]["vacaciones"])
        d = self.client.get(reverse("buscar"), {"q": "bonos"}).json()
        self.assertIn(reverse("reporte_bonos"), [p["url"] for p in d["paginas"]])
        self.assertContains(self.client.get(reverse("tablero")), "lat-buscar")
        self.assertEqual(self.client.get(reverse("buscar"), {"q": ""}).json(), {"paginas": [], "empleados": []})

    def test_agente_solo_ve_sus_paginas(self):
        self.client.force_login(self.u)
        d = self.client.get(reverse("buscar"), {"q": "a"}).json()
        self.assertEqual(d["empleados"], [])
        urls = [p["url"] for p in d["paginas"]]
        self.assertNotIn(reverse("configuracion"), urls)
        self.assertTrue(all(not u.startswith("/rh/") for u in urls))


class VacacionesPorDiaTests(Base):
    def setUp(self):
        super().setUp()
        from .models import Configuracion

        self.ana.fecha_alta = date(2023, 1, 9)
        self.ana.save()
        cfg = Configuracion.get()
        cfg.trabaja_sabado = False
        cfg.save()

    def test_pedir_varios_dias_y_aprobar_solo_algunos(self):
        from unittest import mock

        from django.contrib.auth.models import User
        from django.core import mail
        from django.utils import timezone as tz

        from .models import DiaLibre, SolicitudVacaciones

        hoy = date(2026, 12, 14)
        dias = ["2026-12-21", "2026-12-22", "2026-12-23", "2027-01-06"]
        self.client.force_login(self.u)
        with mock.patch.object(tz, "localdate", return_value=hoy):
            r = self.client.get(reverse("mis_vacaciones"))
            self.assertContains(r, "vac-datos")
            r = self.client.post(reverse("mis_vacaciones"), {"fechas": ",".join(dias), "comentario": "Fin de año"})
        self.assertEqual(r.status_code, 302)
        sols = list(SolicitudVacaciones.objects.filter(empleado=self.ana).order_by("desde"))
        self.assertEqual([s.desde.isoformat() for s in sols], dias)
        self.assertEqual({s.lote for s in sols}.__len__(), 1)
        self.assertTrue(all(s.desde == s.hasta and s.dias == 1 for s in sols))
        # RH aprueba 3 y rechaza 1
        rh = User.objects.create_user("rh-v@cruceros.com", "rh-v@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("vacaciones_rh"))
        self.assertContains(r, "Aprobar marcados")
        mail.outbox.clear()
        self.client.post(reverse("resolver_varias"), {"ids": [s.pk for s in sols[:3]], "accion": "aprobar"})
        self.assertEqual(len(mail.outbox), 1)  # un solo correo para los 3 días
        self.client.post(reverse("resolver_varias"), {"ids": [sols[3].pk], "accion": "rechazar"})
        estados = [s.estado for s in SolicitudVacaciones.objects.filter(empleado=self.ana).order_by("desde")]
        self.assertEqual(estados, ["APROBADA"] * 3 + ["RECHAZADA"])
        self.assertEqual(DiaLibre.objects.filter(empleado=self.ana, tipo=DiaLibre.VACACIONES).count(), 3)

    def test_validaciones(self):
        from .services import vacaciones as vac

        with self.assertRaisesMessage(vac.ErrorVacaciones, "no son laborables"):
            vac.solicitar_dias(self.ana, [date(2027, 1, 3)], "", self.u)  # domingo
        vac.solicitar_dias(self.ana, [date(2027, 1, 4)], "", self.u)
        with self.assertRaisesMessage(vac.ErrorVacaciones, "Ya pediste"):
            vac.solicitar_dias(self.ana, [date(2027, 1, 4), date(2027, 1, 5)], "", self.u)
        with self.assertRaisesMessage(vac.ErrorVacaciones, "a partir de hoy"):
            vac.solicitar_dias(self.ana, [date(2020, 1, 6)], "", self.u)
        self.beto.fecha_alta = date(2026, 11, 2)  # recién ingresado: aún no tiene días ni adelanto
        self.beto.save()
        with self.assertRaisesMessage(vac.ErrorVacaciones, "No te alcanzan"):
            vac.solicitar_dias(self.beto, [date(2027, 1, 4), date(2027, 1, 5)], "", self.u)
        self.assertEqual(vac.lista_fechas([date(2026, 12, 21), date(2026, 12, 22), date(2027, 1, 6)]), "21 y 22 dic; 6 ene")


class DescansoObligatorioTests(Base):
    def test_dias_de_ley(self):
        from .services import festivos

        l26 = festivos.ley(2026)
        self.assertIn(date(2026, 12, 25), l26)
        self.assertIn(date(2026, 2, 2), l26)    # 1er lunes de febrero
        self.assertIn(date(2026, 3, 16), l26)   # 3er lunes de marzo
        self.assertIn(date(2026, 11, 16), l26)  # 3er lunes de noviembre
        self.assertEqual(festivos.nombre(date(2027, 1, 1)), "Año Nuevo")
        self.assertIn(date(2030, 10, 1), festivos.ley(2030))
        self.assertNotIn(date(2026, 10, 1), l26)

    def test_comedor_y_rondin(self):
        from .models import Configuracion, RondinComedor
        from .services import comedor as com
        from .services import festivos, rondin

        self.assertFalse(com.es_dia_comedor(date(2026, 12, 25)))
        with self.assertRaisesMessage(com.ErrorComedor, "descanso obligatorio"):
            com.pedir(self.ana, date(2026, 12, 25), self.ana.usuario, "Pollo", por_rh=True)
        from .models import MenuDia, PedidoComida

        MenuDia.objects.create(fecha=date(2026, 12, 25), platillo_1="Pollo")
        PedidoComida.objects.create(empleado=self.ana, fecha=date(2026, 12, 25), platillo="Pollo", precio=45)
        com.cerrar_sin_minimo(aw(date(2026, 12, 21), 9, 0))
        self.assertFalse(PedidoComida.objects.filter(fecha=date(2026, 12, 25), estado=PedidoComida.ACTIVO).exists())
        # El límite del lunes 28 cuenta hacia atrás saltando el viernes 25: jueves 24
        self.assertEqual(com.limite(date(2026, 12, 28)).date(), date(2026, 12, 24))
        # Rondín: el 25 no cuenta como faltante
        falta = [d for d, _ in rondin.faltantes(date(2026, 12, 21))]
        self.assertNotIn(date(2026, 12, 25), falta)
        self.assertIn(date(2026, 12, 24), falta)
        # Días extra de la empresa
        cfg = Configuracion.get()
        cfg.dias_descanso_extra = "24/12/2026 Nochebuena\nbasura"
        cfg.save()
        self.assertEqual(festivos.nombre(date(2026, 12, 24)), "Nochebuena")
        self.assertNotIn(date(2026, 12, 24), [d for d, _ in rondin.faltantes(date(2026, 12, 21))])
        # La pantalla del rondín no deja asignar ese día
        rh = User.objects.create_user("rh-f@cruceros.com", "rh-f@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(reverse("rondin_semana") + "?semana=2026-12-21")
        self.assertContains(r, "Descanso obligatorio · Navidad")
        self.client.post(reverse("rondin_semana"), {"semana": "2026-12-21", "d20261225": str(self.ana.pk)})
        self.assertFalse(RondinComedor.objects.filter(fecha=date(2026, 12, 25)).exists())


class HorarioAlternoTests(Base):
    def test_entra_en_cualquiera_de_sus_dos_horarios_sin_retardo(self):
        from datetime import time as t

        from .models import Empleado, Horario, Marcaje
        from .services.jornada import jornada_hoy

        h830 = Horario.objects.create(nombre="8:30 a 13:30", entrada=t(8, 30), salida=t(13, 30), comida_inicio=t(13, 0))
        h900 = Horario.objects.create(nombre="9:00 a 14:00", entrada=t(9, 0), salida=t(14, 0), comida_inicio=t(13, 30))
        self.ana.tipo_horario, self.ana.horario_fijo, self.ana.horario_alterno = Empleado.FIJO, h830, h900
        self.ana.save()
        casos = [((8, 28), h830, False), ((8, 38), h830, False), ((8, 58), h900, False), ((9, 5), h900, False),
                 ((9, 25), h900, True)]
        for i, ((hh, mm), esperado, retardo) in enumerate(casos):
            dia = LUNES + timedelta(days=7 * i)
            Marcaje.objects.create(empleado=self.ana, fecha_hora=aw(dia, hh, mm), tipo=Marcaje.ENTRADA, origen=Marcaje.WEB)
            j = jornada_hoy(self.ana, aw(dia, 12, 0))
            self.assertEqual((j.horario, j.retardo), (esperado, retardo), f"llegada {hh}:{mm:02d}")
        # sin checar todavía: su horario de siempre
        self.assertEqual(jornada_hoy(self.ana, aw(LUNES + timedelta(days=1), 8, 0)).horario, h830)


class FestivoSinPlaneacionTests(Base):
    NAVIDAD = date(2026, 12, 25)

    def _codigo(self, fecha):
        from .services.asistencia_mensual import matriz

        return matriz(fecha, fecha, [self.ana], aw(date(2026, 12, 28), 9))[0]

    def test_festivo_sin_planeacion_no_es_falta(self):
        f = self._codigo(self.NAVIDAD)
        self.assertEqual((f.celdas[0].codigo, f.resumen.faltas), ("OH", 0))
        self.assertEqual(self._codigo(date(2026, 12, 23)).celdas[0].codigo, "AUS")  # un día normal sí es falta

    def test_si_vino_es_festivo_trabajado(self):
        self.marca(self.ana, aw(self.NAVIDAD, 9, 55), Marcaje.ENTRADA, Marcaje.WEB)
        self.assertEqual(self._codigo(self.NAVIDAD).celdas[0].codigo, "OHW")

    def test_con_turno_planeado_si_falta(self):
        from datetime import time as t

        from .models import Horario, PlanDia

        h = Horario.objects.create(nombre="Nav", entrada=t(10), salida=t(19), comida_inicio=t(14))
        PlanDia.objects.create(empleado=self.ana, fecha=self.NAVIDAD, horario=h, valor="3")
        self.assertEqual(self._codigo(self.NAVIDAD).celdas[0].codigo, "AUS")

    def test_dia_extra_de_empresa_no_cambia_la_asistencia(self):
        cfg = Configuracion.get()
        cfg.dias_descanso_extra = "24/12/2026 Nochebuena"
        cfg.save()
        self.assertEqual(self._codigo(date(2026, 12, 24)).celdas[0].codigo, "AUS")

    def test_ausencia_automatica(self):
        from .models import PlanDia
        from .services import ausencias

        self.assertEqual(ausencias.marcar(self.NAVIDAD), [])
        PlanDia.objects.create(empleado=self.ana, fecha=self.NAVIDAD, codigo="AUS", valor="AUS", origen="AUTO",
                               aus_automatico=True, creado_por_aus=True)
        self.assertEqual(self._codigo(self.NAVIDAD).celdas[0].codigo, "OH")
        self.assertEqual(ausencias.revisar(self.NAVIDAD, self.NAVIDAD), 1)
        self.assertFalse(PlanDia.objects.filter(empleado=self.ana, fecha=self.NAVIDAD).exists())


class RecursosTests(Base):
    """1.7.0: menos procesos y consultas, con el mismo resultado."""

    def test_configuracion_una_vez_por_pagina(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        admin = User.objects.create_superuser("adm-rec@cruceros.com", "adm-rec@cruceros.com", "x")
        self.client.force_login(admin)
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get(reverse("tablero")).status_code, 200)
        self.assertEqual(sum('FROM "asistencia_configuracion"' in c["sql"] for c in q.captured_queries), 1)

    def test_configuracion_en_memoria_se_renueva_y_no_se_contagia(self):
        from . import middleware

        middleware._local.memoria = {}
        try:
            a = Configuracion.get()
            a.nombre_empresa = "Sin guardar"
            self.assertNotEqual(Configuracion.get().nombre_empresa, "Sin guardar")
            a.nombre_empresa = "Guardada"
            a.save()
            self.assertEqual(Configuracion.get().nombre_empresa, "Guardada")
        finally:
            middleware._local.memoria = None

    def test_consultas_no_crecen_con_los_empleados(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        hoy = date(2026, 12, 15)
        h = Horario.objects.first()

        def consultas():
            with CaptureQueriesContext(connection) as q:
                jornadas(Empleado.objects.filter(activo=True), hoy, hoy)
            return len(q)

        Empleado.objects.create(numero="R0", nombre="Rec0", email="rec0@cruceros.com", tipo_horario=Empleado.FIJO, horario_fijo=h)
        antes = consultas()
        for i in range(1, 6):
            Empleado.objects.create(numero=f"R{i}", nombre=f"Rec{i}", email=f"rec{i}@cruceros.com",
                                    tipo_horario=Empleado.FIJO, horario_fijo=h)
        self.assertEqual(consultas(), antes)

    def test_paginas_comprimidas(self):
        r = self.client.get(reverse("login"), headers={"accept-encoding": "gzip"})
        self.assertEqual(r["Content-Encoding"], "gzip")

    def test_una_tarea_que_falla_no_detiene_a_las_demas(self):
        from .services import tareas

        with mock.patch.object(tareas, "_tareas", return_value=(("mala", mock.Mock(side_effect=ValueError)),
                                                               ("buena", lambda: "hecha"))), self.assertLogs(tareas.log):
            self.assertEqual(tareas.revisar(), ["buena: hecha"])

    def test_limpia_solo_sesiones_vencidas_una_vez_al_dia(self):
        from django.contrib.sessions.models import Session

        from .services.tareas import limpiar_sesiones

        Session.objects.create(session_key="vieja", session_data="x", expire_date=timezone.now() - timedelta(days=1))
        Session.objects.create(session_key="viva", session_data="x", expire_date=timezone.now() + timedelta(hours=1))
        self.assertIn("1", limpiar_sesiones())
        self.assertEqual(list(Session.objects.values_list("session_key", flat=True)), ["viva"])
        self.assertIsNone(limpiar_sesiones())


class PlanningSecuenciaTests(Base):
    """1.9.0: enero se carga siguiendo la secuencia de diciembre."""

    ENERO = date(2027, 1, 1)

    def setUp(self):
        super().setUp()
        from .models import PlanDia

        self.P = PlanDia
        self.h3 = Horario.objects.get(clave_plan="3")
        parche = mock.patch("asistencia.services.planning_auto.timezone.localdate", return_value=date(2026, 12, 29))
        parche.start()
        self.addCleanup(parche.stop)
        self.lun = date(2026, 12, 7)
        self.ana.captura_puntos = True
        self.ana.save()

    def semanas(self, emp, turnos, sabados):
        for i, (h, s) in enumerate(zip(turnos, sabados)):
            for d in range(6):
                f = self.lun + timedelta(weeks=i, days=d)
                if d == 5:
                    self.P.objects.create(empleado=emp, fecha=f, horario=self.h3 if s else None, codigo="" if s else "R")
                else:
                    self.P.objects.create(empleado=emp, fecha=f, horario=h)

    def test_secuencia_sabados_festivos_y_cambios(self):
        from .services.planning_auto import cargar_mes

        self.semanas(self.ana, [self.h9, self.h11, self.h9, self.h11], [1, 0, 1, 0])  # última semana: 28-dic, turno 2
        self.beto.es_supervisora = True
        self.beto.save()
        self.semanas(self.beto, [self.h9] * 4, [1, 0, 1, 0])
        self.P.objects.update_or_create(empleado=self.ana, fecha=date(2027, 1, 12), defaults={"horario": self.h3, "codigo": "", "origen": "MANUAL"})
        cargar_mes(self.ENERO)
        de = lambda e, d: self.P.objects.get(empleado=e, fecha=date(2027, 1, d))
        self.assertEqual([de(self.ana, d).horario for d in (4, 8, 11, 15, 18, 25)],
                         [self.h9, self.h9.corto, self.h11, self.h11.corto, self.h9, self.h11])  # viernes: 1 h menos
        self.assertEqual(de(self.ana, 12).horario, self.h3)  # el cambio a mano queda y no altera la secuencia
        self.assertEqual([de(self.ana, d).horario for d in (9, 16, 23, 30)], [self.h3] * 4)  # agentes: todos los sábados
        self.assertEqual([de(self.beto, d).codigo for d in (9, 16, 23, 30)], ["", "R", "", "R"])  # supervisora: alterna
        self.assertEqual([de(self.beto, d).horario for d in (4, 11, 18)], [self.h9] * 3)  # siempre el mismo turno
        self.assertEqual(de(self.ana, 10).codigo, "R")
        self.assertEqual(de(self.ana, 2).codigo, "R")  # 2-ene ya venía de diciembre: no se toca
        n = self.P.objects.count()
        self.assertEqual(cargar_mes(self.ENERO), (0, 0))
        self.assertEqual(self.P.objects.count(), n)
        # Febrero sigue a enero y respeta el descanso obligatorio
        cargar_mes(date(2027, 2, 1))
        f = lambda d: self.P.objects.get(empleado=self.ana, fecha=date(2027, 2, d))
        self.assertEqual((f(1).codigo, f(2).horario, f(8).horario), ("OH", self.h9, self.h11))

    def test_vacaciones_autorizadas(self):
        from .services.planning_auto import cargar_mes

        self.semanas(self.ana, [self.h9, self.h11, self.h9, self.h11], [1, 0, 1, 0])
        for d in (11, 12, 13, 14, 15, 20):
            DiaLibre.objects.create(empleado=self.ana, fecha=date(2027, 1, d), tipo=DiaLibre.VACACIONES)
        cargar_mes(self.ENERO)
        d = lambda n: self.P.objects.get(empleado=self.ana, fecha=date(2027, 1, n))
        self.assertTrue(self.jornada(self.ana, date(2027, 1, 13)).de_vacaciones)
        self.assertFalse(self.jornada(self.ana, date(2027, 1, 13)).falta)
        self.assertEqual(d(16).codigo, "R")  # sábado de la semana que estuvo fuera
        self.assertEqual(d(23).horario, self.h3)
        rh = User.objects.create_superuser("adm-pl@cruceros.com", "adm-pl@cruceros.com", "x")
        self.client.force_login(rh)
        r = self.client.get(reverse("planeacion") + "?mes=2027-01")
        self.assertContains(r, "VAC")
        self.assertContains(r, "Este mes se llenó solo")
        self.client.post(reverse("planeacion"), {"mes": "2027-01", "accion": "celda", "empleado": self.ana.pk,
                                                 "fecha": "2027-01-04", "valor": "R"})
        cargar_mes(self.ENERO)
        self.assertEqual((d(4).codigo, d(4).origen), ("R", "MANUAL"))

    def test_el_20_y_una_sola_vez(self):
        from .services.planning_auto import automatico

        self.assertIsNone(automatico(aw(date(2026, 12, 19), 23)))
        self.assertIn("01/2027", automatico(aw(date(2026, 12, 20), 0, 1)))
        p = self.P.objects.get(empleado=self.ana, fecha=date(2027, 1, 5))
        self.assertEqual(p.horario, horario_de(self.ana, date(2027, 1, 5)))  # sin historia: rotación de siempre
        p.delete()
        self.assertIsNone(automatico(aw(date(2026, 12, 29), 12)))
        self.assertFalse(self.P.objects.filter(empleado=self.ana, fecha=date(2027, 1, 5)).exists())


class ReporteRetardosTests(Base):
    def test_retardos_super_retardos_y_ausencias(self):
        import openpyxl

        self.beto.tipo_horario, self.beto.horario_fijo = Empleado.FIJO, self.h9
        self.beto.save()
        dia = lambda n: LUNES + timedelta(days=n)
        for n, (h, m) in enumerate(((9, 0), (9, 15), (9, 25), (9, 26))):  # a tiempo, 2 retardos, 1 súper
            self.marca(self.ana, aw(dia(n), h, m))
        self.marca(self.beto, aw(dia(0), 9, 40))
        CodigoDia.objects.create(empleado=self.beto, fecha=dia(0), codigo="A", nota="Justificado")
        CodigoDia.objects.create(empleado=self.beto, fecha=dia(1), codigo="I")
        p = {"desde": dia(0).isoformat(), "hasta": dia(6).isoformat()}
        url = reverse("reporte_retardos")
        self.client.force_login(self.u)
        self.assertNotEqual(self.client.get(url, p).status_code, 200)
        rh = User.objects.create_user("rh-r@cruceros.com", "rh-r@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        r = self.client.get(url, p)
        n = {f["empleado"].nombre: (f["retardos"], f["super"], f["ausencias"]) for f in r.context["filas"]}
        self.assertEqual(n["Ana"], (2, 1, 1))  # el viernes no vino; sábado y domingo no cuentan
        self.assertEqual(n["Beto"], (0, 0, 3))  # justificado e incapacidad no cuentan
        self.assertEqual(r.context["total"], {"retardos": 2, "super": 1, "ausencias": 4})
        self.assertContains(r, "Súper retardo")
        r = self.client.get(url, {**p, "excel": "1"})
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual([c.value for c in wb["Resumen"][2]][4:], [2, 1, 1])
        self.assertEqual(wb["Días"].max_row, 8)
        hoy = timezone.localdate()
        self.assertEqual(self.client.get(url).context["form"].cleaned_data["desde"], hoy.replace(day=1))
        self.assertIn(url, [i["url"] for g in self.client.get(url).context["nav_menu"]["grupos"] for i in g["items"]])


class GenerarPlanningTests(PlanningSecuenciaTests):
    """1.11.0: generador con preguntas y una hora menos jueves y viernes si se trabaja el sábado."""

    def setUp(self):
        super().setUp()
        self.semanas(self.ana, [self.h9, self.h11, self.h9, self.h11], [1, 0, 1, 1])
        self.semanas(self.beto, [self.h11, self.h9, self.h11, self.h9], [1, 0, 1, 1])
        self.beto.captura_puntos = True
        self.beto.save()
        self.rh = User.objects.create_superuser("adm-g@cruceros.com", "adm-g@cruceros.com", "x")

    # No repetir aquí las pruebas de la clase base
    test_secuencia_sabados_festivos_y_cambios = test_vacaciones_autorizadas = test_el_20_y_una_sola_vez = None

    def entradas(self, e, *dias):
        res = []
        for d in dias:
            p = self.P.objects.select_related("horario").get(empleado=e, fecha=date(2027, 1, d))
            res.append(f"{p.horario.entrada:%H}-{p.horario.salida:%H}" if p.horario_id else p.codigo)
        return res

    def test_preguntas_y_horarios(self):
        from .services.planning_auto import cargar_mes

        cargar_mes(self.ENERO)
        self.assertEqual(self.entradas(self.ana, 6, 7, 8, 9), ["09-18", "09-17", "09-17", "10-19"])
        self.assertEqual(self.entradas(self.beto, 6, 7, 8, 9), ["11-20", "12-20", "12-20", "10-19"])
        self.client.force_login(self.u)
        self.assertNotEqual(self.client.get(reverse("planeacion_generar")).status_code, 200)
        self.client.force_login(self.rh)
        url = reverse("planeacion_generar")
        r = self.client.get(url + "?mes=2027-01")
        # Paso 1: planning base en borrador; todos trabajan los sábados y no se guarda nada
        self.P.objects.filter(empleado=self.beto, fecha=date(2027, 1, 16)).update(horario=None, codigo="R", origen="MANUAL")
        antes = list(self.P.objects.order_by("pk").values_list("pk", "horario", "codigo", "origen"))
        r = self.client.get(url + "?mes=2027-01")
        self.assertContains(r, "Borrador")
        celda = lambda r, e, d: next(c["txt"] for f in r.context["base_filas"] if f["e"].pk == e.pk
                                     for c in f["celdas"] if c["d"] == date(2027, 1, d))
        self.assertEqual([celda(r, self.beto, d) for d in (4, 11, 16, 18)], ["2", "1", "3", "2"])
        r = self.client.get(url + f"?mes=2027-01&inv={self.beto.pk}")
        self.assertEqual([celda(r, self.beto, d) for d in (4, 11, 18)], ["1", "2", "1"])
        self.assertEqual(celda(r, self.ana, 4), "1")
        self.assertEqual(antes, list(self.P.objects.order_by("pk").values_list("pk", "horario", "codigo", "origen")))
        self.P.objects.filter(empleado=self.beto, fecha=date(2027, 1, 16)).update(horario=self.h3, codigo="", origen="SECUENCIA")
        r = self.client.post(url, {"mes": "2027-01", "paso": "quienes"})
        self.assertContains(r, "¿Quiénes van a descansar 2 sábados?")
        self.assertContains(r, "¿Quiénes van a descansar 1 sábado?")
        r = self.client.post(url, {"mes": "2027-01", "paso": "sabados", "dos": [self.ana.pk], "uno": [self.beto.pk]})
        prop = {f["e"].pk: [c["s"] for c in f["celdas"] if c["on"]] for f in r.context["filas"]}
        self.assertEqual((len(prop[self.ana.pk]), len(prop[self.beto.pk])), (2, 1))
        self.assertFalse(set(prop[self.ana.pk]) & set(prop[self.beto.pk]))  # repartidos
        self.assertEqual(self.entradas(self.ana, 9, 16), ["10-19", "10-19"])  # todavía no se guarda
        # un cambio a mano entre semana se conserva
        self.client.post(reverse("planeacion"), {"mes": "2027-01", "accion": "celda", "empleado": self.ana.pk,
                                                 "fecha": "2027-01-05", "valor": "SUSP"})
        self.client.post(url, {"mes": "2027-01", "paso": "generar", "dos": [self.ana.pk], "uno": [self.beto.pk],
                               f"s{self.ana.pk}": ["2027-01-09", "2027-01-23"], f"s{self.beto.pk}": ["2027-01-16"]})
        self.assertEqual(self.entradas(self.ana, 5, 7, 8, 9), ["SUSP", "09-18", "09-18", "R"])
        self.assertEqual(self.entradas(self.ana, 13, 14, 15, 16), ["11-20", "12-20", "12-20", "10-19"])
        self.assertEqual(self.entradas(self.beto, 7, 8, 9), ["12-20", "12-20", "10-19"])
        self.assertEqual(self.entradas(self.beto, 14, 15, 16), ["09-18", "09-18", "R"])
        # al volver a entrar salen marcadas las respuestas anteriores
        r = self.client.get(url + "?mes=2027-01")
        self.assertEqual({x.empleado.pk: x.cuantos for x in r.context["personas"]}, {self.ana.pk: 2, self.beto.pk: 1})
        r = self.client.get(reverse("planeacion") + "?mes=2027-01")
        self.assertContains(r, "Generar planning de enero")
        self.assertContains(r, "1 hora menos porque trabaja el sábado")

    def test_secuencia_corregida_se_conserva(self):
        url = reverse("planeacion_generar")
        self.client.force_login(self.rh)
        self.client.post(url, {"mes": "2027-01", "paso": "generar", "inv": [self.beto.pk]})
        self.assertEqual(self.entradas(self.beto, 4, 7, 11, 14), ["09-18", "09-17", "11-20", "12-20"])
        self.client.post(url, {"mes": "2027-01", "paso": "generar", "uno": [self.beto.pk], f"s{self.beto.pk}": ["2027-01-09"]})
        self.assertEqual(self.entradas(self.beto, 4, 7, 9, 11, 14), ["09-18", "09-18", "R", "11-20", "12-20"])

    def test_cambiar_un_sabado_ajusta_jueves_y_viernes(self):
        from .services.planning_auto import cargar_mes

        cargar_mes(self.ENERO)
        self.client.force_login(self.rh)
        post = lambda v: self.client.post(reverse("planeacion"), {
            "mes": "2027-01", "accion": "celda", "empleado": self.beto.pk, "fecha": "2027-01-09", "valor": v})
        post("R")
        self.assertEqual(self.entradas(self.beto, 7, 8, 9), ["11-20", "11-20", "R"])
        post(f"h:{self.h3.pk}")
        self.assertEqual(self.entradas(self.beto, 7, 8, 9), ["12-20", "12-20", "10-19"])
        # febrero sigue la secuencia aunque enero tenga turnos cortos
        cargar_mes(date(2027, 2, 1))
        self.assertEqual(self.P.objects.get(empleado=self.beto, fecha=date(2027, 2, 2)).horario, self.h11)

    def test_retardo_y_descanso_en_turno_corto(self):
        from .services.jornada import plan_del_dia
        from .services.planning_auto import cargar_mes

        cargar_mes(self.ENERO)
        jue = date(2027, 1, 7)
        self.marca(self.beto, aw(jue, 12, 5))
        self.marca(self.ana, aw(jue, 9, 0))
        ahora = aw(jue, 13)
        j = jornadas([self.beto], jue, jue, ahora)[0]
        self.assertFalse(j.retardo)
        a = jornadas([self.ana], jue, jue, ahora)[0]
        self.assertEqual(timezone.localtime(a.salida_programada).hour, 17)
        pd = plan_del_dia(a)
        if pd.desc2:
            self.assertLessEqual(pd.desc2[1], a.salida_programada)
        # con horario fijo también aplica el turno corto
        self.ana.tipo_horario, self.ana.horario_fijo = Empleado.FIJO, self.h9
        self.ana.save()
        self.assertEqual(horario_de(self.ana, jue), self.h9.corto)


class EnviarAccesosTests(Base):
    def test_a_todos_menos_direccion_contabilidad_y_el_mio(self):
        from django.contrib.auth.models import Group

        yo = User.objects.create_superuser("yo-a@cruceros.com", "yo-a@cruceros.com", "mia-12345")
        crea = lambda n, u=None, **k: Empleado.objects.create(numero=n, nombre=n, email=f"{n}@cruceros.com", usuario=u,
                                                              fecha_alta=date(2024, 1, 1), **k)
        u = lambda n, **k: User.objects.create_user(f"{n}@cruceros.com", f"{n}@cruceros.com", "igual-12345", **k)
        jorge = crea("jorge-x", u("jorge-x", is_staff=True), vista_direccion=True)
        conta = crea("conta-x", u("conta-x"))
        conta.usuario.groups.add(Group.objects.get_or_create(name="Contabilidad")[0])
        mio, nuevo = crea("yo-x", yo), crea("sinusuario")
        url = reverse("empleados_accesos")
        rh = User.objects.create_user("rh-a@cruceros.com", "rh-a@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.assertEqual(self.client.get(url).status_code, 302)  # solo el administrador general
        self.client.force_login(yo)
        r = self.client.get(url)
        self.assertLessEqual({jorge.pk, conta.pk, mio.pk}, {e.pk for e in r.context["fuera"]})
        self.assertFalse({jorge.pk, conta.pk, mio.pk} & {e.pk for e in r.context["lista"]})
        self.assertIn(self.ana, r.context["lista"])
        mail.outbox.clear()
        for e in (jorge, conta, mio):
            self.assertEqual(self.client.post(url, {"empleado": e.pk}).status_code, 400)
        self.assertEqual(len(mail.outbox), 0)
        for e, clave in ((jorge, "igual-12345"), (conta, "igual-12345"), (mio, "mia-12345")):
            self.assertTrue(User.objects.get(pk=e.usuario_id).check_password(clave))
        for e in (self.ana, nuevo):
            self.assertTrue(self.client.post(url, {"empleado": e.pk, "mensaje": "Hola equipo"}).json()["ok"])
            m = mail.outbox[-1]
            e.refresh_from_db()
            self.assertEqual(m.to, [e.email])
            self.assertIn("Hola equipo", m.body)
            clave = m.body.split("temporal: ")[1].split("\n")[0]
            self.assertTrue(e.usuario.check_password(clave))
            self.assertIsNotNone(e.acceso_enviado)
        # si el correo falla, conserva la contraseña que tenía
        with mock.patch("asistencia.views_rh.send_mail", side_effect=OSError), self.assertLogs("asistencia.views_rh"):
            self.assertFalse(self.client.post(url, {"empleado": self.ana.pk}).json()["ok"])
        self.ana.refresh_from_db()
        clave = next(m for m in mail.outbox if m.to == [self.ana.email]).body.split("temporal: ")[1].split("\n")[0]
        self.assertTrue(User.objects.get(pk=self.ana.usuario_id).check_password(clave))


class ConexionesTests(Base):
    def test_en_linea_ultima_conexion_y_desde_donde(self):
        from .models import Conexion
        from .services import conexiones as cx

        cx._anotado.clear()
        cfg = Configuracion.get()
        cfg.ips_permitidas = "201.141.5.0/24"
        cfg.save()
        fila = lambda: next(f for f in cx.lista() if f["empleado"].pk == self.ana.pk)
        self.assertFalse(fila()["en_linea"])
        ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605 Version/18.0 Mobile/15E Safari/604"
        self.client.force_login(self.ana.usuario)
        self.assertEqual(self.client.get(reverse("conexiones")).status_code, 302)  # un agente no la ve
        self.client.get(reverse("cuenta"), HTTP_USER_AGENT=ua, REMOTE_ADDR="201.141.5.9")
        f = fila()
        self.assertTrue(f["en_linea"] and f["oficina"])
        self.assertEqual(f["con"].dispositivo, "Celular · iPhone · Safari")
        with self.assertNumQueries(0):  # la misma conexión se anota una vez por minuto
            r = type("R", (), {"META": {"HTTP_USER_AGENT": ua}})()
            cx.anotar(r, self.ana.usuario, "201.141.5.9")
        self.client.get(reverse("cuenta"), HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0) Chrome/140 Safari/537",
                        REMOTE_ADDR="8.8.8.8")
        f = fila()
        self.assertIs(f["oficina"], False)
        self.assertEqual(f["con"].dispositivo, "Computadora · Windows · Chrome")
        self.assertEqual(Conexion.objects.filter(usuario=self.ana.usuario).count(), 1)
        self.client.logout()
        self.assertFalse(fila()["en_linea"])
        self.client.force_login(self.ana.usuario)
        self.client.get(reverse("cuenta"))
        self.assertTrue(fila()["en_linea"])
        Conexion.objects.update(ultima=timezone.now() - timedelta(minutes=7))
        self.assertFalse(fila()["en_linea"])
        rh = User.objects.create_user("rh-c@cruceros.com", "rh-c@cruceros.com", "x", is_staff=True)
        self.client.force_login(rh)
        self.assertContains(self.client.get(reverse("conexiones")), "Desconectado")
