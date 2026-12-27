"""De punta a punta: llm con las opciones por defecto (un usuario: llama.cpp, en GPU si hay), con su token."""
import json
import unittest
import urllib.error
import urllib.request

from tests.e2e import DeploymentTestCase


class LLMTestMixin:

    def request(self, path: str, body=None, token="default"):
        token = self.outputs["LLM_API_KEY"] if token == "default" else token
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        data = json.dumps(body).encode() if body is not None else None
        with urllib.request.urlopen(urllib.request.Request(self.outputs["LLM_URL"] + path, data, headers),
                                    timeout=300) as r:
            return json.load(r)

    def test_01_models(self):
        self.assertIn(self.outputs["LLM_MODEL"], [m["id"] for m in self.request("/models")["data"]])

    def test_02_chat(self):
        reply = self.request("/chat/completions", {
            "model": self.outputs["LLM_MODEL"], "max_tokens": 200, "temperature": 0,
            "messages": [{"role": "user", "content": "¿Cuál es la capital de Francia? Responde con una palabra."}]})
        self.assertIn("parís", reply["choices"][0]["message"]["content"].lower())

    def test_03_token(self):
        # En el chat (llama.cpp deja /v1/models y /health sin token; vllm pide token en todo)
        for token in (None, "x" * 48):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.request("/chat/completions", {"model": self.outputs["LLM_MODEL"], "max_tokens": 1,
                                                   "messages": [{"role": "user", "content": "hola"}]}, token=token)
            self.assertEqual(ctx.exception.code, 401)


class LLMSingleTest(LLMTestMixin, DeploymentTestCase):
    COMPONENTS = ["llm"]

    def test_00_engine(self):
        self.assertEqual(self.deployment.components["llm"]["runtime"]["variant"], "single")


if __name__ == "__main__":
    unittest.main()
