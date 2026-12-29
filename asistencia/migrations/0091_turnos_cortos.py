"""Turnos con una hora menos (jueves y viernes de la semana en que se trabaja el sábado) y sus descansos."""

from datetime import time

from django.db import migrations


def crear(apps, schema_editor):
    Horario = apps.get_model("asistencia", "Horario")
    Ventana = apps.get_model("asistencia", "VentanaDescanso")
    usadas = set(Horario.objects.exclude(clave_plan="").values_list("clave_plan", flat=True))
    libres = [str(n) for n in range(4, 100) if str(n) not in usadas]
    for clave, entrada, salida in (("1", time(9), time(17)), ("2", time(12), time(20))):
        h = Horario.objects.filter(clave_plan=clave).order_by("id").first()
        if not h or Horario.objects.filter(corto_de=h).exists():
            continue
        nombre = f"{h.nombre[:45]} (1 h menos)"
        if Horario.objects.filter(nombre=nombre).exists():
            nombre = f"{nombre} J-V"
        Horario.objects.create(nombre=nombre, entrada=entrada, salida=salida, comida_inicio=h.comida_inicio,
                               clave_plan=libres.pop(0), corto_de=h)
        v = Ventana.objects.filter(dias="LV", hora_entrada=h.entrada).first()
        if v:  # quien entra a las 12 toma sus descansos a las mismas horas que quien entra a las 11
            Ventana.objects.get_or_create(dias="LV", hora_entrada=entrada, defaults={
                "desc1_desde": v.desc1_desde, "desc1_hasta": v.desc1_hasta,
                "desc2_desde": v.desc2_desde, "desc2_hasta": v.desc2_hasta})


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0090_horario_corto_de")]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
