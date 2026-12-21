"""Mapa «Atlas» de una provincia de la República Dominicana: relieve a color hipsométrico, zonas urbanas en naranja,
carreteras, ríos y poblados jerarquizados, sobre papel crema con columna tipográfica a la izquierda.

Uso (terminal):   python mapa_atlas.py Valverde -o valverde.jpg
                  python mapa_atlas.py "La Vega" --motor blender
Uso (Python):     from mapa_atlas import generar; generar("Valverde")

Datos (todo público, sin cuentas): Copernicus GLO-30 (AWS), Esri Land Cover 10 m (zonas urbanas y agua), Overture Maps
(carreteras, ríos, poblados), límites provinciales del IGN-RD (incluidos en provincias.gpkg).
Motores de relieve: «python» (sombreado propio, rápido) o «blender» (Cycles, vista cenital; necesita bpy o Blender).
"""
import argparse, json, math, os, subprocess, sys, unicodedata
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from scipy import ndimage as ndi
Image.MAX_IMAGE_PIXELS = None
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import mapa_cobertura as mc
import atlas_datos as ad

REGIONES = {
    "Cibao Norte": ["Santiago", "Espaillat", "Puerto Plata"],
    "Cibao Sur": ["La Vega", "Monseñor Nouel", "Sánchez Ramírez"],
    "Cibao Nordeste": ["Duarte", "Hermanas Mirabal", "María Trinidad Sánchez", "Samaná"],
    "Cibao Noroeste": ["Valverde", "Montecristi", "Dajabón", "Santiago Rodríguez"],
    "Valdesia": ["San Cristóbal", "Peravia", "San José de Ocoa", "Azua"],
    "Enriquillo": ["Barahona", "Bahoruco", "Independencia", "Pedernales"],
    "El Valle": ["San Juan", "Elías Piña"],
    "Yuma": ["La Altagracia", "La Romana", "El Seibo"],
    "Higüamo": ["San Pedro de Macorís", "Hato Mayor", "Monte Plata"],
    "Ozama": ["Distrito Nacional", "Santo Domingo"],
}
PAPEL = (244, 238, 221)
TINTA = (42, 34, 28)
PARDO = (122, 98, 78)
NARANJA = (226, 112, 52)
AGUA = (96, 150, 192)
RIO = (84, 138, 184)
# rampa hipsométrica: (t, color) con t = altura relativa dentro de la provincia
RAMPA = [(0.00, (112, 163, 72)), (0.14, (124, 170, 70)), (0.30, (170, 192, 76)), (0.48, (228, 210, 92)),
         (0.66, (216, 164, 68)), (0.83, (165, 116, 68)), (1.00, (118, 82, 60))]


def _quitar_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


def region_de(provincia):
    k = _quitar_acentos(provincia)
    for r, ps in REGIONES.items():
        if any(_quitar_acentos(p) == k for p in ps): return r
    return None


def hipsometrico(t):
    """t en [0, 1] (array) -> RGB float (…, 3)."""
    xs = [p[0] for p in RAMPA]
    return np.stack([np.interp(t, xs, [p[1][c] for p in RAMPA]) for c in range(3)], -1)


def _fuente(peso, tam):
    arch = {"Light": "FiraSans-Light.ttf", "Regular": "FiraSans-Regular.ttf", "Medium": "FiraSans-Medium.ttf",
            "SemiBold": "FiraSans-SemiBold.ttf", "Bold": "FiraSans-Bold.ttf", "Italic": "FiraSans-Italic.ttf",
            "LightItalic": "FiraSans-LightItalic.ttf", "SerifRegular": "LiberationSerif-Regular.ttf",
            "SerifBold": "LiberationSerif-Bold.ttf", "SerifItalic": "LiberationSerif-Italic.ttf"}[peso]
    for c in (os.path.join(AQUI, "fuentes", arch), f"/usr/share/fonts/truetype/google-fonts/ofl/firasans/{arch}",
              f"/usr/share/fonts/truetype/liberation/{arch}", "DejaVuSerif.ttf" if peso.startswith("Serif") else "DejaVuSans.ttf"):
        try: return ImageFont.truetype(c, max(8, int(tam)))
        except Exception: pass
    return ImageFont.load_default()


# ------------------------------------------------------------------ relieve ---
def _sombreado(z, cs, ex, az=315.0, el=38.0):
    """Sombreado multiescala normalizado: 1.0 = terreno plano; <1 sombra, >1 cara iluminada."""
    a, e = math.radians(az), math.radians(el)
    L = np.array([math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e)], np.float32)

    def sh(zz):
        gy, gx = np.gradient(zz * ex, cs)                                   # filas hacia el sur
        nx, ny, nz = -gx, gy, np.ones_like(zz)                               # ny: dz/dnorte = -gy -> -(-gy)
        n = np.sqrt(nx * nx + ny * ny + nz * nz)
        return (nx * L[0] + ny * L[1] + nz * L[2]) / n
    s = 0.45 * sh(ndi.gaussian_filter(z, 1.2)) + 0.55 * sh(ndi.gaussian_filter(z, 4.5))
    return (s / math.sin(e)).astype(np.float32)


def _limpiar(mask, min_ha, cs, cierre=1):
    """Cierra huecos, quita manchas menores de `min_ha` hectáreas."""
    if cierre: mask = ndi.binary_closing(mask, iterations=cierre)
    lab, n = ndi.label(mask)
    if n == 0: return mask
    tam = np.bincount(lab.ravel())
    ok = tam * (cs * cs) / 1e4 >= min_ha; ok[0] = False
    return ok[lab]


def _poligono_mask(polys, tr, X0, Y1, cs, w, h, SS=2):
    mk = Image.new("L", (w * SS, h * SS), 0); d = ImageDraw.Draw(mk)
    px = lambda ring: [((x - X0) / cs * SS, (Y1 - y) / cs * SS) for x, y in (tr.transform(p[0], p[1]) for p in ring)]
    for pl in polys:
        d.polygon(px(pl[0]), fill=255)
        for hole in pl[1:]: d.polygon(px(hole), fill=0)
    return mk


def _correr_blender(cmd, progreso=None, f0=0.35, f1=0.85):
    """Corre Blender leyendo su salida en vivo: mueve la barra con «Sample n/m» y, si se interrumpe la celda, cierra Blender."""
    import re
    P = progreso or (lambda f, t="": None)
    lineas = []
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    try:
        for l in pr.stdout:
            lineas.append(l.rstrip()); del lineas[:-400]
            m = re.search(r"Sample (\d+)/(\d+)", l)
            if m:
                n, t = int(m.group(1)), max(int(m.group(2)), 1)
                falta = re.search(r"Remaining:([\d:.]+)", l)
                P(f0 + (f1 - f0) * n / t, f"Blender renderizando: muestra {n}/{t}" + (f" · faltan ≈{falta.group(1).split('.')[0]}" if falta else ""))
        pr.wait()
    finally:
        if pr.poll() is None: pr.kill(); pr.wait()
    out = "\n".join(lineas)
    return subprocess.CompletedProcess(cmd, pr.returncode, out, out)


def _render_blender(rgb, alfa, z0, cs, carp, blender, muestras, gpu, ancho_render, azimut, elevacion, exageracion, sol, ambiente, reutilizar=False, progreso=None,
                   sombra=True, marco=None):
    import mapa_blender as mb
    os.makedirs(carp, exist_ok=True); h2, w2 = z0.shape
    Image.fromarray(np.dstack([rgb, alfa]), "RGBA").save(f"{carp}/color.png")
    dentro = z0[alfa > 127]
    p99 = float(np.percentile(dentro, 99) - np.percentile(dentro, 1)) if dentro.size else 300.0
    zmin = float(np.percentile(dentro, 0.5)) if dentro.size else 0.0
    zbajo = float(dentro.min()) if dentro.size else zmin
    np.save(f"{carp}/height.npy", z0.astype(np.float32)); json.dump({"w": w2, "h": h2, "cs": cs}, open(f"{carp}/meta.json", "w"))
    ex = exageracion if exageracion else float(np.clip(3.0 * (1500 / max(p99, 100)) ** 0.6, 3.0, 9.0))
    paso = max(1, math.ceil(math.sqrt(w2 * h2 / 3.5e6)))
    print(f"relieve útil {p99:.0f} m -> exageración ×{ex:.1f}; malla cada {cs*paso:.0f} m; render {ancho_render} px, {muestras} muestras")
    out_png = f"{carp}/render.png"; alfa_png = f"{carp}/render_terreno.png"
    # con sombra: suelo que solo recibe la sombra y un marco algo más grande que la provincia para que la sombra quepa;
    # después se recorta el centro (el terreno) y la sombra sale de comparar las dos pasadas (con y sin suelo)
    mf = (marco or MARCO_SOMBRA) if sombra else 1.0
    json.dump(dict(carpeta=carp, salida=out_png, ancho=int(round(ancho_render * mf)), muestras=muestras, paso=paso, azimut=azimut, elevacion=elevacion,
                   exageracion=ex, sol=sol, ambiente=ambiente, gpu=gpu, zmin=zmin, suelo=bool(sombra), marco=[mf, mf], desplaza=0.0,
                   separacion_m=max(5.0, (zmin - zbajo) * ex + 5.0),   # el suelo, por debajo de lo más bajo de la provincia (no tapa nada)
                   **({"alfa_salida": alfa_png} if sombra else {})),
              open(f"{carp}/params.json", "w"))
    if os.path.exists(out_png) and not reutilizar: os.remove(out_png)
    r = subprocess.CompletedProcess([], 0, "", "") if (reutilizar and os.path.exists(out_png)) else \
        _correr_blender(mb._comando_blender(f"{carp}/params.json", None if blender in (True, "auto") else blender), progreso)
    if r.returncode or not os.path.exists(out_png):
        print(r.stdout[-1500:], r.stderr[-2500:]); raise SystemExit("falló el render de Blender")
    if gpu and r.stdout:                                    # confirma si Blender de verdad usó la GPU (render_bl.py imprime «GPU: OPTIX [...]»)
        lg = [l for l in r.stdout.splitlines() if l.startswith("GPU:")]
        print("  " + (f"Blender usó la {lg[-1]}" if lg else "Blender no encontró la GPU: renderizó con la CPU"))
    full = Image.open(out_png).convert("RGBA"); sombra_bl = None
    if sombra:
        FW_, FH_ = full.size; bx, by = FW_ * (1 - 1 / mf) / 2, FH_ * (1 - 1 / mf) / 2
        caja = (int(round(bx)), int(round(by)), int(round(FW_ - bx)), int(round(FH_ - by)))
        if os.path.exists(alfa_png):                         # sombra = lo opaco del render con suelo menos el terreno
            a_t = np.asarray(Image.open(alfa_png).convert("RGBA").resize(full.size, Image.BILINEAR), np.float32)[..., 3]
            sh = np.clip(np.asarray(full, np.float32)[..., 3] - a_t, 0, 255)
            yy, xx = np.mgrid[0:FH_, 0:FW_].astype(np.float32)   # se desvanece en los bordes del marco para que no haya cortes
            borde = np.minimum(np.minimum(xx, FW_ - 1 - xx) / max(bx, 1), np.minimum(yy, FH_ - 1 - yy) / max(by, 1))
            sombra_bl = Image.fromarray((sh * np.clip(borde, 0, 1)).astype(np.uint8))
        full = full.crop(caja)
    ren = np.asarray(full.convert("RGB").resize((w2, h2), Image.LANCZOS)).astype(np.float32)
    # calibración: en terreno llano la luz de Blender debe devolver el color tal cual (así el verde de las llanuras no se «quema»)
    gy, gx = np.gradient(ndi.gaussian_filter(z0, 2.0), cs)
    llano = (np.hypot(gx, gy) < 0.02) & (alfa > 127) & (rgb.sum(-1) > 30)
    if llano.sum() > 500:
        r = np.median(ren[llano] / np.maximum(rgb[llano].astype(np.float32), 1.0), axis=0)
        print("  calibración de brillo (llano):", np.round(r, 2)); ren = ren / np.clip(r, 0.3, 3.0)
    return np.clip(ren, 0, 255).astype(np.uint8), sombra_bl


# ------------------------------------------------------------------ tipografía ---
def _ancho_esp(fo, t, tr):
    return sum(fo.getlength(c) for c in t) + tr * max(0, len(t) - 1)


def _texto_esp(dr, x, y, t, fo, fill, tr):
    """Texto con espaciado entre letras; (x, y) = esquina superior izquierda."""
    for c in t:
        dr.text((x, y), c, font=fo, fill=fill); x += fo.getlength(c) + tr


def _partir(t, maxc):
    if len(t) <= maxc or " " not in t: return t
    pal = t.split(" "); mejor = None
    for i in range(1, len(pal)):
        a, b = " ".join(pal[:i]), " ".join(pal[i:])
        s = max(len(a), len(b))
        if mejor is None or s < mejor[0]: mejor = (s, a + "\n" + b)
    return mejor[1]


def _envolver(t, fo, ancho, dr):
    lin, act = [], ""
    for p in t.split(" "):
        prueba = (act + " " + p).strip()
        if dr.textlength(prueba, font=fo) <= ancho or not act: act = prueba
        else: lin.append(act); act = p
    if act: lin.append(act)
    return lin


def _barra(dr, x, y, L_px, n, paso, unidad, fo, u):
    """Barra de escala alternada. (x, y) = esquina superior izquierda de la barra."""
    h = int(9 * u); seg = L_px / n
    for i in range(n):
        x0, x1 = x + i * seg, x + (i + 1) * seg
        if i % 2 == 0: dr.rectangle([x0, y, x1, y + h], fill=TINTA)
        else: dr.rectangle([x0, y, x1, y + h], fill=PAPEL, outline=TINTA, width=max(1, int(2 * u)))
    for i in range(n + 1):
        t = f"{paso * i:g}" + (f" {unidad}" if i == n else "")
        xx = x + i * seg
        dr.line([xx, y - 7 * u, xx, y], fill=TINTA, width=max(1, int(2 * u)))
        dr.text((xx, y - 12 * u), t, font=fo, fill=TINTA, anchor="ms")


def _elegir_barra(m_px, ancho_max, pasos, metros_unidad):
    mejor = None
    for p in pasos:
        for n in (2, 3, 4):
            L = p * n * metros_unidad / m_px
            if L <= ancho_max and (mejor is None or L > mejor[0]): mejor = (L, n, p)
    return mejor or (ancho_max * 0.5, 2, pasos[0])


def _papel(CW, CH, semilla=7):
    rng = np.random.default_rng(semilla)
    base = np.empty((CH, CW, 3), np.float32); base[:] = PAPEL
    fino = ndi.gaussian_filter(rng.standard_normal((CH, CW)).astype(np.float32), 0.9) * 5.5
    g = rng.standard_normal((CH // 8 + 2, CW // 8 + 2)).astype(np.float32)
    grueso = np.asarray(Image.fromarray(ndi.gaussian_filter(g, 1.5)).resize((CW, CH), Image.BICUBIC)) * 3.5
    yy, xx = np.mgrid[0:CH, 0:CW].astype(np.float32)
    vig = 1 - 0.035 * (((xx / CW - 0.5) ** 2 + (yy / CH - 0.5) ** 2) * 2.0)
    base = (base + (fino + grueso)[..., None]) * vig[..., None]
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))


MARCO_SOMBRA = 1.2   # con Blender y sombra, el render abarca 1,2 veces la provincia para que la sombra quepa (cuesta ~45 % más de render)


def _sombra_papel(lienzo, capa, x, y, fuerza=0.45):
    """Oscurece el papel de `lienzo` con la capa L `capa` (0–255 = sin sombra–sombra plena) colocada en (x, y); recorta a los bordes."""
    x, y = int(round(x)), int(round(y)); W_, H_ = lienzo.size
    a0, b0 = max(0, x), max(0, y); a1, b1 = min(W_, x + capa.width), min(H_, y + capa.height)
    if a1 <= a0 or b1 <= b0: return
    s_ = np.asarray(capa.crop((a0 - x, b0 - y, a1 - x, b1 - y)), np.float32) / 255.0
    reg = np.asarray(lienzo.crop((a0, b0, a1, b1)), np.float32) * (1.0 - fuerza * s_)[..., None]
    lienzo.paste(Image.fromarray(np.clip(reg, 0, 255).astype(np.uint8)), (a0, b0))


def _sombra_2d(mask_c, azimut, largo=0.016, difuso=0.012):
    """Sombra «de recorte de papel» para el motor Python: la silueta desplazada en sentido contrario al sol y difuminada.
    Devuelve (capa L, margen): la capa empieza `margen` px a la izquierda y arriba del recuadro del mapa."""
    t = max(mask_c.size); d = largo * t; r = max(1.0, difuso * t)
    ang = math.radians(azimut + 180.0); dx, dy = d * math.sin(ang), -d * math.cos(ang)   # el norte arriba: la sombra va hacia azimut+180
    mg = int(math.ceil(d + 3 * r)) + 2
    capa = Image.new("L", (mask_c.width + 2 * mg, mask_c.height + 2 * mg), 0)
    capa.paste(mask_c, (int(round(mg + dx)), int(round(mg + dy))))
    return capa.filter(ImageFilter.GaussianBlur(r)), mg


def _lineas(geom):
    if geom.is_empty: return []
    return [geom] if geom.geom_type == "LineString" else [g for g in getattr(geom, "geoms", []) if g.geom_type == "LineString"]


# ------------------------------------------------------------------ principal ---
def generar(provincia, salida=None, trabajo="trabajo_atlas", carpeta_datos="datos_atlas", anio=2024, dem="cop30",
            ign=True, ancho=5000, formato=(5, 4), motor="python", blender=None, muestras=48, gpu=False, ancho_render=3600,
            azimut=315, elevacion=26, exageracion=None, exageracion_py=None, sol=4.2, ambiente=0.75,
            titulo=None, subtitulo=None, region=None, autor="@elisaurysuárez", ancho_cm=60, escala=None,
            carreteras=True, rios=True, poblados=True, picos=0, urbano=True, agua=True, min_urbano_ha=2.5, max_poblados=140,
            gamma=0.72, calidad=93, reutilizar_render=False, mostrar=False, progreso=None,
            sombra=True, sombra_fuerza=0.45):
    """Genera el mapa Atlas de `provincia` y devuelve la ruta del JPG.

    motor: «python» (sombreado propio) o «blender» (Cycles; `blender` = ruta al ejecutable, o None para usar el módulo bpy).
    ancho: píxeles del lienzo; formato: proporción (5, 4). ancho_cm: ancho de impresión con el que se calcula la escala numérica
    (o `escala` = denominador fijo, p. ej. 100000, y entonces se informa el ancho de impresión necesario).
    progreso: función opcional f(fracción 0–1, texto) para la barra del panel.
    sombra: sombra de la provincia sobre el papel, opuesta al sol (`azimut`); con Blender la proyecta Cycles sobre un suelo invisible.
    sombra_fuerza: cuánto oscurece el papel (0–1)."""
    _prog = progreso or (lambda f, t="": None)
    mc.FUENTE_LIMITES = dict(archivo=os.path.join(AQUI, "provincias.gpkg"), campo="TOPONIMIA") if ign else None
    slug = mc._slug(provincia); salida = salida or f"atlas_{slug}.jpg"
    os.makedirs(carpeta_datos, exist_ok=True)
    _prog(0.08, "Descargando cobertura y relieve (la primera vez tarda; después queda en caché)…")
    D = mc.cargar_datos(provincia, trabajo, anio, dem, ())
    _prog(0.30, "Datos listos; preparando colores…")
    lc, z, X0, Y1, W, H, RES, K, polys, tr = (D[k] for k in ("lc", "z", "X0", "Y1", "W", "H", "RES", "K", "polys", "tr"))
    h2, w2 = H // K, W // K; cs = float(RES * K)
    if K > 1:
        z = z.reshape(h2, K, w2, K).mean((1, 3))
        built = (lc == 7).reshape(h2, K, w2, K).mean((1, 3)) >= 0.2
        wat = (lc == 1).reshape(h2, K, w2, K).mean((1, 3)) >= 0.4
    else:
        built, wat = lc == 7, lc == 1
    del lc

    # ---- máscara de la provincia y recorte al recuadro ----
    mk = _poligono_mask(polys, tr, X0, Y1, cs, w2, h2)
    m_ = np.asarray(mk.resize((w2, h2), Image.LANCZOS)) > 127
    jj, ii = np.where(m_); mg = 8
    i0, i1 = max(0, ii.min() - mg), min(w2, ii.max() + 1 + mg); j0, j1 = max(0, jj.min() - mg), min(h2, jj.max() + 1 + mg)
    z, built, wat = z[j0:j1, i0:i1], built[j0:j1, i0:i1], wat[j0:j1, i0:i1]
    X0, Y1 = X0 + i0 * cs, Y1 - j0 * cs; h2, w2 = z.shape
    D = dict(D, X0=X0, Y1=Y1)
    mk = _poligono_mask(polys, tr, X0, Y1, cs, w2, h2); mask_g = np.asarray(mk.resize((w2, h2), Image.LANCZOS)) > 127
    dentro = z[mask_g]
    print(f"{provincia}: {w2*cs/1000:.1f}×{h2*cs/1000:.1f} km, rejilla {w2}×{h2} a {cs:.0f} m; altura {dentro.min():.0f}–{dentro.max():.0f} m")

    # ---- color: hipsométrico + zonas urbanas + agua ----
    zlo, zhi = float(np.percentile(dentro, 1.0)), float(np.percentile(dentro, 99.5))
    t = np.clip((z - zlo) / max(zhi - zlo, 1.0), 0, 1) ** gamma
    rgb = hipsometrico(t).astype(np.float32)
    a_urb = np.zeros((h2, w2), np.float32)
    if urbano:
        mb_ = _limpiar(built & ~wat, min_urbano_ha, cs)
        mb_ = ndi.binary_dilation(mb_, iterations=1)
        a_urb = np.clip((ndi.gaussian_filter(mb_.astype(np.float32), 1.0) - 0.5) * 4 + 0.5, 0, 1)
    a_agua = np.zeros((h2, w2), np.float32)
    if agua:
        mw_ = _limpiar(wat & ~built, 2.0, cs, cierre=0)
        a_agua = np.clip((ndi.gaussian_filter(mw_.astype(np.float32), 0.8) - 0.5) * 4 + 0.5, 0, 1)
    for a, col in ((a_agua, AGUA), (a_urb, NARANJA)):
        rgb = rgb * (1 - a[..., None]) + np.array(col, np.float32) * a[..., None]

    # ---- relieve ----
    sombra_bl = None
    _prog(0.35, "Renderizando el relieve con Blender…" if motor == "blender" else "Calculando el sombreado del relieve…")
    z0 = ndi.gaussian_filter(z, 1.0)
    if motor == "blender":
        alfa = np.asarray(Image.fromarray((ndi.binary_dilation(mask_g, iterations=4) * 255).astype(np.uint8)))
        rel, sombra_bl = _render_blender(np.clip(rgb, 0, 255).astype(np.uint8), alfa, z0, cs, os.path.abspath(f"{trabajo}/{slug}_atlas_bl"), blender,
                                         muestras, gpu, ancho_render, azimut, elevacion, exageracion, sol, ambiente, reutilizar_render, progreso=_prog,
                                         sombra=sombra)
        relieve_txt = "Relieve sombreado renderizado con Blender (Cycles) a partir del modelo digital de elevación"
        img_rel = Image.fromarray(rel)
    else:
        p99 = float(np.percentile(dentro, 99) - np.percentile(dentro, 1))
        ex = exageracion_py or float(np.clip(2.2 * (1200 / max(p99, 100)) ** 0.5, 1.6, 6.0))
        f = _sombreado(z, cs, ex, azimut, 38.0)
        gan = 1.0 - 0.55 * np.maximum(a_urb, a_agua)                          # lo urbano y el agua se sombrean menos
        fac = np.clip(1.0 + 0.85 * (f - 1.0) * gan, 0.5, 1.32)
        img_rel = Image.fromarray(np.clip(rgb * fac[..., None], 0, 255).astype(np.uint8))
        relieve_txt = "Relieve sombreado calculado a partir del modelo digital de elevación"
    del rgb

    # ---- lienzo y colocación del mapa ----
    CW = int(ancho); CH = int(round(ancho * formato[1] / formato[0])); u = CW / 5000.0
    lienzo = _papel(CW, CH)
    ax0, ax1, ay0, ay1 = 0.335 * CW, 0.965 * CW, 0.055 * CH, 0.945 * CH
    sc = min((ax1 - ax0) / w2, (ay1 - ay0) / h2)
    mw, mh = int(round(w2 * sc)), int(round(h2 * sc)); m_px = cs / sc
    ox = int(round(ax0 + ((ax1 - ax0) - mw) / 2)); oy = int(round(ay0 + ((ay1 - ay0) - mh) / 2))
    P = lambda x, y: ((x - X0) / m_px, (Y1 - y) / m_px)                        # metros UTM -> píxeles dentro del recuadro del mapa
    rel_c = img_rel.resize((mw, mh), Image.LANCZOS if sc < 1 else Image.BICUBIC)
    SS = 2 if mw * mh * 4 < 60e6 else 1
    mask_c = _poligono_mask(polys, tr, X0, Y1, m_px, mw, mh, SS=SS).resize((mw, mh), Image.LANCZOS)
    mapa = rel_c.copy()

    _prog(0.86, "Dibujando carreteras, ríos, poblados y textos (descarga Overture la primera vez)…")
    # ---- carreteras y ríos (capas de transparencia, dentro del límite) ----
    from capas_cobertura import geom_utm
    geom = geom_utm(D)
    fuentes = []
    vias = ad.carreteras(geom, carpeta_datos, slug) if carreteras else []
    rios_ = ad.rios(geom, carpeta_datos, slug) if rios else []
    if vias or rios_:
        S = SS
        cap_v = Image.new("L", (mw * S, mh * S), 0); dv = ImageDraw.Draw(cap_v)
        ancho_via = {4: 6.0, 3: 5.2, 2: 3.8, 1: 2.8, 0: 1.7, -1: 1.2}; alfa_via = {4: 255, 3: 255, 2: 245, 1: 225, 0: 190, -1: 110}
        for clase, niv, ln in sorted(vias, key=lambda q: q[1]):
            if niv < 0 and clase != "track": continue
            if niv < 0: continue
            for l in _lineas(ln):
                pts = [(a * S, b * S) for a, b in (P(x, y) for x, y in l.coords)]
                if len(pts) > 1: dv.line(pts, fill=alfa_via.get(niv, 190), width=max(1, int(ancho_via.get(niv, 1.7) * u * S)), joint="curve")
        cap_r = Image.new("L", (mw * S, mh * S), 0); dr_ = ImageDraw.Draw(cap_r)
        for nombre, tipo, ln in rios_:
            ancho_r = 3.4 if tipo == "river" else 2.0
            for l in _lineas(ln):
                pts = [(a * S, b * S) for a, b in (P(x, y) for x, y in l.coords)]
                if len(pts) > 1: dr_.line(pts, fill=235 if tipo == "river" else 190, width=max(1, int(ancho_r * u * S)), joint="curve")
        cap_v = cap_v.resize((mw, mh), Image.LANCZOS); cap_r = cap_r.resize((mw, mh), Image.LANCZOS)
        ml = np.asarray(mask_c, np.float32) / 255
        for cap, col in ((cap_r, RIO), (cap_v, (255, 255, 255))):
            a = Image.fromarray((np.asarray(cap, np.float32) * ml).astype(np.uint8))
            mapa.paste(Image.new("RGB", (mw, mh), col), (0, 0), a)
        if vias or rios_: fuentes.append("Overture Maps Foundation")
    if sombra:                                                                  # sombra de la provincia sobre el papel
        if sombra_bl is not None:                                               # Blender: la sombra que proyectó Cycles (marco ampliado)
            fw, fh = int(round(mw * MARCO_SOMBRA)), int(round(mh * MARCO_SOMBRA))
            capa = sombra_bl.resize((fw, fh), Image.BILINEAR).filter(ImageFilter.GaussianBlur(max(1.0, 1.5 * u)))
            _sombra_papel(lienzo, capa, ox - (fw - mw) / 2, oy - (fh - mh) / 2, sombra_fuerza)
        else:
            capa, mg = _sombra_2d(mask_c, azimut)
            _sombra_papel(lienzo, capa, ox - mg, oy - mg, sombra_fuerza)
    lienzo.paste(mapa, (ox, oy), mask_c)
    dr = ImageDraw.Draw(lienzo)

    ocupado = []

    def choca(b): return any(not (b[2] < o[0] or b[0] > o[2] or b[3] < o[1] or b[1] > o[3]) for o in ocupado)
    # ---- nombres de ríos (cursiva, siguiendo la corriente) ----
    if rios_:
        from shapely.ops import linemerge, unary_union
        grupos = {}
        for nombre, tipo, ln in rios_:
            if nombre and tipo == "river":
                k = _quitar_acentos(ad.nombre_rio(nombre)); grupos.setdefault(k, (ad.nombre_rio(nombre), []))[1].extend(_lineas(ln.intersection(geom)))
        cand = []
        for k, (nom, ls) in grupos.items():
            if not ls: continue
            uu = unary_union(ls)
            try: mm = uu if uu.geom_type == "LineString" else linemerge(uu)
            except Exception: mm = uu
            partes = [mm] if mm.geom_type == "LineString" else _lineas(mm)
            if not partes: continue
            mayor = max(partes, key=lambda p: p.length)
            if mayor.length >= 4000: cand.append((mayor.length, nom, mayor))
        for _, nom, ln in sorted(cand, key=lambda q: -q[0])[:5]:
            nom = " ".join(p if p.lower() not in ("del", "de", "la", "las") else p.lower() for p in nom.split(" "))
            fo = _fuente("LightItalic", 30 * u)
            ancho_t = _ancho_esp(fo, nom, 3 * u) + 10 * u
            L = ln.length; paso_ = ancho_t * m_px
            if L < paso_ * 1.3: continue
            mejor = None                                                       # el tramo con menos zona urbana debajo
            for fr in (0.5, 0.4, 0.6, 0.3, 0.7, 0.25, 0.75):
                s0 = L * fr - paso_ / 2
                if s0 < 0 or s0 + paso_ > L: continue
                pr = [ln.interpolate(s0 + paso_ * q) for q in np.linspace(0, 1, 12)]
                ci = np.clip(((np.array([p.x for p in pr]) - X0) / cs).astype(int), 0, w2 - 1); cj = np.clip(((Y1 - np.array([p.y for p in pr])) / cs).astype(int), 0, h2 - 1)
                pen = float(a_urb[cj, ci].mean())
                if mejor is None or pen < mejor[0]: mejor = (pen, s0)
            if mejor is None: continue
            s0 = mejor[1]; s1 = s0 + paso_
            pa, pb = ln.interpolate(s0), ln.interpolate(s1)
            (xa, ya), (xb, yb) = P(pa.x, pa.y), P(pb.x, pb.y)
            ang = math.degrees(math.atan2(-(yb - ya), xb - xa))
            if ang > 90: ang -= 180
            if ang < -90: ang += 180
            tw, th = int(ancho_t + 20 * u), int(60 * u)
            tx = Image.new("L", (tw, th), 0); _texto_esp(ImageDraw.Draw(tx), 10 * u, th * 0.25, nom, fo, 255, 3 * u)
            tx = tx.rotate(ang, expand=True, resample=Image.BICUBIC)
            cx, cy = ox + (xa + xb) / 2, oy + (ya + yb) / 2
            lienzo.paste(Image.new("RGB", tx.size, (52, 104, 156)), (int(cx - tx.width / 2), int(cy - tx.height / 2)), tx.point(lambda v: int(v * 0.92)))
            ocupado.append((cx - tx.width / 2, cy - tx.height / 2, cx + tx.width / 2, cy + tx.height / 2))

    # ---- poblados con jerarquía ----
    if poblados:
        pts = ad.poblados(geom, carpeta_datos, slug)
        if pts:
            fuentes.append("Overture Maps Foundation")
            niveles = {0: ("SemiBold", 54, True), 1: ("Bold", 40, True), 2: ("SemiBold", 28, False), 3: ("Regular", 21, False)}
            halo = (250, 246, 233)
            rd = {0: 8, 1: 7, 2: 6, 3: 3.6}
            vistos = []                                                  # Overture repite nombres (localidad + distrito): se conserva el de mayor rango
            for q in sorted(pts, key=lambda q: (q[1], q[0])):
                k = _quitar_acentos(q[0])
                if any(k == v[0] and math.hypot(q[2] - v[1], q[3] - v[2]) < 4000 for v in vistos): continue
                vistos.append((k, q[2], q[3], q))
            items = [v[3] for v in vistos][:max_poblados + 30]
            for nombre, niv, x, y in items:                              # los puntos de rango alto ocupan sitio antes
                if niv <= 2:
                    px_, py_ = P(x, y); px_ += ox; py_ += oy; r = rd[niv] * u
                    ocupado.append((px_ - r, py_ - r, px_ + r, py_ + r))
            colocados = 0
            for nombre, niv, x, y in items:
                peso, tam, caps = niveles[niv]; fo = _fuente(peso, tam * u)
                texto = nombre.upper() if caps else nombre
                texto = _partir(texto, 14 if niv <= 2 else 17)
                px_, py_ = P(x, y); px_ += ox; py_ += oy; r = rd[niv] * u
                sw = max(2, int(fo.size * 0.17))
                bb = dr.multiline_textbbox((0, 0), texto, font=fo, spacing=int(2 * u), stroke_width=sw)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]; g = r + 7 * u; pad = 2 * u
                opciones = [(px_ + g, py_ - th / 2), (px_ - g - tw, py_ - th / 2), (px_ - tw / 2, py_ - g - th), (px_ - tw / 2, py_ + g),
                            (px_ + g * 0.6, py_ - g - th), (px_ + g * 0.6, py_ + g * 0.6), (px_ - g * 0.6 - tw, py_ - g - th), (px_ - g * 0.6 - tw, py_ + g * 0.6)]
                for (tx_, ty_) in opciones:
                    b = (tx_ - pad, ty_ - pad, tx_ + tw + pad, ty_ + th + pad)
                    if b[0] < 0.30 * CW or b[2] > CW - 10 or b[1] < 10 or b[3] > CH - 10 or choca(b): continue
                    ocupado.append(b)
                    if niv > 2: ocupado.append((px_ - r - 2, py_ - r - 2, px_ + r + 2, py_ + r + 2))
                    dr.multiline_text((tx_ - bb[0], ty_ - bb[1]), texto, font=fo, fill=(26, 20, 16) if niv <= 2 else (52, 44, 38), spacing=int(2 * u),
                                      stroke_width=sw, stroke_fill=halo, align="left")
                    dr.ellipse([px_ - r - 2 * u, py_ - r - 2 * u, px_ + r + 2 * u, py_ + r + 2 * u], fill=halo)
                    dr.ellipse([px_ - r, py_ - r, px_ + r, py_ + r], fill=(22, 18, 14))
                    colocados += 1; break
                if colocados >= max_poblados: break
            print(f"  poblados rotulados: {colocados} de {len(pts)}")

    # ---- picos (triángulo + nombre y altitud), después de los poblados ----
    if picos:
        import capas_geo as cg
        cim = cg.cimas(geom, carpeta_datos, picos)
        if cim:
            fuentes.append("GeoNames")
            fo = _fuente("SemiBold", 27 * u); col_p = (82, 42, 24); halo = (250, 246, 233); n_p = 0
            for nom, alt, x, y in cim:
                px_, py_ = P(x, y); px_ += ox; py_ += oy; r = 13 * u
                texto = _partir(nom, 20) + (f"\n{int(alt):,} m".replace(",", " ") if alt else "")
                sw = max(2, int(fo.size * 0.16))
                bb = dr.multiline_textbbox((0, 0), texto, font=fo, spacing=int(2 * u), stroke_width=sw)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]; g = r + 8 * u; pad = 2 * u
                opciones = [(px_ + g, py_ - th / 2), (px_ - g - tw, py_ - th / 2), (px_ - tw / 2, py_ - g - th), (px_ - tw / 2, py_ + g),
                            (px_ + g * 0.6, py_ - g - th), (px_ + g * 0.6, py_ + g * 0.6), (px_ - g * 0.6 - tw, py_ - g - th), (px_ - g * 0.6 - tw, py_ + g * 0.6)]
                for (tx_, ty_) in opciones:
                    b = (tx_ - pad, ty_ - pad, tx_ + tw + pad, ty_ + th + pad)
                    if b[0] < 0.30 * CW or b[2] > CW - 10 or b[1] < 10 or b[3] > CH - 10 or choca(b): continue
                    ocupado.append(b); ocupado.append((px_ - r, py_ - r, px_ + r, py_ + r))
                    dr.multiline_text((tx_ - bb[0], ty_ - bb[1]), texto, font=fo, fill=col_p, spacing=int(2 * u), stroke_width=sw, stroke_fill=halo)
                    for kk, cc_ in ((1.5, halo), (1.0, (30, 16, 10))):
                        dr.polygon([(px_, py_ - r * kk), (px_ - r * 0.95 * kk, py_ + r * 0.7 * kk), (px_ + r * 0.95 * kk, py_ + r * 0.7 * kk)], fill=cc_)
                    n_p += 1; break
            print(f"  picos rotulados: {n_p} de {len(cim)}")

    # ---- columna tipográfica ----
    cx0 = int(0.065 * CW); colw = int(0.255 * CW)
    reg = region if region is not None else region_de(provincia)
    nombre_t = (titulo or provincia).upper()
    es_dn = _quitar_acentos(provincia) == "distrito nacional"
    sub = subtitulo or (("DISTRITO NACIONAL" if es_dn else "PROVINCIA") + (f" · REGIÓN {reg.upper()}" if reg else ""))
    cursor = 0.905 * CH
    # créditos
    dem_txt = mc.nombre_dem(dem)
    fu_txt = "Overture Maps Foundation" if "Overture Maps Foundation" in fuentes else "OpenStreetMap"
    cred = (f"{relieve_txt} {dem_txt}. Color hipsométrico propio; zonas urbanas de Esri Land Cover {anio}; carreteras, ríos y topónimos de "
            f"{fu_txt}{'; cimas de GeoNames' if 'GeoNames' in fuentes else ''}. Límite: {'IGN-RD, División Político-Administrativa 2023' if ign else 'OpenStreetMap'}. Elaborado por {autor}.")
    fc = _fuente("Regular", 22 * u); lin = _envolver(cred, fc, colw, dr)
    hl = int(31 * u); y_c = cursor - len(lin) * hl
    for i, l in enumerate(lin): dr.text((cx0, y_c + i * hl), l, font=fc, fill=(96, 86, 76))
    ft = _fuente("SemiBold", 22 * u); tt = "MAPA ELABORADO CON RELIEVE RENDERIZADO" if motor == "blender" else "MAPA ELABORADO CON RELIEVE SOMBREADO"
    _texto_esp(dr, cx0, y_c - 46 * u, tt, ft, TINTA, 2.6 * u)
    cursor = y_c - 46 * u - 40 * u
    # escala numérica
    if escala:
        den = int(escala); cm_nec = CW * m_px / (den / 100.0) / (CW / CW)
        cm_nec = (CW * m_px) / (den / 100.0)
        t_esc = f"ESCALA 1:{den:,}".replace(",", " ") + f" · IMPRESO A {cm_nec:.0f} CM DE ANCHO"
    else:
        den = (CW * m_px) / ancho_cm * 100.0 / (CW / CW)
        den = int(round(den / 5000.0) * 5000) or int(round(den, -2))
        t_esc = f"ESCALA 1:{den:,}".replace(",", " ") + f" · A {ancho_cm:g} CM DE ANCHO"
    fe = _fuente("Regular", 22 * u); _texto_esp(dr, cx0, cursor - 22 * u, t_esc, fe, PARDO, 2.4 * u)
    cursor -= 22 * u + 56 * u
    # barras
    fb = _fuente("Regular", 25 * u)
    Lm, nm, pm = _elegir_barra(m_px, colw * 0.98, [0.5, 1, 2, 3, 5, 10, 15, 20, 25, 50], 1609.344)
    _barra(dr, cx0, cursor - 9 * u, Lm, nm, pm, "mi", fb, u); cursor -= 9 * u + 58 * u
    Lk, nk, pk = _elegir_barra(m_px, colw * 0.98, [0.5, 1, 2, 3, 5, 10, 15, 20, 25, 50], 1000.0)
    _barra(dr, cx0, cursor - 9 * u, Lk, nk, pk, "km", fb, u); cursor -= 9 * u + 62 * u
    # subtítulo
    fs = _fuente("Medium", 41 * u)
    while _ancho_esp(fs, sub, 5.5 * u) > colw and fs.size > 18: fs = _fuente("Medium", fs.size - 2)
    cursor -= fs.size * 1.0; _texto_esp(dr, cx0, cursor, sub, fs, (70, 58, 48), 5.5 * u); cursor -= 52 * u
    # título (serif); si no cabe, dos líneas
    ftit = _fuente("SerifRegular", 230 * u); tr_t = 14 * u
    lineas_t = [nombre_t]
    if _ancho_esp(ftit, nombre_t, tr_t) > colw and " " in nombre_t:
        lineas_t = _partir(nombre_t, 1).split("\n")
    tam = 230 * u
    while max(_ancho_esp(_fuente("SerifRegular", tam), l, tam * 0.06) for l in lineas_t) > colw and tam > 40: tam -= 4 * u
    ftit = _fuente("SerifRegular", tam); tr_t = tam * 0.06
    for l in reversed(lineas_t):
        cursor -= ftit.size * 1.02; _texto_esp(dr, cx0, cursor, l, ftit, TINTA, tr_t)
    cursor -= 46 * u
    fk = _fuente("Medium", 30 * u); _texto_esp(dr, cx0, cursor, "REPÚBLICA DOMINICANA", fk, PARDO, 7 * u)

    _prog(0.97, "Guardando el JPG…")
    lienzo.save(salida, quality=calidad, subsampling=0, dpi=(CW / (ancho_cm / 2.54),) * 2)
    print("listo:", salida, f"({CW}×{CH} px)")
    if mostrar:
        try:
            from IPython.display import display; display(lienzo.resize((CW // 3, CH // 3)))
        except Exception: pass
    return salida


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Mapa Atlas de una provincia de RD")
    ap.add_argument("provincia"); ap.add_argument("-o", "--salida"); ap.add_argument("--motor", choices=["python", "blender"], default="python")
    ap.add_argument("--blender", help="ruta al ejecutable de Blender (si no, usa el módulo bpy)")
    ap.add_argument("--dem", default="cop30"); ap.add_argument("--ancho", type=int, default=5000)
    ap.add_argument("--muestras", type=int, default=48); ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--ancho-render", type=int, default=3600); ap.add_argument("--osm", action="store_true", help="límite de OpenStreetMap en vez de IGN")
    ap.add_argument("--reutilizar-render", action="store_true", help="no vuelve a renderizar si ya hay un render de Blender guardado")
    ap.add_argument("--picos", type=int, default=0, help="cuántos picos rotular (GeoNames)")
    ap.add_argument("--escala", type=int, help="denominador de la escala (p. ej. 100000)"); ap.add_argument("--autor", default="@elisaurysuárez")
    a = ap.parse_args()
    generar(a.provincia, a.salida, dem=a.dem, ancho=a.ancho, motor=a.motor, blender=a.blender, muestras=a.muestras, gpu=a.gpu,
            ancho_render=a.ancho_render, ign=not a.osm, escala=a.escala, autor=a.autor, picos=a.picos, reutilizar_render=a.reutilizar_render)
