#!/bin/sh
set -e

# Espera la base, migra, crea la caché y el administrador (la primera vez)
python manage.py preparar

exec "$@"
