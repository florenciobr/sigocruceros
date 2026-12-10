#!/bin/sh
set -e

# Espera a que la base de datos acepte conexiones
python - <<'PY'
import os, sys, time
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.db import connection
for i in range(60):
    try:
        connection.ensure_connection()
        break
    except Exception as e:
        print("Esperando la base de datos...", e)
        time.sleep(2)
else:
    sys.exit("La base de datos no respondió")
PY

python manage.py migrate --noinput
python manage.py createcachetable

# Crea el usuario administrador de RH la primera vez (si se definieron las variables)
if [ -n "$ADMIN_EMAIL" ] && [ -n "$ADMIN_PASSWORD" ]; then
  python manage.py crear_admin
fi

# Tareas automáticas (cierre diario de puntos a las 9 PM) en segundo plano
( while true; do python manage.py programador || true; sleep 30; done ) &

exec "$@"
