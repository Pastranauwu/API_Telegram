# Convertidor MP3 Telegram + FastAPI (app)

API en FastAPI que recibe webhooks del bot de Telegram y convierte videos de YouTube a MP3.

## Endpoints

- `POST /webhook/{token}`: procesa actualizaciones de Telegram. El `{token}` debe ser igual a `TELEGRAM_BOT_TOKEN`.
- `GET /downloads/{filename}`: sirve archivos MP3 ya generados.

## Variables de entorno

- `TELEGRAM_BOT_TOKEN`: token del bot.
- `WEBHOOK_HOST`: host público donde vive la API (para registrar el webhook).
- `DOWNLOAD_BASE_URL`: base para construir enlaces de descarga (ej: `https://tu.host/downloads`).

## Ejecutar con Docker (recomendado)

En la raíz del repo:

```bash
docker-compose up --build
```

Esto levanta la API en `http://localhost:8000` y persiste los archivos en el volumen `media_data`.

## Registrar Webhook

Suponiendo que tu API es accesible en `https://tu.host` y tu token es `123:ABC`:

```bash
curl -sS -X POST "https://api.telegram.org/bot123:ABC/setWebhook?url=https://tu.host/webhook/123:ABC" | jq
```

Para desarrollo local, usa ngrok:

```bash
ngrok http 8000
# Toma la URL https y regístrala en Telegram
```

## Notas

- Límite de Telegram para documentos: ~50MB. Si el MP3 supera ese tamaño, el bot enviará un enlace de descarga.
- Seguridad básica: el token en la ruta del webhook actúa como secreto compartido. Considera medidas extra en producción.
- Logs mínimos: se imprimen en stdout (útil con `docker logs`).

## Mejoras futuras (sugeridas)

- Cola de tareas (Redis + RQ/Celery) para trabajos concurrentes.
- Almacenamiento S3/GCS para ficheros grandes.
- Autenticación en `/downloads` con enlaces firmados temporales.
