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
        settings.deployments_dir = cls.tmp
        cls.catalog = Catalog(settings.catalog_dir)
        cls.deployment = Deployment(cls.NAME, settings)
        cls.deployment.plan(cls.catalog.resolve(cls.COMPONENTS), cls.SETS)
        cls.deployment.save(cls.catalog)
        cls.driver = DockerDriver()
        try:
            # build: las imágenes propias se reconstruyen para probar el código actual (con caché, segundos)
            cls.driver.deploy(cls.deployment, build=True)
        except Exception:
            cls.tearDownClass()
            raise
        cls.outputs = cls.deployment.outputs(cls.catalog)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.driver.destroy(cls.deployment, purge=True)
        finally:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def compose(cls, *args: str) -> str:
        """docker compose del despliegue (p. ej. exec -T <servicio> <comando>); devuelve la salida."""
        files = [arg for path in cls.deployment.compose_files() for arg in ("-f", path)]
        return subprocess.run([*cls.driver.docker, "compose", "-p", cls.deployment.project, "--project-directory",
                               str(cls.deployment.dir), "--env-file", str(cls.deployment.dir / ".env"), *files,
                               *args], capture_output=True, text=True, check=True).stdout
