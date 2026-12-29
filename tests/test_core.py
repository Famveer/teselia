"""Núcleo sin Docker: catálogo, dependencias, opciones, claves, puertos y ficha de conexión."""
import dataclasses
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import PACKAGE, Settings
from teselia.deployment import Deployment
from teselia.hardware import GPU, Hardware, Host
from teselia.i18n import _, localize, use
from teselia.monitor import Monitor


def host(cuda=None, vram_free=23.0):
    """Máquina simulada: sin cuda, sin GPU; con cuda, una RTX 3090 (compute capability 8.6)."""
    gpus = [GPU("0", "RTX 3090", 24.0, vram_free, "86")] if cuda else []
    return Host(cpu="cpu", cpus=8, ram_total_gb=32, ram_free_gb=16, driver="550" if cuda else None, cuda=cuda,
                gpus=gpus)


def fake_component(folder: Path, name: str, depends_on=(), optional=()) -> None:
    (folder / name).mkdir()
    (folder / name / "component.yaml").write_text(f"name: {name}\ntitle: {name}\ndescription: prueba\n"
                                                  f"depends_on: {list(depends_on)}\n"
                                                  f"optional_depends_on: {list(optional)}\n")
    (folder / name / "compose.yaml").write_text("services: {}\n")


class CoreTest(unittest.TestCase):

    def setUp(self):
        use("es")  # los mensajes esperados están en español
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = Settings()
        self.settings.deployments_dir = self.tmp / "deployments"
        self.settings.state_dir = self.tmp / "state"
        self.settings.gateway_dir = self.tmp / "gateway"
        self.settings.gateway, self.settings.gateway_cert, self.settings.domain = True, "", "localhost"
        self.settings.gateway_port = 8780
        self.catalog = Catalog(self.settings.catalog_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_01_catalog(self):
        self.assertTrue({"cache", "storage", "vectors", "embeddings"} <= set(self.catalog.components))
        self.assertEqual(list(self.catalog.get("embeddings").params)[:2], ["device", "gpu_id"])
        with self.assertRaisesRegex(ValueError, "desconocido"):
            self.catalog.get("nada")

    def test_02_dependencies(self):
        folder = self.tmp / "catalog"
        folder.mkdir()
        fake_component(folder, "c")
        fake_component(folder, "b", ["c"])
        fake_component(folder, "a", ["b", "c"])
        fake_component(folder, "x", ["y"])
        fake_component(folder, "y", ["x"])
        fake_component(folder, "o")
        fake_component(folder, "r", ["c"], optional=["o"])
        catalog = Catalog(folder)
        self.assertEqual([c.name for c in catalog.resolve(["a"])], ["c", "b", "a"])
        self.assertEqual([c.name for c in catalog.resolve(["c", "a"])], ["c", "b", "a"])
        # Opcional: no se agrega sola; si se pide, va antes de quien la usa
        self.assertEqual([c.name for c in catalog.resolve(["r"])], ["c", "r"])
        self.assertEqual([c.name for c in catalog.resolve(["r", "o"])], ["c", "o", "r"])
        with self.assertRaisesRegex(ValueError, "circular"):
            catalog.resolve(["x"])

    def test_03_plan_keeps_secrets_ports_and_params(self):
        d = Deployment("demo", self.settings)
        d.plan(self.catalog.resolve(["cache", "vectors"]), {"cache.maxmemory": "1gb"})
        d.save(self.catalog)
        first = d.components

        again = Deployment("demo", self.settings)
        again.plan(self.catalog.resolve(["cache", "vectors"]), {})
        self.assertEqual(again.components, first)
        self.assertEqual(first["cache"]["params"]["maxmemory"], "1gb")
        self.assertEqual(first["vectors"]["params"]["shared_buffers"], "256MB")
        self.assertNotEqual(first["cache"]["ports"]["port"], first["vectors"]["ports"]["port"])
        self.assertEqual(len(first["cache"]["secrets"]["password"]), 48)
        # Al quitar un componente sale del estado
        again.plan(self.catalog.resolve(["cache"]), {})
        self.assertEqual(list(again.components), ["cache"])
        # En la base, las claves van cifradas
        raw = b"".join(f.read_bytes() for f in self.settings.state_dir.iterdir())
        self.assertNotIn(first["cache"]["secrets"]["password"].encode(), raw)
        self.assertEqual((self.settings.state_dir / "teselia.db").stat().st_mode & 0o777, 0o600)

    def test_04_env_outputs_and_files(self):
        d = Deployment("demo", self.settings)
        d.plan(self.catalog.resolve(["cache"]), {})
        d.save(self.catalog)
        state = d.components["cache"]
        env = d.env()
        self.assertEqual(env["CACHE_PASSWORD"], state["secrets"]["password"])
        self.assertEqual(env["CACHE_PORT"], str(state["ports"]["port"]))
        self.assertEqual(env["CACHE_DIR"], str(d.dir / "components" / "cache"))
        self.assertEqual(d.outputs(self.catalog)["CACHE_URL"],
                         f"redis://:{state['secrets']['password']}@localhost:{state['ports']['port']}/0")
        self.assertTrue((d.dir / "components" / "cache" / "compose.yaml").is_file())
        # El .env de compose existe solo mientras se usa
        with d.env_file() as path:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn(f"CACHE_PASSWORD={state['secrets']['password']}\n", path.read_text())
        self.assertFalse(path.exists())
        self.assertEqual(sorted(f.name for f in d.dir.iterdir()), ["components", "compose.limits.yaml"])

    def test_05_invalid_input(self):
        with self.assertRaisesRegex(ValueError, "no válido"):
            Deployment("Mal_Nombre", self.settings)
        d = Deployment("demo", self.settings)
        with self.assertRaisesRegex(ValueError, "Opción desconocida"):
            d.plan(self.catalog.resolve(["cache"]), {"cache.nada": "1"})
        with self.assertRaisesRegex(ValueError, "Opción desconocida"):
            d.plan(self.catalog.resolve(["cache"]), {"vectors.shared_buffers": "1GB"})

    def test_06_device(self):
        images = self.catalog.get("embeddings").device["images"]

        def runtime(gpus, **sets):
            d = Deployment("demo", self.settings)
            with mock.patch("teselia.deployment.Hardware.gpus", return_value=gpus):
                d.plan(self.catalog.resolve(["embeddings"]), {f"embeddings.{k}": v for k, v in sets.items()})
            runtime = d.components["embeddings"]["runtime"]
            # Sin los límites (test_11)
            return d, {k: v for k, v in runtime.items() if k not in ("mem_limit_gb", "cpus")}

        # Sin GPU: auto → CPU sin aviso
        d, rt = runtime({})
        self.assertEqual(rt, {"device": "cpu", "image": images["cpu"]})
        self.assertEqual(d.notes, [])
        # GPU 8.6: imagen 86 y compose.gpu.yaml; el .env lleva imagen y dispositivo
        d, rt = runtime({"0": "86"})
        self.assertEqual(rt, {"device": "gpu", "image": images["gpu"]["86"]})
        d.save(self.catalog)
        self.assertTrue(d.compose_files()[-2].endswith("embeddings/compose.gpu.yaml"))
        self.assertEqual(d.env()["EMBEDDINGS_IMAGE"], images["gpu"]["86"])
        # device=cpu con GPU: CPU
        self.assertEqual(runtime({"0": "86"}, device="cpu")[1]["device"], "cpu")
        # Pide gpu sin GPU, o GPU sin imagen para su arquitectura: CPU con aviso
        d, rt = runtime({}, device="gpu")
        self.assertEqual(rt["device"], "cpu")
        self.assertIn("no se detecta la GPU 0", d.notes[0])
        d, rt = runtime({"0": "120"})
        self.assertEqual(rt["device"], "cpu")
        self.assertIn("compute capability 120", d.notes[0])
        # Otra GPU (gpu_id) y valor no válido
        self.assertEqual(runtime({"0": "75", "1": "89"}, gpu_id="1")[1]["image"], images["gpu"]["89"])
        with self.assertRaisesRegex(ValueError, "no válido"):
            runtime({}, device="tpu")

    def test_07_default_by_device(self):
        model = self.catalog.get("reranker").params["model"]["default"]

        def plan(gpus, d=None, **sets):
            d = d or Deployment("demo", self.settings)
            with mock.patch("teselia.deployment.Hardware.gpus", return_value=gpus):
                d.plan(self.catalog.resolve(["reranker"]), {f"reranker.{k}": v for k, v in sets.items()})
            return d

        self.assertEqual(plan({}).components["reranker"]["params"]["model"], model["cpu"])
        self.assertEqual(plan({"0": "86"}).components["reranker"]["params"]["model"], model["gpu"])
        self.assertEqual(plan({"0": "86"}, model="otro/modelo").components["reranker"]["params"]["model"],
                         "otro/modelo")
        # Ya creado, se conserva aunque cambie el dispositivo
        d = plan({"0": "86"})
        self.assertEqual(plan({}, d).components["reranker"]["params"]["model"], model["gpu"])

    def plan_llm(self, machine, d=None, **sets):
        d = d or Deployment("demo", self.settings)
        with mock.patch.object(Hardware, "detect", return_value=machine):
            d.plan(self.catalog.resolve(["llm"]), {f"llm.{k}": v for k, v in sets.items()})
        return d, d.components["llm"]

    def test_08_gpu_image_by_cuda(self):
        for cuda, tag in (("12.4", "server-cuda-b8580"), ("12.6", "server-cuda-b8580"), ("12.8", "server-cuda-b13642"),
                          ("13.0", "server-cuda13-b13642")):
            _, llm = self.plan_llm(host(cuda))
            self.assertEqual(llm["runtime"]["image"], f"ghcr.io/ggml-org/llama.cpp:{tag}", cuda)
        # Driver demasiado viejo: CPU con aviso
        d, llm = self.plan_llm(host("12.2"))
        self.assertEqual(llm["runtime"]["device"], "cpu")
        self.assertIn("CUDA 12.2 y hace falta al menos 12.4", d.notes[0])

    def test_09_variant(self):
        # single (por defecto): llama.cpp; modelo y slots de la opción según el dispositivo
        d, llm = self.plan_llm(host())
        self.assertEqual((llm["runtime"]["variant"], llm["params"]["model"], llm["params"]["slots"]),
                         ("single", "unsloth/Qwen3-1.7B-GGUF:Q4_K_M", "2"))
        # multi con GPU y CUDA 12.4: vllm 0.8.5, su modelo, y la parte de la GPU que reserva
        d, llm = self.plan_llm(host("12.4"), users="multi")
        self.assertEqual((llm["runtime"]["variant"], llm["runtime"]["image"], llm["params"]["model"]),
                         ("multi", "vllm/vllm-openai:v0.8.5.post1", "Qwen/Qwen3-4B-Instruct-2507"))
        est = Budget.estimate(self.catalog.get("llm"), llm)["vram_gb"]
        self.assertEqual(llm["runtime"]["vram_fraction"], f"{est / 24 + 0.03:.2f}")
        d.save(self.catalog)
        self.assertEqual([f.rsplit("/", 1)[1] for f in d.compose_files()],
                         ["compose.yaml", "compose.multi.yaml", "compose.gpu.yaml", "compose.limits.yaml"])
        self.assertEqual(d.env()["LLM_VRAM_FRACTION"], llm["runtime"]["vram_fraction"])
        # Volver a single en el mismo despliegue: el modelo de vllm no sirve, vuelve el de llama.cpp
        _, llm = self.plan_llm(host("12.4"), d, users="single")
        self.assertEqual(llm["params"]["model"], "unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M")
        # multi sin GPU, o con device=cpu: respaldo single en CPU, con aviso
        for machine, sets in ((host(), {}), (host("12.4"), {"device": "cpu"})):
            d, llm = self.plan_llm(machine, users="multi", **sets)
            self.assertEqual((llm["runtime"]["variant"], llm["runtime"]["device"]), ("single", "cpu"))
            self.assertIn("users=multi no disponible", d.notes[0])
        # Un modelo elegido a mano se respeta
        _, llm = self.plan_llm(host("12.4"), model="unsloth/Qwen3-8B-GGUF:Q4_K_M")
        self.assertEqual(llm["params"]["model"], "unsloth/Qwen3-8B-GGUF:Q4_K_M")

    def test_10_budget(self):
        # Con 4 GB libres no entran embeddings y llm en la GPU (~5 GB juntos): aviso
        machine = host("12.4", vram_free=4.0)
        d = Deployment("demo", self.settings)
        with mock.patch.object(Hardware, "detect", return_value=machine):
            d.plan(self.catalog.resolve(["embeddings", "llm", "cache"]), {"llm.context": "4096", "llm.slots": "1"})
        rows, warnings = Budget(self.catalog, machine).report(d.components)
        est = {name: e for name, _, e in rows}
        # llm: 3,3 GB + 0,15 GB por cada 1000 tokens × 4096 × 1 slot
        self.assertEqual(est["llm"], {"vram_gb": round(3.3 + 0.15 * 4.096, 1), "ram_gb": 0.5})
        self.assertEqual(est["cache"], {"vram_gb": 0, "ram_gb": 0.3})
        self.assertEqual(est["total"]["vram_gb"], round(est["embeddings"]["vram_gb"] + est["llm"]["vram_gb"], 1))
        self.assertIn("GPU 0: se necesitan", warnings[0])
        # Modelo fuera de la lista: memoria desconocida
        with mock.patch.object(Hardware, "detect", return_value=machine):
            d.plan(self.catalog.resolve(["embeddings"]), {"embeddings.model": "otro/modelo"})
        self.assertIn("memoria desconocida", Budget(self.catalog, machine).report(d.components)[1][0])
        # scale: reader suma por worker y por página en OCR (workers × ocr_workers), según su component.yaml
        reader = self.catalog.get("reader")
        spec = reader.resources["cpu"]
        for workers, ocr in ((1, 1), (3, 5)):
            expected = spec["ram_gb"] + sum(t["gb"] * (workers if t["by"] == ["workers"] else workers * ocr)
                                            for t in spec["scale"])
            state = {"params": {"workers": str(workers), "ocr_workers": str(ocr)}, "runtime": {"device": "cpu"}}
            self.assertEqual(Budget.estimate(reader, state)["ram_gb"], round(expected, 1))

    def test_11_limits(self):
        d = Deployment("demo", self.settings)
        with mock.patch.object(Hardware, "detect", return_value=host("12.4")):
            d.plan(self.catalog.resolve(["cache", "llm", "vectors"]), {"vectors.mem_limit": "0", "vectors.cpus": "2"})
        runtime = {name: state["runtime"] for name, state in d.components.items()}
        # cache: 0,3 GB estimados × 2; llm en GPU: el mínimo de 4 GB (0,5 estimados × 2 es poco para cargar)
        self.assertEqual((runtime["cache"]["mem_limit_gb"], runtime["cache"]["cpus"]), (0.6, None))
        self.assertEqual(runtime["llm"]["mem_limit_gb"], 4.0)
        self.assertEqual((runtime["vectors"]["mem_limit_gb"], runtime["vectors"]["cpus"]), (None, 2.0))
        d.save(self.catalog)
        self.assertEqual(d.limits()["services"]["cache"], {"mem_limit": "614m"})
        self.assertEqual(d.limits()["services"]["vectors"], {"cpus": 2.0})
        self.assertEqual(d.compose_files()[-1], str(d.dir / "compose.limits.yaml"))
        with self.assertRaisesRegex(ValueError, "cache.mem_limit=mucho no válido"):
            d.plan(self.catalog.resolve(["cache"]), {"cache.mem_limit": "mucho"})

    def test_12_gateway(self):
        d = Deployment("demo", self.settings)
        with mock.patch.object(Hardware, "detect", return_value=host()):
            d.plan(self.catalog.resolve(["llm", "cache"]), {})
        d.save(self.catalog)
        outputs = d.outputs(self.catalog)
        # HTTP por el gateway (subdominio); cache (no HTTP) con su puerto
        self.assertEqual(outputs["LLM_URL"], "http://llm.demo.localhost:8780/v1")
        self.assertIn(f"@localhost:{d.components['cache']['ports']['port']}/", outputs["CACHE_URL"])
        routes = yaml.safe_load((self.tmp / "gateway" / "demo.yaml").read_text())["http"]
        self.assertEqual(routes["routers"]["demo-llm"]["rule"], "Host(`llm.demo.localhost`)")
        self.assertEqual(routes["services"]["demo-llm"]["loadBalancer"]["servers"][0]["url"],
                         "http://teselia-demo-llm-1:8000")
        self.assertEqual(list(routes["routers"]), ["demo-llm"])
        # Lo que pasa por el gateway no publica su puerto directo (cache, sin TLS, sí)
        ports = lambda name: yaml.safe_load((d.dir / "components" / name / "compose.yaml").read_text())[
            "services"][name].get("ports")
        self.assertIsNone(ports("llm"))
        self.assertTrue(ports("cache"))
        # Con certificado: HTTPS (y sin el puerto si es el 443); cache por el gateway (TCP con TLS, por SNI)
        self.settings.gateway_cert, self.settings.gateway_port = "cert.pem", 443
        self.assertEqual(d.outputs(self.catalog)["LLM_URL"], "https://llm.demo.localhost/v1")
        routes = d.routes(self.catalog)
        self.assertEqual(routes["http"]["routers"]["demo-llm"]["tls"], {})
        self.assertEqual(routes["tcp"]["routers"]["demo-cache"]["rule"], "HostSNI(`cache.demo.localhost`)")
        self.assertEqual(routes["tcp"]["services"]["demo-cache"]["loadBalancer"]["servers"],
                         [{"address": "teselia-demo-cache-1:6379"}])
        password = d.components["cache"]["secrets"]["password"]
        self.assertEqual(d.outputs(self.catalog)["CACHE_URL"], f"rediss://:{password}@cache.demo.localhost:443/0")
        d.save(self.catalog)
        self.assertIsNone(ports("cache"))
        # Let's Encrypt: las rutas piden su certificado al resolvedor le
        self.settings.gateway_cert, self.settings.gateway_acme_email = "", "admin@example.com"
        routes = d.routes(self.catalog)
        self.assertEqual(routes["http"]["routers"]["demo-llm"]["tls"], {"certResolver": "le"})
        self.assertEqual(routes["tcp"]["routers"]["demo-cache"]["tls"], {"certResolver": "le"})
        # La UI y la API (teselia serve, en el host) por teselia.<dominio>, con el mismo TLS
        from teselia.drivers.docker import DockerDriver
        api = DockerDriver.api_routes(self.settings)["http"]
        self.assertEqual(api["routers"]["teselia-api"]["rule"], "Host(`teselia.localhost`)")
        self.assertEqual(api["routers"]["teselia-api"]["tls"], {"certResolver": "le"})
        self.assertEqual(api["services"]["teselia-api"]["loadBalancer"]["servers"],
                         [{"url": f"http://host.docker.internal:{self.settings.api_port}"}])
        self.assertEqual(self.settings.gateway_url(self.settings.api_host), "https://teselia.localhost")
        self.settings.gateway_acme_email = ""
        self.assertNotIn("tls", DockerDriver.api_routes(self.settings)["http"]["routers"]["teselia-api"])
        # Sin gateway: el puerto directo y sin archivo de rutas
        self.settings.gateway = False
        d.save(self.catalog)
        self.assertEqual(d.outputs(self.catalog)["LLM_URL"], f"http://localhost:{d.components['llm']['ports']['port']}/v1")
        self.assertFalse((self.tmp / "gateway" / "demo.yaml").exists())
        self.settings.gateway = True
        d.save(self.catalog)
        d.delete()
        self.assertFalse((self.tmp / "gateway" / "demo.yaml").exists())

    def test_13_monitor(self):
        """Avisos del monitoreo: muerto por memoria, cerca del límite, sobre la estimación (suma de los servicios)."""
        d = Deployment("demo", self.settings)
        with mock.patch.object(Hardware, "detect", return_value=host("12.4")):
            d.plan(self.catalog.resolve(["llm", "cache"]), {})
        d.save(self.catalog)
        self.assertEqual(d.services(), {"llm": "llm", "cache": "cache"})
        vram = Budget.estimate(self.catalog.get("llm"), d.components["llm"])["vram_gb"]
        metric = lambda **kw: {"state": "running", "health": "healthy", "cpu": 5.0, "ram_gb": 0.1, "limit_gb": 4.0,
                               "vram_gb": 0.0, "restarts": 0, "oom": False, **kw}
        monitor = Monitor(self.catalog, self.settings)
        report = monitor.usage(d, {("teselia-demo", "llm"): metric(vram_gb=vram * 1.1),
                                   ("teselia-demo", "cache"): metric()})
        self.assertEqual(report["warnings"], [])     # dentro del margen (20 %)
        rows = {r["service"]: r for r in report["services"]}
        self.assertEqual(rows["llm"]["estimate"]["vram_gb"], vram)
        report = monitor.usage(d, {("teselia-demo", "llm"): metric(vram_gb=vram * 2),
                                   ("teselia-demo", "cache"): metric(ram_gb=3.8, restarts=2, oom=True)})
        texts = " | ".join(report["warnings"])
        for text in ("cache: Docker lo mató", "cache: RAM al 95%", f"llm: usa {vram * 2:.1f} GB de VRAM"):
            self.assertIn(text, texts)
        # Sin contenedores (detenido): filas vacías, sin avisos
        report = monitor.usage(d, {})
        self.assertEqual(({r["state"] for r in report["services"]}, report["warnings"]), ({None}, []))

    def test_14_home(self):
        """TESELIA_HOME: datos y .env ahí (rutas relativas o absolutas); el catálogo, dentro del paquete."""
        (self.tmp / ".env").write_text("TESELIA_STATE_DIR=otro\nTESELIA_HF_CACHE=/modelos\n")
        with mock.patch.dict(os.environ, {"TESELIA_HOME": str(self.tmp)}):
            settings = Settings()
        self.assertEqual((settings.state_dir, settings.deployments_dir, settings.hf_cache),
                         (self.tmp / "otro", self.tmp / "deployments", Path("/modelos")))
        self.assertEqual(settings.catalog_dir, PACKAGE / "components")
        self.assertTrue((settings.catalog_dir / "rag" / "image" / "Dockerfile").is_file())

    def test_15_languages(self):
        """Mensajes en el idioma pedido (inglés si no es uno de los tres); todos los textos del código traducidos."""
        for lang, text in (("en", "Unknown component: x"), ("pt", "Componente desconhecido: x"),
                           ("es", "Componente desconocido: x"), ("fr-FR", "Unknown component: x")):
            use(lang)
            with self.assertRaises(ValueError) as error:
                self.catalog.get("x")
            self.assertTrue(str(error.exception).startswith(text), (lang, str(error.exception)))
        use("pt-BR,pt;q=0.9")
        self.assertEqual(_("Listo"), "Pronto")
        missing = {lang: sorted(set(TEXTS) - set(json.loads((PACKAGE / "locales" / f"{lang}.json").read_text())))
                   for lang in ("en", "pt")}
        self.assertEqual(missing, {"en": [], "pt": []})
        # Catálogo: title y description de cada componente, opción, variante y modelo, traducidos al mostrarlos
        catalog = Catalog(PACKAGE / "components")
        found = set(catalog_texts([dataclasses.asdict(c) for c in catalog.components.values()]))
        missing = {lang: sorted(found - set(json.loads((PACKAGE / "locales" / f"catalog.{lang}.json").read_text())))
                   for lang in ("en", "pt")}
        self.assertEqual(missing, {"en": [], "pt": []})
        use("en")
        self.assertEqual(localize({"title": "Base de vectores (PostgreSQL + pgvector)", "models": {"m": {
            "description": "Gemma 3 1B: muy liviano"}}}), {"title": "Vector database (PostgreSQL + pgvector)",
                                                             "models": {"m": {"description": "Gemma 3 1B: very light"}}})


def catalog_texts(value) -> list:
    """Los title y description (no vacíos) de un valor del catálogo, a cualquier profundidad."""
    if isinstance(value, dict):
        return [t for k, v in value.items() for t in
                ([v] if k in ("title", "description") and isinstance(v, str) and v else catalog_texts(v))]
    return [t for v in value for t in catalog_texts(v)] if isinstance(value, list) else []


def texts() -> list:
    """Los textos de _("...") en el código de Teselia (y de tests/runner.py)."""
    import ast
    found = []
    for path in [*(PACKAGE).rglob("*.py"), PACKAGE.parent / "tests" / "runner.py"]:
        if "components" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_" and node.args
                    and isinstance(node.args[0], ast.Constant)):
                found.append(node.args[0].value)
    return found


TEXTS = texts()


if __name__ == "__main__":
    unittest.main()
