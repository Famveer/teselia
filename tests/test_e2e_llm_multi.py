"""De punta a punta: llm para varios usuarios (vllm en GPU; sin GPU, pasa a llama.cpp y la prueba lo dice)."""
import unittest

from tests.e2e import DeploymentTestCase
from tests.test_e2e_llm import LLMTestMixin


class LLMMultiTest(LLMTestMixin, DeploymentTestCase):
    COMPONENTS = ["llm"]
    SETS = {"llm.users": "multi"}

    def test_00_engine(self):
        runtime = self.deployment.components["llm"]["runtime"]
        if runtime["variant"] != "multi":
            self.skipTest(f"vllm no disponible aquí: {'; '.join(self.deployment.notes)}")
        self.assertTrue(runtime["image"].startswith("vllm/vllm-openai:"))


if __name__ == "__main__":
    unittest.main()
