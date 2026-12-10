"""Restaurar un respaldo completo de la base (archivo .sql o .sql.gz de pg_dump en formato texto).

Se usa para arrancar una instancia nueva con los datos de otra (p. ej. al pasar de asistencia.iconectando.com a
cruceros.sigolaboral.com) o para volver a un respaldo. Reemplaza TODA la base: usuarios, empleados, checadas,
incidencias, documentos… y al final aplica las migraciones que falten.

Lo hace sin `psql`: lee el respaldo y lo ejecuta con la misma conexión de Django (sentencias y bloques COPY),
todo dentro de una sola transacción: si algo falla, la base queda exactamente como estaba.
"""

from __future__ import annotations

import gzip
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from django.db import connection


@dataclass
class Estado:
    fase: str = "esperando"  # esperando | restaurando | migrando | verificando | listo | error
    mensaje: str = ""
    tablas: int = 0
    filas: int = 0
    inicio: float = field(default_factory=time.time)
    fin: float | None = None
    avisos: list = field(default_factory=list)
    resumen: dict = field(default_factory=dict)


def _guardar(estado: Estado, ruta: Path | None):
    if ruta:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(estado), ensure_ascii=False))
        tmp.replace(ruta)


def leer_estado(ruta: Path) -> dict | None:
    try:
        return json.loads(ruta.read_text())
    except (OSError, ValueError):
        return None


def _abrir(archivo: Path):
    with open(archivo, "rb") as f:
        gz = f.read(2) == b"\x1f\x8b"
    return gzip.open(archivo, "rt", encoding="utf-8") if gz else open(archivo, encoding="utf-8")


def es_respaldo_valido(archivo: Path) -> bool:
    """Revisa el encabezado: debe ser un pg_dump en formato texto."""
    try:
        with _abrir(archivo) as f:
            inicio = "".join(f.readline() for _ in range(15))
    except (OSError, UnicodeDecodeError, EOFError):
        return False
    return "PostgreSQL database dump" in inicio


def restaurar(archivo: Path, ruta_estado: Path | None = None) -> Estado:
    from django.core.management import call_command

    est = Estado(fase="restaurando", mensaje="Leyendo el respaldo…")
    _guardar(est, ruta_estado)
    try:
        if connection.vendor != "postgresql":
            raise RuntimeError("La restauración solo funciona con PostgreSQL.")
        connection.ensure_connection()
        conn = connection.connection
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("DROP SCHEMA public CASCADE")
            cur.execute("CREATE SCHEMA public")
            sentencia: list[str] = []
            en_dolar = False  # dentro del cuerpo $$ … $$ de una función
            with _abrir(archivo) as f:
                for linea in f:
                    if not sentencia and (linea.startswith("--") or linea.startswith("\\") or not linea.strip()):
                        continue  # comentarios y comandos de psql (\connect, \restrict…)
                    sentencia.append(linea)
                    if linea.count("$$") % 2:
                        en_dolar = not en_dolar
                    if en_dolar or not linea.rstrip().endswith(";"):
                        continue
                    sql = "".join(sentencia).strip()
                    sentencia = []
                    if sql.startswith("COPY ") and sql.rstrip(";").rstrip().endswith("FROM stdin"):
                        with cur.copy(sql.rstrip(";")) as cp:
                            for dato in f:
                                if dato == "\\.\n" or dato == "\\.":
                                    break
                                cp.write(dato)
                                est.filas += 1
                        est.tablas += 1
                        if est.tablas % 10 == 0:
                            est.mensaje = f"{est.tablas} tablas y {est.filas:,} registros copiados…"
                            _guardar(est, ruta_estado)
                    elif sql.startswith("SELECT pg_catalog.set_config('search_path'"):
                        continue  # se deja el search_path normal para el resto de la sesión
                    else:
                        cur.execute(sql)
        connection.close()  # la conexión vieja conoce las tablas anteriores

        est.fase, est.mensaje = "migrando", "Aplicando las actualizaciones del sistema…"
        _guardar(est, ruta_estado)
        call_command("migrate", interactive=False, verbosity=0)
        call_command("createcachetable", verbosity=0)

        est.fase, est.mensaje = "verificando", "Revisando los datos cifrados…"
        _guardar(est, ruta_estado)
        est.resumen, est.avisos = verificar()
        est.fase, est.fin = "listo", time.time()
        est.mensaje = (f"Listo: {est.tablas} tablas y {est.filas:,} registros restaurados en "
                       f"{int(est.fin - est.inicio)} s.")
    except Exception as e:  # noqa: BLE001
        est.fase, est.fin, est.mensaje = "error", time.time(), f"No se restauró nada: {e}"
    _guardar(est, ruta_estado)
    return est


def verificar() -> tuple[dict, list[str]]:
    """Cuenta lo principal y prueba que los datos cifrados se puedan leer con la llave de esta instancia."""
    from cryptography.fernet import InvalidToken

    from ..models import (CodigoDia, Configuracion, DocumentoEmpleado, Empleado, Marcaje, SolicitudVacaciones)
    from .expediente import contenido

    resumen = {
        "Empleados activos": Empleado.objects.filter(activo=True).count(),
        "Empleados dados de baja": Empleado.objects.filter(activo=False).count(),
        "Checadas": Marcaje.objects.count(),
        "Códigos e incidencias": CodigoDia.objects.count(),
        "Solicitudes de vacaciones": SolicitudVacaciones.objects.count(),
        "Documentos de expediente": DocumentoEmpleado.objects.count(),
        "Empresa": Configuracion.get().nombre_empresa or "—",
    }
    avisos = []
    try:
        for e in Empleado.objects.exclude(rfc="").exclude(rfc__isnull=True)[:5]:
            _ = e.rfc  # se descifra al leer
        doc = DocumentoEmpleado.objects.first()
        if doc:
            contenido(doc)
    except (InvalidToken, ValueError):
        avisos.append("Los datos cifrados (RFC, CURP, NSS, cuenta y documentos) NO se pueden leer con la llave de "
                      "esta instancia. Copia en Dokploy el mismo SECRET_KEY (o CIFRADO_LLAVE) del sistema anterior y "
                      "vuelve a desplegar.")
    return resumen, avisos
