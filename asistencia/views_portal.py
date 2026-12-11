"""Portal del empleado: marcar con código, elegir horario (remotos) y ver sus registros."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import AsignacionSemanal, CodigoVerificacion, Configuracion, Empleado, Horario, Marcaje, lunes_de
from .services import codigos
from .services.jornada import ResolutorHorarios, horario_automatico, jornada_hoy, jornadas
from .utils import MSG_CELULAR, es_celular, ip_cliente, solo_empleado


@login_required
def inicio(request):
    if request.user.is_staff:
        emp = getattr(request.user, "empleado", None)
        return redirect("direccion" if emp and emp.vista_direccion else "tablero")
    from .utils import es_contabilidad

    if es_contabilidad(request.user) and not getattr(request.user, "empleado", None):
        return redirect("asistencia_mensual")
    return redirect("mi_jornada")


@login_required
def mas(request):
    """Todo el menú en una página: lo que no cabe en el menú inferior del celular, más la cuenta."""
    return render(request, "asistencia/mas.html", {"opciones_apariencia": [
        ("claro", "Claro", "Fondo blanco. Ideal con buena luz."),
        ("oscuro", "Oscuro", "Fondo oscuro. Descansa la vista y ahorra batería."),
        ("auto", "Como el dispositivo", "Cambia solo según la configuración de tu celular o computadora."),
    ]})


@login_required
@require_POST
def apariencia(request):
    """Claro, oscuro o como el dispositivo. Se guarda en el empleado (sigue a la persona en cualquier equipo)
    y en una cookie (para usuarios sin ficha de empleado)."""
    from django.utils.http import url_has_allowed_host_and_scheme

    valor = request.POST.get("apariencia", "claro")
    if valor not in dict(Empleado.APARIENCIAS):
        valor = Empleado.CLARO
    emp = getattr(request.user, "empleado", None)
    if emp is not None:
        Empleado.objects.filter(pk=emp.pk).update(apariencia=valor)
    destino = request.POST.get("next") or reverse("inicio")
    if not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        destino = reverse("inicio")
    resp = redirect(destino)
    resp.set_cookie("sigo_apariencia", valor, max_age=365 * 24 * 3600, samesite="Lax", secure=request.is_secure(), httponly=True)
    return resp


@solo_empleado
def mi_jornada(request):
    emp = request.empleado
    j = jornada_hoy(emp)
    acciones = codigos.acciones_disponibles(emp) if emp.marca_web else []
    pendiente = (
        CodigoVerificacion.objects.filter(
            empleado=emp, usado=False, invalidado=False, expira__gt=timezone.now()
        ).first()
    )
    from .models import RondinComedor
    from .views_rondin import instrucciones

    rondin = RondinComedor.objects.filter(fecha=timezone.localdate(), empleado=emp).first()
    return render(request, "asistencia/portal/mi_jornada.html", {
        "celular": es_celular(request) and not emp.marca_celular,
        "rondin": rondin, "rondin_lista": instrucciones() if rondin else [],
        "j": j,
        "acciones": [(a, codigos.ETIQUETAS_BOTON[a]) for a in acciones],
        "solo_descansos": codigos.solo_descansos(emp), "msg_dahua": codigos.MSG_DAHUA,
        "pendiente": pendiente,
        "ahora": timezone.localtime(),
        "plan": _plan(j),
        "salida_antes": (
            request.GET.get("salida_antes") and j.salida_programada and timezone.now() < j.salida_programada
            and Marcaje.SALIDA in acciones
        ),
        "faltan_min": int((j.salida_programada - timezone.now()).total_seconds() // 60) + 1 if j.salida_programada else 0,
        "vacaciones": _regreso_vacaciones(emp, j.fecha) if j.de_vacaciones else None,
    })


def _regreso_vacaciones(emp, hoy):
    """Hasta cuándo está de vacaciones y qué día regresa (según el planning y los días libres)."""
    from datetime import timedelta

    from .services.jornada import jornadas

    ultimo, regreso, dias = hoy, None, 1
    for j in jornadas([emp], hoy + timedelta(days=1), hoy + timedelta(days=45)):
        if j.de_vacaciones:
            ultimo, dias = j.fecha, dias + 1
        elif j.laborable and not j.dia_libre:
            regreso = j.fecha
            break
    return {"hasta": ultimo, "regreso": regreso, "dias": dias}


@require_POST
@solo_empleado
def marcar(request):
    emp = request.empleado
    if es_celular(request) and not emp.marca_celular:
        messages.error(request, MSG_CELULAR)
        return redirect("mi_jornada")
    accion = request.POST.get("accion", "")
    if accion == Marcaje.SALIDA and not request.POST.get("confirmo_antes"):
        j = jornada_hoy(emp)
        if j.salida_programada and timezone.now() < j.salida_programada:
            return redirect(f"{reverse('mi_jornada')}?salida_antes=1")
    try:
        motivo = ""
        if accion == Marcaje.BANO_INI:
            motivo = codigos.motivo_pausa(request.POST.get("motivo", ""), request.POST.get("motivo_otro", ""))
        cv = codigos.solicitar_codigo(emp, accion, ip_cliente(request), motivo=motivo)
    except codigos.ErrorMarcaje as e:
        messages.error(request, str(e))
        return redirect("mi_jornada")
    except Exception:  # noqa: BLE001  (falla del servidor de correo)
        messages.error(request, "No se pudo enviar el correo con el código. Avisa a Recursos Humanos.")
        return redirect("mi_jornada")
    messages.info(request, f"Te enviamos un código a {emp.email}.")
    return redirect("confirmar", pk=cv.pk)


def _codigo_propio(request, pk):
    cv = get_object_or_404(CodigoVerificacion, pk=pk)
    if cv.empleado_id != request.empleado.id:
        raise PermissionDenied
    return cv


@solo_empleado
def confirmar(request, pk):
    cv = _codigo_propio(request, pk)
    if cv.usado or cv.invalidado:
        return redirect("mi_jornada")
    if request.method == "POST":
        if es_celular(request) and not request.empleado.marca_celular:
            messages.error(request, MSG_CELULAR)
            return redirect("mi_jornada")
        try:
            m = codigos.confirmar_codigo(cv, request.POST.get("codigo", ""), ip_cliente(request))
        except codigos.ErrorMarcaje as e:
            messages.error(request, str(e))
            cv.refresh_from_db()
            agotado = cv.intentos >= Configuracion.get().codigo_max_intentos
            if cv.invalidado or cv.usado or agotado or timezone.now() > cv.expira:
                return redirect("mi_jornada")
            return redirect("confirmar", pk=cv.pk)
        messages.success(
            request, f"Listo: {m.get_tipo_display()} registrada a las {timezone.localtime(m.fecha_hora):%H:%M}."
        )
        if m.tipo == Marcaje.SALIDA:
            _aviso_salida(request, m)
        elif m.tipo == Marcaje.ENTRADA:
            from .services.jornada import plan_del_dia

            texto = plan_del_dia(jornada_hoy(request.empleado)).texto()
            if texto:
                messages.info(request, f"Tu horario de hoy: {texto}.")
        return redirect("mi_jornada")
    return render(request, "asistencia/portal/confirmar.html", {
        "cv": cv,
        "accion": dict(Marcaje.TIPOS)[cv.accion],
        "email": request.empleado.email,
    })


def _plan(j):
    from .services.jornada import plan_del_dia

    return plan_del_dia(j) if j.entrada_programada else None


def _aviso_salida(request, m):
    """Mensaje al agente si su salida no fue a la hora de su horario."""
    j = jornada_hoy(request.empleado)
    if not j.salida_programada:
        return
    prog = timezone.localtime(j.salida_programada)
    dif = int((m.fecha_hora - j.salida_programada).total_seconds() // 60)
    if dif < 0:
        messages.error(request, f"Saliste {-dif} min antes de tu hora de salida ({prog:%H:%M}). Quedó registrado como salida anticipada.")
    elif dif > Configuracion.get().aviso_salida_agente_min:
        messages.warning(request, f"Saliste {dif} min después de tu horario ({prog:%H:%M}). Necesitas salir a la hora de tu horario.")


@require_POST
@solo_empleado
def reenviar(request, pk):
    cv = _codigo_propio(request, pk)
    try:
        codigos.reenviar_codigo(cv)
        messages.info(request, "Te enviamos un código nuevo.")
    except codigos.ErrorMarcaje as e:
        messages.error(request, str(e))
    except Exception:  # noqa: BLE001
        messages.error(request, "No se pudo enviar el correo. Intenta de nuevo.")
    return redirect("confirmar", pk=cv.pk)


@require_POST
@solo_empleado
def cancelar_codigo(request, pk):
    cv = _codigo_propio(request, pk)
    if not cv.usado:
        cv.invalidado = True
        cv.save(update_fields=["invalidado"])
    return redirect("mi_jornada")


SEMANAS_A_ELEGIR = 4


@solo_empleado
def mi_horario(request):
    emp = request.empleado
    if emp.tipo_horario != Empleado.REMOTO:
        messages.info(request, "Tu horario lo asigna Recursos Humanos.")
        return redirect("mi_jornada")
    hoy = timezone.localdate()
    lunes_actual = lunes_de(hoy)
    semanas = [lunes_actual + timedelta(weeks=i) for i in range(SEMANAS_A_ELEGIR + 1)]
    horarios = list(Horario.objects.filter(activo=True))
    asign = {a.semana: a for a in AsignacionSemanal.objects.filter(empleado=emp, semana__in=semanas)}
    res = ResolutorHorarios([emp], lunes_actual, semanas[-1])

    def editable(s):
        # La semana en curso solo se puede elegir si aún no tiene horario elegido/asignado
        return s > lunes_actual or (s == lunes_actual and s not in asign)

    if request.method == "POST":
        cambios = 0
        for s in semanas:
            val = request.POST.get(f"semana_{s.isoformat()}")
            if not val or not editable(s):
                continue
            h = next((x for x in horarios if str(x.id) == val), None)
            if not h:
                continue
            a = asign.get(s)
            if a and not a.elegido_por_empleado:
                continue  # RH lo fijó; el empleado no lo puede cambiar
            if a and a.horario_id == h.id:
                continue
            AsignacionSemanal.objects.update_or_create(
                empleado=emp, semana=s,
                defaults={"horario": h, "elegido_por_empleado": True, "actualizado_por": request.user},
            )
            cambios += 1
        messages.success(request, f"Horario guardado ({cambios} semana(s) actualizada(s)).")
        return redirect("mi_horario")

    filas = []
    for s in semanas:
        a = asign.get(s)
        filas.append({
            "semana": s,
            "fin": s + timedelta(days=5),
            "actual": a.horario if a else None,
            "sugerido": horario_automatico(emp, s, res.cfg),
            "editable": editable(s) and not (a and not a.elegido_por_empleado),
            "fijado_rh": bool(a and not a.elegido_por_empleado),
        })
    return render(request, "asistencia/portal/mi_horario.html", {"filas": filas, "horarios": horarios})


@solo_empleado
def mis_registros(request):
    """El mes del agente, del día 1 al último: retardos, excesos en pausas y salidas fuera de horario."""
    import calendar
    from datetime import date

    emp = request.empleado
    hoy = timezone.localdate()
    try:
        a, m = (int(x) for x in request.GET.get("mes", "").split("-"))
        ini = date(a, m, 1)
    except ValueError:
        ini = hoy.replace(day=1)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    from .services.historial import historial

    cfg = Configuracion.get()
    h = historial(emp, ini, fin, hoy)
    filas, t = h.filas, h.t
    bonos = None
    if ini <= hoy:
        from .services.asistencia_mensual import matriz

        r = matriz(ini, min(fin, hoy), [emp])[0].resumen
        bonos = {
            "r": r,
            "quedan_p": max(0, cfg.max_retardos_puntualidad - r.total_ret),
            "quedan_d": max(0, cfg.max_retardos_despensa - r.total_ret),
            "motivo_p": ", ".join(
                [f"{r.total_ret} retardos (máximo {cfg.max_retardos_puntualidad})"] * (r.total_ret > cfg.max_retardos_puntualidad)
                + [f"{r.ret_graves} retardo(s) de más de {cfg.retardo_grave_min} min"] * bool(r.ret_graves)
                + [f"{r.faltas} falta(s)"] * bool(r.faltas and cfg.falta_quita_puntualidad)),
            "motivo_d": ", ".join(
                [f"{r.total_ret} retardos (máximo {cfg.max_retardos_despensa})"] * (r.total_ret > cfg.max_retardos_despensa)
                + [f"{r.faltas} falta(s)"] * bool(r.faltas and cfg.falta_quita_despensa)),
        }
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]
    return render(request, "asistencia/portal/mis_registros.html", {
        "filas": filas, "t": t, "ini": ini, "emp": emp, "titulo": f"{meses[ini.month - 1].capitalize()} {ini.year}",
        "mes_nombre": meses[ini.month - 1], "cerrado": fin < hoy, "cfg": cfg,
        "anterior": (ini - timedelta(days=1)).replace(day=1), "siguiente": fin + timedelta(days=1),
        "es_futuro": ini > hoy, "bonos": bonos,
    })


@login_required
def aceptar_documentos(request):
    """Aviso de privacidad y términos de uso: leerlos y aceptarlos (queda constancia con fecha, IP y versión)."""
    from .models import AceptacionDocumento, Configuracion

    cfg = Configuracion.get()
    destino = request.GET.get("next") or request.POST.get("next") or "/"
    if not destino.startswith("/") or destino.startswith("//"):
        destino = "/"
    ya = AceptacionDocumento.objects.filter(usuario=request.user, version=cfg.documentos_version).first()
    if request.method == "POST" and not ya:
        if not request.POST.get("acepto"):
            messages.error(request, "Para continuar marca que leíste y aceptas el aviso y los términos.")
        else:
            AceptacionDocumento.objects.create(usuario=request.user, version=cfg.documentos_version,
                                               acepta_biometria=bool(request.POST.get("biometria")), ip=ip_cliente(request))
            messages.success(request, "Gracias. Quedó registrada tu aceptación.")
            return redirect(destino)
    return render(request, "asistencia/portal/aceptar.html", {"cfg": cfg, "ya": ya, "next": destino})


def contrasena_nueva(request):
    """«Olvidé mi contraseña»: genera una nueva y la envía al correo empresarial registrado.

    Siempre responde lo mismo (no revela si el correo existe) y limita los envíos por correo y por IP.
    """
    from django.contrib.auth.models import User
    from django.core.cache import cache
    from django.core.mail import send_mail

    from .views_rh import _password_temporal

    if request.method == "POST":
        correo = (request.POST.get("email") or "").strip().lower()
        ip = ip_cliente(request)
        k_correo, k_ip = f"pwreset:c:{correo}", f"pwreset:ip:{ip}"
        if correo and not cache.get(k_correo) and cache.get(k_ip, 0) < 5:
            cache.set(k_correo, 1, 10 * 60)  # una vez cada 10 minutos por correo
            try:
                cache.incr(k_ip)
            except ValueError:
                cache.set(k_ip, 1, 60 * 60)
            u = User.objects.filter(username__iexact=correo, is_active=True).first() or \
                User.objects.filter(email__iexact=correo, is_active=True).first()
            emp = getattr(u, "empleado", None) if u else None
            if u and (u.is_staff or (emp and emp.activo)):
                password = _password_temporal()
                u.set_password(password)
                u.save(update_fields=["password"])
                url = request.build_absolute_uri(reverse("login"))
                try:
                    send_mail(
                        "Tu nueva contraseña de SIGO",
                        f"Hola {(emp.nombre if emp else u.get_full_name()) or ''}:\n\n"
                        f"Pediste una contraseña nueva para SIGO.\n\nDirección: {url}\nUsuario: {u.email or u.username}\n"
                        f"Contraseña: {password}\n\nGuárdala en un lugar seguro y no la compartas. "
                        "Si no fuiste tú, avisa a Recursos Humanos.",
                        None, [u.email or u.username],
                    )
                except Exception:  # noqa: BLE001
                    import logging

                    logging.getLogger(__name__).exception("No se pudo enviar la contraseña nueva")
        messages.success(request, "Si el correo está registrado, te enviamos una contraseña nueva. Revisa tu bandeja "
                                  "(y la carpeta de correo no deseado) en unos minutos.")
        return redirect("login")
    return render(request, "asistencia/contrasena_nueva.html")


@login_required
def cambiar_contrasena(request):
    """Solo administradores cambian su contraseña aquí; los agentes piden una nueva desde la entrada."""
    from django.contrib.auth import views as auth_views

    if not request.user.is_staff:
        messages.info(request, "Tu contraseña la genera el sistema. Si la pierdes, pide una nueva desde la pantalla de entrada.")
        return redirect("inicio")
    return auth_views.PasswordChangeView.as_view(template_name="asistencia/password.html", success_url="/")(request)


@solo_empleado
def mis_bonos(request):
    """Cómo va el trabajador con sus bonos del mes."""
    import calendar
    from datetime import date

    from .services.mis_bonos import estado

    emp = request.empleado
    hoy = timezone.localdate()
    try:
        a, m = (int(x) for x in request.GET.get("mes", "").split("-"))
        ini = date(a, m, 1)
    except ValueError:
        ini = hoy.replace(day=1)
    ini = min(ini, hoy.replace(day=1))
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]
    return render(request, "asistencia/portal/mis_bonos.html", {
        "e": estado(emp, max(ini, emp.fecha_alta), fin, hoy), "emp": emp, "cfg": Configuracion.get(),
        "titulo": f"{meses[ini.month - 1].capitalize()} {ini.year}", "cerrado": fin < hoy,
        "anterior": (ini - timedelta(days=1)).replace(day=1), "siguiente": fin + timedelta(days=1) if fin < hoy else None,
    })
