"""Núcleo sin Docker: catálogo, dependencias, opciones, claves, puertos y ficha de conexión."""
import shutil
import tempfile
import unittest
from pathlib import Path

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
        self.assertTrue({"cache", "storage", "vectors"} <= set(self.catalog.components))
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


if __name__ == "__main__":
    unittest.main()
