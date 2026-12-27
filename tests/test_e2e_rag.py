"""De punta a punta: rag con lo mínimo (sin reranker ni llm: devuelve los fragmentos). Sube un .txt, espera a que
quede listo, pregunta, y lo borra."""
import json
import time
import unittest
import urllib.error
import urllib.request
import uuid

from tests.e2e import DeploymentTestCase

TEXT = ("Horario de atención.\n\nLa oficina central atiende al público de lunes a viernes de 8:00 a 16:00. "
        "Los sábados atiende de 9:00 a 12:00 solo para pagos.")
QUESTION = "¿En qué horario atiende la oficina central?"


class RagTestMixin:
    """Peticiones a la API del rag y un documento subido a la colección "pruebas" (self.document)."""

    @classmethod
    def request(cls, method: str, path: str, body=None, token="default", content_type="application/json"):
        token = cls.outputs["RAG_API_KEY"] if token == "default" else token
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        headers = {"Content-Type": content_type, **({"Authorization": f"Bearer {token}"} if token else {})}
        request = urllib.request.Request(cls.outputs["RAG_URL"] + path, body, headers, method=method)
        with urllib.request.urlopen(request, timeout=300) as r:
            data = r.read()
            return json.loads(data) if data else None

    @classmethod
    def upload(cls, collection: str, filename: str, text: str) -> dict:
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
                f"Content-Type: text/plain\r\n\r\n{text}\r\n--{boundary}--\r\n").encode()
        return cls.request("POST", f"/v1/collections/{collection}/documents", body,
                           content_type=f"multipart/form-data; boundary={boundary}")

    @classmethod
    def wait_ready(cls, document: dict, timeout: float = 600) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            current = cls.request("GET", f"/v1/collections/{document['collection']}/documents/{document['id']}")
            if current["status"] in ("ready", "error"):
                return current
            time.sleep(2)
        raise TimeoutError(f"El documento no terminó de procesarse: {current}")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            cls.document = cls.wait_ready(cls.upload("pruebas", "horario.txt", TEXT))
        except Exception:
            cls.tearDownClass()
            raise

    def ask(self, question: str = QUESTION, collections=("pruebas",), **extra) -> dict:
        return self.request("POST", "/v1/answer", {"question": question, "collections": list(collections), **extra})


class RagTest(RagTestMixin, DeploymentTestCase):
    COMPONENTS = ["rag"]

    def test_01_dependencies(self):
        self.assertEqual(list(self.deployment.components),
                         ["vectors", "cache", "storage", "reader", "embeddings", "rag"])

    def test_02_token(self):
        for token in (None, "x" * 48):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.request("GET", "/v1/collections/pruebas/documents", token=token)
            self.assertEqual(ctx.exception.code, 401)

    def test_03_document_ready(self):
        self.assertEqual(self.document["status"], "ready", self.document["message"])
        self.assertGreaterEqual(self.document["chunk_count"], 1)
        self.assertIn(self.document["id"], [d["id"] for d in self.request("GET", "/v1/collections/pruebas/documents")])

    def test_04_unsupported_format(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.upload("pruebas", "programa.exe", "x")
        self.assertEqual(ctx.exception.code, 415)

    def test_05_answer_without_llm(self):
        result = self.ask()
        self.assertEqual(result["outcome"], "retrieved", result)
        self.assertEqual(result["references"][0]["document_id"], self.document["id"])
        self.assertIn("8:00 a 16:00", result["references"][0]["excerpt"])
        # Otra colección: no hay documentos
        self.assertEqual(self.ask(collections=["otra"])["outcome"], "no_context")
        self.assertEqual(self.ask("hola")["outcome"], "small_talk")

    def test_06_delete(self):
        document = self.wait_ready(self.upload("borrar", "nota.txt", "Nota de prueba para borrar el documento."))
        path = f"/v1/collections/borrar/documents/{document['id']}"
        self.request("DELETE", path)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.request("GET", path)
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
