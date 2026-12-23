"""De punta a punta: embeddings en el dispositivo que elija auto (GPU si hay), con su token."""
import json
import unittest
import urllib.error
import urllib.request

from tests.e2e import DeploymentTestCase


class EmbeddingsTest(DeploymentTestCase):
    COMPONENTS = ["embeddings"]

    def post(self, path: str, body: dict, token=None):
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        request = urllib.request.Request(self.outputs["EMBEDDINGS_URL"] + path, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=60) as r:
            return json.load(r)

    def test_01_embed(self):
        vectors = self.post("/embed", {"inputs": ["query: hola", "passage: agua potable"]},
                            self.outputs["EMBEDDINGS_API_KEY"])
        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), 768)   # multilingual-e5-base

    def test_02_openai(self):
        result = self.post("/v1/embeddings", {"input": "query: hola", "model": self.outputs["EMBEDDINGS_MODEL"]},
                           self.outputs["EMBEDDINGS_API_KEY"])
        self.assertEqual(len(result["data"][0]["embedding"]), 768)

    def test_03_token(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("/embed", {"inputs": "hola"})
        self.assertEqual(ctx.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
