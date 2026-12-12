# Análisis del Excel de referencia

Archivo: `GENERADOR DE CÓDIGOS DE BARRAS - SOFIA ERP.xlsx` (una hoja, 472 filas de datos).
El archivo no se publica en el repositorio.

## Columnas
| Columna | Contenido |
|---|---|
| A `F1` | Correlativo, 1 a 472, sin saltos |
| B `F2` | Factor (constante escrita a mano, formato `0`) |
| C `P` | `=A*B` |
| D `N` | `=CEILING(suma,10)-suma`, con pesos 1,3,1,3… sobre los 12 caracteres de `P` |
| E `CODIGOS` | `=CONCATENATE(C,D)` (texto) |

## Factor por tramos
F2 **no** es el mismo en todas las filas:

| F1 | F2 | Dígitos de F2 |
|---|---|---|
| 1 – 3 | 300002222222 | 12 |
| 4 – 33 | 30000222222 | 11 |
| 34 – 333 | 3000022222 | 10 |
| 334 – 472 | 300002222 | 9 |

La regla implícita: cuando `F1 × F2` pasaría de 12 dígitos, a F2 se le quita su
último dígito. El sistema la reproduce exactamente.

## Comprobaciones
- Los 472 valores de `P` tienen 12 dígitos y los 472 códigos 13.
- Los 472 coinciden con el dígito verificador EAN-13 estándar. No hay duplicados.
- No hay ceros iniciales.

## Límites de la fórmula original y cómo se tratan
| Caso | Excel | SOFIA BARCODE |
|---|---|---|
| `P` con más de 12 dígitos | Calcularía el dígito sobre los 12 primeros y concatenaría el número entero (código inválido) | **Ajuste automático**: reduce el factor y lo informa por tramo. **Estricto**: error. Nunca trunca `P` |
| `P` con menos de 12 dígitos | `#VALUE!` | Error por defecto; opción explícita de completar con ceros a la izquierda |
| Códigos repetidos al cambiar de tramo | No se detectan | Se detectan y se informan |
