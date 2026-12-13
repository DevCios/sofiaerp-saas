# Instalación en producción

## Requisitos
Docker con Compose v2.24 o superior, 2 GB de RAM libres y un registro DNS `A` de `barcode.sofiaerp.com`
apuntando al servidor.

## Variables de entorno
Copiar `.env.example` a `.env`. Cada variable está explicada en el archivo. En producción:
`ENVIRONMENT=production` (desactiva los pagos de prueba), `PUBLIC_URL=https://barcode.sofiaerp.com`
(la cookie de sesión pasa a ser `Secure`) y SMTP configurado para verificar correos y recuperar contraseñas.

## Registro protegido con Cloudflare Turnstile
1. En dash.cloudflare.com, abrir **Turnstile** y añadir un widget para `barcode.sofiaerp.com` (modo «Managed»).
   No hace falta mover el DNS a Cloudflare.
2. Copiar las dos claves en `TURNSTILE_SITE_KEY` y `TURNSTILE_SECRET_KEY` del `.env` y repetir el `up -d`.
3. Comprobar: `curl https://barcode.sofiaerp.com/api/v1/auth/config` debe devolver la clave de sitio.

Con las claves vacías el registro funciona sin comprobación. Si Cloudflare no responde, no se crean cuentas.

## Modo A: en el mismo servidor que SOFIA ERP
El NGINX de SOFIA ya ocupa los puertos 80 y 443, así que BARCODE se conecta a su red.

1. Comprobar que hay un certificado que cubra el dominio: `certbot certificates`.
2. Ver el nombre de la red: `docker network ls | grep sofia-net-public` y ponerlo en `SOFIA_EDGE_NETWORK`.
3. Levantar:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.sofia.yml up -d --build
   ```
4. Copiar `nginx/edge-barcode.sofiaerp.com.conf.example` a
   `infrastructure/docker/nginx/conf.d/barcode.sofiaerp.com.conf`, revisar la ruta del certificado y:
   ```bash
   docker exec sofia-edge-router nginx -t && docker exec sofia-edge-router nginx -s reload
   ```
   Si `nginx -t` falla, borrar el archivo copiado antes de reiniciar nada.

## Modo B: servidor propio
```bash
mkdir -p /var/www/certbot
certbot certonly --standalone -d barcode.sofiaerp.com
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
```
Para renovar sin detener el servicio: `certbot certonly --webroot -w /var/www/certbot -d barcode.sofiaerp.com`
y después `docker compose exec nginx nginx -s reload`.

## Después de instalar
- Ingresar con `ADMIN_EMAIL` y cambiar la contraseña en «Mi cuenta». Luego se puede vaciar `ADMIN_PASSWORD` del `.env`.
- Revisar precios, límites e instrucciones de pago en «Administración».
- Programar el respaldo: `scripts/respaldo.sh` (la cabecera trae la línea de cron).

## Operación
- Estado: `docker compose ps` y `curl https://barcode.sofiaerp.com/api/health`.
- Registros: `docker compose logs -f backend` (rotan a 5 archivos de 10 MB).
- Actualizar: `git pull` y repetir el `up -d --build`; las migraciones se aplican al arrancar.
- Restaurar: `docker compose exec -T db pg_restore -U barcode -d barcode --clean < respaldo.dump`.

## Límites conocidos
- El límite de solicitudes del backend es por proceso (hay dos); NGINX aplica además un límite por IP.
- Por archivo: ZIP hasta 2 000 imágenes, PDF hasta 5 000 etiquetas, Excel hasta 50 000 filas.
