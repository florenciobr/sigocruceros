"""Bitácora de cambios: se engancha a las señales de Django para los modelos que son evidencia laboral."""

from decimal import Decimal

from django.db.models.signals import post_delete, post_save, pre_save

SENSIBLES = {"rfc", "curp", "nss", "numero_cuenta", "sueldo_diario", "sueldo_mensual", "banco", "correo_personal",
             "fecha_nacimiento", "infonavit", "regimen_fiscal"}
IGNORAR = {"actualizado", "creado", "archivo", "contenido"}


def _valor(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, Decimal):
        return str(v)
    return str(v)


def foto(obj) -> dict:
    datos = {}
    for f in obj._meta.concrete_fields:
        if f.name in IGNORAR or f.primary_key:
            continue
        v = getattr(obj, f.attname)
        datos[f.attname] = "•••" if (f.name in SENSIBLES and v not in (None, "")) else _valor(v)
    return datos


def _empleado(obj):
    from .models import Empleado

    if isinstance(obj, Empleado):
        return obj.pk, obj.nombre_completo or obj.nombre
    e = getattr(obj, "empleado", None) if getattr(obj, "empleado_id", None) else None
    return (e.pk, e.nombre_completo or e.nombre) if e else (None, "RESA" if hasattr(obj, "puntos_ad") else "")


def _registrar(obj, accion, antes, despues):
    from .middleware import ip_actual, usuario_actual
    from .models import Bitacora

    if accion == Bitacora.CAMBIAR and antes == despues:
        return
    if accion == Bitacora.CAMBIAR:  # solo lo que cambió
        claves = {k for k in set(antes) | set(despues) if antes.get(k) != despues.get(k)}
        antes = {k: antes.get(k) for k in claves}
        despues = {k: despues.get(k) for k in claves}
    u = usuario_actual()
    eid, etxt = _empleado(obj)
    Bitacora.objects.create(
        usuario=u, usuario_texto=(u.get_full_name() or u.username) if u else "sistema", ip=ip_actual(),
        accion=accion, modelo=obj._meta.verbose_name.capitalize()[:40], objeto_id=obj.pk,
        empleado_id_ref=eid, empleado_texto=(etxt or "")[:150], antes=antes, despues=despues,
    )


def _pre_save(sender, instance, **kw):
    if kw.get("raw"):
        return
    viejo = sender.objects.filter(pk=instance.pk).first() if instance.pk else None
    instance._bitacora_antes = foto(viejo) if viejo else None


def _post_save(sender, instance, created, **kw):
    if kw.get("raw"):
        return
    from .models import Bitacora

    antes = getattr(instance, "_bitacora_antes", None)
    _registrar(instance, Bitacora.CREAR if created or antes is None else Bitacora.CAMBIAR, antes or {}, foto(instance))


def _post_delete(sender, instance, **kw):
    from .models import Bitacora

    _registrar(instance, Bitacora.BORRAR, foto(instance), None)


def conectar():
    from . import models as m

    for modelo in (m.Marcaje, m.CodigoDia, m.CambioHorario, m.SolicitudVacaciones, m.Empleado, m.DiaLibre,
                   m.RegistroPuntos, m.PedidoComida, m.CierreDiario, m.AjusteVacaciones, m.DocumentoEmpleado):
        uid = f"bitacora-{modelo.__name__}"
        pre_save.connect(_pre_save, sender=modelo, dispatch_uid=uid + "-pre")
        post_save.connect(_post_save, sender=modelo, dispatch_uid=uid + "-post")
        post_delete.connect(_post_delete, sender=modelo, dispatch_uid=uid + "-del")
