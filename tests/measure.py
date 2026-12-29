"""Mide la memoria real de los modelos del catálogo frente a su estimación (component.yaml): levanta cada modelo solo,
sin límite de RAM, espera a que esté sano, mide RAM y VRAM con el monitoreo y lo baja con sus datos.

    python3 -m tests.measure llm embeddings reranker      # todos sus modelos, en cada motor y dispositivo posible
    python3 -m tests.measure --cached llm                 # solo los modelos que ya están en la caché (sin descargar)
    python3 -m tests.measure reader                       # el pico de RAM leyendo un PDF escaneado (OCR)

Pesado: un despliegue por modelo y dispositivo (los que no están en la caché se descargan, varios GB).

ponytail: mide en reposo, tras SETTLE segundos de sano (llama.cpp y TEI reservan su memoria al arrancar); con carga
puede subir algo más. En vllm la VRAM medida es la reserva que le dio Teselia (LLM_VRAM_FRACTION), no su consumo: no
se compara.

reader: con carga, no en reposo. Arma dentro del contenedor un PDF solo de imágenes (como uno escaneado), lo manda
workers veces a la vez y guarda el pico de RAM (una muestra por segundo). Con tres combinaciones de workers y
ocr_workers despeja la base y los GB por worker y por página en OCR (el scale de su component.yaml).
"""
import argparse
import shutil
import subprocess
import threading
import urllib.request
import tempfile
import time
from pathlib import Path

from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import DockerDriver
from teselia.hardware import Hardware
from teselia.monitor import Monitor
from teselia.table import FAIL, ICON_COLOR, OK, SKIP, print_table

SETTLE = 10
NAME = "measure"


def cached(settings: Settings, model: str) -> bool:
    """El repo del modelo ya está en la caché de Hugging Face (hub/ o llama.cpp/)."""
    folder = "models--" + model.split(":")[0].replace("/", "--")
    return any((settings.hf_cache / sub / folder).is_dir() for sub in ("hub", "llama.cpp"))


def cases(catalog: Catalog, names: list, gpu: bool):
    """(componente, opción de la variante, dispositivo, modelo) de cada modelo de la lista."""
    for name in names:
        c = catalog.get(name)
        for option in list(c.variant.get("options", {})) or [None]:
            profile = c.profile(option)
            for device in profile["device"].get("images", {}):
                if device == "gpu" and not gpu:
                    continue
                for model, spec in profile["models"].items():
                    if device in spec:
                        yield c, option, device, model


def measure(catalog: Catalog, settings: Settings, driver: DockerDriver, c, option, device, model) -> list:
    sets = {f"{c.name}.model": model, f"{c.name}.device": device, f"{c.name}.mem_limit": "0"}
    if option:
        sets[f"{c.name}.{c.variant['param']}"] = option
    deployment = Deployment(NAME, settings)
    deployment.plan(catalog.resolve([c.name]), sets)
    deployment.save(catalog)
    try:
        driver.deploy(deployment)
        time.sleep(SETTLE)
        row = next(s for s in Monitor(catalog, settings).usage(deployment, driver.metrics(deployment.project))["services"]
                   if s["service"] == c.name)
    finally:
        driver.destroy(deployment, purge=True)
        deployment.delete()
    estimate = row["estimate"] or {"ram_gb": 0, "vram_gb": 0}
    reserved = option == "multi"
    over = row["ram_gb"] > estimate["ram_gb"] * 1.2 or (not reserved and (row["vram_gb"] or 0) > estimate["vram_gb"] * 1.2)
    return [FAIL if over else OK, f"{estimate['ram_gb']:.1f}", f"{row['ram_gb']:.1f}",
            f"{estimate['vram_gb']:.1f}", "reserva" if reserved else f"{row['vram_gb'] or 0:.1f}"]


# PDF de PAGES páginas solo con imagen (texto renderizado a 200 ppp): el reader no ve texto digital y hace OCR
SCANNED_PDF = """
import sys, fitz
pdf, text = fitz.open(), fitz.open()
for n in range(PAGES):
    page = text.new_page()
    page.insert_textbox(fitz.Rect(50, 50, 545, 790), f"Página {n + 1}. " + "Teselia mide la memoria del OCR. " * 60,
                        fontsize=11)
    image = page.get_pixmap(dpi=200)
    pdf.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, stream=image.tobytes("png"))
sys.stdout.buffer.write(pdf.tobytes(deflate=True, garbage=3))
"""
PAGES = 16
# (workers, ocr_workers): de estas tres sale la base, lo de cada worker y lo de cada página en OCR
READER_CASES = ((1, 1), (1, 4), (2, 4))


def reader_peak(catalog: Catalog, settings: Settings, driver: DockerDriver, workers: int, ocr: int) -> float:
    deployment = Deployment(NAME, settings)
    deployment.plan(catalog.resolve(["reader"]), {"reader.workers": str(workers), "reader.ocr_workers": str(ocr),
                                                  "reader.mem_limit": "0"})
    deployment.save(catalog)
    try:
        driver.deploy(deployment)
        with deployment.env_file() as env_file:
            pdf = subprocess.run(driver.command(deployment, env_file, "exec", "-T", "reader", "python", "-c",
                                                SCANNED_PDF.replace("PAGES", str(PAGES))),
                                 capture_output=True, check=True).stdout
        outputs = deployment.outputs(catalog)
        request = urllib.request.Request(outputs["READER_URL"] + "/v1/read/file?filename=scan.pdf", pdf,
                                         {"Authorization": f"Bearer {outputs['READER_API_KEY']}"})
        reads = [threading.Thread(target=lambda: urllib.request.urlopen(request, timeout=900).read())
                 for _ in range(workers)]
        for t in reads:
            t.start()
        peak = 0.0
        while any(t.is_alive() for t in reads):
            m = driver.metrics(deployment.project).get((deployment.project, "reader")) or {}
            peak = max(peak, m.get("ram_gb") or 0)
            time.sleep(1)
        return peak
    finally:
        driver.destroy(deployment, purge=True)
        deployment.delete()


def measure_reader(catalog: Catalog, settings: Settings, driver: DockerDriver) -> None:
    peaks = {}
    for workers, ocr in READER_CASES:
        print(f"\n▶ reader · workers={workers} · ocr_workers={ocr}", flush=True)
        peaks[workers, ocr] = reader_peak(catalog, settings, driver, workers, ocr)
    c = catalog.get("reader")
    rows = []
    for (workers, ocr), peak in peaks.items():
        est = Budget.estimate(c, {"params": {"workers": workers, "ocr_workers": ocr}, "runtime": {"device": "cpu"}})
        rows.append([f"{workers} × {ocr}", FAIL if peak > est["ram_gb"] * 1.2 else OK, f"{est['ram_gb']:.1f}",
                     f"{peak:.1f}"])
    print()
    print_table(["WORKERS × OCR", "", "RAM EST.", "RAM PICO"], rows, [{1: ICON_COLOR[r[1]]} for r in rows])
    # m(1,1) = base + w + p · m(1,4) = base + w + 4p · m(2,4) = base + 2w + 8p
    page = (peaks[1, 4] - peaks[1, 1]) / 3
    worker = peaks[2, 4] - peaks[1, 4] - 4 * page
    base = peaks[1, 1] - worker - page
    print(f"\nPara reader/component.yaml: ram_gb: {base:.2f}, por worker: {worker:.2f}, por página en OCR: {page:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python3 -m tests.measure")
    parser.add_argument("components", nargs="+")
    parser.add_argument("--cached", action="store_true", help="solo los modelos que ya están en la caché")
    args = parser.parse_args()
    tmp = Path(tempfile.mkdtemp())
    settings = Settings()
    settings.deployments_dir, settings.state_dir = tmp / "deployments", tmp / "state"
    catalog, driver = Catalog(settings.catalog_dir), DockerDriver()
    rows = []
    try:
        if "reader" in args.components:
            measure_reader(catalog, settings, driver)
        for c, option, device, model in cases(catalog, args.components, bool(Hardware.detect().gpus)):
            label = [c.name, option or "—", device, model]
            if args.cached and not cached(settings, model):
                rows.append(label + [SKIP, "", "", "", "no está en la caché"])
                continue
            print(f"\n▶ {' · '.join(label)}", flush=True)
            try:
                rows.append(label + measure(catalog, settings, driver, c, option, device, model))
            except Exception as e:
                rows.append(label + [FAIL, "", "", "", f"{type(e).__name__}: {e}"[:60]])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not rows:
        return
    # GB; ✘ = más de un 20 % sobre lo estimado: subir esa cifra en el component.yaml
    print()
    print_table(["COMPONENTE", "MOTOR", "DISP.", "MODELO", "", "RAM EST.", "RAM MEDIDA", "VRAM EST.", "VRAM MEDIDA"],
                rows, [{4: ICON_COLOR[r[4]]} for r in rows])


if __name__ == "__main__":
    main()
