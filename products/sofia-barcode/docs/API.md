# API REST (`/api/v1`)

Documentación interactiva en `/api/docs` y esquema en `/api/openapi.json`.

## Autenticación
- **Sistemas externos** (plan con API): cabecera `X-API-Key`. Se crea en «Mi cuenta». Sirve para códigos,
  plantillas y consumo; no permite tocar la cuenta, los pagos ni la administración.
- **Navegador**: cookie de sesión más la cabecera `X-Requested-With: sofia-barcode`.

## Errores
```json
{ "error": { "code": "limite_alcanzado", "message": "Necesitas 5 códigos y te quedan 2 en el plan Gratis." } }
```

## Ejemplos
```bash
curl https://barcode.sofiaerp.com/api/v1/barcodes -H "X-API-Key: $CLAVE" \
  -H "Content-Type: application/json" -d '{"format":"ean13","value":"750103131130","label":"Arroz 1 kg"}'

curl https://barcode.sofiaerp.com/api/v1/barcodes/bulk -H "X-API-Key: $CLAVE" \
  -H "Content-Type: application/json" -d '{"method":"formula","factor":300002222222,"start":1,"quantity":50}'

curl -o codigo.png "https://barcode.sofiaerp.com/api/v1/barcodes/1/download?type=png" -H "X-API-Key: $CLAVE"
```

## Rutas principales
| Ruta | Uso |
|---|---|
| `POST /barcodes` | Generar un código |
| `POST /barcodes/bulk` | Lote (`list`, `range`, `formula`); `dry_run` para previsualizar |
| `POST /barcodes/bulk/import` | Lote desde Excel |
| `POST /barcodes/validate`, `/preview` | Validar y ver una muestra sin consumir |
| `GET /barcodes`, `/barcodes/history` | Códigos y generaciones |
| `GET /barcodes/{id}/image`, `/download` | Imagen PNG, SVG o PDF |
| `POST /barcodes/export` | ZIP, PDF de etiquetas o Excel |
| `/templates` | Plantillas de etiquetas |
| `GET /plans`, `/usage` | Planes y consumo |
| `/subscriptions`, `/payments/webhook/{proveedor}` | Contratación y notificación de pago |
| `/auth`, `/users/me` | Cuenta, sesiones y claves API |
| `/admin` | Administración (rol administrador) |

## Integrar un proveedor de pagos (SOFIA PAY)
Implementar `PaymentProvider` en `backend/app/services/payments.py`: `instructions` y `parse_notification`,
que debe **verificar la firma** antes de devolver nada. Registrarlo en `providers()`. La activación de la
suscripción ocurre solo en `apply`, que además comprueba importe y moneda y no se repite.
