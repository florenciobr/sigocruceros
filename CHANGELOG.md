# Historial de versiones

## 2.2.0 · 11 de diciembre de 2026 — Logotipo final, paleta índigo y modo oscuro

- **Logotipo final** (índigo y azul, «Gestión que fortalece tu empresa»). Isotipo: la «O» con el reloj, en vector,
  para favicon, ícono de la app (iPhone y Android) y pie de página.
- **Paleta tomada del logotipo**: índigo `#1F1D47` (títulos, menú), índigo medio `#363667` (paneles), azul `#1A4A91`
  (botones y enlaces), azul claro `#3A6EBC` (íconos y detalles), texto `#1C1B3A`, gris índigo `#555A77`,
  bordes `#DDE1EC`, fondo `#F4F5FA`. Migración 0074 la aplica en la configuración.
- **Logotipos alineados** en la barra lateral: SIGO y el de la empresa centrados y del mismo ancho.
- **Modo claro, oscuro o como el dispositivo**, por persona: en el menú lateral (computadora) y en «Más» (celular).
  Se guarda en la ficha del empleado, así lo sigue en cualquier equipo. Versión del logotipo para fondo oscuro.

## 2.1.0 · 10 de diciembre de 2026 — Nueva identidad y paleta SIGO

- **Logotipo e isotipo nuevos** (versión facetada) con el lema «Gestión que fortalece tu empresa».
- **Isotipo plano en vector** para tamaños chicos (favicon, pie de página), donde las facetas no se distinguen.
- Ícono de la app (iPhone y Android, con versión *maskable*) con el isotipo sobre fondo blanco.
- **Paleta SIGO Laboral como colores del sistema**: azul marino `#062B40` (títulos, menú), azul petróleo `#18475B`
  (paneles), turquesa oscuro `#007F75` (botones y enlaces), turquesa `#009E91` (íconos y detalles), gris pizarra
  `#465D6B` (texto secundario), gris suave `#DCE5EA` (bordes) y gris azulado `#F3F6F8` (fondos).
  Se agregaron `#006A62` (hover de botones), `#2EC4B6` (acentos sobre azul marino) y `#E6F4F2` (opción activa).
- La paleta SIGO es la predeterminada en Mi negocio; la de cruceros.com y las de temporada siguen disponibles.
- Crédito del sistema: **iconectando**, empresa que desarrolla SIGO Laboral.

## 2.0.1 · 10 de diciembre de 2026 — Identidad visual

- **Logotipo oficial de SIGO Laboral** («Gestión de personal y jornada») como logotipo principal en la entrada,
  contraseña nueva, instalar la app, el menú lateral, el encabezado del celular y el pie de página.
- En la entrada, debajo del logotipo, el nombre de la empresa en texto (cruceros.com).
- Ya dentro, el logotipo de la empresa acompaña al de SIGO en una tarjeta del menú (con los íconos de temporada).
- **Isotipo** (el reloj de la «O») en vector: favicon (SVG y PNG), ícono de la app en iPhone y Android
  (incluye versión *maskable*) y pantalla de carga en azul marino de la marca.
- Colores fijos de la marca: azul marino `#03273B` y verde `#008676`. La paleta del mes de cada empresa
  (Mi negocio) se sigue aplicando al contenido.
- Descriptor del producto: «Gestión de personal y jornada».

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
