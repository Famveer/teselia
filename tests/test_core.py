"""Núcleo sin Docker: catálogo, dependencias, opciones, claves, puertos y ficha de conexión."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment


def fake_component(folder: Path, name: str, depends_on=()) -> None:
    (folder / name).mkdir()
    (folder / name / "component.yaml").write_text(f"name: {name}\ntitle: {name}\ndescription: prueba\n"
                                                  f"depends_on: {list(depends_on)}\n")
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
        catalog = Catalog(folder)
        self.assertEqual([c.name for c in catalog.resolve(["a"])], ["c", "b", "a"])
        self.assertEqual([c.name for c in catalog.resolve(["c", "a"])], ["c", "b", "a"])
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


if __name__ == "__main__":
    unittest.main()
