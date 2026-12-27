"""Servidor web de SIGO: un proceso con 12 hilos, suficiente para una empresa de 40 personas.

Si algún día hiciera falta más capacidad: WEB_CONCURRENCY=2 en las variables de Dokploy.
"""

import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("WEB_CONCURRENCY") or 1)
worker_class = "gthread"
threads = 12  # el envío de correos (espera de red) no bloquea a los demás a la hora de entrada
preload_app = True  # el código se carga una sola vez
timeout = 60
keepalive = 5
accesslog = "-"


def post_worker_init(worker):
    from asistencia.services.tareas import iniciar

    iniciar()
