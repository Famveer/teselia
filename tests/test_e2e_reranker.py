"""De punta a punta: reranker en el dispositivo que elija auto (GPU si hay), con su token."""
import json
import unittest
import urllib.error
import urllib.request

from tests.e2e import DeploymentTestCase


class RerankerTest(DeploymentTestCase):
    COMPONENTS = ["reranker"]

    def rerank(self, token=None):
        body = {"query": "¿Qué es el agua potable?",
                "texts": ["El fútbol se juega con once jugadores.", "El agua potable es apta para el consumo humano."]}
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        request = urllib.request.Request(self.outputs["RERANKER_URL"] + "/rerank", json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=60) as r:
            return json.load(r)

    def test_01_rerank(self):
        ranking = self.rerank(self.outputs["RERANKER_API_KEY"])
        self.assertEqual(ranking[0]["index"], 1)   # el texto sobre agua potable, primero

    def test_02_token(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.rerank()
        self.assertEqual(ctx.exception.code, 401)


if __name__ == "__main__":
    unittest.main()
