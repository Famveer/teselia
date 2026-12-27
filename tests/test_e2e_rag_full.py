"""De punta a punta: rag con reranker y llm (llama.cpp por defecto): la respuesta generada cita el documento."""
import json
import unittest
import urllib.request

from tests.e2e import DeploymentTestCase
from tests.test_e2e_rag import QUESTION, RagTestMixin


class RagFullTest(RagTestMixin, DeploymentTestCase):
    COMPONENTS = ["rag", "reranker", "llm"]

    def test_01_dependencies(self):
        names = list(self.deployment.components)
        self.assertLess(names.index("reranker"), names.index("rag"))
        self.assertLess(names.index("llm"), names.index("rag"))

    def test_02_answer(self):
        result = self.ask()
        self.assertEqual(result["outcome"], "answered", result)
        self.assertIn("8", result["answer"])
        self.assertEqual(result["references"][0]["document_id"], self.document["id"])
        self.assertIn("rerank_score", result["references"][0])
        self.assertEqual(result["model"], self.outputs["LLM_MODEL"])

    def test_03_stream(self):
        body = json.dumps({"question": QUESTION, "collections": ["pruebas"], "stream": True}).encode()
        request = urllib.request.Request(self.outputs["RAG_URL"] + "/v1/answer", body, {
            "Content-Type": "application/json", "Authorization": f"Bearer {self.outputs['RAG_API_KEY']}"})
        with urllib.request.urlopen(request, timeout=300) as r:
            events = [line.split(": ", 1)[1] for line in r.read().decode().splitlines() if line.startswith("event: ")]
        self.assertIn("token", events)
        self.assertEqual(events[-1], "done")


if __name__ == "__main__":
    unittest.main()
