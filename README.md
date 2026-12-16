# dashboard_sequia — INSPIRAGUA

Sistema de alerta temprana de sequía para dos cuencas piloto de Caldas:
**quebrada Grande** y **río Tapias**. Continúa el trabajo del contrato
387-2025, que calculaba indicadores sobre series históricas cerradas; aquí los
indicadores se calculan en **ventanas móviles** sobre datos que llegan cada
semana.

## Qué calcula

Para cada cuenca, en los cortes del **1, 11 y 21** de cada mes, sobre la
ventana de **30 días** que termina en el corte:

| Indicador | Qué es | Unidad | Tablero |
|---|---|---|---|
| `SPI` | lluvia acumulada en la ventana, estandarizada por gamma mixta | adimensional, recortado a ±3.09 | **sí** |
| `SPI_90` | el mismo SPI, con la lluvia acumulada en 90 días | adimensional, recortado a ±3.09 | **sí** |
| `DSL_dias` | días sin lluvia (< 1 mm) en la ventana | días | **sí** |
| `DSL_pct` | esos mismos días secos como percentil de la climatología | 0–100 | respaldo |
| `DSL_anom` | esos mismos días secos menos la media de la climatología | días | respaldo |
| `ONI` / `RONI` | índices del Niño 3.4, del CPC de la NOAA | adimensional | **sí** |

La columna `ventana_dias` dice el largo de cada ventana. Para calcular el SPI con
otro largo basta con agregarlo a `ventanas.spi_adicionales` en el YAML.

La columna `publicar` del CSV marca cuáles van al tablero. `DSL_pct` y
`DSL_anom` quedan calculados para poder responder si un conteo alto es raro o
es lo normal del mes; `DSL_anom` además da continuidad con el `anomalia_dias`
que publicaba el pipeline del 387.

`DSL_dias` es un conteo, así que no depende de la climatología: se publica
aunque la muestra de calibración sea demasiado corta para el percentil. Es la
única salida que sobrevive cuando el histórico no alcanza.

El principio es el mismo para todos: el valor del corte se agrega sobre
`[t−29, t]` y se estandariza contra **la misma ventana calendario** en cada año
del periodo de calibración. Así el indicador no arrastra estacionalidad.

**Calibración:** 1991-2020, la normal climatológica vigente para Colombia, con
series del IDEAM (`data/historico/`).
**Operación:** estaciones del SIMAC, descargadas del CDIAC.

Si una ventana no reúne los días con dato que exige el YAML, el corte sale como
**no calculable**, con el motivo. No se rellena ni se sustituye por otra
estación.

### Ventanas incompletas

A una ventana le puede faltar hasta el 20 % de los días, 6 de 30 o 18 de 90. Para que un día sin dato
no cuente como un día sin lluvia, la lluvia y los días secos se llevan a la
ventana completa, × largo de la ventana / días con dato, igual en la operación que en la
climatología (`ventanas.escalar_faltantes` en el YAML). No se inventa ningún
dato diario: solo se ajusta el total. El CSV guarda lo medido en `valor_bruto` y
lo que se comparó en `valor_equivalente`; el tablero muestra lo medido.

Quitando 6 días a ventanas completas de 1991-2020, el SPI sin escalar queda en
promedio 0.56 más seco en quebrada Grande y 0.42 en Tapias. Escalado, el sesgo
es de 0.01 y 0.04, aunque cada corte conserva un error medio de 0.31 y 0.25.

### Confianza del SPI

Cada corte con días faltantes se revisa solo, siempre con la misma regla:

1. Se calcula el SPI como si no hubiera llovido en los días sin dato.
2. Se calcula como si hubiera llovido mucho: el percentil 90 de lo que cayó en
   **esas mismas fechas** en los años de calibración
   (`confianza.cuantil_faltantes` en el YAML).
3. Si esos dos valores y el publicado caen en la misma categoría, es **firme**.
   Si no, es **preliminar**.

La marca queda en la columna `confianza` del CSV, para quien revise los datos.
El tablero no la muestra.

En la misma prueba, con 2, 4 y 6 días faltantes, la categoría resultó
equivocada en el 1 a 3 % de los firmes y en el 32 a 40 % de los preliminares.
Escalar hace que se escapen algunas sequías que sin escalar sí se veían: las
127 que se escaparon quedaron marcadas como preliminares.

**Que un valor sea extremo o no tenga antecedentes no lo vuelve preliminar.** El
tope de ±3.09 se publica como «≤ -3.09» porque ahí el número es una cota. La
regla solo evalúa los días faltantes: no detecta un pluviómetro que mida mal;
para eso hay que contrastarlo con estaciones vecinas.

## Cómo se corre

**Cualquiera debe poder lanzarlo desde un clon limpio.** Lo único que se pone a
mano, una sola vez, es el token del CDIAC en `config/cdiac_credenciales.txt`, en
una sola línea. Ese archivo está en el `.gitignore` y no se sube nunca.

Las librerías no hay que prepararlas. Si al Python que lo lanza le falta alguna,
`corp_entorno.py` crea `.venv` dentro del proyecto, instala `requirements.txt` y
vuelve a lanzar la corrida ahí. Solo pasa la primera vez y necesita internet.

Todo va en un comando:

```bash
python src/corp_actualizar.py
```

Encadena los cuatro pasos —descarga, ENSO, cálculo y tablero—, deja bitácora en
`salidas/bitacora/` y avisa si alguna estación lleva dos cortes o más sin
reportar. Devuelve 0 si todo salió bien y 1 si algún paso falló.

En Windows, `actualizar.bat` hace lo mismo usando el venv sin tener que
activarlo, y su encabezado trae el comando `schtasks` para programarlo. El
CDIAC actualiza los **jueves**, así que la corrida natural es los viernes.

Los pasos también se pueden correr sueltos:

```bash
python src/descarga/corp_cdiac.py        # CDIAC -> data/raw/ y data/processed/
python src/descarga/corp_enso.py         # NOAA  -> data/enso/oni_roni.csv
python src/sequia/corp_indicadores.py    # cálculo -> salidas/
python src/dashboard/corp_tablero.py     # tablero -> dashboard/
```

Los tres son idempotentes: se pueden volver a correr sin duplicar nada.
`corp_cdiac.py` acumula en `data/raw/` y sigue desde el último dato que tenga
en disco hasta ayer, así que resuelve solo el desfase de la actualización
semanal del CDIAC. La primera vez, con `data/raw/` vacío, trae 400 días de
historia, no la serie completa desde que se instaló cada estación.

Los tres pasos están aislados: si falla la descarga del ENSO, igual se calculan
los indicadores con lo que haya, y la bitácora registra cuál falló y por qué.
Está verificado, no solo documentado.

**Toda la configuración va en código o en YAML, nunca en argumentos de
terminal.** Los parámetros metodológicos —periodo de calibración, largo de
ventana, umbrales, días de corte— están en `config/<cuenca>.yaml`. Los
operativos —rango de descarga, modo de cálculo— son constantes al principio de
cada script, en un bloque marcado `Configuración (editar aquí)`.

### Nada puesto a mano en los resultados

Lo que muestra el tablero se calcula en cada corrida. Las `observaciones` de
`estaciones_simac.csv` son notas para quien mantiene la lista: no salen al
tablero ni cambian el cálculo. Un juicio sobre los datos de una estación tiene
que salir de una regla en el código, no de una frase en un archivo.

`tests/test_corrida_completa.py` lo vigila: copia solo los archivos versionados,
simula el CDIAC y la NOAA, corre la cadena entera y comprueba el tablero.

## Estructura

```
config/          un YAML por cuenca: parámetros metodológicos
data/
  cuencas/       polígonos (shapefile, EPSG:9377)
  estaciones/    estaciones seleccionadas + catálogo del CDIAC (ver su README)
  historico/     series de calibración del IDEAM (ver su README)
  enso/          ONI y RONI acumulados
  raw/           5 minutos como los entrega el CDIAC      ·  no versionado
  processed/     diarios agregados                        ·  no versionado
src/
  corp_actualizar.py   orquestador de la corrida semanal
  descarga/      corp_cdiac.py, corp_enso.py
  dashboard/     corp_tablero.py
  sequia/        corp_ventanas.py (núcleo), corp_thiessen.py,
                 corp_config.py, corp_indicadores.py
dashboard/
  corp_tablero_sequia.html   el tablero vivo                ·  no versionado
  logos/         se incrustan en el encabezado
  ejemplo/       una copia fechada, para verlo sin correr nada
  historial/     una copia por día de corrida completa     ·  no versionado
salidas/         indicadores y pesos de Thiessen            ·  no versionado
  bitacora/      registro de cada corrida                   ·  no versionado
tests/
```

**Lo que no se versiona se regenera.** Un clon recién hecho no trae datos ni
tablero: aparecen al correr la cadena. Se dejan fuera a propósito, porque los
reescribe cada corrida y versionarlos llena el historial de diferencias en
archivos que nadie edita a mano. Para ver el resultado sin correr nada está
`dashboard/ejemplo/`.

## El tablero

`dashboard/corp_tablero_sequia.html` se regenera en cada corrida y **abre con
doble clic**: los datos van embebidos y los gráficos son SVG escrito a mano,
sin Plotly ni CDN. No necesita servidor ni conexión, que es como se va a
consultar en campo.

Muestra por cuenca el último SPI y los días sin lluvia, la serie de los últimos
tres meses, el estado de las estaciones y los pesos de Thiessen que se usaron.

Los cortes que no se pudieron calcular aparecen **en gris y rotulados «sin
dato»**, no como cero ni como un hueco. En un tablero de sequía un hueco sin
explicación se lee como «no hay sequía», que es lo contrario de lo que pasa
cuando falta el dato.

Para ajustar cuánta historia se muestra, `MESES_A_MOSTRAR` en
`src/dashboard/corp_tablero.py`.

## Validación

`corp_ventanas.py` es el núcleo y está validado contra el pipeline del contrato
387: con corte el último día de cada mes y ventana igual a los días del mes, el
SPI por ventanas reproduce el SPI-1 de `climate_indices` sobre quebrada Grande
1985-2024 — **r = 1.0000, MAE = 0.0019**, error máximo 0.0256, y coincidencia
del 100 % en el umbral de SPI < −1 sobre 462 meses comparables.

Con ventanas de tres meses reproduce también el SPI-3, con r = 1.0000 y
MAE = 0.0032 sobre 441 meses sin días faltantes.

`corp_thiessen.py` se verifica contra geometría de respuesta conocida, y
`corp_enso.py` contra la regla de que un pronóstico escrito a mano sobrevive
hasta que el CPC publica el observado de esa temporada.

```bash
pip install -r requirements-pruebas.txt
python -m pytest tests/ -v
```

## Thiessen dinámico

Con dos o más estaciones disponibles, la serie areal se pondera por polígonos
de Thiessen recortados con el límite de la cuenca. **Los polígonos se
recalculan con el subconjunto de estaciones que tiene dato cada día**, no se
renormalizan unos pesos fijos. No es lo mismo: si cae una estación, el área que
atendía no se reparte en proporción a los pesos de las demás, se reparte según
quién quede más cerca de cada punto del terreno. En un caso de prueba con tres
estaciones asimétricas la diferencia entre los dos criterios es de media
cuenca. Con una sola estación disponible, su peso es 1.

Cada corrida escribe en `salidas/thiessen_<cuenca>.csv` los pesos que se usaron
y cuántos días aplicó cada combinación. Sin eso no se puede auditar un valor
después.

## Estado

**Río Tapias funciona.** Dos estaciones reportando dentro de la cuenca —Neira
Alcaldía (1973 m) y Río Tapias (825 m)— y los cuatro cortes de noviembre de
2026 calculables. La serie areal saca los cuatro aunque Neira Alcaldía sola
solo alcance tres: los días que esa falló los cubrió la otra.

**Quebrada Grande depende de una sola estación.** De sus tres estaciones, una
está muda desde septiembre de 2026 y otra no está habilitada en el sistema de
consultas del CDIAC. La única que responde es Marmato Alcaldía, que está fuera
de la cuenca y hoy no tiene otra configurada para contrastarse. Cuántos días y registros
entregó en cada ventana lo calcula el tablero en cada corrida.

**Fuera de alcance por ahora:** SSI (la estación Río Tapias solo entrega caudal
en el 9.9 % de sus registros), y SPEI, ETP, ETR, IA y SDI por decisión
metodológica.
