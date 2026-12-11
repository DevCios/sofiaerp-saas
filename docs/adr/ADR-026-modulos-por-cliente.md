# ADR-026: Módulos personalizados por cliente en el Odoo compartido

- **Estado:** Aceptado
- **Fecha:** 2026-12-11
- **Relacionado:** ADR-002 (base de datos por cliente), ADR-015 (dbfilter)

## Contexto

Algunos clientes necesitan módulos propios. Todos comparten el mismo proceso de Odoo, así que cualquier módulo
presente en `addons_path` aparece en la lista de Aplicaciones de todas las bases.

## Decisión

1. **Carpeta por cliente fuera del repositorio público:** `/opt/sofiaerp-clientes/<cliente>/<modulo>/`, montada en el
   contenedor como `/mnt/clientes` (solo lectura). `<cliente>` es el subdominio; `-` y `_` se tratan igual
   (`pruebas-tippic` → base `sofia_tenant_pruebas_tippic`).
2. **Rutas automáticas:** el entrypoint de Odoo agrega a `addons_path` cada carpeta de cliente que tenga módulos.
   Un cliente nuevo solo requiere reiniciar `odoo-runtime`.
3. **Módulo `sofia_addons_cliente`**, instalado en la plantilla y en todas las bases:
   - una restricción `ir.access` oculta los módulos de carpetas de otros clientes;
   - instalar un módulo ajeno (directo o como dependencia) se rechaza;
   - el cliente no puede desinstalar este módulo.

## Consecuencias y límites

- **Es ocultamiento, no aislamiento.** El código de todos corre en el mismo proceso: un módulo defectuoso puede
  afectar a los demás, y quien pueda ejecutar código Python en su base podría leer archivos de otros clientes.
  Riesgo aceptado por el responsable del proyecto. Para aislar: contenedor de Odoo propio.
- Los nombres técnicos de módulo deben ser únicos: usar el prefijo del cliente.
- Un `__manifest__.py` con errores en cualquier carpeta puede afectar a todas las bases: probar antes de copiar.
- Los comandos `-i`/`-u` de consola no aplican el filtro: son solo para el administrador del servidor.

## Uso

1. Copiar (o clonar desde un repositorio privado) los módulos en `/opt/sofiaerp-clientes/<cliente>/`.
2. `docker compose restart odoo-runtime`.
3. En la base del cliente: Aplicaciones → Actualizar lista de aplicaciones → instalar.
4. Para actualizarlo: copiar la versión nueva y ejecutar
   `safe_update.sh <modulo> sofia_tenant_<cliente>`. La carpeta de clientes se usa en vivo: la vuelta atrás del
   script no la cubre.

## Instalación inicial en el servidor

```bash
cd /opt/sofiaerp && git pull && cd infrastructure/docker && docker compose up -d --build odoo-runtime
bash /opt/sofiaerp/infrastructure/scripts/safe_update.sh sofia_addons_cliente --all --install
```
