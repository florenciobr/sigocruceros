from django.db import migrations, models


def copiar(apps, schema_editor):
    MenuDia = apps.get_model("asistencia", "MenuDia")
    PedidoComida = apps.get_model("asistencia", "PedidoComida")
    menus = {m.fecha: m for m in MenuDia.objects.all()}
    for p in PedidoComida.objects.filter(platillo=""):
        m = menus.get(p.fecha)
        if m:
            p.platillo = m.platillo_1
            p.guarnicion1 = m.guarnicion_1
            p.guarnicion2 = m.guarnicion_2
            p.save(update_fields=["platillo", "guarnicion1", "guarnicion2"])


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0007_comedor_nomina")]
    operations = [
        migrations.RenameField("menudia", "platillo", "platillo_1"),
        migrations.RenameField("menudia", "guarnicion1", "guarnicion_1"),
        migrations.RenameField("menudia", "guarnicion2", "guarnicion_2"),
        migrations.AlterField("menudia", "platillo_1", models.CharField("platillo opción 1", max_length=150)),
        migrations.AlterField("menudia", "guarnicion_1", models.CharField("guarnición opción 1", max_length=150, blank=True)),
        migrations.AlterField("menudia", "guarnicion_2", models.CharField("guarnición opción 2", max_length=150, blank=True)),
        migrations.AddField("menudia", "platillo_2", models.CharField("platillo opción 2", max_length=150, blank=True, default=""), preserve_default=False),
        migrations.AddField("menudia", "platillo_3", models.CharField("platillo opción 3", max_length=150, blank=True, default=""), preserve_default=False),
        migrations.AddField("menudia", "guarnicion_3", models.CharField("guarnición opción 3", max_length=150, blank=True, default=""), preserve_default=False),
        migrations.AddField("pedidocomida", "platillo", models.CharField(max_length=150, blank=True, default=""), preserve_default=False),
        migrations.AddField("pedidocomida", "guarnicion1", models.CharField("guarnición 1", max_length=150, blank=True, default=""), preserve_default=False),
        migrations.AddField("pedidocomida", "guarnicion2", models.CharField("guarnición 2", max_length=150, blank=True, default=""), preserve_default=False),
        migrations.RunPython(copiar, migrations.RunPython.noop),
    ]
