"""Datos vectoriales para el estilo «Atlas»: carreteras, ríos y poblados (Overture Maps) de una provincia.

Todo se devuelve en EPSG:32619 (UTM 19N) y se cachea por provincia en `carpeta_datos` (pickle).
Overture se lee con DuckDB directamente desde S3 (sin cuentas). Si falla, las funciones devuelven listas vacías
y el mapa se dibuja igual, sin esa capa.
"""
import os, pickle, re
import numpy as np
from pyproj import Transformer
from shapely import wkb
from shapely.ops import transform as _tr

UTM = 32619
# jerarquía de carreteras -> (orden de dibujo, ancho relativo)
CLASES_VIA = {"motorway": 4, "trunk": 4, "primary": 3, "secondary": 2, "tertiary": 1, "residential": 0, "unclassified": 0,
              "living_street": 0, "service": -1, "track": -1, "pedestrian": -1, "path": -2, "footway": -2, "cycleway": -2, "steps": -2}
# jerarquía de poblados -> nivel (0 = el más importante)
NIVEL_POBLADO = {"city": 0, "town": 1, "village": 2, "hamlet": 3, "neighborhood": 3}


def _ver():
    import capas_geo as cg
    return cg._version_overture()


def _con():
    import duckdb
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region='us-west-2';")
    return con


def _bbox_ll(geom_utm, margen=0.01):
    T = Transformer.from_crs(UTM, 4326, always_xy=True)
    x0, y0, x1, y1 = geom_utm.bounds
    (w, e), (s, n) = T.transform([x0, x1], [y0, y1])
    return w - margen, s - margen, e + margen, n + margen


def _a_utm(g):
    T = Transformer.from_crs(4326, UTM, always_xy=True)
    return _tr(lambda x, y, z=None: T.transform(x, y), g)


def _cache(carpeta, nombre, fn):
    os.makedirs(carpeta, exist_ok=True)
    f = os.path.join(carpeta, nombre)
    if os.path.exists(f):
        try: return pickle.load(open(f, "rb"))
        except Exception: pass
    r = fn()
    pickle.dump(r, open(f, "wb"))
    return r


def _leer(con, ver, theme, typ, bb, cols):
    w, s, e, n = bb
    ruta = f"s3://overturemaps-us-west-2/release/{ver}/theme={theme}/type={typ}/*"
    return con.execute(f"SELECT {cols} FROM read_parquet('{ruta}', hive_partitioning=1) "
                       f"WHERE bbox.xmin<={e} AND bbox.xmax>={w} AND bbox.ymin<={n} AND bbox.ymax>={s}").fetchall()


def carreteras(geom, carpeta, slug):
    """Lista de (clase, nivel, LineString UTM) recortada al límite (con holgura). nivel: 4 autopista … 0 calle … -2 sendero."""
    def f():
        con = _con(); ver = _ver(); bb = _bbox_ll(geom)
        filas = _leer(con, ver, "transportation", "segment", bb, "class, subtype, ST_AsWKB(geometry)")
        caja = geom.buffer(1500); out = []
        for clase, subt, g in filas:
            if subt != "road": continue
            niv = CLASES_VIA.get(clase, 0)
            if niv <= -2: continue
            try: ln = _a_utm(wkb.loads(bytes(g)))
            except Exception: continue
            if not ln.intersects(caja): continue
            out.append((clase, niv, ln.intersection(caja)))
        return out
    try: return _cache(carpeta, f"atlas_vias_{slug}.pkl", f)
    except Exception as ex:
        print("  (carreteras no disponibles:", repr(ex)[:120], ")"); return []


def rios(geom, carpeta, slug):
    """Lista de (nombre|None, tipo, LineString UTM): ríos y arroyos (tipo 'river'/'stream') con nombre si lo tienen."""
    def f():
        con = _con(); ver = _ver(); bb = _bbox_ll(geom)
        filas = _leer(con, ver, "base", "water", bb, "class, subtype, names.primary, ST_AsWKB(geometry)")
        caja = geom.buffer(1500); out = []
        for clase, subt, nombre, g in filas:
            if clase not in ("river", "stream") and subt not in ("river", "stream"): continue
            try: gg = _a_utm(wkb.loads(bytes(g)))
            except Exception: continue
            if gg.geom_type not in ("LineString", "MultiLineString"): continue
            if not gg.intersects(caja): continue
            for p in getattr(gg, "geoms", [gg]):
                out.append((nombre, clase or subt, p.intersection(caja)))
        return out
    try: return _cache(carpeta, f"atlas_rios_{slug}.pkl", f)
    except Exception as ex:
        print("  (ríos no disponibles:", repr(ex)[:120], ")"); return []


def cuerpos_agua(geom, carpeta, slug):
    """Polígonos de agua (lagos, embalses) en UTM."""
    def f():
        con = _con(); ver = _ver(); bb = _bbox_ll(geom)
        filas = _leer(con, ver, "base", "water", bb, "class, subtype, ST_AsWKB(geometry)")
        out = []
        for clase, subt, g in filas:
            try: gg = _a_utm(wkb.loads(bytes(g)))
            except Exception: continue
            if gg.geom_type in ("Polygon", "MultiPolygon") and gg.area > 2e4 and gg.intersects(geom): out.append(gg)
        return out
    try: return _cache(carpeta, f"atlas_agua_{slug}.pkl", f)
    except Exception as ex:
        print("  (cuerpos de agua no disponibles:", repr(ex)[:120], ")"); return []


def poblados(geom, carpeta, slug):
    """Lista de (nombre, nivel, x, y) con nivel 0 ciudad … 3 paraje; solo los que caen dentro del límite."""
    def f():
        con = _con(); ver = _ver(); bb = _bbox_ll(geom, 0.0)
        filas = _leer(con, ver, "divisions", "division", bb, "subtype, class, names.primary, ST_AsWKB(geometry)")
        out = []; T = Transformer.from_crs(4326, UTM, always_xy=True)
        from shapely.geometry import Point
        for subt, clase, nombre, g in filas:
            clave = clase if subt == "locality" else subt
            if clave not in NIVEL_POBLADO or not nombre: continue
            p = wkb.loads(bytes(g))
            if p.geom_type != "Point": continue
            x, y = T.transform(p.x, p.y)
            if geom.contains(Point(x, y)): out.append((nombre, NIVEL_POBLADO[clave], x, y))
        return out
    try: return _cache(carpeta, f"atlas_poblados_{slug}.pkl", f)
    except Exception as ex:
        print("  (poblados no disponibles:", repr(ex)[:120], ")"); return []


def _norm(s):
    return re.sub(r"\s+", " ", s).strip()


def nombre_rio(n):
    """«Mao» -> «Río Mao»; deja tal cual si ya empieza por Río/Arroyo/Cañada…"""
    n = _norm(n)
    if re.match(r"(?i)^(r[ií]o|arroyo|ca[ñn]ada|cañada|canal|quebrada|guayubín)\b", n): return n
    return f"Río {n}"
