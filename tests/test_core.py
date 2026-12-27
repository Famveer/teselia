"""Núcleo sin Docker: catálogo, dependencias, opciones, claves, puertos y ficha de conexión."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.hardware import GPU, Hardware, Host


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
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = Settings()
        self.settings.deployments_dir = self.tmp / "deployments"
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
        self.assertEqual((d.dir / ".env").stat().st_mode & 0o777, 0o600)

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
            return d, d.components["embeddings"]["runtime"]

        # Sin GPU: auto → CPU sin aviso
        d, rt = runtime({})
        self.assertEqual(rt, {"device": "cpu", "image": images["cpu"]})
        self.assertEqual(d.notes, [])
        # GPU 8.6: imagen 86 y compose.gpu.yaml; el .env lleva imagen y dispositivo
        d, rt = runtime({"0": "86"})
        self.assertEqual(rt, {"device": "gpu", "image": images["gpu"]["86"]})
        d.save(self.catalog)
        self.assertTrue(d.compose_files()[-1].endswith("embeddings/compose.gpu.yaml"))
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
                         ["compose.yaml", "compose.multi.yaml", "compose.gpu.yaml"])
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
        machine = host("12.4", vram_free=5.0)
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


if __name__ == "__main__":
    unittest.main()
