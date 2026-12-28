"""API del plano de control con un driver de Docker simulado (sin contenedores, en segundos)."""
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from teselia.api import ControlPlane
from teselia.config import Settings
from teselia.hardware import Hardware
from teselia.i18n import use
from tests.test_core import host


class FakeDriver:
    """Como DockerDriver: deploy espera a release (para probar el 409 mientras despliega) y falla si fail."""

    def __init__(self):
        self.release, self.fail = threading.Event(), False

    def deploy(self, deployment, build=False, log=None):
        log(f"Container {deployment.project}-cache-1 Started")
        self.release.wait(5)
        if self.fail:
            raise subprocess.CalledProcessError(1, "docker compose up")

    def destroy(self, deployment, purge=False, log=None):
        log(f"Container {deployment.project}-cache-1 Removed")

    @staticmethod
    def containers(_deployment):
        return [{"service": "cache", "state": "running", "health": "healthy"}]

    @staticmethod
    def metrics(project):
        return {(project, "cache"): {"state": "running", "health": "healthy", "cpu": 1.0, "ram_gb": 0.59,
                                     "limit_gb": 0.6, "vram_gb": None, "restarts": 0, "oom": False}}


class APITest(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        settings = Settings()
        settings.deployments_dir, settings.state_dir = self.tmp / "deployments", self.tmp / "state"
        settings.gateway_dir = self.tmp / "gateway"
        settings.api_key = "t" * 32
        settings.lang = "es"  # los mensajes esperados están en español
        use("es")
        self.driver = FakeDriver()
        self.plane = ControlPlane(settings, self.driver)
        self.client = TestClient(self.plane.create(), headers={"Authorization": f"Bearer {'t' * 32}"})
        self.detect = mock.patch.object(Hardware, "detect", return_value=host("12.4"))
        self.detect.start()

    def tearDown(self):
        self.driver.release.set()
        self.detect.stop()
        shutil.rmtree(self.tmp)

    def wait(self, name: str) -> dict:
        for _ in range(100):
            current = self.plane.store.status(name)
            if not current or current["status"] not in ("deploying", "destroying"):
                return current
            time.sleep(0.05)
        raise TimeoutError(name)

    def test_01_token(self):
        self.assertEqual(TestClient(self.plane.create()).get("/api/catalog").status_code, 401)
        # La UI no pide token (lo pide ella misma)
        self.assertIn("<title>Teselia</title>", TestClient(self.plane.create()).get("/").text)
        self.assertEqual(self.client.get("/api/hardware").json()["gpus"][0]["name"], "RTX 3090")

    def test_02_catalog_and_plan(self):
        rag = next(c for c in self.client.get("/api/catalog").json() if c["name"] == "rag")
        self.assertEqual(rag["optional_depends_on"], ["reranker", "llm"])
        llm = next(c for c in self.client.get("/api/catalog").json() if c["name"] == "llm")
        self.assertEqual(set(llm["variant"]["options"]), {"single", "multi"})
        self.assertIsNone(rag["variant"])
        plan = self.client.post("/api/plan", json={"name": "demo", "components": ["rag", "llm"]}).json()
        self.assertEqual(plan["added"], ["vectors", "cache", "storage", "reader", "embeddings"])
        self.assertEqual(plan["rows"][-1]["name"], "total")
        self.assertGreater(plan["rows"][-1]["memory"]["vram_gb"], 0)
        # Planear no guarda nada
        self.assertEqual(self.client.get("/api/deployments").json(), [])
        self.assertEqual(self.client.post("/api/plan", json={"name": "Mal", "components": ["cache"]}).status_code, 400)
        # Los errores, en el idioma de la petición (Accept-Language; la UI manda el elegido)
        for lang, text in (("en", "Unknown component"), ("pt-BR", "Componente desconhecido"), (None, "Componente desconocido")):
            response = self.client.post("/api/plan", json={"name": "demo", "components": ["x"]},
                                        headers={"Accept-Language": lang} if lang else {})
            self.assertTrue(response.json()["detail"].startswith(text), response.json())

    def test_03_deploy(self):
        response = self.client.post("/api/deployments", json={"name": "demo", "components": ["cache"]})
        self.assertEqual(response.status_code, 202)
        # Una operación a la vez
        self.assertEqual(self.client.post("/api/deployments", json={"name": "demo", "components": ["cache"]})
                         .status_code, 409)
        self.driver.release.set()
        self.assertEqual(self.wait("demo")["status"], "running")
        stream = self.client.get("/api/deployments/demo/events").text
        self.assertIn("teselia-demo-cache-1 Started", stream)
        self.assertIn('"status": "running"', stream)
        detail = self.client.get("/api/deployments/demo").json()
        self.assertEqual(detail["containers"][0]["health"], "healthy")
        outputs = self.client.get("/api/deployments/demo/outputs").json()
        password = self.plane.store.get("demo")["components"]["cache"]["secrets"]["password"]
        self.assertIn(password, outputs["CACHE_URL"])
        self.assertNotIn(password, json.dumps(detail))
        self.assertIn("CACHE_URL=redis://", self.client.get("/api/deployments/demo/outputs?format=env").text)
        metrics = self.client.get("/api/deployments/demo/metrics").json()
        self.assertEqual(metrics["services"][0]["ram_gb"], 0.59)
        self.assertIn("RAM al 98%", metrics["warnings"][0])
        # Bajar con los datos: el despliegue desaparece
        self.assertEqual(self.client.delete("/api/deployments/demo?purge=true").status_code, 202)
        self.assertIsNone(self.wait("demo"))
        self.assertEqual(self.client.get("/api/deployments/demo").status_code, 404)

    def test_04_deploy_error(self):
        self.driver.fail = True
        self.driver.release.set()
        self.client.post("/api/deployments", json={"name": "demo", "components": ["cache"]})
        current = self.wait("demo")
        self.assertEqual(current["status"], "error")
        self.assertIn("código 1", current["message"])
        # Un despliegue que quedó a medias al reiniciar la API pasa a error
        self.plane.store.set_status("demo", "deploying")
        ControlPlane(self.plane.settings, self.driver)
        self.assertIn("se reinició la API", self.plane.store.status("demo")["message"])

    def test_05_users(self):
        def as_user(token):
            return TestClient(self.plane.create(), headers={"Authorization": f"Bearer {token}"})

        alice = as_user(self.client.post("/api/users", json={"name": "alice"}).json()["token"])
        bob_token = self.client.post("/api/users", json={"name": "bob"}).json()["token"]
        bob = as_user(bob_token)
        self.assertEqual(alice.get("/api/me").json(), {"name": "alice", "admin": False})
        self.assertEqual(self.client.post("/api/users", json={"name": "alice"}).status_code, 409)
        self.assertEqual(self.client.post("/api/users", json={"name": "admin"}).status_code, 400)
        # Cada uno ve lo suyo, con su nombre delante (demo → alice-demo; las dos formas sirven)
        self.driver.release.set()
        response = alice.post("/api/deployments", json={"name": "demo", "components": ["cache"]})
        self.assertEqual((response.status_code, response.json()["name"]), (202, "alice-demo"))
        self.wait("alice-demo")
        self.assertEqual(alice.get("/api/deployments/demo").json()["name"], "alice-demo")
        self.assertEqual(alice.get("/api/deployments/alice-demo").status_code, 200)
        self.assertEqual(bob.get("/api/deployments").json(), [])
        for path in ("/api/deployments/demo", "/api/deployments/alice-demo", "/api/deployments/alice-demo/outputs"):
            self.assertEqual(bob.get(path).status_code, 404, path)
        self.assertEqual(bob.delete("/api/deployments/alice-demo").status_code, 404)
        self.assertEqual(bob.post("/api/plan", json={"name": "demo", "components": ["cache"]}).json()["name"],
                         "bob-demo")
        self.assertEqual([d["name"] for d in alice.get("/api/deployments").json()], ["alice-demo"])
        self.assertEqual(self.client.get("/api/deployments").json()[0]["owner"], "alice")
        # El token de administrador usa el nombre completo
        self.assertEqual(self.client.get("/api/deployments/alice-demo").status_code, 200)
        # Usuarios: solo el administrador
        self.assertEqual(alice.get("/api/users").status_code, 403)
        self.assertEqual({u["name"]: u["deployments"] for u in self.client.get("/api/users").json()},
                         {"alice": 1, "bob": 0})
        self.assertEqual(self.client.delete("/api/users/alice").status_code, 409)
        # Token nuevo: el anterior deja de servir
        self.client.post("/api/users/bob/token")
        self.assertEqual(as_user(bob_token).get("/api/me").status_code, 401)
        self.assertEqual(self.client.delete("/api/users/bob").status_code, 204)
        # El token se guarda como hash (la base y su WAL)
        for f in (self.tmp / "state").iterdir():
            self.assertNotIn(bob_token.encode(), f.read_bytes(), f.name)


if __name__ == "__main__":
    unittest.main()
