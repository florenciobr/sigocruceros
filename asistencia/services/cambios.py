"""Cambio (intercambio) de horario de un día entre dos personas."""

from django.db import transaction

from ..models import CambioHorario
from .jornada import ResolutorHorarios


class ErrorCambio(Exception):
    pass


@transaction.atomic
def intercambiar(fecha, a, b, usuario=None, motivo=""):
    if a == b:
        raise ErrorCambio("Elige dos personas distintas.")
    CambioHorario.objects.filter(fecha=fecha, empleado__in=[a, b]).delete()
    res = ResolutorHorarios([a, b], fecha, fecha)
    horarios = {}
    for e in (a, b):
        h = res.horario(e, fecha) if res.es_laborable(e, fecha) else None
        if not h:
            raise ErrorCambio(f"{e.nombre} no tiene horario de trabajo el {fecha:%d/%m/%Y} (descanso, vacaciones o sin turno).")
        horarios[e] = h
    if horarios[a].id == horarios[b].id:
        raise ErrorCambio(f"{a.nombre} y {b.nombre} ya tienen el mismo horario ese día.")
    ca = CambioHorario.objects.create(fecha=fecha, empleado=a, horario=horarios[b], con=b, creado_por=usuario, motivo=motivo[:200])
    cb = CambioHorario.objects.create(fecha=fecha, empleado=b, horario=horarios[a], con=a, creado_por=usuario, motivo=motivo[:200])
    return ca, cb


def horario_especial(entrada, salida, comida):
    """Horario a la medida para un cambio de una sola persona (se reutiliza si ya existe)."""
    from ..models import Horario

    if not (entrada and salida and comida):
        raise ErrorCambio("Indica entrada, salida e inicio de comida.")
    if not (entrada < comida < salida):
        raise ErrorCambio("La comida debe quedar entre la entrada y la salida.")
    h, _ = Horario.objects.get_or_create(
        nombre=f"Especial {entrada:%H:%M}-{salida:%H:%M} (comida {comida:%H:%M})",
        defaults={"entrada": entrada, "salida": salida, "comida_inicio": comida, "activo": False},
    )
    return h


@transaction.atomic
def cambiar_solo(fecha, empleado, horario, motivo="", usuario=None):
    """Una sola persona cambia de horario ese día (asunto personal, etc.); no afecta a nadie más."""
    if not horario:
        raise ErrorCambio("Elige el horario que se va a tomar en cuenta.")
    CambioHorario.objects.filter(fecha=fecha, empleado=empleado).delete()
    return CambioHorario.objects.create(fecha=fecha, empleado=empleado, horario=horario, motivo=motivo[:200],
                                        creado_por=usuario)


@transaction.atomic
def deshacer(cambio: CambioHorario):
    """Quita el cambio de las dos personas: cada quien vuelve a su horario."""
    q = CambioHorario.objects.filter(fecha=cambio.fecha, empleado=cambio.empleado)
    if cambio.con_id:
        q = q | CambioHorario.objects.filter(fecha=cambio.fecha, empleado_id=cambio.con_id, con=cambio.empleado)
    q.delete()
