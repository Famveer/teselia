"""De punta a punta con Docker: levanta cache, storage y vectors en un despliegue temporal, prueba la ficha de
conexión de cada uno y lo borra con sus datos."""
import shutil
import socket
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.drivers.docker import DockerDriver


@unittest.skipIf(shutil.which("docker") is None, "Docker no está instalado")
class E2ETest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        settings = Settings()
        settings.deployments_dir = cls.tmp
        cls.catalog = Catalog(settings.catalog_dir)
        cls.deployment = Deployment("e2e-test", settings)
        cls.deployment.plan(cls.catalog.resolve(["cache", "storage", "vectors"]), {})
        cls.deployment.save(cls.catalog)
        cls.driver = DockerDriver()
        try:
            cls.driver.deploy(cls.deployment)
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

    def test_01_cache(self):
        url = urlparse(self.outputs["CACHE_URL"])
        with socket.create_connection((url.hostname, url.port), timeout=5) as s:
            s.sendall(f"AUTH {url.password}\r\nPING\r\n".encode())
            reply = b""
            while b"PONG" not in reply and len(reply) < 200:
                reply += s.recv(100)
        self.assertEqual(reply, b"+OK\r\n+PONG\r\n")

    def test_02_storage(self):
        endpoint = self.outputs["S3_ENDPOINT"]
        with urllib.request.urlopen(f"{endpoint}/healthz", timeout=5) as r:
            self.assertEqual(r.status, 200)
        # Sin firma: rechazado (las credenciales están activas)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{endpoint}/", timeout=5)
        self.assertEqual(ctx.exception.code, 403)

    def test_03_vectors(self):
        url = urlparse(self.outputs["VECTORS_URL"])
        socket.create_connection((url.hostname, url.port), timeout=5).close()
        files = [arg for path in self.deployment.compose_files() for arg in ("-f", path)]
        result = subprocess.run(
            [*self.driver.docker, "compose", "-p", self.deployment.project, "--project-directory",
             str(self.deployment.dir), "--env-file", str(self.deployment.dir / ".env"), *files, "exec", "-T",
             "vectors", "psql", "-U", "teselia", "-d", "vectors", "-tAc",
             "SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pgcrypto')"],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "2")


if __name__ == "__main__":
    unittest.main()
