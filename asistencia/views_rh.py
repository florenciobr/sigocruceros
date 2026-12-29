"""Pantallas de Recursos Humanos."""

import logging
import os
import secrets
import tempfile
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    BajaForm, ConfiguracionForm, DiaLibreForm, EmpleadoForm, HorarioForm, ImportarForm, MarcajeManualForm, SUGERENCIAS,
)
from .models import AsignacionSemanal, Configuracion, DiaLibre, Empleado, Horario, Importacion, Marcaje, lunes_de
from .services import dahua
from .services.jornada import ResolutorHorarios, horario_automatico, jornadas, rango_fechas
from .utils import entero, es_contabilidad, objeto_o_404, rh_o_contabilidad, solo_lectura_contabilidad, solo_rh

User = get_user_model()


def _parse_fecha(s, default):
    try:
        return date.fromisoformat(s) if s else default
    except ValueError:
        return default


# ------------------------------------------------------------------ Tablero de hoy

@solo_rh
def tablero(request):
    hoy = _parse_fecha(request.GET.get("fecha"), timezone.localdate())
    emps = list(Empleado.objects.filter(activo=True, checa_asistencia=True))
    js = jornadas(emps, hoy, hoy)
    # El mismo orden que la asistencia y el planning (CRUV / antigüedad); quien no está en el planning, al final
    js.sort(key=lambda j: (j.empleado.solo_entrada_salida, j.empleado.clave_orden))
    resumen = {
        "presentes": sum(1 for j in js if j.entrada or j.asistencia_por_admin),
        "sin_entrada": sum(1 for j in js if j.laborable and not j.entrada and not j.asistencia_por_admin),
        "en_pausa": sum(1 for j in js if j.estado.startswith("pausa_")),
        "retardos": sum(1 for j in js if j.retardo),
        "excesos": sum(1 for j in js for p in j.pausas.values() if p.exceso_min),
        "libres": sum(1 for j in js if j.dia_libre),
    }
    es_hoy = hoy == timezone.localdate()
    ahora = timezone.localtime()
    return render(request, "asistencia/rh/tablero.html", {
        "jornadas": js, "fecha": hoy, "es_hoy": es_hoy, "resumen": resumen,
        "ayer": hoy - timedelta(days=1), "manana": hoy + timedelta(days=1), "ahora": ahora,
        "avisos": _avisos_hoy(request, js, emps, hoy, ahora) if es_hoy else [],
        "linea": _linea_del_dia(js, ahora if es_hoy else None),
        "checadas": _checadas_del_dia(hoy),
    })


def _avisos_hoy(request, js, emps, hoy, ahora):
    """Lo que requiere atención hoy: retardos, quién no ha llegado, solicitudes, salidas sin checar y rondín."""
    from .models import SolicitudVacaciones

    av = []
    tarde = [j for j in js if j.retardo]
    if len(tarde) > 3:
        av.append({"color": "ambar", "ico": str(len(tarde)), "titulo": f"{len(tarde)} retardos hoy",
                   "txt": ", ".join(f"{j.empleado.nombre} ({j.minutos_tarde} min)" for j in tarde[:6]) + ("…" if len(tarde) > 6 else ""),
                   "url": "#detalle"})
    for j in (tarde if len(tarde) <= 3 else []):
        if j.retardo:
            if j.retardo_de:
                titulo = f"{j.empleado.nombre}: retardo compartido con {j.retardo_de.nombre}"
                txt = (f"Cambiaron turno y {j.retardo_de.nombre} llegó {j.minutos_tarde} min tarde; "
                       f"por la regla del cambio, los dos tienen retardo.")
            else:
                titulo = f"{j.empleado.nombre} llegó {j.minutos_tarde} min tarde"
                txt = (f"Entró a las {timezone.localtime(j.entrada):%H:%M}; su turno empieza a las "
                       f"{timezone.localtime(j.entrada_programada):%H:%M}.")
            av.append({"color": "ambar", "ico": "!", "titulo": titulo, "txt": txt,
                       "url": reverse("empleado_dia", args=[j.empleado.pk, hoy.isoformat()])})
    faltan = [j for j in js if j.laborable and not j.entrada and not j.asistencia_por_admin and not j.dia_libre
              and j.entrada_programada and ahora > j.entrada_programada + timedelta(minutes=15)]
    if len(faltan) == 1:
        j = faltan[0]
        av.append({"color": "rojo", "ico": "?", "titulo": f"{j.empleado.nombre} no ha llegado",
                   "txt": f"Su turno empezó a las {timezone.localtime(j.entrada_programada):%H:%M}. "
                          "Si checó en el Dahua, aparece al importar.",
                   "url": reverse("empleado_dia", args=[j.empleado.pk, hoy.isoformat()])})
    elif faltan:
        nombres = ", ".join(j.empleado.nombre for j in faltan[:6]) + ("…" if len(faltan) > 6 else "")
        av.append({"color": "rojo", "ico": str(len(faltan)), "titulo": f"{len(faltan)} personas sin entrada registrada",
                   "txt": f"{nombres}. Si checaron en el Dahua, aparecen al importar.", "url": "#detalle"})
    for j in js:
        if j.de_vacaciones and j.marcajes_ignorados:
            h = timezone.localtime(j.marcajes_ignorados[0].fecha_hora)
            av.append({"color": "azul", "ico": "V", "titulo": f"{j.empleado.nombre} checó pero está de vacaciones",
                       "txt": f"Checó a las {h:%H:%M} y no cuenta. Si vino a trabajar, quita el día de vacaciones.",
                       "url": reverse("empleado_dia", args=[j.empleado.pk, hoy.isoformat()])})
    pend = SolicitudVacaciones.objects.filter(estado=SolicitudVacaciones.PENDIENTE).count()
    if pend:
        av.append({"color": "azul", "ico": str(pend), "titulo": f"{pend} solicitud{'es' if pend > 1 else ''} de vacaciones",
                   "txt": "Apruébalas o recházalas en «Permisos».", "url": reverse("vacaciones_rh")})
    ayer = hoy - timedelta(days=1)
    for j in jornadas(emps, ayer, ayer):
        if j.entrada and not j.salida:
            av.append({"color": "ambar", "ico": "!", "titulo": f"{j.empleado.nombre}: no checó su salida",
                       "txt": f"{ayer:%d/%m} · entró a las {timezone.localtime(j.entrada):%H:%M}. Toca para corregir.",
                       "url": reverse("empleado_dia", args=[j.empleado.pk, ayer.isoformat()])})
    if hoy.weekday() != 6:
        from .services import rondin

        falta = rondin.faltantes(hoy)
        if falta:
            dias = ", ".join(f"{d:%d/%m}" for d, _ in falta[:4])
            av.append({"color": "morado", "ico": "R", "titulo": "Falta asignar el rondín del comedor",
                       "txt": f"Días sin nadie: {dias}.", "url": reverse("rondin_semana")})
    return av


LINEA_DESDE, LINEA_HASTA = 7, 21


def _linea_del_dia(js, ahora):
    """Barras por persona: turno (contorno), trabajo (verde), tarde (rojo; morado si es grave), descanso (azul claro),
    comida (azul fuerte) y pausas (gris)."""
    filas = [j for j in js if j.entrada or j.entrada_programada]
    if not filas:
        return None
    tz = timezone.get_current_timezone()
    # Barra fija de 7:00 a 21:00 para que todos los días se lean igual
    ini_h, fin_h = LINEA_DESDE, LINEA_HASTA
    base = timezone.make_aware(datetime.combine(filas[0].fecha, time(ini_h)), tz)
    total = (fin_h - ini_h) * 60

    def pct(t):
        m = (timezone.localtime(t, tz) - base).total_seconds() / 60
        return round(max(0, min(100, m / total * 100)), 2)

    def seg(a, b, clase):
        x1, x2 = pct(a), pct(b)
        return {"clase": clase, "left": x1, "width": max(0.6, round(x2 - x1, 2))} if x2 > x1 else None

    res = []
    for j in filas:
        segs = []
        fin = j.salida or (ahora if ahora and j.entrada else None)
        if j.entrada and j.entrada_programada and j.entrada > j.entrada_programada and j.retardo:
            segs.append(seg(j.entrada_programada, j.entrada, "tarde-grave" if j.retardo_grave else "tarde"))
        if j.entrada and fin:
            segs.append(seg(j.entrada, fin, "trabajo"))
            for clave, p in j.pausas.items():
                if p.inicio:
                    pf = p.fin or (ahora if p.en_curso and ahora else None)
                    if pf:
                        segs.append(seg(p.inicio, pf, "comida" if clave == "comida" else "descanso"))
            for ini, pf, _mins, _motivo in j.banos:
                pf = pf or ahora
                if ini and pf:
                    segs.append(seg(ini, pf, "pausa"))
        turno = None
        if j.entrada_programada and j.salida_programada and not j.dia_libre:
            turno = {"left": pct(j.entrada_programada), "width": round(pct(j.salida_programada) - pct(j.entrada_programada), 2)}
        res.append({"j": j, "turno": turno, "segs": [x for x in segs if x]})
    horas = [{"txt": f"{h}:00", "left": round((h - ini_h) * 60 / total * 100, 2), "par": (h - ini_h) % 2 == 0}
             for h in range(ini_h, fin_h + 1)]
    en_rango = ahora and base <= ahora <= base + timedelta(minutes=total)
    return {"filas": res, "horas": horas, "ahora": pct(ahora) if en_rango else None,
            "n_horas": fin_h - ini_h,
            "grave_min": Configuracion.get().retardo_grave_min}


def _checadas_del_dia(fecha):
    from .models import Marcaje

    return (Marcaje.objects.filter(fecha_hora__date=fecha, anulado=False, empleado__activo=True)
            .select_related("empleado").order_by("-fecha_hora")[:15])


# ------------------------------------------------------------------ Empleados

@rh_o_contabilidad
def empleados(request):
    estado = request.GET.get("estado", "activos")
    q = request.GET.get("q", "").strip()
    qs = Empleado.objects.select_related("horario_fijo", "usuario")
    qs = qs.filter(activo=(estado != "bajas"))
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(numero__icontains=q) | Q(email__icontains=q) | Q(nombre_completo__icontains=q) | Q(numero_nomina__icontains=q))
    return render(request, "asistencia/rh/empleados.html", {
        "empleados": qs, "estado": estado, "q": q,
        "total_activos": Empleado.objects.filter(activo=True).count(),
    })


def _password_temporal():
    return "Asis-" + secrets.token_urlsafe(6)


def _enviar_acceso(request, emp, password, mensaje=""):
    url = request.build_absolute_uri(reverse("login"))
    send_mail(
        "Tu acceso al sistema de asistencia",
        f"Hola {emp.nombre}:\n\nYa tienes acceso al sistema de asistencia.\n\n"
        + (f"{mensaje}\n\n" if mensaje else "")
        + f"Dirección: {url}\nUsuario: {emp.email}\nContraseña temporal: {password}\n\n"
        "Guárdala en un lugar seguro y no la compartas. Si la pierdes, pide una nueva desde la pantalla de entrada "
        "(«¿Olvidaste tu contraseña?»).",
        None, [emp.email],
    )


@rh_o_contabilidad
def empleado_nuevo(request):
    form = EmpleadoForm(request.POST or None)
    _campo_rol(form, request)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            emp = form.save(commit=False)
            password = _password_temporal()
            emp.usuario = User.objects.create_user(
                username=emp.email, email=emp.email, password=password, first_name=emp.nombre[:150]
            )
            emp.save()
            _guardar_rol(form, emp)
        enviado = False
        if request.POST.get("enviar_acceso"):
            try:
                _enviar_acceso(request, emp, password)
                enviado = True
            except Exception:  # noqa: BLE001
                messages.warning(request, "No se pudo enviar el correo con el acceso.")
        messages.success(
            request,
            f"Empleado dado de alta. Usuario: {emp.email} · Contraseña temporal: {password}"
            + (" (también se envió por correo)" if enviado else "")
            + ". Ahora sube sus documentos al expediente.",
        )
        return redirect("expediente", pk=emp.pk)
    from .forms import SUGERENCIAS

    return render(request, "asistencia/rh/empleado_form.html", {"form": form, "nuevo": True, "sugerencias": SUGERENCIAS})


@rh_o_contabilidad
def empleado_editar(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    email_anterior = emp.email
    lectura = solo_lectura_contabilidad(request)
    if lectura and request.method == "POST":
        messages.error(request, "Contabilidad puede ver los datos del empleado, pero no modificarlos.")
        return redirect("empleado_editar", pk=pk)
    form = EmpleadoForm(request.POST or None, instance=emp)
    _campo_rol(form, request, emp)
    if lectura:
        for f in form.fields.values():
            f.disabled = True
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            emp = form.save()
            _guardar_rol(form, emp)
            if emp.usuario and emp.email != email_anterior:
                emp.usuario.username = emp.email
                emp.usuario.email = emp.email
                emp.usuario.save(update_fields=["username", "email"])
        messages.success(request, "Cambios guardados.")
        return redirect("empleados")
    from .services import vacaciones as vac

    return render(request, "asistencia/rh/empleado_form.html",
                  {"form": form, "emp": emp, "saldo": vac.saldo(emp), "lectura": lectura, "sugerencias": SUGERENCIAS})


def _campo_rol(form, request, emp=None):
    """Solo el administrador asigna el rol Contabilidad."""
    if not request.user.is_staff:
        return
    from django import forms as f

    from .utils import GRUPO_CONTABILIDAD

    form.fields["rol_contabilidad"] = f.BooleanField(
        label="Rol Contabilidad", required=False,
        help_text="Puede ver Hoy, asistencia (día, quincena y mes) y descargar Excel, dar de alta y ver empleados, "
        "consultar vacaciones, administrar el comedor y ver puntos de venta.",
        initial=bool(emp and emp.usuario and emp.usuario.groups.filter(name=GRUPO_CONTABILIDAD).exists()),
    )
    form.SECCIONES = [(t, c + (["rol_contabilidad"] if i == 0 else [])) for i, (t, c) in enumerate(form.SECCIONES)]


def _guardar_rol(form, emp):
    if "rol_contabilidad" not in form.fields or not emp.usuario:
        return
    from django.contrib.auth.models import Group

    from .utils import GRUPO_CONTABILIDAD

    g, _ = Group.objects.get_or_create(name=GRUPO_CONTABILIDAD)
    if form.cleaned_data.get("rol_contabilidad"):
        emp.usuario.groups.add(g)
    else:
        emp.usuario.groups.remove(g)


def _puede_dar_baja(request):
    """Solo la dirección (Florencio y Jorge, superusuarios) da de baja o reactiva empleados."""
    if not request.user.is_superuser:
        messages.error(request, "Solo la dirección puede dar de baja o reactivar empleados.")
        return False
    return True


@solo_rh
def empleado_baja(request, pk):
    if not _puede_dar_baja(request):
        return redirect("empleados")
    emp = get_object_or_404(Empleado, pk=pk, activo=True)
    form = BajaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            emp.activo = False
            emp.fecha_baja = form.cleaned_data["fecha_baja"]
            emp.motivo_baja = form.cleaned_data["motivo_baja"]
            emp.save()
            if emp.usuario:
                emp.usuario.is_active = False
                emp.usuario.save(update_fields=["is_active"])
        messages.success(request, f"{emp.nombre} fue dado de baja. Su historial se conserva para reportes.")
        return redirect("empleados")
    return render(request, "asistencia/rh/empleado_baja.html", {"form": form, "emp": emp})


@require_POST
@solo_rh
def empleado_reactivar(request, pk):
    if not _puede_dar_baja(request):
        return redirect("empleados")
    emp = get_object_or_404(Empleado, pk=pk, activo=False)
    emp.activo = True
    emp.fecha_baja = None
    emp.motivo_baja = ""
    emp.save()
    if emp.usuario:
        emp.usuario.is_active = True
        emp.usuario.save(update_fields=["is_active"])
    messages.success(request, f"{emp.nombre} fue reactivado.")
    return redirect("empleados")


@require_POST
@solo_rh
def empleado_password(request, pk):
    emp = get_object_or_404(Empleado, pk=pk)
    password = _password_temporal()
    if not emp.usuario:
        emp.usuario = User.objects.create_user(username=emp.email, email=emp.email, password=password,
                                               first_name=emp.nombre[:150])
        emp.save(update_fields=["usuario"])
    else:
        emp.usuario.set_password(password)
        emp.usuario.save()
    msg = f"Nueva contraseña temporal de {emp.nombre}: {password}"
    if request.POST.get("enviar"):
        try:
            _enviar_acceso(request, emp, password)
            msg += " (enviada por correo)"
        except Exception:  # noqa: BLE001
            msg += " (no se pudo enviar por correo)"
    messages.success(request, msg)
    return redirect("empleado_editar", pk=emp.pk)


def _recibe_acceso(emp, user) -> bool:
    """A quién se le puede mandar contraseña en el envío a todos: nunca a uno mismo, al administrador general, a
    Dirección ni a Contabilidad (la suya se cambia, si hace falta, desde su ficha)."""
    u = emp.usuario
    return not (emp.vista_direccion or (u and (u.pk == user.pk or u.is_superuser or es_contabilidad(u))))


@solo_rh
def conexiones(request):
    from .services.conexiones import lista

    filas = lista()
    return render(request, "asistencia/rh/conexiones.html", {
        "filas": filas, "en_linea": sum(f["en_linea"] for f in filas), "nunca": sum(not f["ultima"] for f in filas)})


MENSAJE_INICIO = ("Esta semana puedes entrar a explorarlo. A partir del lunes 4 de enero de 2027 su uso será oficial. "
                  "Los pedidos de comida y las solicitudes de vacaciones que hagas sí se registran.")


@solo_rh
def empleados_accesos(request):
    """Enviar contraseña nueva a varios a la vez. La página los manda uno por uno y va mostrando el resultado."""
    if not request.user.is_superuser:
        messages.error(request, "El envío a todos es solo para el administrador general.")
        return redirect("empleados")
    todos = list(Empleado.objects.filter(activo=True).select_related("usuario"))
    if request.method == "POST":
        emp = next((e for e in todos if e.pk == entero(request.POST.get("empleado"))), None)
        if not emp or not _recibe_acceso(emp, request.user):
            return JsonResponse({"ok": False, "error": "No se le envía"}, status=400)
        password = _password_temporal()
        try:
            with transaction.atomic():  # si el correo no sale, conserva su contraseña anterior
                if emp.usuario:
                    emp.usuario.set_password(password)
                    emp.usuario.save(update_fields=["password"])
                else:
                    emp.usuario = User.objects.create_user(username=emp.email, email=emp.email, password=password,
                                                           first_name=emp.nombre[:150])
                emp.acceso_enviado = timezone.now()
                emp.save(update_fields=["usuario", "acceso_enviado"])
                _enviar_acceso(request, emp, password, request.POST.get("mensaje", "").strip()[:600])
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("No se pudo enviar el acceso a un empleado")
            return JsonResponse({"ok": False, "error": "No se pudo enviar"})
        return JsonResponse({"ok": True})
    return render(request, "asistencia/rh/empleados_accesos.html", {
        "lista": [e for e in todos if _recibe_acceso(e, request.user)],
        "fuera": [e for e in todos if not _recibe_acceso(e, request.user)],
        "mensaje": MENSAJE_INICIO if timezone.localdate() < date(2027, 1, 4) else "",
    })


# ------------------------------------------------------------------ Detalle del día / correcciones

@solo_rh
def empleado_dia(request, pk, fecha):
    emp = get_object_or_404(Empleado, pk=pk)
    f = _parse_fecha(fecha, timezone.localdate())
    form = MarcajeManualForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        dt = timezone.make_aware(datetime.combine(f, form.cleaned_data["hora"]))
        Marcaje.objects.create(
            empleado=emp, fecha_hora=dt, tipo=form.cleaned_data["tipo"], origen=Marcaje.MANUAL,
            nota=form.cleaned_data["nota"], creado_por=request.user,
        )
        from .services.ausencias import revisar

        if revisar(f, f):
            messages.success(request, "Registro agregado. Se quitó el AUS que el sistema había puesto en el planning.")
        else:
            messages.success(request, "Registro agregado.")
        return redirect("empleado_dia", pk=emp.pk, fecha=f.isoformat())
    j = jornadas([emp], f, f)[0]
    todos = Marcaje.objects.filter(
        empleado=emp,
        fecha_hora__gte=timezone.make_aware(datetime.combine(f, datetime.min.time())),
        fecha_hora__lt=timezone.make_aware(datetime.combine(f + timedelta(days=1), datetime.min.time())),
    ).select_related("creado_por")
    return render(request, "asistencia/rh/empleado_dia.html", {
        "emp": emp, "fecha": f, "j": j, "marcajes": todos, "form": form,
        "ayer": f - timedelta(days=1), "manana": f + timedelta(days=1),
    })


@require_POST
@solo_rh
def marcaje_anular(request, pk):
    m = get_object_or_404(Marcaje, pk=pk)
    m.anulado = not m.anulado
    m.nota = (m.nota + f" | {'anulado' if m.anulado else 'restaurado'} por {request.user.username}").strip(" |")[:200]
    m.save(update_fields=["anulado", "nota"])
    messages.success(request, "Registro anulado." if m.anulado else "Registro restaurado.")
    return redirect("empleado_dia", pk=m.empleado_id, fecha=m.fecha_local.isoformat())


# ------------------------------------------------------------------ Horarios

@solo_rh
def horarios_semanales(request):
    hoy = timezone.localdate()
    inicio = lunes_de(_parse_fecha(request.GET.get("desde"), hoy))
    n = 6
    semanas = [inicio + timedelta(weeks=i) for i in range(n)]
    emps = list(Empleado.objects.filter(activo=True, checa_asistencia=True).select_related("horario_fijo"))
    horarios = list(Horario.objects.filter(activo=True, corto_de=None))
    res = ResolutorHorarios(emps, semanas[0], semanas[-1] + timedelta(days=6))

    if request.method == "POST":
        cambios = 0
        hmap = {str(h.id): h for h in horarios}
        for e in emps:
            for s in semanas:
                val = request.POST.get(f"h_{e.id}_{s.isoformat()}")
                if val is None:
                    continue
                a = res.asignaciones.get((e.id, s))
                if val == "auto":
                    if a:
                        a.delete()
                        cambios += 1
                    continue
                h = hmap.get(val)
                if not h or (a and a.horario_id == h.id):
                    continue
                if not a and h == horario_automatico(e, s, res.cfg):
                    continue  # igual al automático, no hace falta guardarlo
                AsignacionSemanal.objects.update_or_create(
                    empleado=e, semana=s,
                    defaults={"horario": h, "elegido_por_empleado": False, "actualizado_por": request.user},
                )
                cambios += 1
        messages.success(request, f"{cambios} cambio(s) guardado(s).")
        return redirect(f"{reverse('horarios_semanales')}?desde={inicio.isoformat()}")

    filas = []
    for e in emps:
        celdas = []
        for s in semanas:
            a = res.asignaciones.get((e.id, s))
            celdas.append({
                "semana": s,
                "auto": horario_automatico(e, s, res.cfg),
                "asignado": a.horario if a else None,
                "por_empleado": bool(a and a.elegido_por_empleado),
            })
        filas.append({"emp": e, "celdas": celdas})
    return render(request, "asistencia/rh/horarios_semanales.html", {
        "semanas": semanas, "filas": filas, "horarios": horarios,
        "anterior": inicio - timedelta(weeks=n), "siguiente": inicio + timedelta(weeks=n), "cfg": res.cfg,
    })


@solo_rh
def horarios_catalogo(request, pk=None):
    h = get_object_or_404(Horario, pk=pk) if pk else None
    form = HorarioForm(request.POST or None, instance=h)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Horario guardado.")
        return redirect("horarios_catalogo")
    return render(request, "asistencia/rh/horarios_catalogo.html", {
        "form": form, "editando": h, "horarios": Horario.objects.all(),
    })


# ------------------------------------------------------------------ Días libres

@solo_rh
def dias_libres(request):
    form = DiaLibreForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        n = 0
        for d in rango_fechas(c["fecha"], c["hasta"] or c["fecha"]):
            for e in c["empleados"]:
                DiaLibre.objects.update_or_create(
                    empleado=e, fecha=d, defaults={"tipo": c["tipo"], "nota": c["nota"], "creado_por": request.user}
                )
                n += 1
        messages.success(request, f"{n} día(s) libre(s) registrados.")
        return redirect("dias_libres")
    desde = timezone.localdate() - timedelta(days=30)
    lista = DiaLibre.objects.filter(fecha__gte=desde).select_related("empleado").order_by("-fecha", "empleado__nombre")
    # Próximo sábado como sugerencia
    hoy = timezone.localdate()
    if not form.is_bound:
        form.initial["fecha"] = hoy + timedelta(days=(5 - hoy.weekday()) % 7)
    return render(request, "asistencia/rh/dias_libres.html", {"form": form, "lista": lista})


@require_POST
@solo_rh
def dia_libre_borrar(request, pk):
    get_object_or_404(DiaLibre, pk=pk).delete()
    messages.success(request, "Día libre eliminado.")
    return redirect("dias_libres")


# ------------------------------------------------------------------ Importación Dahua

@solo_rh
def importar(request):
    form = ImportarForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        f = form.cleaned_data["archivo"]
        imp = Importacion.objects.create(nombre_archivo=f.name, contenido=f.read(), subido_por=request.user)
        return redirect("importar_revisar", pk=imp.pk)
    Importacion.objects.filter(estado=Importacion.PENDIENTE, creado__lt=timezone.now() - timedelta(days=1)).delete()
    return render(request, "asistencia/rh/importar.html", {
        "form": form, "historial": Importacion.objects.filter(estado=Importacion.APLICADA, tipo=Importacion.DAHUA)[:20],
    })


@solo_rh
def importar_revisar(request, pk):
    imp = get_object_or_404(Importacion, pk=pk, estado=Importacion.PENDIENTE, tipo=Importacion.DAHUA)
    an = dahua.analizar(imp.nombre_archivo, bytes(imp.contenido))
    choques = dahua.conflictos(an.validas)
    if request.method == "POST":
        decisiones = {c.clave: request.POST.get(f"c_{c.clave}") for c in choques}
        try:
            dahua.aplicar(imp, request.user, decisiones)
        except ValueError as e:
            messages.error(request, str(e))
        else:
            extra = ""
            if choques:
                dejo_dahua = sum(1 for v in decisiones.values() if v == "dahua")
                extra = (f" De {len(choques)} registros repetidos: {dejo_dahua} se quedaron con el Dahua y "
                         f"{len(choques) - dejo_dahua} con la computadora.")
            messages.success(
                request,
                f"Importación terminada: {imp.importados} checadas nuevas, {imp.duplicados} ya existían.{extra}",
            )
            return redirect("importar_resultado", pk=imp.pk)
    m = an.mapeo
    columnas = {}
    if m:
        columnas = {
            "ID de persona": m.encabezados[m.col_id],
            "Nombre": m.encabezados[m.col_nombre] if m.col_nombre is not None else "—",
        }
        if m.col_fechahora is not None:
            columnas["Fecha y hora"] = m.encabezados[m.col_fechahora]
        else:
            columnas["Fecha"] = m.encabezados[m.col_fecha]
            columnas["Hora"] = m.encabezados[m.col_hora]
    return render(request, "asistencia/rh/importar_revisar.html", {
        "imp": imp, "an": an, "columnas": columnas, "muestra": an.filas[:25], "choques": choques,
        "elegidos": request.POST if request.method == "POST" else {},
        "con_error": [f for f in an.filas if f.error and f.error != "ID no registrado en el sistema"][:50],
    })


@solo_rh
def importar_resultado(request, pk):
    imp = get_object_or_404(Importacion, pk=pk, estado=Importacion.APLICADA)
    return render(request, "asistencia/rh/importar_resultado.html", {"imp": imp})


# ------------------------------------------------------------------ Configuración

@solo_rh
def configuracion(request):
    cfg = Configuracion.get()
    from .utils import ip_cliente

    mi_ip = ip_cliente(request)
    if request.method == "POST" and request.POST.get("accion") == "agregar_ip":
        redes = [l.strip() for l in (cfg.ips_permitidas or "").splitlines() if l.strip()]
        if mi_ip and mi_ip not in redes:
            redes.append(mi_ip)
            cfg.ips_permitidas = "\n".join(redes)
            cfg.save(update_fields=["ips_permitidas"])
        messages.success(request, f"Red de la oficina agregada: {mi_ip}. Desde ahora solo se puede checar desde ahí.")
        return redirect("configuracion")
    form = ConfiguracionForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Configuración guardada.")
        return redirect("configuracion")
    from django.conf import settings as dj

    backend = dj.EMAIL_BACKEND.rsplit(".", 1)[-1]
    metodo = {
        "GraphEmailBackend": f"Microsoft 365 (Graph) · remitente {dj.MS_REMITENTE or dj.DEFAULT_FROM_EMAIL}",
        "EmailBackend": f"SMTP {getattr(dj, 'EMAIL_HOST', '')} · usuario {getattr(dj, 'EMAIL_HOST_USER', '')}",
    }.get(backend, "")
    if "console" in dj.EMAIL_BACKEND:
        metodo = "Sin configurar: los correos solo se escriben en el log del servidor"
    from django.contrib.auth import get_user_model

    admins = get_user_model().objects.filter(is_staff=True, is_active=True).select_related("empleado").order_by("first_name", "username")
    return render(request, "asistencia/rh/configuracion.html", {"form": form, "metodo_correo": metodo, "admins": admins,
                                                                "mi_ip": mi_ip, "ips": cfg.ips_permitidas})


@require_POST
@solo_rh
def correo_prueba(request):
    destino = (request.POST.get("destino") or request.user.email or "").strip()
    try:
        send_mail(
            "Prueba del sistema de asistencia",
            "Si recibiste este correo, el envío de códigos de verificación está funcionando.",
            None, [destino], fail_silently=False,
        )
        messages.success(request, f"Correo de prueba enviado a {destino}. Revisa la bandeja (y el correo no deseado).")
    except Exception as e:  # noqa: BLE001
        messages.error(request, f"No se pudo enviar a {destino}: {str(e)[:300]}")
    return redirect("configuracion")


# ------------------------------------------------------------------ Carga masiva de empleados

@solo_rh
def plantilla_empleados(request):
    from django.http import HttpResponse

    from .services import empleados_excel as ee

    resp = HttpResponse(
        ee.plantilla(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    resp["Content-Disposition"] = 'attachment; filename="plantilla_empleados.xlsx"'
    return resp


@solo_rh
def empleados_cargar(request):
    form = ImportarForm(request.POST or None, request.FILES or None)
    form.fields["archivo"].help_text = "La plantilla de empleados llena (.xlsx). También acepta .xls o .csv con los mismos encabezados."
    if request.method == "POST" and form.is_valid():
        f = form.cleaned_data["archivo"]
        imp = Importacion.objects.create(
            tipo=Importacion.EMPLEADOS, nombre_archivo=f.name, contenido=f.read(), subido_por=request.user
        )
        return redirect("empleados_cargar_revisar", pk=imp.pk)
    return render(request, "asistencia/rh/empleados_cargar.html", {"form": form})


@solo_rh
def empleados_cargar_revisar(request, pk):
    from .services import empleados_excel as ee

    imp = get_object_or_404(Importacion, pk=pk, estado=Importacion.PENDIENTE, tipo=Importacion.EMPLEADOS)
    an = ee.analizar(imp.nombre_archivo, bytes(imp.contenido))
    if request.method == "POST" and an.validas and not an.errores:
        cred = ee.aplicar(an, request.user)
        imp.estado = Importacion.APLICADA
        imp.total_filas = len(an.filas)
        imp.importados = len(an.validas)
        imp.contenido = b""
        imp.save()
        enviados = 0
        if request.POST.get("enviar_acceso"):
            for c in cred:
                try:
                    e = Empleado.objects.get(numero=c["numero"])
                    _enviar_acceso(request, e, c["password"])
                    enviados += 1
                except Exception:  # noqa: BLE001
                    pass
        request.session["credenciales_carga"] = cred
        messages.success(
            request,
            f"Listo: {len(an.nuevas)} empleado(s) nuevo(s) y {len(an.actualizar)} actualizado(s)."
            + (f" Se enviaron {enviados} correos de acceso." if request.POST.get("enviar_acceso") else ""),
        )
        return redirect("empleados_cargar_resultado")
    return render(request, "asistencia/rh/empleados_cargar_revisar.html", {"imp": imp, "an": an})


@solo_rh
def empleados_cargar_resultado(request):
    from .services import empleados_excel as ee

    cred = request.session.get("credenciales_carga") or []
    if request.GET.get("excel") and cred:
        from django.http import HttpResponse

        url = request.build_absolute_uri(reverse("login"))
        resp = HttpResponse(
            ee.excel_credenciales(cred, url),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = 'attachment; filename="accesos_empleados.xlsx"'
        return resp
    if request.method == "POST":
        request.session.pop("credenciales_carga", None)
        messages.info(request, "Contraseñas borradas de la pantalla.")
        return redirect("empleados")
    return render(request, "asistencia/rh/empleados_cargar_resultado.html", {"cred": cred})


@solo_rh
def depurar_registros(request):
    """Borrar checadas y códigos de asistencia hasta una fecha (conserva vacaciones). Con respaldo y confirmación."""
    from datetime import date as _date

    from django.http import HttpResponse

    from .services import depurar as dp

    try:
        hasta = _date.fromisoformat(request.GET.get("hasta") or request.POST.get("hasta") or "")
    except ValueError:
        hoy = timezone.localdate()
        hasta = hoy.replace(day=1) - timedelta(days=1) if hoy.day < 28 else hoy
    if request.GET.get("descargar"):
        imp = get_object_or_404(Importacion, pk=request.GET["descargar"], tipo="RESPALDO")
        r = HttpResponse(bytes(imp.contenido), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="{imp.nombre_archivo}"'
        return r
    if request.GET.get("respaldo"):
        r = HttpResponse(dp.respaldo(hasta), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="respaldo_asistencia_hasta_{hasta:%Y-%m-%d}.xlsx"'
        return r
    if request.method == "POST":
        if request.POST.get("confirmar", "").strip().upper() != "BORRAR":
            messages.error(request, "Para borrar escribe BORRAR en el cuadro de confirmación.")
        else:
            c = dp.depurar(hasta)
            messages.success(
                request,
                f"Listo: se borraron {c.checadas} checadas, {c.codigos} códigos de asistencia, {c.importaciones} "
                f"importaciones del lector y {c.codigos_correo} códigos de verificación hasta el {hasta:%d/%m/%Y}. "
                f"Se conservaron {c.vacaciones_que_se_quedan} días de vacaciones.",
            )
            return redirect(f"{reverse('depurar_registros')}?hasta={hasta:%Y-%m-%d}")
    return render(request, "asistencia/rh/depurar.html", {
        "hasta": hasta, "c": dp.contar(hasta),
        "respaldos": Importacion.objects.filter(tipo="RESPALDO").defer("contenido")[:10],
    })


@solo_rh
@require_POST
def admin_enviar_acceso(request, pk):
    """Genera una contraseña temporal para un administrador y se la envía por correo."""
    from django.contrib.auth import get_user_model

    u = get_object_or_404(get_user_model(), pk=pk, is_staff=True, is_active=True)
    if not u.email:
        messages.error(request, "Ese administrador no tiene correo.")
        return redirect("configuracion")
    password = _password_temporal()
    u.set_password(password)
    u.save(update_fields=["password"])
    url = request.build_absolute_uri(reverse("login"))
    try:
        send_mail(
            f"Tu acceso a {settings.SISTEMA_MARCA} · {Configuracion.get().nombre_empresa}",
            f"Hola {u.first_name or u.email}:\n\nYa tienes acceso como administrador a {settings.SISTEMA_MARCA} de "
            f"{Configuracion.get().nombre_empresa}.\n\nDirección: {url}\nUsuario: {u.email}\nContraseña temporal: {password}\n\n"
            "Cámbiala desde «Contraseña» la primera vez que entres.",
            None, [u.email],
        )
        messages.success(request, f"Se envió el acceso a {u.email}.")
    except Exception as ex:  # noqa: BLE001
        messages.error(request, f"No se pudo enviar el correo a {u.email}: {ex}")
    return redirect("configuracion")


@solo_rh
def cambio_horario(request):
    from .models import CambioHorario
    from .services import cambios

    hoy = timezone.localdate()
    fecha = _parse_fecha(request.GET.get("fecha") or request.POST.get("fecha"), hoy)
    emps = list(Empleado.objects.filter(activo=True, checa_asistencia=True))
    if request.method == "POST":
        try:
            if request.POST.get("deshacer"):
                c = get_object_or_404(CambioHorario, pk=request.POST["deshacer"])
                cambios.deshacer(c)
                messages.success(request, f"Se quitó el cambio de {c.empleado.nombre}"
                                          f"{' y ' + c.con.nombre if c.con else ''}: cada quien vuelve a su horario.")
            elif request.POST.get("modo") == "solo":
                from datetime import time as _t

                e = get_object_or_404(Empleado, pk=request.POST.get("empleado"))
                hid = request.POST.get("horario")
                if hid == "otro":
                    hora = lambda k: _t(*map(int, request.POST[k].split(":")[:2])) if request.POST.get(k) else None  # noqa: E731
                    h = cambios.horario_especial(hora("entrada"), hora("salida"), hora("comida"))
                else:
                    h = Horario.objects.filter(pk=hid).first() if hid else None
                c = cambios.cambiar_solo(fecha, e, h, request.POST.get("motivo", ""), request.user)
                messages.success(request, f"Cambio guardado para el {fecha:%d/%m/%Y}: {e.nombre} entra a las "
                                          f"{c.horario.entrada:%H:%M} y sale a las {c.horario.salida:%H:%M} "
                                          f"(comida {c.horario.comida_inicio:%H:%M}).")
            else:
                a = objeto_o_404(Empleado, request.POST.get("empleado"))
                b = objeto_o_404(Empleado, request.POST.get("con"))
                ca, cb = cambios.intercambiar(fecha, a, b, request.user, request.POST.get("motivo", ""))
                messages.success(request, f"Cambio guardado para el {fecha:%d/%m/%Y}: {a.nombre} entra a las "
                                          f"{ca.horario.entrada:%H:%M} y {b.nombre} a las {cb.horario.entrada:%H:%M}.")
            return redirect(f"{reverse('cambio_horario')}?fecha={fecha:%Y-%m-%d}")
        except cambios.ErrorCambio as ex:
            messages.error(request, str(ex))
    res = ResolutorHorarios(emps, fecha, fecha)
    opciones = []
    for e in emps:
        h = res.horario(e, fecha, sin_cambio=True) if res.es_laborable(e, fecha) or res.cambio(e, fecha) else None
        opciones.append((e, h))
    return render(request, "asistencia/rh/cambio_horario.html", {
        "fecha": fecha, "hoy": hoy, "opciones": opciones,
        "horarios": Horario.objects.filter(activo=True).order_by("entrada"),
        "cambios": CambioHorario.objects.filter(fecha=fecha).select_related("empleado", "con", "horario", "creado_por"),
        "recientes": CambioHorario.objects.filter(fecha__lt=fecha).select_related("empleado", "con", "horario")[:20],
    })


@solo_rh
def bitacora(request):
    """Historial inmutable de cambios a checadas, códigos, vacaciones, empleados, puntos y comida."""
    from .models import Bitacora

    hoy = timezone.localdate()
    desde = _parse_fecha(request.GET.get("desde"), hoy - timedelta(days=30))
    hasta = _parse_fecha(request.GET.get("hasta"), hoy)
    qs = Bitacora.objects.filter(fecha__date__range=(desde, hasta))
    emp = request.GET.get("empleado") or ""
    if emp.isdigit():
        qs = qs.filter(empleado_id_ref=int(emp))
    modelo = request.GET.get("modelo") or ""
    if modelo:
        qs = qs.filter(modelo=modelo)
    filas = []
    for b in qs.select_related("usuario")[:300]:
        cambios = []
        for k in sorted(set((b.antes or {}).keys()) | set((b.despues or {}).keys())):
            cambios.append((k.replace("_id", ""), (b.antes or {}).get(k), (b.despues or {}).get(k)))
        filas.append((b, cambios))
    return render(request, "asistencia/rh/bitacora.html", {
        "filas": filas, "desde": desde, "hasta": hasta, "emp": emp, "modelo": modelo,
        "empleados": Empleado.objects.all(), "modelos": Bitacora.objects.values_list("modelo", flat=True).distinct().order_by("modelo"),
        "total": qs.count(),
    })


def _respaldos_dir():
    from pathlib import Path

    from django.conf import settings as dj

    return Path(getattr(dj, "RESPALDOS_DIR", "/respaldos"))


def _archivos_respaldo(base):
    return [p for patron in ("sigo-*.sql.gz", "sici-*.sql.gz", "mensual/sigo-*.sql.gz", "mensual/sici-*.sql.gz")
            for p in base.glob(patron)]


@solo_rh
def respaldos(request):
    """Respaldos automáticos de la base (solo Dirección): ver y descargar para guardarlos fuera del servidor."""
    from django.http import FileResponse, Http404

    if not request.user.is_superuser:
        messages.error(request, "Los respaldos solo los descarga la Dirección.")
        return redirect("configuracion")
    base = _respaldos_dir()
    nombre = request.GET.get("descargar")
    if nombre:
        archivos = {p.name: p for p in _archivos_respaldo(base)}
        p = archivos.get(nombre)  # solo nombres que existen: sin rutas arbitrarias
        if not p:
            raise Http404
        return FileResponse(open(p, "rb"), as_attachment=True, filename=p.name)
    filas = []
    for p in sorted(_archivos_respaldo(base), key=lambda p: p.stat().st_mtime, reverse=True):
        st = p.stat()
        filas.append({"nombre": p.name, "mensual": p.parent.name == "mensual", "mb": st.st_size / 1_048_576,
                      "fecha": timezone.localtime(datetime.fromtimestamp(st.st_mtime, tz=timezone.get_current_timezone()))})
    return render(request, "asistencia/rh/respaldos.html", {"filas": filas, "existe": base.exists(),
                                                            "puede_restaurar": restaurar_permitido()})


@solo_rh
def aceptaciones(request):
    """Quién aceptó la versión vigente del aviso y los términos (constancia para inspecciones)."""
    from .models import AceptacionDocumento

    cfg = Configuracion.get()
    acept = {a.usuario_id: a for a in AceptacionDocumento.objects.filter(version=cfg.documentos_version)}
    filas = [(e, acept.get(e.usuario_id)) for e in Empleado.objects.filter(activo=True).select_related("usuario")]
    return render(request, "asistencia/rh/aceptaciones.html", {
        "cfg": cfg, "filas": filas, "aceptaron": sum(1 for _, a in filas if a), "total": len(filas)})


# ------------------------------------------------------------------ Historial de personal (altas antiguas como baja)
@solo_rh
def empleados_historial(request):
    form = ImportarForm(request.POST or None, request.FILES or None)
    form.fields["archivo"].help_text = "La hoja «Solicitud de alta de personal» de Contabilidad (.xlsx)."
    if request.method == "POST" and form.is_valid():
        f = form.cleaned_data["archivo"]
        imp = Importacion.objects.create(tipo="HISTORIAL", nombre_archivo=f.name, contenido=f.read(), subido_por=request.user)
        return redirect("empleados_historial_revisar", pk=imp.pk)
    return render(request, "asistencia/rh/empleados_historial.html", {"form": form})


@solo_rh
def empleados_historial_revisar(request, pk):
    from .services import historial_personal as hp

    imp = get_object_or_404(Importacion, pk=pk, estado=Importacion.PENDIENTE, tipo="HISTORIAL")
    filas, errores = hp.analizar(imp.nombre_archivo, bytes(imp.contenido))
    nuevos = [f for f in filas if not f.existente]
    existentes = [f for f in filas if f.existente]
    if request.method == "POST" and not errores:
        elegidos = {int(x) for x in request.POST.getlist("fila") if x.isdigit()}
        creados = hp.aplicar(filas, elegidos)
        imp.estado = Importacion.APLICADA
        imp.total_filas, imp.importados, imp.duplicados = len(filas), len(creados), len(existentes)
        imp.contenido = b""
        imp.save()
        messages.success(request, f"Historial cargado: {len(creados)} agregados como baja; {len(existentes)} ya estaban y no se tocaron.")
        return redirect(f"{reverse('empleados')}?estado=bajas")
    return render(request, "asistencia/rh/empleados_historial_revisar.html", {
        "imp": imp, "errores": errores, "nuevos": nuevos, "existentes": existentes,
    })


# ------------------------------------------------------------------ Restaurar un respaldo completo (arranque)
_RESTAURAR_DIR = os.path.join(tempfile.gettempdir(), "sigo-restaurar")


def restaurar_permitido() -> bool:
    """Solo en una instancia recién creada (todavía sin checadas) o si en el servidor se activó PERMITIR_RESTAURAR=1."""
    import os

    return os.environ.get("PERMITIR_RESTAURAR") == "1" or not Marcaje.objects.exists()


@solo_rh
def restaurar_respaldo(request):
    import secrets
    import subprocess
    import sys
    from pathlib import Path

    if not request.user.is_superuser:
        messages.error(request, "Solo el administrador puede restaurar un respaldo.")
        return redirect("configuracion")
    if not restaurar_permitido():
        messages.error(request, "Esta instancia ya tiene datos. Para reemplazarlos, activa PERMITIR_RESTAURAR=1 en el "
                                "servidor y vuelve a desplegar.")
        return redirect("respaldos")
    if request.method == "POST":
        from .services.restaurar import es_respaldo_valido

        f = request.FILES.get("archivo")
        if request.POST.get("confirmar", "").strip().upper() != "RESTAURAR":
            messages.error(request, "Escribe RESTAURAR para confirmar.")
        elif not f:
            messages.error(request, "Elige el archivo del respaldo (.sql.gz).")
        else:
            base = Path(_RESTAURAR_DIR)
            base.mkdir(parents=True, exist_ok=True)
            token = secrets.token_urlsafe(16)
            archivo = base / f"{token}.sql.gz"
            with open(archivo, "wb") as dest:
                for trozo in f.chunks():
                    dest.write(trozo)
            if not es_respaldo_valido(archivo):
                archivo.unlink(missing_ok=True)
                messages.error(request, "Ese archivo no es un respaldo de la base (.sql o .sql.gz de SIGO).")
            else:
                estado = base / f"{token}.json"
                subprocess.Popen(  # noqa: S603 — argumentos fijos, sin shell
                    [sys.executable, "manage.py", "restaurar_respaldo", str(archivo), "--estado", str(estado), "--si"],
                    cwd=str(Path(__file__).resolve().parent.parent), start_new_session=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return redirect("restaurar_avance", token=token)
    return render(request, "asistencia/rh/restaurar.html", {"nueva": not Marcaje.objects.exists()})


def restaurar_avance(request, token):
    """Avance de la restauración. No pide sesión: al restaurar se reemplazan los usuarios y la sesión deja de valer;
    el enlace lleva un identificador aleatorio que solo conoce quien subió el respaldo."""
    import re
    from pathlib import Path

    from django.http import Http404, JsonResponse

    from .services.restaurar import leer_estado

    if not re.fullmatch(r"[\w-]{20,30}", token):
        raise Http404
    est = leer_estado(Path(_RESTAURAR_DIR) / f"{token}.json") or {"fase": "restaurando", "mensaje": "Iniciando…"}
    if est.get("fase") in ("listo", "error"):
        (Path(_RESTAURAR_DIR) / f"{token}.sql.gz").unlink(missing_ok=True)
    if request.GET.get("json"):
        return JsonResponse({k: est.get(k) for k in ("fase", "mensaje")})
    from django.conf import settings as dj
    from django.template.loader import render_to_string
    from django.http import HttpResponse

    # Sin procesadores de contexto: no se consulta la base mientras se está reemplazando
    html = render_to_string("asistencia/rh/restaurar_avance.html", {"est": est, "token": token,
                                                                    "sistema": {"marca": dj.SISTEMA_MARCA}})
    return HttpResponse(html)
