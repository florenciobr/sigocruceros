FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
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
# Ajustes en gunicorn.conf.py (un proceso, 12 hilos y las tareas automáticas)
CMD ["gunicorn", "config.wsgi:application"]
