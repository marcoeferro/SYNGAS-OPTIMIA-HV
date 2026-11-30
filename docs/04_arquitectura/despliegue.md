# Despliegue

> Cómo corre el sistema en una máquina (PC o servidor/VPS) con Docker:
> servicios, horario del ETL, recursos y conexiones necesarias. Los pasos
> de instalación están en [instalación](../05_uso/instalacion.md).

## Servicios (Docker Compose)

```mermaid
graph LR
    subgraph Host["Máquina con Docker"]
        W["etl_worker<br/>(supercronic: cron del ETL)"]
        J["etl_pipeline<br/>(ejecución manual)"]
        DASH["dashboard<br/>Streamlit :8501"]
        V1[("./data")]
        V2[("./config")]
        V3[("./logs")]
    end
    U[Navegador] -->|HTTP 8501| DASH
    W -.lee y escribe.-> V1
    J -.lee y escribe.-> V1
    W -.lee.-> V2
    J -.lee.-> V2
    W -.escribe.-> V3
    DASH -.sólo lee.-> V1
```

| Servicio | Contenedor | Qué hace |
|---|---|---|
| `etl_worker` | `biomasa_etl_worker` | supercronic: corre el ETL según `config/crontab` y deja sus logs en `docker logs`. |
| `dashboard` | `biomasa_dashboard` | Sirve el dashboard en el puerto 8501. Monta `./data` en sólo lectura. |
| `etl_pipeline` | `biomasa_etl` | Ejecución única del ETL a pedido (perfil `etl`): `docker compose --profile etl run --rm etl_pipeline`. |

- Una sola imagen (`etl-biomasa:latest`) sirve para el ETL y el dashboard.
- Las carpetas `data/`, `config/` y `logs/` del repositorio se montan en los
  contenedores: los datos sobreviven aunque se borren los contenedores.
- El código del ETL **está dentro de la imagen**: después de actualizar el
  código (`git pull`) hay que reconstruirla (`docker compose up -d --build`
  o `.\scripts\Run-Etl.ps1`, que la reconstruye solo). El código del
  dashboard se monta desde la carpeta, pero conviene reconstruir igual.

## Horario del ETL

Se configura en `config/crontab` (lo lee supercronic dentro de
`etl_worker`). Formato cron estándar, **cinco campos**:

```
0 6 * * 1 python -m etl.pipelines.run_etl --config config/paths.yaml
```

| Ejemplo | Significado |
|---|---|
| `0 6 * * 1` | Los lunes a las 06:00 (valor actual) |
| `0 6 * * *` | Todos los días a las 06:00 |
| `0 */12 * * *` | Cada 12 horas |
| `30 7 * * 1-5` | Lunes a viernes a las 07:30 |
| `0 0 1 * *` | El día 1 de cada mes a medianoche |

La hora es la de la variable `TZ` (por defecto Buenos Aires). Para validar
el archivo: `docker compose run --rm --no-deps etl_worker supercronic -test
config/crontab`. Después de cambiarlo: `docker compose restart etl_worker`.
Si una corrida sigue cuando llega la siguiente, supercronic no las superpone.

Al actualizar un servidor que usaba Ofelia, el contenedor
`biomasa_scheduler` queda huérfano: `docker compose up -d --build
--remove-orphans` lo borra.

Las fuentes agrícolas se actualizan pocas veces por mes y las tarifas,
mensualmente: por eso el ETL corre **una vez por semana**. Una corrida
diaria sólo repetía los mismos datos (≈ 30 min de descargas y ≈ 10 MB de
MAGyP por corrida).

## Variables de entorno

Se definen en un archivo `.env` junto a `docker-compose.yml` (opcional).

| Variable | Valor por defecto | Para qué |
|---|---|---|
| `LOG_LEVEL` | `INFO` | Detalle de los logs (`DEBUG`, `INFO`, `WARNING`) |
| `DASHBOARD_PORT` | `127.0.0.1:8501` | Dirección y puerto del dashboard; por defecto solo en la interfaz local |
| `ETL_UID` / `ETL_GID` | `1000` | Usuario sin privilegios del ETL; `data/` y `logs/` deben pertenecerle (`sudo chown -R 1000:1000 data logs`) |
| `TZ` | `America/Argentina/Buenos_Aires` | Zona horaria del horario del ETL |
| `EPE_API_KEY` | clave pública del sitio de EPE | Sólo si EPE cambia la clave de su API de descargas |
| `NOTIFY_WEBHOOK_URL` | (vacío) | Webhook para avisos (Slack, Discord, Teams, Google Chat). Ver [avisos](#avisos) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | (vacío) | Avisos por un bot de Telegram |
| `NOTIFY_ON_SUCCESS` | (vacío) | `1` para avisar también las corridas sin problemas |
| `DATOS_VIEJOS_HORAS` | `192` | Horas sin datos nuevos a partir de las cuales el dashboard muestra un aviso |

## Avisos

El ETL avisa por mensaje cuando:

| Situación | Aviso |
|---|---|
| La corrida falla (fuente caída sin descarga previa, invariante rota, error de código) | 🔴 con la causa |
| Hay alertas de calidad (salto de tarifa, cambio grande de totales) | 🟠 con la lista de alertas; en modo `--estricto` aclara que no se publicaron los datos nuevos |
| Todo salió bien | 🟢 sólo si `NOTIFY_ON_SUCCESS=1` |

Una alerta de calidad se avisa **una sola vez**: si la corrida siguiente
vuelve a detectar la misma (mismo control, entidad y valores, p.ej. un
salto de tarifa mientras el cuadro vigente no cambie) no se reenvía.
Sigue registrada en `alertas_calidad.parquet` y en el dashboard, con
`nueva = False`. En modo `--estricto` se avisan todas, porque los datos no
se publicaron.

Canales (se puede usar uno, varios o ninguno), configurados en el archivo
`.env` junto a `docker-compose.yml`:

```ini
# Slack / Discord / Teams / Google Chat: URL del "webhook entrante" del canal
NOTIFY_WEBHOOK_URL=https://hooks.slack.com/services/...

# Telegram: crear un bot con @BotFather (da el token) y obtener el id del chat
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_CHAT_ID=123456789
```

Después de cambiar `.env`: `docker compose up -d` (recrea el worker con las
variables nuevas). Un aviso que no se puede enviar no hace fallar el ETL;
queda en el log. Las URL y tokens son secretos: no subir `.env` al
repositorio.

**Si el ETL directamente no corre** (`etl_worker` detenido, servidor
apagado), no hay quién mande el aviso. Para eso, el dashboard muestra un
cartel en todas las páginas cuando los datos tienen más de
`DATOS_VIEJOS_HORAS` horas (192 por defecto: una corrida semanal
perdida más un día de margen). El código está en `etl/notifications.py` y `dashboard/app.py`.

## Recursos

Estimación con los datos de octubre de 2026 (orientativa):

| Recurso | Uso aproximado |
|---|---|
| Memoria | Dashboard: 300 a 600 MB. ETL: hasta ~1 GB durante la corrida. |
| CPU | Baja; el ETL tarda unos minutos, casi todo esperando las descargas (MAGyP hace ≈ 540 pedidos). |
| Disco | Imagen Docker ≈ 1 GB. Datos: unos 10 MB nuevos por día de descargas (ver [limpieza](ciclo_de_vida_de_los_datos.md#limpieza-del-disco)). |

Un VPS con **2 GB de RAM, 1 vCPU y 20 GB de disco** alcanza. Los scripts
`Run-Etl.ps1` y `make docker-etl` borran las imágenes viejas del
proyecto (etiqueta `project=etl-biomasa`) para que no se acumulen.

## Seguridad y acceso

- El dashboard **no tiene usuario ni contraseña**. En un servidor público,
  ponerlo detrás de un proxy con autenticación (Nginx, Caddy, Traefik) o de
  una VPN. El puerto 8501 se publica solo en `127.0.0.1`, porque Docker
  publica los puertos antes que las reglas de `ufw`.
- Ningún contenedor monta el socket de Docker: el cron (supercronic) corre
  dentro de `etl_worker`, sin privilegios.
- `etl_worker` y `etl_pipeline` corren sin privilegios (`ETL_UID`, por
  defecto 1000). Antes de actualizar un servidor donde corrían como root,
  ejecutar `sudo chown -R 1000:1000 data logs`.
- supercronic está fijado en la versión 0.2.51 y se verifica su SHA1 al
  construir la imagen (`Dockerfile`).

## Dominios necesarios

El ETL necesita salida a Internet (HTTPS) hacia estos sitios. Si el
servidor o la red filtran el tráfico, deben estar permitidos.

| Dominio | Uso |
|---|---|
| `datosestimaciones.magyp.gob.ar` | Estimaciones agrícolas (MAGyP) |
| `bccba.sharepoint.com`, `*.sharepoint.com` | Bolsa de Cereales de Córdoba |
| `www.argentina.gob.ar`, `www.energia.gob.ar` | Portal nacional de cuadros tarifarios |
| `oceba.gba.gov.ar` | EDEN, EDEA, EDES, EDELAP |
| `www.epe.santafe.gov.ar`, `epe.santafe.gov.ar` | EPE (página y API de descargas) |
| `www.edenor.com`, `www.edesur.com.ar`, `www.edeaweb.com.ar`, `www.ecsapem.com.ar`, `www.secheep.gob.ar`, `www.epec.com.ar`, `www.dpec.com.ar`, `www.enersa.com.ar`, `recursosyenergia.com.ar`, `www.ejesa.com.ar`, `susepu.jujuy.gob.ar`, `www.edelar.com.ar`, `www.edemsa.com`, `epremendoza.gob.ar`, `energia.misiones.gob.ar`, `www.energiademisiones.com.ar`, `www.epen.gov.ar`, `www.edersa.com.ar`, `www.eprern.gov.ar`, `www.edesa.com.ar`, `oficinavirtualedesal.com.ar`, `epresanjuan.gob.ar`, `spse.ar`, `www.edese.com.ar`, `www.dpe.com.ar`, `www.edetsa.com`, `epre.gov.ar` | Sitios propios de distribuidoras y entes reguladores |
| `www.naturgysj.com.ar` | Energía San Juan (Naturgy) |
| `seym.lapampa.gob.ar` | Cuadros tarifarios de APE (Secretaría de Energía y Minería de La Pampa) |
| `servicios.infoleg.gob.ar` | Resoluciones del ENRE con la tarifa de inyección de EDENOR y EDESUR |
| Opcional: `spse.gob.ar` | Podría cubrir SPSE (hoy sin dato) |

Algunos sitios bloquean o limitan pedidos desde fuera de Argentina (EPEC
lo hizo durante un tiempo): un servidor en el país tiene mejores chances.

El **navegador** de quien abre el dashboard necesita acceso a
`cdn.plot.ly` (cartografía base de los mapas); sin él, los mapas quedan
en blanco.

## Migrar a la nube

La imagen es la misma para cualquier proveedor. Opciones:

- **VPS o máquina virtual** (lo más simple): igual que en una PC, con
  Docker Compose.
- **Servicios gestionados** (Cloud Run, Azure Container Apps, ECS): el
  dashboard como servicio web y el ETL como tarea programada (Cloud
  Scheduler, EventBridge) en lugar de supercronic; `data/` en un disco o
  almacenamiento compartido entre ambos.
