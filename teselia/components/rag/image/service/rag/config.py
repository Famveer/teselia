import hashlib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, FrozenSet, Tuple

import yaml


@dataclass(frozen=True)
class RagConfig:
    """Parámetros del grafo (variables RAG_*, EMBEDDINGS_MODEL) y textos del idioma (service/languages/<idioma>.yaml:
    prompts, respuestas fijas y etiquetas de los mensajes al modelo)."""
    top_k_candidates: int
    min_similarity: float
    max_contexts: int
    min_question_chars: int
    max_question_chars: int
    history_messages: int
    contextualize: bool
    temperature: float
    top_p: float
    max_answer_tokens: int
    embedding_model: str
    greeting_words: FrozenSet[str]
    closing_words: FrozenSet[str]
    rewrite_reply: str
    no_context_reply: str
    greeting_reply: str
    closing_reply: str
    error_reply: str
    system_prompt: str
    contextualize_prompt: str
    # Mensajes de error por "componente.motivo" (p. ej. "llm.timeout"); si falta, error_reply
    error_messages: Dict[str, str] = field(default_factory=dict)
    # Búsqueda híbrida: buscadores (semantic, lexical), su peso en la fusión RRF y la constante de RRF
    retrievers: Tuple[str, ...] = ("semantic",)
    retriever_weights: Tuple[float, ...] = ()
    rrf_k: int = 60
    # Reranker: candidatos que reordena y puntuación mínima (0-1) para usar un fragmento como contexto
    rerank_top_k: int = 20
    min_rerank_score: float = 0.30
    reranker_model: str = ""
    # Caracteres del fragmento que lleva cada referencia (excerpt; 0 = el fragmento completo)
    reference_excerpt_chars: int = 300
    # Etiquetas de los mensajes al modelo (user, assistant, history, last_question, context, question, interpreted_as,
    # page, slide)
    labels: Dict[str, str] = field(default_factory=dict)

    def error_message(self, component: str, reason: str) -> str:
        return (self.error_messages.get(f"{component}.{reason}") or self.error_messages.get(component)
                or self.error_reply)

    def fingerprint(self, llm_model: str = "") -> str:
        """Huella de lo que cambia una respuesta (para la caché): prompt, modelos y parámetros de búsqueda."""
        parts = [self.system_prompt, self.embedding_model, llm_model, str(self.min_similarity),
                 str(self.max_contexts), str(self.top_k_candidates), str(self.temperature),
                 ",".join(self.retrievers), ",".join(map(str, self.retriever_weights)), str(self.rrf_k),
                 self.reranker_model, str(self.rerank_top_k), str(self.min_rerank_score),
                 str(self.reference_excerpt_chars)]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    @staticmethod
    def words(value: str) -> FrozenSet[str]:
        return frozenset(w.strip().lower() for w in value.split(",") if w.strip())

    @classmethod
    def from_settings(cls) -> "RagConfig":
        # Import local: el grafo se puede probar sin la configuración del RAG (con su propio RagConfig)
        from service.config import settings
        text = cls.language(settings.RAG_LANGUAGE)
        replies = text["replies"]
        return cls(
            top_k_candidates=settings.RAG_TOP_K_CANDIDATES, min_similarity=settings.RAG_MIN_SIMILARITY,
            max_contexts=settings.RAG_MAX_CONTEXTS, min_question_chars=settings.RAG_MIN_QUESTION_CHARS,
            max_question_chars=settings.RAG_MAX_QUESTION_CHARS, history_messages=settings.RAG_HISTORY_MESSAGES,
            contextualize=settings.RAG_CONTEXTUALIZE, temperature=settings.RAG_TEMPERATURE, top_p=settings.RAG_TOP_P,
            max_answer_tokens=settings.RAG_MAX_ANSWER_TOKENS, embedding_model=settings.EMBEDDINGS_MODEL,
            greeting_words=cls.words(text["greeting_words"]), closing_words=cls.words(text["closing_words"]),
            rewrite_reply=replies["rewrite"], no_context_reply=replies["no_context"],
            greeting_reply=replies["greeting"], closing_reply=replies["closing"], error_reply=replies["error"],
            system_prompt=text["system_prompt"].strip(), contextualize_prompt=text["contextualize_prompt"].strip(),
            error_messages=text["errors"], labels=text["labels"],
            retrievers=tuple(settings.rag_retrievers), retriever_weights=tuple(settings.rag_retriever_weights),
            rrf_k=settings.RAG_RRF_K, rerank_top_k=settings.RAG_RERANK_TOP_K,
            min_rerank_score=settings.RAG_MIN_RERANK_SCORE,
            reranker_model=settings.RERANKER_MODEL if settings.reranker_enabled else "",
            reference_excerpt_chars=settings.RAG_REFERENCE_EXCERPT_CHARS,
        )

    @staticmethod
    @lru_cache
    def language(name: str) -> Dict:
        """Textos de un idioma (service/languages/<nombre>.yaml)."""
        path = Path(__file__).resolve().parent.parent / "languages" / f"{name}.yaml"
        if not path.is_file():
            raise ValueError(f"Idioma no disponible: {name}")
        return yaml.safe_load(path.read_text(encoding="utf-8"))
