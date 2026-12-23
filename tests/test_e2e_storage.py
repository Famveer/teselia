"""De punta a punta: storage (S3) con sus credenciales activas."""
import unittest
import urllib.error
import urllib.request

from tests.e2e import DeploymentTestCase


class StorageTest(DeploymentTestCase):
    COMPONENTS = ["storage"]

    def test_01_health_and_auth(self):
        endpoint = self.outputs["S3_ENDPOINT"]
        with urllib.request.urlopen(f"{endpoint}/healthz", timeout=5) as r:
            self.assertEqual(r.status, 200)
        # Sin firma: rechazado (las credenciales están activas)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{endpoint}/", timeout=5)
        self.assertEqual(ctx.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
