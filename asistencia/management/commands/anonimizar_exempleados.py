"""Supresión de datos de exempleados vencido el plazo de conservación (aviso de privacidad).

Por defecto solo MUESTRA a quién afectaría. Con --aplicar borra RFC, CURP, NSS, banco, CLABE, sueldos, correo
personal, fecha de nacimiento e INFONAVIT. Las checadas y la bitácora se conservan con el nombre.
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Suprime datos sensibles de exempleados dados de baja hace más de N años (por defecto 5)."

    def add_arguments(self, parser):
        parser.add_argument("--anios", type=int, default=5)
        parser.add_argument("--aplicar", action="store_true")

    def handle(self, *args, **o):
        from asistencia.models import Conexion, Empleado, FotoEmpleado

        limite = timezone.localdate() - timedelta(days=365 * o["anios"])
        qs = Empleado.objects.filter(activo=False, fecha_baja__lt=limite)
        for e in qs:
            self.stdout.write(f"{e.numero} {e.nombre_completo or e.nombre} · baja {e.fecha_baja:%d/%m/%Y}")
            if o["aplicar"]:
                for c in ("rfc", "curp", "nss", "banco", "numero_cuenta", "correo_personal", "infonavit", "regimen_fiscal"):
                    setattr(e, c, "")
                e.sueldo_diario = e.sueldo_mensual = e.fecha_nacimiento = None
                e.tiene_foto = False
                FotoEmpleado.objects.filter(empleado=e).delete()
                Conexion.objects.filter(usuario=e.usuario_id).delete()
                e.save()
        self.stdout.write(f"{qs.count()} exempleado(s) {'anonimizados' if o['aplicar'] else 'por anonimizar (usa --aplicar)'}.")
