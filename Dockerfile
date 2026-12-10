FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=America/Cancun

RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN SECRET_KEY=build python manage.py collectstatic --noinput && chmod +x entrypoint.sh && chown -R app:app /app

USER app
EXPOSE 8000
ENTRYPOINT ["./entrypoint.sh"]
# 3 procesos x 8 hilos: el envío del código por correo (espera de red) ya no bloquea a los demás a la hora de entrada
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--worker-class", "gthread", "--threads", "8", "--timeout", "60", "--keep-alive", "5", "--access-logfile", "-"]
