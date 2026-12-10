"""Pedidos de comida del martes 1 de diciembre de 2026 (capturados fuera del sistema)."""

from datetime import date

from django.db import migrations

FECHA = date(2026, 12, 1)
CH, FL = "Chicharrón con carne en salsa verde", "Flautas de pollo"
AR, FR, EN = "Arroz frito", "Frijoles bayos refritos", "Ensalada mixta"
PEDIDOS = {
    "felipe": (CH, AR, FR),
    "leonardo": (CH, "", ""),
    "aragon": (CH, AR, ""),
    "david": (CH, FR, EN),
    "selena": (CH, AR, FR),
    "eduardo": (FL, AR, FR),
    "cano": (FL, AR, FR),
    "estefania": (FL, AR, EN),
    "jessica": (FL, AR, AR),
    "liz": (CH, AR, FR),
    "polo": (CH, AR, EN),
    "raul": (FL, AR, EN),
}


def cargar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Pedido = apps.get_model("asistencia", "PedidoComida")
    Cfg = apps.get_model("asistencia", "Configuracion")
    cfg = Cfg.objects.first()
    precio = cfg.comida_precio if cfg else 45
    for nombre, (pl, g1, g2) in PEDIDOS.items():
        e = Empleado.objects.filter(nombre__iexact=nombre, activo=True).first()
        if not e or Pedido.objects.filter(empleado=e, fecha=FECHA, estado="ACTIVO", extra=False).exists():
            continue
        Pedido.objects.create(empleado=e, fecha=FECHA, precio=precio, platillo=pl, guarnicion1=g1, guarnicion2=g2,
                              nota="Capturado por administración (pedido del 1-dic)")


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0036_menu_semana_1_dic")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
