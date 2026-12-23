"""De punta a punta: cache (Valkey) con su contraseña."""
import socket
import unittest
from urllib.parse import urlparse

from tests.e2e import DeploymentTestCase


class CacheTest(DeploymentTestCase):
    COMPONENTS = ["cache"]

    def test_01_ping(self):
        url = urlparse(self.outputs["CACHE_URL"])
        with socket.create_connection((url.hostname, url.port), timeout=5) as s:
            s.sendall(f"AUTH {url.password}\r\nPING\r\n".encode())
            reply = b""
            while b"PONG" not in reply and len(reply) < 200:
                reply += s.recv(100)
        self.assertEqual(reply, b"+OK\r\n+PONG\r\n")


if __name__ == "__main__":
    unittest.main()
