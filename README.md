<p align="center">
  <img src="asistencia/static/asistencia/sigo-icono.png" width="88" alt="SIGO Laboral">
</p>

<h1 align="center">SIGO Laboral</h1>
<p align="center"><b>Registro de jornada y control de personal</b><br>
Instancia de <b>cruceros.com</b> · <a href="https://cruceros.sigolaboral.com">cruceros.sigolaboral.com</a></p>

<p align="center">
  <img alt="Versión" src="https://img.shields.io/badge/versión-2.0.0-201D48">
  <img alt="Django" src="https://img.shields.io/badge/Django-5.2%20LTS-204A92">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-16-204A92">
  <img alt="Licencia" src="https://img.shields.io/badge/licencia-propietaria-555">
</p>

---

## Qué es

SIGO Laboral registra la jornada de cada trabajador como lo exige el **artículo 132, fracción XXXIV, de la Ley
Federal del Trabajo** (registro electrónico obligatorio desde el 1 de enero de 2027): entrada, salida y comida por
reconocimiento facial; descansos y pausas desde la computadora de la oficina. Calcula retardos, faltas y bonos,
controla vacaciones e incidencias con sus justificantes, guarda el expediente laboral de cada empleado y entrega
reportes listos para la nómina y para una inspección de la STPS.

Este repositorio es la **instancia privada de cruceros.com**. Cada empresa cliente tiene su propia instancia,
base de datos y llave de cifrado, en su subdominio de `sigolaboral.com`.

## Módulos

| Área | Qué incluye |
|---|---|
| **Registro de jornada** | Lector facial Dahua (entrada, comida, salida) · descansos en horarios por turno · pausas con motivo (WC, llamada, otro) · código de verificación por correo · solo desde la red de la oficina |
| **Planning y horarios** | Turnos por semana · horarios de descanso por turno · cambios de horario · días libres y festivos (OHW) |
| **Asistencia** | Asistencia del mes · tiempos del mes · ausencias automáticas · conflictos Dahua/computadora |
| **Incidencias** | Faltas y ausencias justificadas con justificante · alerta del art. 47 fr. X (más de 3 faltas en 30 días) |
| **Bonos** | Puntualidad y despensa automáticos · cada trabajador ve cómo va |
| **Vacaciones** | Saldos por antigüedad (LFT 2023) · adelanto desde los 6 meses · solicitudes y aprobación |
| **Personal** | Expediente laboral cifrado (PDF/imagen) · historial de bajas · aviso de privacidad y aceptaciones |
| **Operación** | Puntos de venta · comedor y rondín · tablero de pausas para supervisión |
| **Dirección** | Panel ejecutivo · resumen semanal por correo · bitácora inalterable · respaldos diarios |
| **Mi negocio** | Datos fiscales · logotipo · paletas de color por mes · familias y estilos de íconos |

## Arquitectura

```
Traefik (Dokploy, HTTPS) ──► web: Django 5.2 + Gunicorn (gthread) + WhiteNoise
                                   │
                                   ├──► db: PostgreSQL 16 (volumen sigo-db)
                                   └──► respaldos: pg_dump diario 23:30 (volumen sigo-respaldos)
```

- **Datos sensibles cifrados en reposo** (RFC, CURP, NSS, CLABE y documentos) con Fernet.
- **Bitácora** de cada cambio, protegida contra edición en la base de datos.
- **Sesiones**: 12 h para el personal; 30 min de inactividad para administración, RH, Contabilidad, Dirección y supervisión.

## Despliegue

La guía completa está en **[docs/DESPLIEGUE.md](docs/DESPLIEGUE.md)**. La migración de los datos del sistema
anterior está en **[docs/MIGRACION.md](docs/MIGRACION.md)**.

Resumen: en Dokploy, proyecto **sigocruceros** → servicio *Docker Compose* con este repositorio → variables de
`.env.example` → dominio `cruceros.sigolaboral.com` (servicio `web`, puerto `8000`, HTTPS) → **Deploy**.

## Desarrollo

```bash
pip install -r requirements.txt
DEBUG=1 python manage.py migrate
DEBUG=1 python manage.py test asistencia     # ~200 pruebas automáticas
DEBUG=1 python manage.py runserver
```

Cada `push` corre las pruebas, revisa que no falten migraciones y audita las dependencias
(`.github/workflows/pruebas.yml`).

## Operación

| Tarea | Dónde |
|---|---|
| Descargar respaldos | Ajustes → Respaldos |
| Restaurar un respaldo | Ajustes → Respaldos → Restaurar (instancia nueva o `PERMITIR_RESTAURAR=1`) |
| Cambiar marca, colores, íconos | Ajustes → Mi negocio |
| Reglas (tolerancias, bonos, sesiones) | Ajustes → Configuración |
| Historial de cambios | Ajustes → Bitácora · [CHANGELOG.md](CHANGELOG.md) |

## Licencia

Software propietario. © 2026 Florencio Balderas. Todos los derechos reservados. Ver [LICENSE](LICENSE).
