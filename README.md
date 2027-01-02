<p align="center"><img src="asistencia/static/asistencia/sigo-logo-lema.png" width="320" alt="SIGO Laboral · Gestión que fortalece tu empresa"></p>

# SIGO Laboral · instancia cruceros.com

> **Documento único del proyecto.** Aquí está todo lo necesario para operar, entender y cambiar el sistema sin
> leer el código completo: qué hace, reglas de negocio, mapa de archivos, despliegue, datos, marca e historial.
> Cuando se haga un cambio, **se actualiza este archivo** en el mismo commit.

| | |
|---|---|
| Producto | **SIGO Laboral** — Registro de jornada y control de personal · lema «Gestión que fortalece tu empresa» |
| Desarrolla | **iconectando** |
| Cliente | **cruceros.com México** (CRUISELINE MEXICO, S. de R.L.) · ~40 empleados · Cancún |
| Sitio en producción | **https://cruceros.sigolaboral.com** |
| Repositorio | `florenciobr/sigocruceros` (privado, licencia propietaria, rama `main`) |
| Versión | **1.13.2** — versión 1 de producción (auditoría de calidad del 16 de diciembre de 2026) |
| Titular del software | **Florencio Balderas Rosas** (persona física, nombre comercial iconectando), único autor; dueño de sigolaboral.com |
| Sitio de la marca | sigolaboral.com (landing pendiente) |

---

## Índice

1. [Reglas para trabajar en el proyecto](#1-reglas-para-trabajar-en-el-proyecto)
2. [Qué hace el sistema](#2-qué-hace-el-sistema)
3. [Reglas de negocio](#3-reglas-de-negocio)
4. [Roles y menús](#4-roles-y-menús)
5. [Mapa del código](#5-mapa-del-código)
6. [Modelo de datos](#6-modelo-de-datos)
7. [Infraestructura y despliegue](#7-infraestructura-y-despliegue)
8. [Variables de entorno](#8-variables-de-entorno)
9. [Respaldos y restauración](#9-respaldos-y-restauración)
10. [Marca y diseño](#10-marca-y-diseño)
11. [Desarrollo local y pruebas](#11-desarrollo-local-y-pruebas)
12. [Historial de versiones](#12-historial-de-versiones)
13. [Pendientes e ideas](#13-pendientes-e-ideas)
14. [Marco legal y comercial](#14-marco-legal-y-comercial)

---

## 1. Reglas para trabajar en el proyecto

- **Idioma:** todo en español de México (pantallas, mensajes, comentarios, commits y nombres de variables).
- **Desplegar = hacer push a `main`.** Un webhook de GitHub avisa a Dokploy y se publica solo (~2 min). Antes de
  subir: **pruebas en verde** y `makemigrations --check` sin cambios.
- **Commits:** autor `florenciobr <florenciobr@users.noreply.github.com>`. Cuando el cambio lo hace Claude, el
  mensaje termina con las líneas `Co-Authored-By` y `Claude-Session`.
- **Nunca cambiar `SECRET_KEY`** en producción: de él se deriva la llave que cifra RFC, CURP, NSS, CLABE y
  documentos (a menos que exista `CIFRADO_LLAVE`). Si cambia, esos datos ya no se pueden leer.
- **Nunca subir datos reales** de empleados al repositorio (ni en pruebas, ni en migraciones nuevas).
- **No se escriben contraseñas, llaves ni secretos** por parte de Claude: los pega el usuario en Dokploy.
- **Solo modo claro.** El modo oscuro se probó y se retiró en 2.3.0 por decisión del cliente.
- **No existen horas extras** en el sistema.
- **Solo se checa desde la oficina** (IP permitidas). Entrada, salida y comida van por el **Dahua**; desde la PC
  solo descansos y pausas. **Excepción por persona:** `Empleado.marca_jornada_pc` («registra toda su jornada en la
  computadora (remoto)», en la ficha del empleado) permite entrada, comida y salida desde la PC y desde cualquier
  red, siempre con código por correo. Hoy solo **Sergio**. Al desmarcarlo vuelve a checar en el Dahua.
- El **service worker** no guarda en caché páginas con datos privados.
- Cada cambio visible para el usuario: subir `SISTEMA_VERSION` (`config/settings.py`) y agregar una línea al
  [historial](#12-historial-de-versiones).

---

## 2. Qué hace el sistema

Registra la jornada de cada trabajador conforme al **art. 132, fracción XXXIV, LFT** (registro electrónico
obligatorio por etapas según el tamaño de la empresa: de 11 a 50 personas, desde el 1-ene-2030) y, con esos registros, calcula retardos, faltas, bonos, vacaciones e
incidencias. Guarda el expediente laboral cifrado y entrega reportes para nómina e inspección de la STPS.

### 2.1 Registro de jornada

| Momento | Dónde se registra |
|---|---|
| Entrada · salida a comer y regreso · salida | Lector facial **Dahua** (se importa su Excel/CSV) |
| Descanso 1 · descanso 2 | **PC de la oficina** → Jornada → botón |
| Pausas (WC, Llamada personal, Otro + texto) | **PC de la oficina** → Jornada → «Tomar pausa» |

- **Código por correo** para cada marcaje desde la PC (vigencia e intentos configurables).
- **Registros pendientes en Jornada:** cada trabajador ve los días de los últimos 15 sin entrada o sin salida
  (o sin ambas = falta). Solo cuenta días que ya cubre algún Excel del Dahua aplicado (`Importacion.fecha_min/max`;
  el archivo se sube al día siguiente antes de las 9), o hasta ayer para remotos. Omite descansos, vacaciones, días
  libres, asistencia capturada por RH (A/AB/ABC) e incapacidades o justificantes del expediente
  (`services/historial.registros_pendientes`). El aviso pide escribir a planning@cruceros.com o ir con contabilidad.
- **Remotos:** quien tiene `marca_jornada_pc` registra entrada, comida y salida en la PC desde cualquier red
  (`codigos.solo_descansos` y `codigos.red_permitida`). Se ve en Personal (columna «Toda la jornada») y en
  Mi negocio → Privacidad y seguridad.
- **Ventanas de descanso por turno** (`VentanaDescanso`): horarios en que se puede tomar cada descanso.
- **Descanso excedido = retardo** (opción `descanso_cuenta_retardo`).
- Pausas solo dentro del horario de trabajo; el agente **no ve** cuánto lleva, pero se cuenta.
- **Importación Dahua:** se revisa y luego se confirma. Primera checada del día = entrada, última = salida, las
  intermedias = comida según horario. Si llega una checada tarde, el día se recalcula (una falta automática se
  quita sola). Conflictos Dahua/PC se señalan.

### 2.2 Horarios y planning

- Catálogo de horarios (entrada, salida, comida). Tipos por empleado: **Rotativo** (grupo 1/2, alterna cada
  semana), **Fijo**, **Remoto** (elige su horario semanal).
- **Planning mensual:** se importa del Excel de RH (una hoja por mes). Códigos de turno, descanso (D), VAC,
  AUS, OH, incapacidad, permisos. Las bajas no aparecen. Cabe en pantalla sin barra vertical.
- **Cambios de horario / enroques** con motivo y registro.
  **Retardo compartido:** si dos personas intercambian turno y una llega tarde, las dos tienen retardo ese día (mismos
  minutos y gravedad; en su Jornada dice «Retardo compartido…»). No aplica si quien lo recibiría no vino o tiene «A».
  Código: `services/jornada._retardo_compartido`.
- Sábados: horario especial y ventana de comida. Días libres: sábado por productividad, festivos, permisos.

### 2.3 Códigos de asistencia

| Código | Significado | Código | Significado |
|---|---|---|---|
| A | Asistencia | V | Vacaciones |
| AB | Asistencia con retardo | I | Incapacidad IMSS |
| ABC | Retardo > 25 min | ABP | Permiso sin goce |
| AUS | Falta | ABPP | Permiso con goce |
| R | Descanso | OH | Festivo oficial |
| RW | Descanso trabajado | OHW | Festivo trabajado |

### 2.4 Reportes

| Reporte | Contenido |
|---|---|
| **Hoy** (tablero) | Quién llegó, retardos, faltas, línea del día y avisos. |
| **Asistencia del mes** | Matriz empleados × días con códigos y totales. Grande, sin barra vertical; retardos en amarillo solo con color de celda. |
| **Tiempos del mes** | Entradas, descansos, comida y salidas por día. |
| **Historial del empleado** | Día por día y totales (= lo que ve el agente en «Registros»). |
| **Bonos** | Puntualidad y despensa por persona. |
| **Retardos y ausencias** | Por trabajador y periodo: retardos (AB, 11–25 min), súper retardos (ABC, más de 25 min) y ausencias (AUS), con sus días y Excel. No suma descansos excedidos (esos van en Bonos). |
| **Incidencias** | Faltas, ausencias justificadas con documento y conteo **art. 47 fr. X LFT** (>3 faltas en 30 días). |
| **Comedor** | Descuentos por quincena para nómina. |
| **Pausas** | Quién está en pausa (motivo), descanso 1/2, comida y **fin de jornada** (según horario; ej. sale 18:00 → aparece a las 18:01). Supervisoras: solo quién y por qué. Admin y Jorge: además minutos/horas fuera y acumulado. |

**Automatismos** (`services/tareas.py`, cada minuto en un hilo del servidor web; a mano: `manage.py programador`):
- **Planning predeterminado:** el día 20 se carga el mes siguiente (una vez) continuando la secuencia real de cada quien:
  alterna turno 1 y 2 por semana o conserva el suyo; sábados todos los agentes en turno 3 (los demás siguen su secuencia de
  sábados), domingo descanso, festivos de ley OH y vacaciones autorizadas respetadas. Nunca cambia celdas con datos; lo
  editado a mano queda. Código: `services/planning_auto.py`.
- **Generar planning** (botón en Horarios y planning): primero enseña el **planning base** en borrador (todos trabajan los
  sábados, con las semanas anteriores para comparar; ⇄ corrige la secuencia de alguien) y no guarda nada; después pregunta quiénes descansan 2 sábados, quiénes 1 y cuáles (propone un
  reparto parejo); los demás trabajan todos. Rehace lo automático y conserva lo cambiado a mano entre semana; solo días futuros.
- **46 h desde 2027:** quien trabaja el sábado tiene 1 hora menos jueves y viernes de esa semana (9:00–17:00 o 12:00–20:00);
  quien descansa ese sábado, horario normal. Son dos turnos ligados (`Horario.corto_de`) y se ajustan solos al cambiar un
  sábado en el planning, el generador o el Excel (`planning_auto.ajustar_semanas`). El turno 3 (10:00–19:00) no tiene reducción.
- **El AUS automático se quita** al poner asistencia (A, AB, ABC), al registrar la entrada en la computadora, al importar el Dahua
  y en un repaso diario de los últimos 31 días. El AUS escrito a mano no se toca.
- **Ausencias automáticas:** al final del día, quien debía trabajar y no checó → **AUS** en el planning (no toca
  descansos, vacaciones, festivos ni días editados a mano; si después llega la checada, se quita).
- **Cierre diario de puntos** por correo (manual o a hora fija, 9 PM por defecto).
- **Recordatorio del rondín** del comedor y aviso si faltan asignados.
- **Depuración:** reinicia checadas/importaciones de un periodo sin tocar vacaciones, empleados, planning,
  comedor ni puntos.

### 2.5 Bonos

- **Puntualidad** y **despensa** automáticos. En Configuración: retardos permitidos por bono y si una falta quita
  cada bono. Regla vigente: puntualidad se pierde con >3 retardos (de >10 min) en el mes o uno de >25 min;
  despensa con >5 retardos o una falta. Retardos de 1 a 10 min se muestran pero no suman.
- **Mis bonos:** el trabajador ve cómo va y recibe avisos antes de perderlos.

### 2.6 Vacaciones

- Días por antigüedad (LFT 2023): 12, 14, 16, 18, 20 y +2 cada 5 años; **completos en cada aniversario**.
- **Adelanto:** desde los 6 meses de cada año de servicio, hasta la mitad de los días del siguiente aniversario
  (saldo negativo que se descuenta al cumplir).
- Saldos cargados al **07-dic-2026** (migración 0065); desde ahí el sistema lleva la cuenta.
- Solicitud del trabajador → aprobación de RH (contador en el menú). Ajustes manuales con motivo en bitácora.

### 2.7 Personal y expediente

- Altas, bajas, reactivación, contraseña. **Carga masiva por Excel** (plantilla → revisión → resultado).
- **Historial de personal:** hoja «Solicitud de alta de personal» de Contabilidad/Nomilínea; quien no existe se
  guarda como **baja** para conservar su historial.
- **Conexiones** (Personal, administradores y RH): quién está en línea (usó SIGO en los últimos 6 min), última conexión y desde
  dónde: oficina o fuera (según las redes permitidas), dispositivo e IP. Una fila por usuario, sin historial.
- **Enviar contraseñas** (Empleados, solo administrador general): genera y envía contraseña nueva a los marcados, uno por uno
  y con resultado por persona. Nunca a uno mismo, administradores generales, Dirección ni Contabilidad. Si el correo falla,
  conserva la anterior. Muestra último envío y última vez que entró.
- Por empleado: checa asistencia, marca desde PC, marca desde celular (excepción), captura puntos, supervisora,
  equipo, tipo de horario, vista de Dirección.
- **Expediente cifrado** (PDF/imagen) en 4 etapas: identificación, contratación, durante la relación,
  terminación. Marca obligatorios; no pide documentos prohibidos (p. ej. no embarazo).
- **Aviso de privacidad y términos** versionados; cada aceptación queda registrada.

### 2.8 Operación

- **Puntos de venta:** captura diaria (agente: lo suyo, mes en curso hasta hoy; supervisora: su equipo; admin:
  cualquier mes), RESA y TOTAL, metas por agente y meta global, importación del reporte diario en Excel,
  plantilla mensual, cierre diario por correo. Todas las columnas (contratos, cabinas, AD, etapa 4 y
  puntos) aceptan decimales, p. ej. 0.5, en la captura y en la importación del Excel; BK y Reports/AD del cierre también.
  **Temporalmente deshabilitado para agentes:** «Puntos» no aparece en Mi desempeño mientras esté apagada la opción
  «los agentes ven Puntos en Mi desempeño» (Mi negocio → Configuración). Supervisoras y admins siguen igual.
- **Buscador del menú lateral** (debajo del logo de la empresa; atajo Ctrl/⌘+K o «/»): busca sin importar acentos
  entre las páginas del menú de cada quien y, para RH, atajos (reporte de bonos, importar, configuración…) y
  empleados por nombre, nombre completo o número (con accesos a su ficha, vacaciones e historial). Flechas y Enter.
  Código: `views_buscar.py`, `static/asistencia/buscar.js`.
- **Horario alterno** (ficha del empleado): una segunda hora de entrada válida (p. ej. Florencio 8:30–13:30 o
  9:00–14:00). Cada día se evalúa con el que le deja menos minutos tarde contando la tolerancia (si empata, el de
  siempre); sin checada aún, el de siempre; no aplica en días con cambio de turno. `jornada._con_horario_alterno`.
- **Días de descanso obligatorio** (art. 74 LFT: 1 ene, 1er lunes de feb, 3er lunes de mar, 1 may, 16 sep, 3er lunes
  de nov, 25 dic y 1 oct cada 6 años desde 2030) más los que se agreguen en Configuración («otros días sin comedor ni
  rondín», uno por línea: «24/12/2026 Nochebuena»). Esos días no hay comedor (no se puede pedir, el menú y Mi comida
  no los muestran, la hora límite salta ese día) ni rondín (no se asigna ni se avisa que falta). Pedidos que hubieran
  quedado ese día se cancelan sin descontar. Código: `services/festivos.py`.
- **Vacaciones por día:** el agente elige los días en un calendario (clic para uno, arrastrar para varios seguidos;
  solo laborables, desde hoy y no pedidos antes). Se guarda **un registro por día** (mismo `lote`), validando el
  saldo día por día. En RH cada solicitud se ve como una tarjeta con sus días y casillas: «Aprobar marcados» o
  «Rechazar marcados» (el resto sigue en espera); un solo correo por acción. Código: `vacaciones.solicitar_dias`,
  `resolver_varias`, `static/asistencia/vac_calendario.js`.
- **Animaciones:** solo las útiles: el indicador de carga de los botones. Las demás se retiraron en 1.7.0 y 1.7.1 para que las páginas consuman menos.
- **Foto del trabajador:** RH la toma con la cámara (webcam de la PC o cámara del celular) o la sube desde la ficha
  del empleado; el trabajador sube o se toma la suya en **Mi foto** (desde su Jornada). Se guarda recortada cuadrada a
  320 px en `FotoEmpleado` (tabla aparte; `Empleado.tiene_foto` y `foto_version`). Miniatura en Hoy y en su panel;
  sin foto, ícono genérico (`static/asistencia/avatar.svg`). La ven RH, supervisoras, Contabilidad y el propio
  trabajador. Se borra al anonimizar exempleados. Código: `services/fotos.py`, `views_fotos.py`, `{% avatar %}`.
- **Gastos** (Operación → Gastos, solo RH/admin): fondo por periodo (por omisión el mes, $4,000 o el monto del
  periodo anterior; se crea solo al entrar y se puede editar o crear otro sin cruzar fechas). KPIs asignado / gastado /
  saldo. Cada gasto: concepto, fecha (hoy por omisión, editable), monto y comprobante opcional (foto → JPEG de 1600 px
  guardado en la base, o PDF). Informes por periodo o fechas libres: **Informe de gastos** (PDF o Excel, como la hoja
  «INFORME DE GASTOS»: Inicio/Saldo/Gastos y una tabla por semana lunes–sábado con conceptos, total por día y por semana)
  y **Comprobantes** (PDF con concepto, fecha, monto e imagen). Código: `services/gastos.py`, `views_gastos.py`.
- **Mínimo del comedor** (Configuración: `comida_minimo` = 10, aplica desde las comidas del 18-dic-2026): el agente ve
  en cada día «X de 10 comidas pedidas» y, si faltan, «Aún no se puede pedir al comedor». Cuentan también las extra.
  Si a la hora límite no se juntan, los pedidos de ese día se cancelan solos (nota «No se juntó el mínimo…»): no se
  piden ni se descuentan en nómina. Lo revisa el programador cada minuto y también las pantallas del comedor
  (`services/comedor.cerrar_sin_minimo`, `minimos`). El PDF del comedor avisa si aún no se junta.
  La revisión del mínimo se hace **una sola vez** por día, a su hora límite (`RevisionMinimoComida`): lo que el
  administrador, Contabilidad o Dirección (Jorge) registren después ya no se cancela, incluidas comidas extra. En
  Pedidos del día, «Reactivar pedidos cancelados por el mínimo» los vuelve a activar si se decide pedir de todos modos.
- **Editar un pedido de comida** (Pedidos del día o Anotar por semana → «Editar»; administrador, Contabilidad y Dirección,
  también fuera de horario): cambia platillo, guarniciones y nota de una comida normal o extra sin cambiar el precio, o
  «Ya no quiere comida» para cancelarla. Queda en la bitácora. Código: `services/comedor.editar`.
- **Comedor:** menú semanal, pedidos con hora límite y anticipación, precio normal/extra, pedidos por otra
  persona, descuento por quincena. **Excel semanal «COMIDAS»** (Menú semanal o Pedidos del día → «Descargar comidas
  de la semana»): mismo formato que la hoja del comedor — franja con el menú de cada día, mes, LUNES–VIERNES, fecha,
  PLATO / GUARNICION 1 / GUARNICION 2, una fila por persona con lo que pidió (nombre con el color de su equipo; gris
  si no tiene), listas desplegables con el menú del día, extras al final y hoja «Resumen» con conteos.
  Código: `services/comedor_excel.py`, vista `comidas_semana_excel`.
  **PDF para el comedor** (Pedidos del día → «PDF para el comedor», o Reporte → «Descargar PDF»): hoja carta por día,
  solo quienes pidieron — franja con día y fecha, NOMBRE / PLATO / GUARNICIÓN 1 / GUARNICIÓN 2, TOTAL COMIDAS y conteo
  de platillos y guarniciones. Código: `services/comedor.pdf_comedor` (reportlab).
- **Rondín del comedor:** asignación por día, recordatorio y aviso. **No se puede asignar** a quien ese día
  descansa, está de vacaciones (planeación, días libres o solicitud aprobada), tiene permiso, incapacidad,
  festivo o suspensión: en la lista aparece en gris con el motivo y, si se intenta, se rechaza ese día con un mensaje
  para elegir a otra persona (`services/rondin.no_disponibles`).

### 2.9 Dirección (Jorge)

Panel con ventas, **cumplimiento de jornada vs. tope legal** (48 h en 2026 → 46 en 2027 → 44 en 2028 → 42 en
2029 → 40 desde 2030), tendencia, cobertura y vacaciones. Resumen por correo con un botón.

### 2.10 Mi negocio (por empresa)

Datos fiscales (razón social, RFC, domicilios, responsable de RH), logotipo de la empresa, paleta (SIGO Laboral por
defecto, Azul institucional de cruceros.com o personalizada), estilo de los íconos (un solo
juego: Lucide), mensaje de entrada y frase del día.

### 2.11 Seguridad

Cifrado en reposo (Fernet) de datos sensibles y documentos · bitácora protegida contra edición · sesiones de 12 h
(personal) y **30 min de inactividad** (admin, RH, Contabilidad, Dirección, supervisoras) · marcaje solo por IP de
oficina + código · contraseña nueva obligatoria en el primer acceso · PWA instalable sin caché de datos privados.
«Olvidé mi contraseña» envía un **enlace de un solo uso (24 h)**; la contraseña no cambia hasta abrirlo y presionar el
botón (nadie puede bloquear a otra persona solo con saber su correo). Excel subidos se leen con `defusedxml`. Datos
inesperados en formularios o direcciones (ids no numéricos, fechas imposibles) responden 404 o un aviso, nunca error 500
(`utils.entero`, `utils.objeto_o_404`). Páginas de error propias: 400, 403, 404, 500 y CSRF. `manage.py check --deploy`
avisa si SECRET_KEY es la de desarrollo (`asistencia/checks.py`).

---

## 3. Reglas de negocio

Resumen de las decisiones que el código ya aplica (útil antes de tocar cálculos):

- Tolerancias, retardo grave (25 min), tolerancia de pausa y de salida: **Configuración**.
- Retardo de 1–10 min: visible, no suma para bonos.
- Descanso excedido cuenta como retardo (si la opción está activa).
- Las pausas no se muestran al agente; sí a supervisión (sin tiempos) y a admin/Dirección (con tiempos).
- Ausencia automática nunca sobrescribe un día editado a mano.
- Vacaciones: días completos en el aniversario; adelanto máximo 50 % desde el mes 6 del año de servicio.
- No hay horas extras; el reporte de Dirección compara contra el tope semanal legal.
- Un teléfono no puede marcar (aunque use «modo escritorio»), salvo excepción `marca_celular`.

---

## 4. Roles y menús

| Rol | Cómo se define | Ve |
|---|---|---|
| **Agente** | Empleado con usuario | Mi día (Jornada, Planning, Comida) · Mi desempeño (Bonos, Registros, Puntos) · Solicitudes (Vacaciones) |
| **Supervisora** | `es_supervisora` | Lo del agente + **Mi equipo** (Puntos del equipo, Pausas sin tiempos) |
| **Corrige puntos** | `gestiona_puntos` | Corrige puntos como supervisora, conserva sus puntos |
| **RH / Admin** | `is_staff` | Hoy, Reportes, Operación, Personal, Permisos, Ajustes |
| **Administrador general** | `is_superuser` (Florencio) | Todo + tiempos de pausas + restaurar respaldos |
| **Dirección** | `vista_direccion` (Jorge) | Panel de Dirección, tiempos de pausas, respaldos, bitácora, documentos |
| **Contabilidad** | grupo Contabilidad | Asistencia, empleados, vacaciones, comedor, descuentos, rondín |
| **No checa** | `checa_asistencia=False` | Solo «Pedir comida» |

Menús: `asistencia/navegacion.py` (lateral en computadora; inferior de 4 + «Más» en celular).
En el celular, RH/Admin tiene **Hoy · Operación · Mi día · Personal · Más** (sin ficha que cheque: Reportes en vez de
Mi día), las supervisoras **Jornada · Mi equipo · Planning · Comida · Más** y Dirección **Dirección · Reportes · Personal ·
Gastos · Más**; cada sección abre la lista de sus páginas (`/seccion/<clave>/`) y «Más» muestra el resto. El círculo de arriba
abre **Mi cuenta** (`/cuenta/`): foto, contraseña, instalar la app y salir.

---

## 5. Mapa del código

```
config/            settings.py (marca, versión, seguridad, correo), urls.py (todas las rutas), wsgi.py
asistencia/
  models.py        todos los modelos (ver §6)
  navegacion.py    menús por rol e íconos
  context.py       variables globales de plantillas (marca, empresa, logo, paleta, menú, frase)
  middleware.py    EncabezadosSeguridad · UsuarioActual · SesionInactiva · AceptacionDocumentos
  cifrado.py       Fernet (llave derivada de SECRET_KEY o CIFRADO_LLAVE)
  bitacora.py      registro de cambios
  correo_graph.py  envío por Microsoft 365 (Graph); si no, SMTP
  frases.py        frase del día · iconos.py  íconos del menú (Lucide, guardados en el código; licencia en licencias/)
  utils.py         IP del cliente, detección de celular, decoradores (solo_empleado…)
  views_portal.py      agente: inicio, Más, Jornada (marcar/confirmar), Mi horario, Registros, Bonos, aceptar documentos
  views_descansos.py   Pausas y ventanas de descanso
  views_rh.py          tablero Hoy, empleados, horarios, días libres, importar Dahua, configuración, respaldos y restauración, bitácora
  views_mensual.py     Asistencia del mes
  views_reportes.py    reportes: bonos, incidencias, tiempos, historial
  views_planeacion.py  planning (RH y agente)
  views_vacaciones.py  vacaciones (agente y RH)
  views_comedor.py     comedor · views_rondin.py  rondín
  views_puntos.py      puntos de venta y cierre diario
  views_expediente.py  expediente cifrado
  views_negocio.py     Mi negocio y logo de la empresa
  views_direccion.py   panel de Dirección
  views_pwa.py         manifest, service worker, sin conexión, instalar
  services/        lógica sin vistas:
    jornada.py (cálculo del día y horarios) · codigos.py (marcaje por PC y código) · dahua.py (importación)
    asistencia_mensual.py · historial.py · incidencias.py · mis_bonos.py · ausencias.py · depurar.py
    planeacion.py · cambios.py · vacaciones.py · comedor.py · rondin.py · puntos.py · puntos_excel.py
    cierre.py · direccion.py · empleados_excel.py · historial_personal.py · expediente.py · tema.py (paletas)
    restaurar.py (restauración de respaldos)
    tareas.py (tareas automáticas de cada minuto)
  management/commands/  preparar (arranque) · programador (tareas a mano) · crear_admin · restaurar_respaldo ·
                        llave_cifrado · anonimizar_exempleados
  templates/asistencia/ base.html, login.html, mas.html…  portal/ (agente) · rh/ (administración) ·
                        direccion/ · correo/
  static/asistencia/    app.css (todo el estilo) · logotipos · íconos · pwa/
  migrations/      0001–0094 (varias son de datos: ver nota)
  tests.py         269 pruebas
Dockerfile · gunicorn.conf.py · entrypoint.sh · docker-compose.yml · .env.example · .github/workflows/pruebas.yml · LICENSE
```

**Nota sobre migraciones de datos:** varias migraciones antiguas siembran datos de cruceros (p. ej. 0023 crea a
Jorge como superusuario; 0026/0032/0053 planning de diciembre; 0065 saldos de vacaciones). En la instancia actual
no estorban porque los datos reales vienen de la restauración. Para un **cliente nuevo** habrá que hacer un
repositorio de producto sin esas siembras (ver pendientes).

---

## 6. Modelo de datos

| Modelo | Para qué |
|---|---|
| `Configuracion` | Única fila: tolerancias, bonos, correo, IP permitidas, automatismos, Mi negocio (datos fiscales, logo, colores, íconos). |
| `Empleado` | Ficha del trabajador (datos cifrados, rol, equipo, tipo de horario, permisos de marcaje). |
| `Horario` | Catálogo de turnos. `AsignacionSemanal` turno por semana. `VentanaDescanso` ventanas por turno. |
| `PlanDia` | Código del día en el planning. `CodigoDia` catálogo de códigos. `DiaLibre` días libres. `CambioHorario` enroques. |
| `Marcaje` | Cada checada (Dahua o PC). `Importacion` cada archivo del Dahua. `CodigoVerificacion` códigos por correo. |
| `SolicitudVacaciones` · `AjusteVacaciones` | Vacaciones y ajustes manuales. |
| `MenuDia` · `PedidoComida` · `RondinComedor` | Comedor. |
| `RegistroPuntos` · `MetaPuntos` · `CierreDiario` · `CierreEnvio` · `EnvioProgramado` | Puntos de venta y envíos. |
| `DocumentoEmpleado` | Expediente cifrado. `AceptacionDocumento` aceptaciones de aviso/consentimientos. |
| `Bitacora` | Quién cambió qué (protegida). |

---

## 7. Infraestructura y despliegue

| Pieza | Detalle |
|---|---|
| Servidor | Dokploy en `panel.iconectando.com` (Traefik, HTTPS Let's Encrypt). |
| Proyecto Dokploy | **sigocruceros** → servicio Compose **cruceros** (`sigocruceros-cruceros-nq2cce`). |
| Origen del código | Proveedor **Git** (SSH): `git@github.com:florenciobr/sigocruceros.git`, rama `main`, `./docker-compose.yml`, llave SSH de Dokploy **github-sigocruceros** registrada en GitHub como *deploy key* **de solo lectura**. (La GitHub App «ICONECTANDOCRM» daba error 500 al agregar el repo.) |
| Despliegue automático | Webhook de GitHub (push) → `https://panel.iconectando.com/api/deploy/compose/…` (URL en Dokploy → Deployments). |
| Dominio | `cruceros.sigolaboral.com` → servicio `web`, puerto 8000, HTTPS. DNS: registro A `cruceros` → IP del servidor. |
| Contenedores | `web` (Django + gunicorn: 1 proceso × 12 hilos, con las tareas automáticas), `db` (PostgreSQL 16), `respaldos` (pg_dump diario). |
| Volúmenes | `sigo-db` (datos) · `sigo-respaldos` (respaldos). |
| Arranque (`entrypoint.sh`) | `manage.py preparar` (espera la base → `migrate` → `createcachetable` → `crear_admin` si hay ADMIN_*) → gunicorn. |
| Capacidad | `WEB_CONCURRENCY` (procesos web, 1 por defecto). Subir a 2 solo si las páginas tardan con mucha gente a la vez. |
| Pruebas en GitHub | Acción «Pruebas»: tests, migraciones completas y `pip-audit`. |
| Sistema anterior | `asistencia.iconectando.com` (repo `florenciobr/asistencia-cruceromx`) detenido el 11-dic-2026 y **ya eliminado de Dokploy** (revisado el 26-dic-2026: sin proyecto, contenedores ni volúmenes). |

---

## 8. Variables de entorno

Se capturan en Dokploy → cruceros → **Environment** (plantilla en `.env.example`).

| Variable | Uso |
|---|---|
| `SECRET_KEY` (!) | Igual al del sistema anterior. **No cambiar.** |
| `CIFRADO_LLAVE` | Vacía (el cifrado usa `SECRET_KEY`). |
| `DB_PASSWORD` (!) | Contraseña de la base de esta instancia. |
| `DOMINIO`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | `cruceros.sigolaboral.com`. |
| `COOKIES_SEGURAS=1`, `TRUST_PROXY=1`, `PROXY_SALTOS=1` | HTTPS y IP real detrás de Traefik. |
| `TZ_EMPRESA` | `America/Cancun`. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Solo para el primer arranque; ya se pueden borrar. |
| `PERMITIR_RESTAURAR` | `1` solo para volver a cargar un respaldo con datos existentes; después vaciar. |
| `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET`, `MS_REMITENTE` | Correo por Microsoft 365 (prioridad). |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | Correo por SMTP (en uso). |
| `SESION_INACTIVA_MIN` | Minutos de inactividad para cerrar sesión de administración (30). |

---

## 9. Respaldos y restauración

- **Automático:** 23:30 (Cancún) y uno al arrancar si no hay del día. Guarda 30 diarios + el del día 1 de cada
  mes durante 12 meses. Archivo `sigo-AAAA-MM-DD.sql.gz`.
- **Descargar:** Ajustes → Respaldos. Recomendado: uno por semana fuera del servidor.
- **Restaurar (solo administrador general):** Ajustes → Respaldos → Restaurar → archivo → escribir `RESTAURAR`.
  Muestra avance y resumen; verifica que los datos cifrados se lean. Solo en instancia vacía o con
  `PERMITIR_RESTAURAR=1`. Al terminar se cierra la sesión y se entra con los usuarios del respaldo.
  Por terminal: `python manage.py restaurar_respaldo archivo.sql.gz --si`.
- Acepta respaldos `sigo-*` y los antiguos `sici-*`.
- **Migración ya hecha:** los datos de `asistencia.iconectando.com` se restauraron en esta instancia
  (usuarios, empleados y bajas, checadas, incidencias, vacaciones, planning, puntos, comedor, expedientes,
  bitácora y configuración).

---

## 10. Marca y diseño

**Logotipo final** (índigo y azul, letras facetadas, «LABORAL», lema «Gestión que fortalece tu empresa»).

| Archivo (`asistencia/static/asistencia/`) | Uso |
|---|---|
| `sigo-logo-lema.png` (1000×521) | Entrada, contraseña nueva, README |
| `sigo-logo.png` (800×335, sin lema) | Menú lateral, encabezado del celular, instalar |
| `sigo-isotipo.svg` | Isotipo (la «O» con el reloj) en vector; pie de página |
| `favicon.svg`, `favicon.png`, `sigo-icono.png` | Pestaña del navegador |
| `apple-touch-icon.png`, `pwa/icon-*.png`, `pwa/maskable-*.png` | App en iPhone y Android (fondo blanco) |
| `logo-horizontal*.png` | Logotipos de **cruceros.com** (predeterminados de la empresa) |

**Paleta SIGO (predeterminada, solo modo claro)** — variables en `:root` de `app.css`; en Mi negocio es la paleta
«SIGO Laboral».

| Color | HEX | Variable | Uso |
|---|---|---|---|
| Índigo | `#1F1D47` | `--navy` | Títulos, menú, pie |
| Índigo medio | `#363667` | `--navy-2` | Paneles destacados |
| Azul | `#1A4A91` | `--electric` | **Botones principales y enlaces** (8.6:1) |
| Azul oscuro | `#143A73` | `--electric-2` | Hover |
| Azul claro | `#3A6EBC` | `--vivo` | Íconos y detalles (no texto pequeño) |
| Azul sobre índigo | `#8FB4EC` | `--sobre-oscuro` | Acentos sobre fondos índigo |
| Tenue | `#E9EEF8` | `--acento-f` | Opción activa del menú, avisos |
| Texto | `#1C1B3A` | `--tinta` | Datos y tablas |
| Gris índigo | `#555A77` | `--gris` | Párrafos y textos secundarios |
| Bordes | `#DDE1EC` | `--linea` | Bordes y separadores |
| Fondo | `#F4F5FA` | `--fondo` | Fondo de página |
| Superficie | `#FFFFFF` | `--sup` | Tarjetas, tablas, menús |

Estados (no cambian con la paleta): verde `#1E7D4F`, rojo `#B3261E`, ámbar `#8A6A00` con sus fondos tenues.

**Diseño:** barra lateral con el logotipo de SIGO y debajo, **centrados y del mismo ancho (172 px)**, el de la
empresa en una tarjeta. En celular: logotipo SIGO | línea |
logotipo de la empresa. Entrada: logotipo SIGO con lema y abajo el nombre de la empresa en texto. Pie: isotipo +
«SIGO Laboral · Gestión de personal y jornada · empresa» y «© año iconectando». Tipografía del sistema.

Textos de marca en `config/settings.py`: `SISTEMA_MARCA`, `SISTEMA_DESCRIPTOR` («Gestión de personal y
jornada»), `SISTEMA_LEMA` («Gestión que fortalece tu empresa»), `SISTEMA_AUTOR` («iconectando»),
`SISTEMA_SITIO`, `SISTEMA_VERSION`.

---

## 11. Desarrollo local y pruebas

```bash
pip install -r requirements.txt
# Pruebas (SQLite en memoria; no usar DATABASE_URL)
unset DATABASE_URL; DEBUG=1 python manage.py test asistencia
DEBUG=1 python manage.py makemigrations --check --dry-run
# Servidor local con PostgreSQL de ensayo
DATABASE_URL=postgres://usuario:clave@localhost:5432/ensayo DEBUG=1 python manage.py migrate
DATABASE_URL=… DEBUG=1 python manage.py runserver
```

La clase base de pruebas (`Base` en `tests.py`) crea configuración, a **Ana** (`self.u`, `self.ana`) y a
**Beto**, y desactiva `pc_solo_descansos`, `descanso_cuenta_retardo` y las ventanas de descanso para aislar
cada prueba.

---

## 12. Historial de versiones

### Auditoría de la versión 1.0.0 (16-dic-2026)

Revisión de seguridad, código, rendimiento, casos borde y diseño, sin cambiar reglas de negocio:

- **Seguridad:** ninguna página de RH abre para agentes ni para anónimos (revisadas todas las rutas); las vistas del
  agente filtran por dueño (sin acceso a registros ajenos); dependencias sin vulnerabilidades conocidas (`pip-audit`);
  sin secretos en el repositorio. Cambios: enlace de un solo uso para contraseña nueva, `defusedxml`, validación de
  color de equipo (#RRGGBB), solo https en el envío por Microsoft Graph, carpeta temporal del sistema para restaurar,
  aviso de despliegue por SECRET_KEY de desarrollo.
- **Código:** sin código muerto (vulture); imports y variables sin uso eliminados (ruff).
- **Rendimiento:** saldos de vacaciones en lote (Vacaciones: de 46 a 16 consultas; Dirección: de 194 a 138); listas y
  el informe de gastos ya no cargan las imágenes de los comprobantes.
- **Casos borde:** prueba con datos basura en todas las rutas (GET y POST, como admin y como agente): 0 errores 500.
  Doble clic: el botón que envía muestra un indicador de carga y no se reactiva si se canceló la confirmación.
- **Diseño:** revisadas 28 pantallas a 375 px y 1280 px: ninguna se desborda a lo ancho (tablas con desplazamiento
  propio en celular).
- **Pendiente sugerido (no urgente):** `views_rh.py` y `tests.py` son archivos grandes; conviene partirlos por módulo
  cuando se toque esa parte. HSTS para subdominios y redirección https las da Traefik.

| Versión | Fecha | Cambios |
|---|---|---|
| **1.13.2** | 2-ene-2027 | Menú del comedor del 4 al 8 de enero de 2027. |
| **1.13.1** | 31-dic-2026 | El AUS automático sale del planning en cuanto hay asistencia; repaso diario de 31 días. |
| **1.13.0** | 29-dic-2026 | Personal: «Conexiones», quién está en línea, última conexión y desde dónde. |
| **1.12.0** | 29-dic-2026 | Empleados: «Enviar contraseñas» a todos o a los que se marquen. |
| **1.11.1** | 29-dic-2026 | Generar planning: primer paso con el planning base en borrador para revisar la secuencia antes de elegir descansos. |
| **1.11.0** | 29-dic-2026 | Botón «Generar planning» con preguntas (quién descansa 2 sábados, 1 y cuáles) y jornada de 46 h: 1 hora menos jueves y viernes si se trabaja el sábado. |
| **1.10.0** | 29-dic-2026 | Nuevo reporte «Retardos y ausencias»: de cada trabajador, retardos, súper retardos y ausencias del periodo. |
| **1.9.0** | 29-dic-2026 | Planning: carga predeterminada del mes siguiente cada día 20 con la secuencia de turnos; enero 2027 cargado al publicar. |
| **1.8.0** | 28-dic-2026 | Comedor: botón «Editar» en cada pedido (platillo, guarniciones, nota) o cancelarlo si ya no lo quiere. Las imágenes TIFF ya no se aceptan (CVE-2026-137940 de Pillow). |
| **1.7.4** | 27-dic-2026 | Celular: menú inferior de Dirección con Dirección, Reportes, Personal, Gastos y Más. |
| **1.7.3** | 27-dic-2026 | Celular: menú inferior de supervisoras con Jornada, Mi equipo, Planning, Comida y Más. |
| **1.7.2** | 27-dic-2026 | Celular: menú inferior de RH/Admin con Hoy, Operación, Mi día, Personal y Más; el círculo de arriba abre Mi cuenta, donde se sale del sistema. |
| **1.7.1** | 26-dic-2026 | Un solo juego de íconos (Refinados, de Lucide). Se retiraron Clásicos, Geométricos, Distinguidos y Animados (PulsoIcon) con sus movimientos y licencia, y la opción en Mi negocio (migración 0089 quita `familia_iconos`). |
| **1.7.0** | 26-dic-2026 | Más ligero, mismas funciones: un solo proceso web (antes 3 + programador), la mitad de memoria; la configuración se lee una vez por página y los horarios en una sola consulta; páginas comprimidas; sin animaciones decorativas (quedan los íconos del menú y el indicador de carga); limpieza diaria de sesiones vencidas; fuera imágenes, letra y estilos sin uso. Sin cambios en tablas ni datos. |
| **1.6.1** | 26-dic-2026 | Descanso obligatorio por ley sin turno en el planning: sale OH (OHW si vino) y ya no cuenta como falta. |
| **1.6.0** | 24-dic-2026 | Íconos animados en todo el menú (familia «Animados», PulsoIcon 7.0.0, licencia ISC en `asistencia/licencias/`): uno propio por módulo, se mueven al pasar el mouse, sin JavaScript ni librerías. Migración 0088 la activa; se cambia en Mi negocio. |
| **1.5.2** | 21-dic-2026 | Horario alterno por empleado (Florencio: 8:30–13:30 o 9:00–14:00) sin retardo en ninguno de los dos. |
| **1.5.1** | 21-dic-2026 | Días de descanso obligatorio (ley + los que agregue la empresa): sin comedor ni rondín ni avisos para asignar. |
| **1.5.0** | 20-dic-2026 | Vacaciones: se piden eligiendo días en el calendario (clic o arrastre), un registro por día; RH aprueba o rechaza solo los días marcados. Animaciones en todo el sistema. |
| **1.4.1** | 18-dic-2026 | Comedor: el mínimo se revisa una sola vez a la hora límite; administrador, Contabilidad y Dirección pueden pedir (también extra) fuera de horario sin que se cancele; botón para reactivar pedidos cancelados por el mínimo. |
| **1.4.0** | 17-dic-2026 | Buscador en el menú lateral: páginas, atajos y empleados (Ctrl/⌘+K). |
| **1.3.3** | 16-dic-2026 | Cambio de turno: en su Jornada, quien llegó a tiempo ve «tienes un retardo por tu compañero X» y quien llegó tarde ve «tu retardo también aplica para tu compañero X». |
| **1.3.2** | 16-dic-2026 | Línea del día: fondo blanco (sin franjas), con la línea de cada trabajador; pausa en gris. |
| **1.3.1** | 16-dic-2026 | Línea del día: turno con línea continua; trabajó verde, tarde rojo, tarde de más de 25 min morado, descanso azul claro, comida azul fuerte y pausa rosa (gris desde 1.3.2). |
| **1.3.0** | 16-dic-2026 | Hoy: nuevo diseño de la línea del día (franjas por hora, barras en tonos suaves, punto rojo en «ahora») con foto de cada trabajador. Foto del trabajador: la toma RH o la sube el trabajador en «Mi foto». |
| **1.2.1** | 16-dic-2026 | Reporte de bonos: por defecto el mes actual (accesos: mes actual, mes anterior, quincena actual, quincena anterior, esta semana); arriba «Pierden bono(s)» y abajo «Conservan bono(s)», en el orden de siempre; el Excel sale igual. |
| **1.2.0** | 16-dic-2026 | Gastos también en el menú de Dirección (Jorge). Mi negocio: paletas solo SIGO Laboral, Azul institucional y personalizada; íconos Clásicos, Geométricos y dos nuevos: Refinados (Lucide) y Distinguidos (Solar); sin representante legal ni registro patronal en los datos del negocio. |
| **1.1.0** | 16-dic-2026 | Comedor: mínimo de 10 comidas por día; el agente ve cuántas van; si no se junta a la hora límite, no se pide ni se descuenta. |
| **1.0.1** | 16-dic-2026 | Importar puntos acepta también el CSV «SEGUIMIENTO_AGENTES_MX» y datos pegados desde Excel; los días en 0 sin registro (por venir o antes del ingreso) se saltan. |
| **1.0.0** | 16-dic-2026 | **Versión 1 de producción.** Auditoría de calidad (ver arriba). Incluye todo lo de 2.3.0–2.8.2. |
| **2.8.2** | 16-dic-2026 | Sin «403 CSRF» por páginas viejas: `csrf.js` pone el token vigente al enviar y recarga las copias de «atrás»; si aun así falla, página amable «La página estaba desactualizada». |
| **2.8.1** | 16-dic-2026 | Cambio de turno: si una de las dos personas llega tarde, las dos tienen retardo. |
| **2.8.0** | 16-dic-2026 | Operación → Gastos: fondo por periodo, gastos con comprobante, informe de gastos (PDF/Excel) e informe de comprobantes. |
| **2.7.0** | 15-dic-2026 | Comedor: el pedido del día se descarga en PDF (solo quienes pidieron) en lugar del Excel para el comedor. |
| **2.6.4** | 15-dic-2026 | Asistencia del mes: la fila de encabezado (Nick, Nombre, días) queda fija al desplazar hacia abajo. |
| **2.6.3** | 15-dic-2026 | Puntos se oculta a los agentes en Mi desempeño (opción en Configuración, apagada por ahora). |
| **2.6.2** | 15-dic-2026 | Puntos de venta: cabinas, AD y etapa 4 también aceptan decimales; la plantilla se importa aunque no sean enteros. |
| **2.6.1** | 15-dic-2026 | Puntos de venta: los contratos pueden llevar decimales (también BK en el cierre diario). |
| **2.6.0** | 15-dic-2026 | Jornada avisa a cada trabajador de días anteriores (últimos 15) sin entrada o sin salida, una vez subido el Excel del Dahua de ese día. |
| 2.5.0 | 14-dic-2026 | Opción por persona «registra toda su jornada en la computadora (remoto)»: entrada, comida y salida desde la PC y desde cualquier red, con código; activada solo para Sergio (migración 0076). |
| 2.4.1 | 14-dic-2026 | Rondín: no permite asignar a quien descansa, está de vacaciones, con permiso o incapacidad ese día. |
| 2.4.0 | 11-dic-2026 | Descarga semanal de comidas en Excel con el formato de la hoja «COMIDAS» del comedor. |
| 2.3.1 | 11-dic-2026 | La pantalla de aviso y términos indica que los emite la empresa (responsable) y que SIGO se usa bajo licencia de Florencio Balderas Rosas; pie «licenciado a <empresa>». |
| 2.3.0 | 11-dic-2026 | **Versión de lanzamiento** (quincena 15-dic). Solo modo claro (se retiró el oscuro). Documentación unificada en este archivo. Sistema anterior detenido. |
| 2.2.0 | 11-dic-2026 | Logotipo final índigo/azul, isotipo circular vectorial, paleta del logotipo (migración 0074), logotipos alineados en la barra lateral. |
| 2.1.0 | 10-dic-2026 | Paleta SIGO como colores del sistema, crédito a iconectando, botones en color de acento. |
| 2.0.1 | 10-dic-2026 | Identidad visual: logotipo SIGO principal, nombre de la empresa en la entrada, favicon e íconos de app. |
| 2.0.0 | 10-dic-2026 | Nueva instancia `cruceros.sigolaboral.com` (repo propio, Dokploy, dominio), marca SIGO Laboral sin textos fijos de cruceros, restauración de respaldos desde la pantalla. |
| 1.x | 2026 | Sistema anterior `asistencia.iconectando.com`: registro Dahua + PC, pausas con motivo, planning, bonos, vacaciones con adelanto, incidencias art. 47, expediente cifrado, Mi negocio, puntos, comedor, rondín, Dirección, sesiones de 30 min. |

---

## 13. Pendientes e ideas

- **Landing page** en `sigolaboral.com` (producto, módulos, contacto).
- **Repositorio de producto** genérico (sin migraciones de datos de cruceros) y **asistente de alta** para nuevos
  clientes: una instancia por cliente en `cliente.sigolaboral.com` (registro DNS comodín `*`).
- Actualizar Pillow a 13.1.0 cuando se publique (la revisión `pip-audit` de GitHub avisa por CVE-2026-137940; SIGO no usa
  ImageMath y ya no acepta TIFF).
- Borrar `ADMIN_PASSWORD` de las variables de Dokploy.

---

## 14. Marco legal y comercial

**Modelo:** licencia de uso no exclusiva (no venta). El cliente paga el servidor (VPS + Dokploy) y la licencia;
Florencio conserva software, marca, dominio y subdominio, e instala desde su repositorio con llave de solo lectura.

**Roles de datos (LFPDPPP 2025):** cruceros.com = **responsable** (emite aviso de privacidad, términos,
consentimientos y convenios de jornada); Florencio = **persona encargada** (solo soporte, por instrucción).

**Paquete legal** (doc «Paquete legal SIGO Laboral · cruceros.com», borradores para revisión de abogado):
1. Convenio de reconocimiento de titularidad (pacto en contrario del art. 103 LFDA) — firmar primero.
2. Contrato de licencia de uso con Anexo A (descripción), Anexo B (precio y soporte) y Anexo C (encargo de datos).
3. Aviso de privacidad integral para empleados (de cruceros.com).
4. Términos y condiciones de uso del sistema (de cruceros.com).
5. Consentimiento expreso para datos sensibles, biométricos y financieros (cada trabajador).
6. Convenio de registro electrónico de jornada (art. 132 fr. XXXIV LFT; prueba plena si se acuerda; multa 250–5,000 UMA; exigible por etapas; empresas de 11 a 50 personas desde 1-ene-2030, reglas DOF 16-dic-2026).

**En el sistema:** el aviso y los términos se capturan en Ajustes → Mi negocio → Privacidad y seguridad
(`Configuracion.aviso_privacidad`, `terminos_uso`, `documentos_version`); al subir la versión todos los vuelven a
aceptar (`AceptacionDocumento`, con casilla de biometría). La pantalla muestra la razón social como emisora.
`SISTEMA_TITULAR` y `SISTEMA_AUTOR` en `config/settings.py`.

**Registros:** INDAUTOR (programa de computación) $367 MXN en 2026, ~15 días hábiles, formato RPDA-01, código
fuente (10 primeras y 10 últimas páginas o USB); INDARELIN suspendido desde 18-feb-2026 (presencial o por correo).
Marca «SIGO Laboral» en IMPI clases 9 y 42 (~$2,814 por clase en línea). Sin registro el derecho de autor existe
igual; mientras tanto: convenio firmado, historial de GitHub y copia fechada del código.

**Pendientes legales:** firmar convenio y contrato; que cruceros.com apruebe aviso, términos, consentimiento y
convenio, y cargarlos en el sistema; recabar firmas del personal; registrar en INDAUTOR e IMPI.

---

<sub>© 2026 iconectando · SIGO Laboral · Software propietario; ver [LICENSE](LICENSE).</sub>
