from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Muestra la llave de cifrado en uso, para guardarla como CIFRADO_LLAVE antes de cambiar SECRET_KEY."

    def handle(self, *args, **opts):
        from django.conf import settings

        from asistencia.cifrado import llave_derivada

        if settings.CIFRADO_LLAVE:
            self.stdout.write("CIFRADO_LLAVE ya está definida en las variables de entorno.")
        else:
            self.stdout.write(f"CIFRADO_LLAVE={llave_derivada()}")
