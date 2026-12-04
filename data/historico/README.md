# Series históricas de calibración

Estos dos archivos son la **climatología** contra la que se estandarizan los
indicadores. No son datos de operación: lo que se mide hoy viene del SIMAC, a
`data/processed/`, y se compara contra estas series.

El periodo de calibración lo define `calibracion.anios` en el YAML de cada
cuenca —hoy **1991-2020**, la normal climatológica vigente para Colombia—, no
el contenido del archivo. Por eso aquí se guarda la serie completa: cambiar de
periodo no obliga a conseguir datos de nuevo, y queda por escrito con qué se
calculó cada valor.

---

## `historico_q_grande.csv`

| | |
|---|---|
| Cuenca | Quebrada Grande (microcuenca "Q. Grande, Rodas", 19.9 km²) |
| Fuente | IDEAM |
| Origen | copia sin modificar del archivo del contrato 387-2025 |
| Columnas | `date`, `PPT`, `Tmedia`, `Caudal_CH`, `Caudal_NH` |
| Fechas | `dd/mm/aaaa`; vacíos como `#N/D` |
| Periodo | 1985-04-01 a 2024-12-31 (14 520 días) |
| Cobertura de `PPT` | 96.7 % |
| Total anual medio | 2 543 mm (años con cobertura ≥ 95 %) |

`PPT` es una **serie areal ya fusionada** de varias estaciones, no el registro
de un pluviómetro. Por eso el YAML la declara como una sola estación llamada
`PPT_cuenca` y sin coordenadas: no tiene un punto al que asignarle un polígono
de Thiessen.

El archivo trae una coma final en cada línea, así que pandas crea una columna
`Unnamed: 5` vacía. Es inofensivo y se dejó tal cual para no alterar el
original.

`Caudal_CH` y `Caudal_NH` no se usan: esta cuenca no tiene caudal operativo
después de 2016, así que no se calcula SSI.

---

## `historico_rio_tapias.csv`

| | |
|---|---|
| Cuenca | Río Tapias (335.5 km²) |
| Fuente | IDEAM — estación **La Cristalina** |
| Origen | generado desde `DATOS_TAPIAS.xlsx`, hoja `Sheet1` |
| Columnas | `date`, `PPT_LaCristalina`, `Q_LaPaila` |
| Fechas | `dd/mm/aaaa` |
| Periodo | 1980-01-01 a 2025-12-31 (16 802 filas) |
| Cobertura de `PPT_LaCristalina` | 88.0 % en toda la serie; 92.2 % dentro de 1991-2020 |
| Total anual medio | 1 989 mm (años con cobertura ≥ 95 %) |

Del Excel original se tomaron solo esas dos columnas. **Quedaron fuera a
propósito** `Q_LaPaila_rellenada`, porque el relleno introduce valores que no
se midieron, y `Q_Tapias`, que es una serie distinta. Después de agregar
`Q_LaPaila` se verificó que la columna de precipitación quedara idéntica byte
a byte a la versión anterior del archivo.

### Limitación conocida

La Cristalina **no reportó entre 2019 y 2023**: 550 días seguidos sin dato, con
2020 vacío por completo. Dentro de 1991-2020 eso deja el 8.5 % de las ventanas
de 30 días en NaN, de modo que en la práctica cada corte se calibra con 27 o 28
años, no con 30. El YAML exige un mínimo de 25
(`ventanas.min_anios_calibracion`), que se cumple.

Se documenta, no se rellena. Completar el hueco con otra estación mezclaría
climatologías de fuentes distintas dentro de una misma muestra, que es
precisamente lo que la estandarización supone que no ocurre.

`Q_LaPaila` todavía no entra al cálculo. La estación de La Paila queda **aguas
abajo** del punto donde mide el SIMAC, así que sus caudales hay que
transponerlos al punto operativo antes de poder calibrar un SSI. Ese análisis
se hace aparte; aquí solo entrará la serie resultante.
