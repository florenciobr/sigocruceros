"""Menú del comedor: lunes 4 a viernes 8 de enero de 2027."""

from datetime import date

from django.db import migrations

MENU = {
    date(2027, 1, 4): (
        ["Pozole blanco de pollo (G: tacos dorados de papa y arroz)", "Guisado de cerdo con calabacitas",
         "Enmoladas de papa con coliflor (crema y queso)"],
        ["Arroz al perejil", "Frijoles de la olla", "Ensalada de jícama y naranja dulce (con Tajín)"],
    ),
    date(2027, 1, 5): (
        ["Pollo al pastor", "Burritos de carne asada", "Tostadas de papa y vegetales (crema, lechuga y queso)"],
        ["Papas salteadas al ajillo", "Arroz a la mexicana", "Ensalada de lechuga y tomate"],
    ),
    date(2027, 1, 6): (
        ["Espagueti a la boloñesa (G: pan)", "Pollo zarandeado con vegetales", "Enchiladas rojas de queso"],
        ["Arroz blanco", "Zanahorias cocidas en caldo de pollo", "Ensalada mixta"],
    ),
    date(2027, 1, 7): (
        ["Pozole rojo (G: tacos de papa)", "Pollo a la plancha con vegetales sazón oriental", "Chile relleno de queso"],
        ["Arroz al cilantro", "Papa gajo", "Ensalada de nopales y tomate"],
    ),
    date(2027, 1, 8): (
        ["Taquitos de los viernes: Pescado al ajillo", "Pollo a la hawaiana", "Croquetas de papa (salsa roja)"],
        ["Arroz frito", "Frijoles «veneno»", "Ensalada americana"],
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
    dependencies = [("asistencia", "0093_conexion")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
