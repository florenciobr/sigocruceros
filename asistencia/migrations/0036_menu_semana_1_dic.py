"""Menú del comedor: martes 1 a viernes 4 de diciembre de 2026."""

from datetime import date

from django.db import migrations

MENU = {
    date(2026, 12, 1): (
        ["Chicharrón con carne en salsa verde", "Flautas de pollo", "Quesadillas con champiñón y rajas"],
        ["Arroz frito", "Frijoles bayos refritos", "Ensalada mixta"],
    ),
    date(2026, 12, 2): (
        ["Pasta fusilli al pesto con pechuga de pollo (G: Pan)", "Milanesa de cerdo", "Tortitas de papa con brócoli (salsa roja)"],
        ["Arroz con verduras", "Frijoles de la olla", "Ensalada de betabel con jícama, piña y yogur"],
    ),
    date(2026, 12, 3): (
        ["Pozole rojo (G: tacos de papa)", "Pollo con marinado ligero de la casa y vegetales", "Papa al gratín vegetariana"],
        ["Arroz blanco con platanitos", "Frijoles charros", "Ensalada de zanahorias y elotes"],
    ),
    date(2026, 12, 4): (
        ["Taquitos de los viernes: Carnitas estilo Michoacán", "Fajitas de pollo", "Espagueti blanco con vegetales (G: Pan)"],
        ["Frijoles enteros sazonados con tocino", "Arroz canario", "Ensalada de col con vinagreta de la casa"],
    ),
}


def cargar(apps, schema_editor):
    MenuDia = apps.get_model("asistencia", "MenuDia")
    for f, (pl, gu) in MENU.items():
        MenuDia.objects.update_or_create(fecha=f, defaults={
            "platillo_1": pl[0], "platillo_2": pl[1], "platillo_3": pl[2],
            "guarnicion_1": gu[0], "guarnicion_2": gu[1], "guarnicion_3": gu[2],
        })


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0035_cambio_horario")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
