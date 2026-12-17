"""Horarios de descanso por turno (Horarios y planning) y Pausas (Supervisión y Dirección)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import Configuracion, Empleado, VentanaDescanso
from .utils import entero, solo_rh


def _hora(v):
    try:
        return datetime.strptime((v or "").strip(), "%H:%M").time()
    except ValueError:
        return None


@solo_rh
def horarios_descanso(request):
    if request.method == "POST":
        if request.POST.get("borrar"):
            VentanaDescanso.objects.filter(pk=entero(request.POST["borrar"], 0)).delete()
            messages.success(request, "Horario de descanso quitado.")
            return redirect("horarios_descanso")
        try:
            with transaction.atomic():
                ids = request.POST.getlist("id")
                for i, pk in enumerate(ids):
                    campos = {k: (request.POST.getlist(k)[i:i + 1] or [""])[0] for k in
                              ("dias", "hora_entrada", "desc1_desde", "desc1_hasta", "desc2_desde", "desc2_hasta")}
                    if not pk and not campos["hora_entrada"]:
                        continue  # fila nueva vacía
                    v = VentanaDescanso.objects.filter(pk=entero(pk, 0)).first() if pk else None
                    v = v or VentanaDescanso()
                    v.dias = campos["dias"] if campos["dias"] in dict(VentanaDescanso.DIAS) else VentanaDescanso.LV
                    v.hora_entrada = _hora(campos["hora_entrada"])
                    v.desc1_desde, v.desc1_hasta = _hora(campos["desc1_desde"]), _hora(campos["desc1_hasta"])
                    v.desc2_desde, v.desc2_hasta = _hora(campos["desc2_desde"]), _hora(campos["desc2_hasta"])
                    etiqueta = f"{v.get_dias_display()}, entrada {campos['hora_entrada'] or '—'}"
                    if not (v.hora_entrada and v.desc1_desde and v.desc1_hasta):
                        raise ValueError(f"{etiqueta}: falta la hora de entrada o el descanso 1.")
                    if v.desc1_desde >= v.desc1_hasta:
                        raise ValueError(f"{etiqueta}: el descanso 1 debe terminar después de empezar.")
                    if bool(v.desc2_desde) != bool(v.desc2_hasta) or (v.desc2_desde and v.desc2_desde >= v.desc2_hasta):
                        raise ValueError(f"{etiqueta}: revisa las horas del descanso 2.")
                    if VentanaDescanso.objects.filter(dias=v.dias, hora_entrada=v.hora_entrada).exclude(pk=v.pk).exists():
                        raise ValueError(f"{etiqueta}: ese turno ya tiene horario de descanso.")
                    v.save()
            messages.success(request, "Horarios de descanso guardados.")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("horarios_descanso")
    return render(request, "asistencia/rh/horarios_descanso.html", {
        "ventanas": VentanaDescanso.objects.all(), "dias": VentanaDescanso.DIAS,
        "cfg_descanso": Configuracion.get().descanso_min,
    })


def puede_ver_bano(user) -> bool:
    """Solo el administrador y Dirección."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    emp = Empleado.objects.filter(usuario=user).first()
    return bool(user.is_staff and emp and emp.vista_direccion)


def _periodo(request, hoy: date):
    ver = request.GET.get("ver", "dia")
    try:
        ref = date.fromisoformat(request.GET.get("fecha") or "")
    except ValueError:
        ref = hoy
    if ver == "rango":
        try:
            d1, d2 = date.fromisoformat(request.GET.get("desde")), date.fromisoformat(request.GET.get("hasta"))
        except (TypeError, ValueError):
            d1 = d2 = hoy
        if d2 < d1:
            d1, d2 = d2, d1
        return ver, ref, d1, min(d2, d1 + timedelta(days=370))
    if ver == "semana":
        d1 = ref - timedelta(days=ref.weekday())
        return ver, ref, d1, d1 + timedelta(days=6)
    if ver == "quincena":
        import calendar

        fin = calendar.monthrange(ref.year, ref.month)[1]
        return (ver, ref, ref.replace(day=1), ref.replace(day=15)) if ref.day <= 15 else (ver, ref, ref.replace(day=16), ref.replace(day=fin))
    if ver == "mes":
        import calendar

        return ver, ref, ref.replace(day=1), ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])
    return "dia", ref, ref, ref


def es_supervision(user) -> bool:
    emp = Empleado.objects.filter(usuario=user, activo=True).first() if user.is_authenticated else None
    return bool(emp and emp.es_supervisora)


def estado_equipo(ahora=None) -> dict:
    """Quién está ahora en pausa, en descanso 1, en descanso 2, en comida y quién ya salió."""
    from .services.jornada import jornadas

    ahora = ahora or timezone.now()
    hoy = timezone.localdate(ahora)
    emps = sorted(Empleado.objects.filter(activo=True, checa_asistencia=True, fecha_alta__lte=hoy),
                  key=lambda e: (e.solo_entrada_salida, e.clave_orden))
    grupos = {"pausa": [], "desc1": [], "desc2": [], "comida": [], "fin": []}
    for j in jornadas(emps, hoy, hoy, ahora):
        if j.de_vacaciones or not j.salida_programada:
            continue  # no le tocaba trabajar hoy
        ocupado = j.bano_en_curso or any(p.en_curso for p in j.pausas.values())
        if ahora >= j.salida_programada and not ocupado:
            # Fin de jornada: ya terminó su horario laboral del día (aunque aún no se importe su salida del Dahua)
            grupos["fin"].append({"e": j.empleado, "desde": j.salida_programada, "motivo": ""})
            continue
        if j.bano_en_curso:
            ini, _, mins, motivo = j.banos[-1]
            grupos["pausa"].append({"e": j.empleado, "desde": ini, "min": mins, "motivo": motivo})
        for clave in ("desc1", "desc2", "comida"):
            p = j.pausas.get(clave)
            if p and p.en_curso:
                grupos[clave].append({"e": j.empleado, "desde": p.inicio, "min": p.duracion_min, "motivo": "",
                                      "excede": bool(p.exceso_min)})
    return grupos


@login_required
def pausas(request):
    """Supervisión: quién está en pausa (y por qué), en descanso, en comida o ya salió.
    Administrador y Dirección: además, los minutos fuera y el acumulado de pausas por periodo."""
    direccion = puede_ver_bano(request.user)
    if not (direccion or es_supervision(request.user)):
        raise PermissionDenied
    ctx = {"estado": estado_equipo(), "con_tiempos": direccion, "ahora": timezone.now(),
           "titulos": [("pausa", "En pausa", "pausa"), ("desc1", "Descanso 1", "desc"), ("desc2", "Descanso 2", "desc"),
                       ("comida", "Comida", "comida"), ("fin", "Fin de jornada", "salio")]}
    if direccion:
        ctx.update(_acumulado(request))
    return render(request, "asistencia/rh/pausas.html", ctx)


def _acumulado(request) -> dict:
    from django.db.models import Q

    from .services.jornada import jornadas

    hoy = timezone.localdate()
    ver, ref, d1, d2 = _periodo(request, hoy)
    emps = sorted(Empleado.objects.filter(Q(activo=True) | Q(fecha_baja__gte=d1), checa_asistencia=True, fecha_alta__lte=d2),
                  key=lambda e: (e.solo_entrada_salida, e.clave_orden))
    filas = {e.id: {"e": e, "salidas": 0, "min": 0, "max": 0, "dias": set(), "detalle": [],
                    "motivos": {"WC": 0, "Llamada personal": 0, "Otro": 0}} for e in emps}
    for j in jornadas(emps, d1, min(d2, hoy)):
        f = filas[j.empleado.id]
        for ini, fin, mins, motivo in j.banos:
            f["salidas"] += 1
            f["dias"].add(j.fecha)
            f["detalle"].append((j.fecha, ini, fin, mins, motivo))
            f["motivos"]["Otro" if motivo.startswith("Otro") else (motivo if motivo in f["motivos"] else "WC")] += 1
            if mins:
                f["min"] += mins
                f["max"] = max(f["max"], mins)
    lista = [dict(f, dias=len(f["dias"]), prom=round(f["min"] / f["salidas"]) if f["salidas"] else 0)
             for f in filas.values()]
    if request.GET.get("todos") != "1":
        lista = [f for f in lista if f["salidas"]]
    persona = None
    if request.GET.get("empleado"):
        persona = next((f for f in lista if str(f["e"].id) == request.GET["empleado"]), None)
    paso = {"dia": 1, "semana": 7}.get(ver)
    return {
        "filas": lista, "ver": ver, "ref": ref, "desde": d1, "hasta": d2, "hoy": hoy, "persona": persona,
        "ant": ref - timedelta(days=paso) if paso else (d1 - timedelta(days=1)),
        "sig": (ref + timedelta(days=paso) if paso else d2 + timedelta(days=1)),
        "total_min": sum(f["min"] for f in lista), "total_salidas": sum(f["salidas"] for f in lista),
        "todos": request.GET.get("todos") == "1",
        "vistas": [("dia", "Día"), ("semana", "Semana"), ("quincena", "Quincena"), ("mes", "Mes"), ("rango", "Rango")],
    }
