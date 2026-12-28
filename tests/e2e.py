"""Base de las pruebas de punta a punta: levanta un despliegue temporal con COMPONENTS, deja la ficha de conexión en
self.outputs y al final lo borra con sus datos."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import DockerDriver
from teselia.monitor import Monitor


@unittest.skipIf(shutil.which("docker") is None, "Docker no está instalado")
class DeploymentTestCase(unittest.TestCase):
    COMPONENTS = []
    SETS = {}          # opciones (componente.opción: valor)
    NAME = "e2e-test"

    @classmethod
    def setUpClass(cls):
        if not cls.COMPONENTS:
            raise unittest.SkipTest("base")
        cls.tmp = Path(tempfile.mkdtemp())
        settings = Settings()
        settings.deployments_dir = cls.tmp / "deployments"
        settings.state_dir = cls.tmp / "state"
        cls.catalog = Catalog(settings.catalog_dir)
        cls.deployment = Deployment(cls.NAME, settings)
        cls.deployment.plan(cls.catalog.resolve(cls.COMPONENTS), cls.SETS)
        cls.deployment.save(cls.catalog)
        cls.driver = DockerDriver()
        try:
            # build: las imágenes propias se reconstruyen para probar el código actual (con caché, segundos)
            cls.driver.deploy(cls.deployment, build=True)
        except Exception:
            # Antes de borrarlo: estado y últimos logs de cada contenedor, para ver cuál falló y por qué
            # Reinicios y si el sistema lo detuvo por pasar su límite de RAM (OOMKilled)
            for container in cls.compose("ps", "-aq").split():
                print(subprocess.run([*cls.driver.docker, "inspect", "-f", "{{.Name}} reinicios={{.RestartCount}} "
                                      "OOMKilled={{.State.OOMKilled}} límite={{.HostConfig.Memory}}", container],
                                     capture_output=True, text=True).stdout.strip())
            for args in (("ps", "-a"), ("logs", "--tail", "40")):
                try:
                    print(cls.compose(*args))
                except Exception as e:
                    print(f"No se pudo ver {' '.join(args)}: {e}")
            cls.tearDownClass()
            raise
        cls.outputs = cls.deployment.outputs(cls.catalog)

    def test_00_limits(self):
        """Cada contenedor corre con el límite de RAM y CPU que calculó Teselia (compose.limits.yaml)."""
        for service, limit in self.deployment.limits()["services"].items():
            container = self.compose("ps", "-q", service).strip()
            memory, cpus = subprocess.run([*self.driver.docker, "inspect", "-f", "{{.HostConfig.Memory}} "
                                           "{{.HostConfig.NanoCpus}}", container], capture_output=True, text=True,
                                          check=True).stdout.split()
            self.assertEqual(int(memory), int(limit["mem_limit"][:-1]) * 1024 ** 2 if "mem_limit" in limit else 0,
                             service)
            self.assertEqual(int(cpus), int(limit.get("cpus", 0) * 1e9), service)

    def test_00_metrics(self):
        """El monitoreo mide cada servicio (CPU y RAM) y la VRAM de los que corren en GPU, sin reinicios por memoria."""
        report = Monitor(self.catalog, self.deployment.settings).usage(
            self.deployment, self.driver.metrics(self.deployment.project))
        for s in report["services"]:
            self.assertIsNotNone(s["ram_gb"], s["service"])
            self.assertFalse(s["oom"], s["service"])
            if s["service"] == s["component"] and \
                    self.deployment.components[s["component"]]["runtime"].get("device") == "gpu":
                self.assertGreater(s["vram_gb"] or 0, 0, s["service"])
        print("\n".join(f"  ⚠ {w}" for w in report["warnings"]))

    @classmethod
    def tearDownClass(cls):
        try:
            cls.driver.destroy(cls.deployment, purge=True)
        finally:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def compose(cls, *args: str) -> str:
        """docker compose del despliegue (p. ej. exec -T <servicio> <comando>); devuelve la salida."""
        with cls.deployment.env_file() as env_file:
            return subprocess.run(cls.driver.command(cls.deployment, env_file, *args), capture_output=True, text=True,
                                  check=True).stdout
