# Migración de datos: asistencia.iconectando.com → cruceros.sigolaboral.com

Se copia **todo**: usuarios y contraseñas, empleados (activos y bajas), checadas, códigos e incidencias,
vacaciones y saldos, planning y horarios, cambios de horario, puntos de venta, comedor, expedientes, bitácora,
configuración y Mi negocio. Es una copia exacta: el sistema anterior no se modifica.

## Requisitos

- La instancia nueva ya está desplegada ([DESPLIEGUE.md](DESPLIEGUE.md)) con el **mismo `SECRET_KEY`** del
  sistema anterior.
- Tu usuario de administrador en el sistema anterior (para descargar el respaldo).

## Pasos

### 1. Descargar el respaldo del sistema anterior

`asistencia.iconectando.com` → **Ajustes → Respaldos** → **Descargar** el más reciente
(`sici-AAAA-MM-DD.sql.gz`).

> Los respaldos se generan a las **23:30**. Para llevar los datos «hasta hoy», haz el cambio **después de las
> 23:30** con el respaldo de ese día.

### 2. Restaurarlo en la instancia nueva

`cruceros.sigolaboral.com` → entra con `ADMIN_EMAIL` → **Ajustes → Respaldos → Restaurar un respaldo** →
elige el archivo → escribe `RESTAURAR` → **Restaurar respaldo**.

La pantalla muestra el avance y al final un resumen: empleados, checadas, incidencias, vacaciones y documentos.
Si algo falla, no se cambia nada. Al terminar se cierra la sesión: **entra con tu usuario y contraseña del sistema
anterior**.

> Si aparece el aviso «Los datos cifrados NO se pueden leer», el `SECRET_KEY` no coincide. Corrígelo en Dokploy,
> vuelve a desplegar, activa `PERMITIR_RESTAURAR=1` y restaura de nuevo.

### 3. Verificar

- [ ] Empleados activos y bajas con el mismo número que en el sistema anterior.
- [ ] Un empleado: se ven su RFC, CURP y NSS (datos cifrados correctos).
- [ ] Un documento del expediente abre.
- [ ] Asistencia del mes, Incidencias y Bonos del mes actual coinciden con el sistema anterior.
- [ ] Vacaciones: saldos iguales.
- [ ] Ajustes → Mi negocio: datos fiscales, logotipo y paleta.
- [ ] Un trabajador de prueba recibe su código por correo y registra un descanso.

### 4. Cambio para el personal

1. Avisa la nueva dirección: **https://cruceros.sigolaboral.com** (mismo usuario y contraseña).
2. En las computadoras de la oficina, reemplaza el acceso directo; en celulares, instala de nuevo la app desde
   `/instalar/`.
3. Desde ese momento, los archivos del Dahua se importan **solo** en la instancia nueva.

### Volver a cargar (ensayo previo y cambio definitivo)

Puedes hacer un ensayo con el respaldo de cualquier día y, el día del cambio, cargar el más reciente:

1. Dokploy → variables → `PERMITIR_RESTAURAR=1` → **Deploy**.
2. Restaura el respaldo (paso 2).
3. Quita `PERMITIR_RESTAURAR` → **Deploy**.

## Desde la terminal (alternativa)

```bash
python manage.py restaurar_respaldo sici-AAAA-MM-DD.sql.gz
```
