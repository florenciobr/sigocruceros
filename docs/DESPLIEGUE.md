# Despliegue de cruceros.sigolaboral.com en Dokploy

Tiempo estimado: 20 minutos. El sistema anterior (`asistencia.iconectando.com`) **no se toca**: esta es una
instancia nueva, con su propia base de datos.

## 1. DNS

En el proveedor del dominio `sigolaboral.com`, crea un registro:

| Tipo | Nombre | Valor | TTL |
|---|---|---|---|
| A | `cruceros` | IP del servidor de Dokploy | 300 |

> Para futuros clientes conviene un comodín: `A  *  IP del servidor`. Así cada subdominio nuevo funciona sin tocar el DNS.

Comprueba con `nslookup cruceros.sigolaboral.com` que ya responda la IP antes del paso 5.

## 2. Acceso de Dokploy al repositorio

En GitHub → **Settings → Applications → Dokploy** (la GitHub App que ya usa el sistema anterior) →
**Repository access** → agrega **sigocruceros**.

## 3. Crear el servicio

Dokploy → **Projects → sigocruceros → Create Service → Compose**

| Campo | Valor |
|---|---|
| Nombre | `cruceros` |
| Provider | GitHub |
| Repositorio | `florenciobr/sigocruceros` |
| Rama | `main` |
| Compose Path | `./docker-compose.yml` |

Activa **Autodeploy** para que cada `push` a `main` se publique solo.

## 4. Variables (pestaña Environment)

Copia el contenido de [`.env.example`](../.env.example) y llena los valores:

| Variable | Valor |
|---|---|
| `SECRET_KEY` | **El mismo** del sistema anterior (Dokploy → proyecto anterior → Environment). De él se deriva la llave que cifra RFC, CURP, NSS, cuentas y documentos: si es distinto, esos datos no se podrán leer. |
| `CIFRADO_LLAVE` | Solo si el sistema anterior la tenía definida: cópiala igual. Si no, déjala vacía. |
| `DB_PASSWORD` | Nueva. Genérala con `openssl rand -hex 32`. |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Un usuario temporal para entrar a restaurar el respaldo. Después de restaurar se reemplaza por los usuarios reales. |
| `MS_*` o `EMAIL_*`, `DEFAULT_FROM_EMAIL` | Los mismos del sistema anterior (correo que envía los códigos). |
| `DOMINIO`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Ya vienen con `cruceros.sigolaboral.com`. |

## 5. Dominio (pestaña Domains)

| Campo | Valor |
|---|---|
| Host | `cruceros.sigolaboral.com` |
| Servicio | `web` |
| Puerto | `8000` |
| HTTPS | Activado · Let's Encrypt |

## 6. Deploy

Presiona **Deploy** y revisa los logs del servicio `web`. La primera vez verás:

```
Applying asistencia.0001_initial... OK
...
Administrador creado: <ADMIN_EMAIL>
[INFO] Listening at: http://0.0.0.0:8000
```

Entra a `https://cruceros.sigolaboral.com` con `ADMIN_EMAIL` y continúa con
**[MIGRACION.md](MIGRACION.md)** para cargar los datos.

## 7. Después de migrar

- Borra `ADMIN_PASSWORD` de las variables (el usuario temporal ya no existe tras restaurar).
- Revisa en **Ajustes → Respaldos** que aparezca el primer respaldo `sigo-AAAA-MM-DD.sql.gz` (se genera al
  arrancar y luego diario a las 23:30). Descarga uno por semana y guárdalo fuera del servidor.

## Variables de referencia

| Variable | Para qué |
|---|---|
| `PERMITIR_RESTAURAR=1` | Habilita restaurar un respaldo aunque la instancia ya tenga datos. Quítala al terminar. |
| `SESION_INACTIVA_MIN` | Minutos de inactividad para cerrar sesión de administración (30 por defecto). |
| `TZ_EMPRESA` | Zona horaria de la empresa (`America/Cancun`). |
| `TRUST_PROXY`, `PROXY_SALTOS` | IP real del trabajador detrás de Traefik (para la restricción de red de la oficina). |
