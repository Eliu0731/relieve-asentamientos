# Mapas Atlas de provincias de la República Dominicana

[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Eliu0731/relieve-asentamientos/blob/main/mapas_atlas_colab.ipynb)

Mapas de estilo «atlas» para cualquier provincia: relieve a color hipsométrico (de verde a pardo), zonas urbanas en naranja,
carreteras, ríos y poblados jerarquizados (ciudad, pueblo, aldea, paraje), sobre papel crema con título serif, doble barra de
escala (km y millas), escala numérica y créditos. **Solo cambia el nombre de la provincia.**

![Ejemplo: Valverde](ejemplos/atlas_valverde.jpg)

## Uso rápido

En Google Colab: pulsa el botón **Abrir en Colab** de arriba (abre `mapas_atlas_colab.ipynb`), ejecuta las celdas y elige la provincia en la lista desplegable. El mapa solo se genera al pulsar **Generar mapa** y el JPG se descarga solo al terminar.

En terminal:

```bash
pip install -r requirements.txt
python mapa_atlas.py Valverde -o valverde.jpg                 # relieve rápido (Python)
python mapa_atlas.py "La Vega" --motor blender --muestras 48  # relieve renderizado con Blender (Cycles)
```

En Python:

```python
from mapa_atlas import generar
generar("Valverde", motor="python", ancho=5000, ancho_cm=60)
```

Opciones útiles de `generar`: `titulo`, `subtitulo`, `region`, `autor`, `dem` (`cop30`, `gem15`, `terrarium`), `anio` (2017–2024),
`escala` (denominador fijo), `carreteras/rios/poblados/urbano/agua` (`True`/`False`), `picos` (número de picos a rotular, 0 = apagado; cimas de GeoNames), `max_poblados`, `gamma` (más bajo = más
amarillo y pardo), `min_urbano_ha`, `exageracion`, `azimut`, `elevacion`, `sombra` (sombra de la provincia sobre el papel, opuesta al sol; `True` por defecto) y `sombra_fuerza`.

## Motores de relieve

| Motor | Qué hace | Requisitos |
|---|---|---|
| `python` | Sombreado multiescala propio, normalizado para que el terreno llano conserve su color | ninguno |
| `blender` | Render cenital con Cycles (sol y luz ambiente); el brillo se calibra con el terreno llano | módulo `bpy` (`pip install bpy`, Python 3.11/3.13) o Blender portable (`mapa_blender.instalar_blender()`) |

## Datos

- **Relieve:** Copernicus GLO-30 (30 m), o GEM-15 de Google (15 m) / AWS Terrarium con `dem=`.
- **Zonas urbanas y agua:** Esri Land Cover 10 m (clases «área construida» y «agua»), limpiadas y suavizadas.
- **Carreteras, ríos y poblados:** Overture Maps Foundation (transportation, base/water, divisions), leídas con DuckDB desde S3.
  Se guardan en caché por provincia en `datos_atlas/`.
- **Picos (opcionales):** cimas de GeoNames (`picos=N`, o la casilla «Picos» del panel), con triángulo, nombre y altitud.
- **Límites:** IGN-RD, División Político-Administrativa 2023 (`provincias.gpkg`, incluido).
- **Tipografías:** Fira Sans y Liberation Serif (licencia OFL, en `fuentes/`).

## Escala numérica

La escala «1:xx 000» se calcula suponiendo que el lienzo se imprime con el ancho `ancho_cm` (60 cm por defecto) y se rotula
junto a ese dato. Si imprimes a otro ancho, vuelve a generar con ese `ancho_cm`, o fija `escala=` para obtener el ancho necesario.
Las barras de km y millas sí son exactas para cualquier tamaño.

## Limitaciones

- «Área construida» de Esri puede incluir terreno desnudo, canteras o instalaciones grandes; las manchas menores de
  `min_urbano_ha` (2,5 ha) se descartan.
- Los nombres de poblados dependen de Overture; en algunas provincias habrá menos parajes que en otras.
- Los ríos se rotulan solo si tienen nombre y tramo largo (≥ 4 km) dentro de la provincia.
- Los nombres de poblados repetidos (a menos de 4 km) se rotulan una sola vez.

## Estructura

```
mapa_atlas.py        generador del mapa (CLI y función generar)
atlas_datos.py       carreteras, ríos y poblados (Overture) con caché
panel_atlas.py       panel ipywidgets (lista de provincias) para Colab
mapas_atlas_colab.ipynb
mapa_cobertura.py    carga de límites, cobertura Esri y DEM
mapa_blender.py, render_bl.py   motor Blender
provincias.gpkg, municipios.gpkg, fuentes/
```

Elaborado con Claude.
