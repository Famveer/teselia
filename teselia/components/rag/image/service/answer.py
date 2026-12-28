"""Respuesta a una pregunta con el grafo de service/rag.

La respuesta se genera en un generador con sus propias conexiones del pool: en streaming, FastAPI devuelve las
conexiones de las dependencias antes de enviar el cuerpo de la respuesta.
"""
import json
import logging
import time
from typing import Dict, Iterator, List

from service.rag.cache import AnswerCache
from service.rag.config import RagConfig
from service.rag.graph import RagGraph
from service.rag.reranker import TeiReranker
from service.rag.retrievers import BaseRetriever
from service.rag.state import Component, FailureReason, Outcome

logger = logging.getLogger(__name__)


class AnswerService:

    def __init__(self, app_state):
        """app_state: pool de la base, Valkey y clientes de embeddings, reranker y LLM (app.state)."""
        self.state = app_state

    def answer(self, question: str, history: List[Dict[str, str]], documents: List[Dict], *,
               document_scope: bool = False) -> Iterator[Dict]:
        """documents: [{"document_id", "title", "updated_at"}] en los que se busca.
        Eventos: {"event": "token", "text"} ... y al final {"event": "done" | "error", ...AnswerResult}."""
        started = time.perf_counter()
        config = RagConfig.from_settings()
        reranker = TeiReranker(self.state.reranker, config.rerank_top_k) if self.state.reranker else None
        graph = RagGraph(config, self.state.embeddings, self.state.llm,
                         BaseRetriever.create(list(config.retrievers), self.state.pool),
                         documents=documents, cache=AnswerCache.from_settings(self.state.cache), reranker=reranker,
                         document_scope=document_scope)
        final: Dict = {}
        try:
            for event in graph.run(question, history):
                if event["type"] == "token":
                    yield {"event": "token", "text": event["text"]}
                else:
                    final = event
        except Exception as e:  # error inesperado fuera de los componentes que vigila el grafo
            logger.exception("Error respondiendo la pregunta")
            final = {"outcome": Outcome.ERROR, "answer": config.error_reply, "references": [],
                     "failure": {"component": Component.RAG, "reason": FailureReason.UNEXPECTED, "node": None,
                                 "partial": False, "detail": f"{type(e).__name__}: {e}"[:500]}}
        metadata = {
            "search_query": final.get("search_query"), "candidates": final.get("candidates"),
            "best_similarity": final.get("best_similarity"), "best_rerank_score": final.get("best_rerank_score"),
            "contexts_used": len(final.get("contexts") or []), "invalid_citations": final.get("invalid_citations") or [],
            "timings": final.get("timings") or {}, "total_ms": round((time.perf_counter() - started) * 1000),
        }
        for key in ("failure", "degraded"):
            if final.get(key):
                metadata[key] = final[key]
        failure = final.get("failure") or {}
        yield {"event": "error" if failure else "done", "outcome": final["outcome"], "answer": final["answer"],
               "references": final.get("references") or [], "grounded": final.get("grounded"),
               "cached": bool(final.get("cached")), "failed_component": failure.get("component"),
               "failure_reason": failure.get("reason"), "metadata": metadata,
               "finish_reason": final.get("finish_reason"), "tokens": (final.get("usage") or {}).get("total_tokens"),
               "model": self.state.llm.model() if self.state.llm and final["outcome"] == Outcome.ANSWERED else None}

    @staticmethod
    def sse(events: Iterator[Dict]) -> Iterator[str]:
        """Eventos → Server-Sent Events (event: token | done | error)."""
        for event in events:
            name = event.pop("event")
            yield f"event: {name}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
