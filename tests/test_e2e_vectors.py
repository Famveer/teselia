"""De punta a punta: vectors (PostgreSQL + pgvector) con sus extensiones."""
import socket
import unittest
from urllib.parse import urlparse

from tests.e2e import DeploymentTestCase


class VectorsTest(DeploymentTestCase):
    COMPONENTS = ["vectors"]

    def test_01_extensions(self):
        url = urlparse(self.outputs["VECTORS_URL"])
        socket.create_connection((url.hostname, url.port), timeout=5).close()
        count = self.compose("exec", "-T", "vectors", "psql", "-U", "teselia", "-d", "vectors", "-tAc",
                             "SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pgcrypto')")
        self.assertEqual(count.strip(), "2")


if __name__ == "__main__":
    unittest.main()
