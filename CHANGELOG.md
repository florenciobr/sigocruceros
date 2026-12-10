# Historial de versiones

## 2.0.0 · diciembre de 2026 — SIGO Laboral

Primera versión bajo la marca **SIGO Laboral**, en su propia instancia para cruceros.com
(`cruceros.sigolaboral.com`).

### Marca y producto
- Marca **SIGO Laboral · Registro de jornada y control de personal** en accesos, títulos, correos, app instalable y
  pie de página; nuevo ícono del producto.
- Los datos de la empresa (nombre, dominio de correo, logotipo, colores) salen de **Ajustes → Mi negocio**; ya no
  están fijos en el código.

### Migración y continuidad
- **Restaurar un respaldo** desde la pantalla (Ajustes → Respaldos): copia exacta de otra instancia, en una sola
  transacción, con verificación de datos cifrados y resumen al terminar. También por terminal:
  `manage.py restaurar_respaldo`.
- Respaldos diarios con el nombre `sigo-AAAA-MM-DD.sql.gz` (se siguen reconociendo los `sici-*` anteriores).

### Base funcional (heredada de la versión 1.x)
Registro de jornada con lector facial y computadora, horarios de descanso por turno, pausas con motivo, planning,
asistencia del mes, incidencias y art. 47, bonos, vacaciones con adelanto, expediente laboral cifrado, puntos de
venta, comedor, panel de Dirección, bitácora y Mi negocio.
