# Estaciones

## `estaciones_simac.csv`
**Lo edita una persona.** Es la lista de estaciones que entran al cálculo, una
fila por estación y variable. Las columnas de la izquierda se llenan a mano;
`station_sk`, `nombre`, `station_type_id` y `net_id` salen del catálogo.

La columna `activa` decide si la estación se descarga y se usa: solo `si`
entra. Las que están en `no` se conservan a propósito, con el motivo en
`observaciones`, para no volver a investigar por qué se descartaron.

## `cdiac_catalogo_estaciones.csv`
**Generado, no editar.** Las 144 estaciones que publica el CDIAC, con los 36
campos que entrega su API, ordenadas por nombre. Ningún script lo lee: está
para consultar de dónde salió cada `station_sk` y para escoger estaciones
nuevas sin tener que abrir el navegador.

Origen: `POST /etl-cdiac/api/querySystem/getStationsByTypology`, descargado el
2026-12-04.

Vale la pena conocer tres columnas:

- `tare` — la tara del limnímetro, en centímetros, para 34 estaciones
  hidrometeorológicas. Río Tapias tiene `537 cm`. Es metadato de instalación
  que hace falta para pasar de nivel a caudal.
- `query_syst_active` — si la estación se puede consultar. Dos del catálogo
  están en `false` pese a estar transmitiendo, entre ellas Río Supía - San
  Cayetano.
- `active` **no es de fiar**: el catálogo daba por activas dos estaciones que
  llevaban meses sin reportar. La única prueba válida es consultar los datos.
