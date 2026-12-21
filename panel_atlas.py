"""Panel interactivo (ipywidgets) para Colab: elegir la provincia de una lista y generar su mapa Atlas.
Nada se genera al mostrar el panel: el mapa se hace solo al pulsar «Generar mapa» y el JPG se descarga solo al terminar.

    import panel_atlas as pa
    pa.mostrar()

Motor de relieve: «Python» (rápido, sombreado propio) o «Blender (Cycles)», que da las sombras más realistas pero tarda más.
Los límites son los oficiales del IGN (provincias.gpkg)."""
import os, subprocess, threading, time, traceback

AQUI = os.path.dirname(os.path.abspath(__file__))
LIMITES = os.path.join(AQUI, "provincias.gpkg")
DEMS = {"Copernicus GLO-30 (30 m)": "cop30", "GEM-15 de Google (15 m, más detalle)": "gem15", "SRTM / Terrarium (~19 m)": "terrarium"}
# etiqueta -> (ancho del lienzo en px, ancho del render de Blender, muestras de Blender)
CALIDAD = {"borrador (3000 px)": (3000, 1800, 12), "buena (5000 px)": (5000, 3000, 32), "impresión 60 cm (7200 px)": (7200, 4200, 48)}
ANIOS = list(range(2024, 2016, -1))


def provincias():
    """Lista [(etiqueta, valor)] de las provincias del IGN, en orden alfabético."""
    from pyogrio import read_dataframe
    d = read_dataframe(LIMITES, read_geometry=False)
    nombres = sorted(set(str(v) for v in d["TOPONIMIA"]), key=lambda s: s.lower())
    return [(n.title().replace(" De ", " de ").replace(" Del ", " del "), n) for n in nombres]


def _nvidia_smi():
    """Ruta de nvidia-smi (en Colab puede no estar en el PATH del kernel), o None."""
    import shutil
    for c in (shutil.which("nvidia-smi"), "/usr/bin/nvidia-smi", "/opt/bin/nvidia-smi", "/usr/local/nvidia/bin/nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi"):
        if c and os.path.exists(c): return c
    return None


def nombre_gpu():
    """Nombre de la GPU de la sesión (p. ej. «Tesla T4») o None. Prueba nvidia-smi, el controlador de NVIDIA y, si hace falta, torch."""
    smi = _nvidia_smi()
    if smi:
        for args in (["--query-gpu=name", "--format=csv,noheader"], ["-L"]):
            try:
                r = subprocess.run([smi, *args], capture_output=True, text=True, timeout=4)
                lin = r.stdout.strip().splitlines()
                if r.returncode == 0 and lin:
                    return lin[0].split(":", 1)[1].split("(UUID")[0].strip() if args == ["-L"] else lin[0].strip()
            except Exception: pass
    try:                                                    # controlador cargado aunque nvidia-smi no responda
        import glob
        for f in glob.glob("/proc/driver/nvidia/gpus/*/information"):
            for l in open(f):
                if l.startswith("Model:"): return l.split(":", 1)[1].strip()
    except Exception: pass
    if os.path.exists("/dev/nvidia0"):                    # torch solo si de verdad hay un dispositivo NVIDIA (importarlo tarda)
        try:
            import torch
            if torch.cuda.is_available(): return torch.cuda.get_device_name(0)
        except Exception: pass
    return None


def uso_gpu():
    """(uso %, memoria usada GB, memoria total GB) de la GPU según nvidia-smi, o None si no hay GPU."""
    try:
        r = subprocess.run([_nvidia_smi() or "nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=3)
        u, mu, mt = [float(v) for v in r.stdout.strip().splitlines()[0].split(",")]
        return u, mu / 1024, mt / 1024
    except Exception: return None


AZUL = "#1a73e8"


def letrero_azul(html):
    """Recuadro azul bien visible para avisar de que la GPU está activa."""
    return (f"<div style='font:13px sans-serif;color:#0b57d0;background:#e8f0fe;border-left:4px solid {AZUL};padding:6px 10px;width:500px'>{html}</div>")


def generar_una(provincia, motor="python", anio=2024, dem="cop30", calidad="buena (5000 px)", titulo=None, subtitulo=None, autor=None,
                blender=None, gpu=False, carpeta="salidas_atlas", trabajo="trabajo_atlas", carpeta_datos="datos_atlas", progreso=None,
                carreteras=True, rios=True, poblados=True, picos=0, urbano=True, agua=True, max_poblados=140, ancho_cm=60, escala=None, sombra=True):
    """Genera UN mapa Atlas y devuelve la ruta del JPG."""
    import mapa_atlas as ma, mapa_cobertura as mc
    P = progreso or (lambda f, t="": None)
    os.makedirs(carpeta, exist_ok=True)
    ancho, ancho_r, muestras = CALIDAD.get(calidad, CALIDAD["buena (5000 px)"])
    sal = os.path.join(carpeta, f"atlas_{mc._slug(provincia)}.jpg")
    P(0.08, "Descargando cobertura, relieve, carreteras y poblados (la primera vez tarda; después queda en caché)…")
    ma.generar(provincia, salida=sal, trabajo=trabajo, carpeta_datos=carpeta_datos, anio=anio, dem=dem, ancho=ancho, motor=motor, blender=blender,
               muestras=muestras, gpu=gpu, ancho_render=ancho_r, titulo=titulo or None, subtitulo=subtitulo or None, autor=autor or "@elisaurysuárez",
               carreteras=carreteras, rios=rios, poblados=poblados, picos=picos, urbano=urbano, agua=agua, max_poblados=max_poblados, ancho_cm=ancho_cm,
               escala=escala, mostrar=False, progreso=P, sombra=sombra)
    P(1.0, "Listo"); return sal


def mostrar(carpeta="salidas_atlas"):
    import ipywidgets as W
    from IPython.display import display, Image as IPImage, clear_output
    estado = dict(blender=None, gpu=None)                  # la GPU solo se busca al elegir Blender (o al generar con Blender)
    est = {"description_width": "120px"}; ancho = W.Layout(width="440px")
    dd_prov = W.Dropdown(options=provincias(), description="Provincia", layout=ancho, style=est)
    tb_motor = W.ToggleButtons(options=[("Relieve rápido (Python)", "python"), ("Relieve con Blender (Cycles)", "blender")], description="Motor",
                               style={"description_width": "120px", "button_width": "210px"})
    dd_cal = W.Dropdown(options=list(CALIDAD), value="buena (5000 px)", description="Calidad", layout=ancho, style=est)
    dd_anio = W.Dropdown(options=ANIOS, value=2024, description="Año (Esri)", layout=W.Layout(width="260px"), style=est)
    dd_dem = W.Dropdown(options=list(DEMS.items()), value="cop30", description="Relieve (DEM)", layout=ancho, style=est)
    t_tit = W.Text(value="", description="Título", placeholder="vacío = nombre de la provincia", layout=ancho, style=est)
    t_sub = W.Text(value="", description="Subtítulo", placeholder="vacío = «PROVINCIA · REGIÓN …»", layout=ancho, style=est)
    t_aut = W.Text(value="", description="Elaborado por", placeholder="vacío = @elisaurysuárez", layout=ancho, style=est)
    cb_car = W.Checkbox(value=True, description="Carreteras", indent=False); cb_rio = W.Checkbox(value=True, description="Ríos", indent=False)
    cb_pob = W.Checkbox(value=True, description="Poblados", indent=False); cb_urb = W.Checkbox(value=True, description="Zonas urbanas", indent=False)
    cb_agu = W.Checkbox(value=True, description="Agua (lagos, embalses)", indent=False)
    cb_som = W.Checkbox(value=True, description="Sombra sobre el papel", indent=False)
    cb_pic = W.Checkbox(value=False, description="Picos", indent=False)
    n_pic = W.BoundedIntText(value=5, min=1, max=20, description="cuántos", layout=W.Layout(width="150px"), style={"description_width": "60px"})
    n_pic.layout.display = "none"
    def cambia_pic(_): n_pic.layout.display = "" if cb_pic.value else "none"
    cb_pic.observe(cambia_pic, names="value")
    n_pob = W.BoundedIntText(value=140, min=10, max=400, description="máx. poblados", layout=W.Layout(width="210px"), style={"description_width": "100px"})
    n_cm = W.BoundedIntText(value=60, min=20, max=200, description="ancho impresión (cm)", layout=W.Layout(width="260px"), style={"description_width": "150px"})
    # La casilla solo aparece si hay GPU (si no, saldría gris y no se podría marcar). Con GPU viene marcada; desmarcarla fuerza la CPU.
    cb_gpu = W.Checkbox(value=True, description="Usar la GPU (Blender)", indent=False)
    html_gpu = W.HTML()
    # Indicador azul del uso de la GPU (solo con Blender y si la sesión tiene GPU): se actualiza cada segundo mientras se genera
    barra_gpu = W.FloatProgress(value=0, min=0, max=100, description="Uso de GPU", bar_style="info", layout=W.Layout(width="520px"),
                                style={"description_width": "120px", "bar_color": AZUL})
    etq_gpu = W.HTML(f"<span style='font:12px sans-serif;color:{AZUL}'>GPU en reposo</span>")
    caja_gpu = W.VBox([barra_gpu, etq_gpu])
    b_gen = W.Button(description="Generar mapa", button_style="primary", icon="map", layout=W.Layout(width="200px"))
    barra = W.FloatProgress(value=0, min=0, max=1, description="Progreso", bar_style="info", layout=W.Layout(width="520px"), style=est)
    etq = W.HTML("<span style='font:12px sans-serif;color:#555'>En espera</span>")
    out = W.Output()
    hist = W.Dropdown(options=[], description="Ya generados", layout=W.Layout(width="520px"), style=est)
    b_redesc = W.Button(description="Descargar", icon="download", layout=W.Layout(width="130px"))

    def prog(f, t=""):
        barra.value = max(0.0, min(1.0, f)); etq.value = f"<span style='font:12px sans-serif;color:#333'><b>{int(barra.value * 100)} %</b> · {t}</span>"

    def actualiza_gpu(redetectar=False):
        """Pone el aviso de GPU según el estado real: letrero azul si hay GPU y se usará, aviso naranja si no hay."""
        blender = tb_motor.value == "blender"
        if redetectar and blender: estado["gpu"] = nombre_gpu()
        gpu = estado["gpu"]
        cb_gpu.layout.display = "" if blender and gpu else "none"
        html_gpu.layout.display = "" if blender else "none"
        caja_gpu.layout.display = "" if blender and gpu and cb_gpu.value else "none"
        if not gpu:
            html_gpu.value = ("<div style='font:12px sans-serif;color:#a60;width:520px'><b>Esta sesión no tiene GPU</b>, y por eso no sale el letrero azul ni la barra "
                              "de uso de GPU: Blender irá por la CPU, más lento.<br>Para activarla: <b>Entorno de ejecución → Cambiar tipo de entorno → T4 GPU → Guardar</b>. "
                              "La sesión se reinicia, así que vuelve a ejecutar todas las celdas.</div>")
        elif cb_gpu.value:
            html_gpu.value = letrero_azul(f"<b>GPU activa:</b> {gpu}. Blender renderizará con la GPU (OptiX/CUDA); el uso se verá abajo mientras genera.")
        else:
            html_gpu.value = f"<span style='font:12px sans-serif;color:#555'>GPU detectada ({gpu}) pero desmarcada: Blender usará la CPU.</span>"

    def cambia_motor(_): actualiza_gpu(redetectar=tb_motor.value == "blender")
    tb_motor.observe(cambia_motor, names="value"); cb_gpu.observe(lambda _: actualiza_gpu(), names="value"); actualiza_gpu()   # con Python no toca la GPU

    def vigilar_gpu(parar, pico):
        """Hilo: lee nvidia-smi cada segundo y pinta el uso en la barra azul hasta que `parar` se activa."""
        nombre = estado["gpu"] or "GPU"
        while not parar.is_set():
            u = uso_gpu()
            if u:
                pico[0] = max(pico[0], u[0]); barra_gpu.value = u[0]
                if pico[0] < 5:
                    etq_gpu.value = letrero_azul(f"<b>GPU lista:</b> {nombre}. Esperando a que Blender empiece a renderizar…")
                else:
                    etq_gpu.value = letrero_azul(f"<b>GPU funcionando:</b> {nombre} · uso {u[0]:.0f} % · memoria {u[1]:.1f} / {u[2]:.1f} GB · máximo {pico[0]:.0f} %")
            parar.wait(1.0)

    def descargar(arch):
        try:
            from google.colab import files
        except ImportError:
            print("(fuera de Colab: los archivos quedan en", os.path.abspath(carpeta), ")"); return
        for a in arch:
            if not os.path.exists(a): continue
            try:
                print(f"Descargando {os.path.basename(a)}…"); files.download(a)
            except Exception as e:
                print(f"No se pudo descargar solo ({e!r:.120}). Está en la carpeta {carpeta}/ del panel Archivos, o usa el botón Descargar de abajo.")

    def refrescar_hist():
        hist.options = sorted(f for f in os.listdir(carpeta) if f.endswith((".png", ".jpg")) and not f.startswith("_")) if os.path.isdir(carpeta) else []

    def generar(_):
        b_gen.disabled = True; barra.bar_style = "info"; prog(0.0, "Iniciando…")
        usa_blender = tb_motor.value == "blender"
        if usa_blender: actualiza_gpu(redetectar=True)      # la GPU solo entra con Blender
        parar, pico, hilo = threading.Event(), [0.0], None
        if usa_blender and estado["gpu"] and cb_gpu.value:
            hilo = threading.Thread(target=vigilar_gpu, args=(parar, pico), daemon=True); hilo.start()
        with out:
            clear_output(); prov, t0 = dd_prov.value, time.time()
            try:
                if tb_motor.value == "blender" and estado.get("blender") is None:
                    try:
                        import bpy  # noqa: F401
                        estado["blender"] = "auto"
                    except ImportError:
                        import mapa_blender as mb
                        print("Instalando Blender (una sola vez por sesión, ≈1 min)…"); estado["blender"] = mb.instalar_blender()
                if usa_blender and not (estado["gpu"] and cb_gpu.value):
                    print("Aviso: Blender sin GPU renderiza con la CPU y puede tardar mucho (decenas de minutos). "
                          "Para ir rápido usa «Relieve rápido (Python)» o activa la GPU T4.")
                print(f"Generando el mapa Atlas de {dd_prov.label} ({dd_anio.value})…")
                sal = generar_una(prov, tb_motor.value, dd_anio.value, dd_dem.value, dd_cal.value, t_tit.value.strip() or None, t_sub.value.strip() or None,
                                  t_aut.value.strip() or None, blender=estado["blender"], gpu=bool(usa_blender and cb_gpu.value and estado["gpu"]), carpeta=carpeta, progreso=prog,
                                  carreteras=cb_car.value, rios=cb_rio.value, poblados=cb_pob.value, picos=(n_pic.value if cb_pic.value else 0), urbano=cb_urb.value, agua=cb_agu.value,
                                  max_poblados=n_pob.value, ancho_cm=n_cm.value, sombra=cb_som.value)
                from PIL import Image
                Image.MAX_IMAGE_PIXELS = None
                im = Image.open(sal); im.thumbnail((1400, 1200)); vp = os.path.join(carpeta, "_vista.jpg"); im.convert("RGB").save(vp, quality=90); display(IPImage(vp))
                print(f"Listo en {(time.time() - t0) / 60:.1f} min: {os.path.basename(sal)}")
                refrescar_hist(); barra.bar_style = "success"; prog(1.0, f"Listo en {(time.time() - t0) / 60:.1f} min")
                descargar([sal])                     # siempre se descarga al terminar
            except BaseException as e:
                if isinstance(e, KeyboardInterrupt):
                    barra.bar_style = "warning"; etq.value = "<span style='font:12px sans-serif;color:#a60'>Detenido</span>"; print("Detenido.")
                    return
                barra.bar_style = "danger"; etq.value = "<span style='font:12px sans-serif;color:#b00'>Falló (ver detalle abajo)</span>"
                print("Falló:", repr(e)[:300]); traceback.print_exc()
            finally:
                if hilo:
                    parar.set(); hilo.join(3); barra_gpu.value = 0
                    etq_gpu.value = letrero_azul(f"GPU en reposo · uso máximo durante el render: <b>{pico[0]:.0f} %</b>")
                b_gen.disabled = False                      # el botón vuelve a quedar activo aunque se detenga o falle
    b_gen.on_click(generar)

    def redescargar(_):
        with out:
            if hist.value: descargar([os.path.join(carpeta, hist.value)])
    b_redesc.on_click(redescargar); refrescar_hist()
    panel = W.VBox([W.HTML("<h3>Mapas Atlas de provincias</h3><div style='font:12px sans-serif;color:#555'>Elige la provincia, el motor de relieve y las capas, y pulsa "
                           "<b>Generar mapa</b>. El mapa solo se hace al pulsar ese botón y se descarga solo al terminar. Puedes cambiar de provincia y repetir; los datos se guardan en caché.</div>"),
                    dd_prov, tb_motor, dd_cal, W.HBox([dd_anio]), dd_dem, t_tit, t_sub, t_aut,
                    W.HTML("<span style='font:12px sans-serif;color:#555'>Capas (Overture Maps, Esri Land Cover y GeoNames para picos):</span>"),
                    W.HBox([cb_car, cb_rio, cb_pob]), W.HBox([cb_pic, n_pic]), W.HBox([cb_urb, cb_agu]), W.HBox([cb_som]), W.HBox([n_pob, n_cm]), W.HBox([cb_gpu]), html_gpu, caja_gpu,
                    b_gen, barra, etq, out, W.HBox([hist, b_redesc])])
    display(panel)
    global controles                                        # para usarlos desde código: pa.controles["provincia"], etc.
    controles = dict(provincia=dd_prov, motor=tb_motor, generar=generar, panel=panel)
    # no devuelve nada: si devolviera el diccionario, Colab lo imprimiría entero debajo del panel


controles = None
