"""Arranque de la prueba completa el 1 de diciembre de 2026 (pedido de RH, 30-nov-2026).

1. Guarda un respaldo en Excel de todo lo que se borra (Importación tipo RESPALDO, descargable en
   Configuración → Depurar registros).
2. Borra hasta el 30-nov-2026: checadas, códigos de asistencia (excepto vacaciones «V»), importaciones del Dahua,
   códigos de verificación, puntos de venta y días libres que no son vacaciones. Borra todos los pedidos de comida.
   Conserva vacaciones, empleados, horarios, planeación, menús y configuración.
3. Ficha del administrador: florencio (ID 1) con el correo f.balderas@cruiseline.eu, enlazada a su usuario.
"""

import io
from datetime import date, datetime, timedelta, timezone as tz

from django.db import migrations

HASTA = date(2026, 11, 30)
LIMITE = datetime(2026, 12, 1, 5, 0, tzinfo=tz.utc)  # 1-dic 00:00 en Cancún (UTC-5)
CANCUN = tz(timedelta(hours=-5))
ADMIN_EMAIL = "f.balderas@cruiseline.eu"


def arrancar(apps, schema_editor):
    from openpyxl import Workbook

    Marcaje = apps.get_model("asistencia", "Marcaje")
    CodigoDia = apps.get_model("asistencia", "CodigoDia")
    Importacion = apps.get_model("asistencia", "Importacion")
    CodigoVerificacion = apps.get_model("asistencia", "CodigoVerificacion")
    PedidoComida = apps.get_model("asistencia", "PedidoComida")
    RegistroPuntos = apps.get_model("asistencia", "RegistroPuntos")
    DiaLibre = apps.get_model("asistencia", "DiaLibre")

    checadas = Marcaje.objects.filter(fecha_hora__lt=LIMITE)
    codigos = CodigoDia.objects.filter(fecha__lte=HASTA).exclude(codigo="V")
    dahua = Importacion.objects.filter(tipo="DAHUA", creado__lt=LIMITE)
    verif = CodigoVerificacion.objects.filter(solicitado_en__lt=LIMITE)
    pedidos = PedidoComida.objects.all()
    puntos = RegistroPuntos.objects.filter(fecha__lte=HASTA)
    libres = DiaLibre.objects.filter(fecha__lte=HASTA).exclude(tipo="VACACIONES")

    total = sum(q.count() for q in (checadas, codigos, dahua, verif, pedidos, puntos, libres))
    if total:
        def emp(e):
            return [e.numero, e.nombre, e.nombre_completo] if e else ["", "RESA", ""]

        wb = Workbook()
        ws = wb.active
        ws.title = "Checadas"
        ws.append(["ID", "Nombre interno", "Nombre real", "Fecha y hora", "Tipo", "Origen", "Nota"])
        for m in checadas.select_related("empleado").order_by("empleado__numero", "fecha_hora"):
            ws.append(emp(m.empleado) + [m.fecha_hora.astimezone(CANCUN).replace(tzinfo=None), m.tipo, m.origen, m.nota])
        ws = wb.create_sheet("Códigos del día")
        ws.append(["ID", "Nombre interno", "Nombre real", "Fecha", "Código", "Nota"])
        for c in codigos.select_related("empleado").order_by("empleado__numero", "fecha"):
            ws.append(emp(c.empleado) + [c.fecha, c.codigo, c.nota])
        ws = wb.create_sheet("Pedidos de comida")
        ws.append(["ID", "Nombre interno", "Nombre real", "Fecha", "Platillo", "Guarnición 1", "Guarnición 2",
                   "Precio", "Extra", "Estado"])
        for p in pedidos.select_related("empleado").order_by("fecha", "empleado__numero"):
            ws.append(emp(p.empleado) + [p.fecha, p.platillo, p.guarnicion1, p.guarnicion2, float(p.precio),
                                         "Sí" if p.extra else "", p.estado])
        ws = wb.create_sheet("Puntos de venta")
        ws.append(["ID", "Nombre interno", "Nombre real", "Fecha", "Contratos", "Cabinas", "Puntos/contrato", "AD",
                   "Puntos AD", "Etapa 4", "Puntos E4"])
        for r in puntos.select_related("empleado").order_by("fecha"):
            ws.append(emp(r.empleado) + [r.fecha, r.contratos, r.cabinas, float(r.puntos_contrato), r.ad,
                                         float(r.puntos_ad), r.etapa4, float(r.puntos_e4)])
        ws = wb.create_sheet("Días libres")
        ws.append(["ID", "Nombre interno", "Nombre real", "Fecha", "Tipo", "Nota"])
        for d in libres.select_related("empleado").order_by("fecha"):
            ws.append(emp(d.empleado) + [d.fecha, d.tipo, d.nota])
        ws = wb.create_sheet("Importaciones Dahua")
        ws.append(["Archivo", "Subido (UTC)", "Del", "Al"])
        for i in dahua:
            ws.append([i.nombre_archivo, i.creado.replace(tzinfo=None), i.fecha_min, i.fecha_max])
        buf = io.BytesIO()
        wb.save(buf)
        Importacion.objects.create(
            tipo="RESPALDO", nombre_archivo=f"respaldo_hasta_{HASTA:%Y-%m-%d}.xlsx", contenido=buf.getvalue(),
            estado="APLICADA", total_filas=total, fecha_max=HASTA,
        )
        verif.delete()
        checadas.delete()
        codigos.delete()
        dahua.delete()
        pedidos.delete()
        puntos.delete()
        libres.delete()

    # Ficha del administrador
    User = apps.get_model("auth", "User")
    Empleado = apps.get_model("asistencia", "Empleado")
    admin = User.objects.filter(username__iexact=ADMIN_EMAIL).first()
    flor = Empleado.objects.filter(numero="1", nombre__iexact="florencio").first()
    if admin and flor and not Empleado.objects.filter(usuario=admin).exclude(pk=flor.pk).exists():
        anterior = flor.usuario
        if anterior and anterior.pk != admin.pk:
            anterior.is_active = False
            anterior.save(update_fields=["is_active"])
        flor.usuario = admin
        flor.email = ADMIN_EMAIL
        if not flor.nombre_completo:
            flor.nombre_completo = "BALDERAS ROSAS FLORENCIO"
        flor.save(update_fields=["usuario", "email", "nombre_completo"])
        admin.first_name, admin.last_name = "Florencio", "Balderas Rosas"
        admin.save(update_fields=["first_name", "last_name"])


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0020_datos_nomina")]
    operations = [migrations.RunPython(arrancar, migrations.RunPython.noop)]
