"""De punta a punta con Docker: cache, storage y vectors, cada uno probado con su ficha de conexión."""
import socket
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlparse

from tests.e2e import DeploymentTestCase


class BaseComponentsTest(DeploymentTestCase):
    COMPONENTS = ["cache", "storage", "vectors"]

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
        count = self.compose("exec", "-T", "vectors", "psql", "-U", "teselia", "-d", "vectors", "-tAc",
                             "SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pgcrypto')")
        self.assertEqual(count.strip(), "2")


if __name__ == "__main__":
    unittest.main()
