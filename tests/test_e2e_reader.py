"""De punta a punta: reader con storage (y su bucket inicial docs): token, formatos, lectura de un .txt subido al S3
del despliegue con su progreso en NDJSON, el mismo archivo mandado directo (/v1/read/file), solo el texto
(?format=text y pages), archivo inexistente y métricas."""
import json
import unittest
import urllib.error
import urllib.request

from tests.e2e import DeploymentTestCase

TEXT = "Horario de atención.\n\nLa oficina atiende de lunes a viernes de 8:00 a 16:00."
# Sube TEXT a s3://docs/horario.txt desde el contenedor del reader (tiene boto3 y la red interna hasta storage). El
# bucket docs ya está: lo crea storage (opción buckets)
UPLOAD = f"""
import boto3, os
from botocore.config import Config
s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], region_name="us-east-1",
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"], aws_secret_access_key=os.environ["S3_SECRET_KEY"],
                  config=Config(s3={{"addressing_style": "path"}}))
s3.put_object(Bucket="docs", Key="horario.txt", Body={TEXT!r}.encode())
"""


class ReaderTest(DeploymentTestCase):
    COMPONENTS = ["storage", "reader"]
    SETS = {"storage.buckets": "docs"}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            cls.compose("exec", "-T", "reader", "python", "-c", UPLOAD)
        except Exception:
            cls.tearDownClass()
            raise

    def request(self, path: str, body=None, token="default"):
        token = self.outputs["READER_API_KEY"] if token == "default" else token
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        data = json.dumps(body).encode() if body is not None else None
        return urllib.request.urlopen(urllib.request.Request(self.outputs["READER_URL"] + path, data, headers),
                                      timeout=60)

    def read(self, key: str, filename: str) -> list:
        with self.request("/v1/read", {"bucket": "docs", "key": key, "filename": filename}) as r:
            return [json.loads(line) for line in r.read().decode().splitlines() if line]

    def test_01_dependency(self):
        self.assertEqual([c for c in self.deployment.components], ["storage", "reader"])
        self.assertEqual(self.outputs["S3_BUCKETS"], "docs")

    def test_02_token(self):
        for token in (None, "x" * 48):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.request("/v1/formats", token=token)
            self.assertEqual(ctx.exception.code, 401)
        with self.request("/health", token=None) as r:
            self.assertEqual(r.status, 200)

    def test_03_formats(self):
        with self.request("/v1/formats") as r:
            self.assertIn(".pdf", json.load(r))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.read("horario.txt", "foto.exe")
        self.assertEqual(ctx.exception.code, 415)

    def test_04_read_text(self):
        lines = self.read("horario.txt", "horario.txt")
        self.assertIn({"progress": "Descargando el archivo"}, lines)
        result = lines[-1]["result"]
        self.assertEqual(result["sections"][0]["text"], TEXT)
        self.assertEqual(result["stats"]["lines"], 3)

    def test_07_missing_file(self):
        self.assertEqual(self.read("no_existe.txt", "no_existe.txt")[-1]["error"]["code"], "processing_failed")

    def test_05_read_file(self):
        """El archivo en el cuerpo de la petición, sin S3."""
        headers = {"Authorization": f"Bearer {self.outputs['READER_API_KEY']}"}
        url = self.outputs["READER_URL"] + "/v1/read/file?filename="
        with urllib.request.urlopen(urllib.request.Request(url + "horario.txt", TEXT.encode(), headers), timeout=60) as r:
            lines = [json.loads(line) for line in r.read().decode().splitlines() if line]
        self.assertNotIn({"progress": "Descargando el archivo"}, lines)
        self.assertEqual(lines[-1]["result"]["sections"][0]["text"], TEXT)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(urllib.request.Request(url + "foto.exe", b"x", headers), timeout=60)
        self.assertEqual(ctx.exception.code, 415)

    def test_08_format(self):
        """?format=text: solo el texto; pages: una entrada por sección (un .txt no tiene página: solo text)."""
        headers = {"Authorization": f"Bearer {self.outputs['READER_API_KEY']}"}
        url = self.outputs["READER_URL"] + "/v1/read/file?filename=horario.txt&format="
        with urllib.request.urlopen(urllib.request.Request(url + "text", TEXT.encode(), headers), timeout=60) as r:
            self.assertEqual(r.read().decode(), TEXT)
        with urllib.request.urlopen(urllib.request.Request(url + "pages", TEXT.encode(), headers), timeout=60) as r:
            self.assertEqual(json.load(r), [{"text": TEXT}])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.request("/v1/read?format=text", {"bucket": "docs", "key": "no_existe.txt", "filename": "no_existe.txt"})
        self.assertEqual((ctx.exception.code, json.load(ctx.exception)["detail"]["code"]), (422, "processing_failed"))

    def test_06_metrics(self):
        self.read("horario.txt", "horario.txt")
        with self.request("/metrics", token=None) as r:
            self.assertIn('reader_reads_total{format="txt",result="ok"}', r.read().decode())


if __name__ == "__main__":
    unittest.main()
