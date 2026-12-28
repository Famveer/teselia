"""Grafo de la conversación (LangGraph).

    pregunta ─► validar ──┬─ saludo/despedida ─► small_talk ─────────────────────────────────► fin
                          ├─ no válida ────────► rewrite ("reescribe…") ─────────────────────► fin
                          ▼
                    contextualizar (con LLM y con historial: reformula la pregunta de seguimiento)
                          ▼
                    caché (solo sin historial) ──── acierto ──────────────────────────────────► fin
                          ▼ fallo
                    recuperar (embeddings → buscadores semantic + lexical: solo los documentos pedidos
                               → fusión RRF → reranker → umbral)
                          ├─ falla embeddings o vectores ──────────────────────► unavailable ─► fin
                          ▼ rerank_score >= RAG_MIN_RERANK_SCORE (sin reranker: similitud >= RAG_MIN_SIMILARITY)
                     ┌────┴──────────────┬──────────────────────┐
                ninguno            hay contexto, sin LLM     hay contexto
                     ▼                   ▼                      ▼
                no_context ─► fin   retrieved ─► fin       generar (LLM, solo con el contexto) ─ falla ─► unavailable
                                    (los fragmentos)            ▼
                                                           verificar (citas [n] válidas; sin texto → unavailable)
                                                                ▼
                                                           guardar en caché (si se puede) ─► fin

unavailable: resultado "error" con el componente (embeddings | vectors | llm), el motivo (caído, tiempo agotado,
cortado, contexto demasiado largo, vacío) y un mensaje en palabras simples (errors del idioma).
Contextualizar no falla: si el LLM no responde ahí, se busca con la pregunta original. El reranker tampoco: si no
responde, se sigue con el orden de la fusión y el umbral de similitud (degraded en el estado; no se cachea).

Los documentos en los que se busca (listos, de las colecciones pedidas) se fijan al crear el grafo: la búsqueda
solo recorre sus fragmentos y cualquier otro se descarta antes de usarlo.
"""
import logging
import re
import socket
import time
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from langgraph.config import get_stream_writer
from langgraph.graph import END, StateGraph

from service.rag.cache import AnswerCache
from service.rag.config import RagConfig
from service.rag.fusion import RankFusion
from service.rag.question import QuestionValidator
from service.rag.state import Component, FailureReason, Outcome, RagState
from service.rag.think_filter import ThinkFilter

logger = logging.getLogger(__name__)


class ContextTooLarge(Exception):
    """Ni con un solo fragmento y sin historial cabe la pregunta en el contexto del modelo."""


class RagGraph:

    # Tokens máximos de la pregunta reformulada (contextualizar)
    CONTEXTUALIZE_MAX_TOKENS = 200
    CITATION = re.compile(r"\[(\d+)\]")
    SPACE_BEFORE_PUNCTUATION = re.compile(r"[ \t]+([.,;:!?)])")

    def __init__(self, config: RagConfig, embeddings, llm, retrievers: List, *, documents: List[Dict],
                 cache: Optional[AnswerCache] = None, reranker=None, document_scope: bool = False):
        """embeddings: embed_query() · llm: LLMClient (model, chat, streaming, count_tokens; None = sin generar:
        se devuelven los fragmentos) · retrievers: BaseRetriever (retrieve(), name) · documents: en los que se busca
        [{"document_id", "title", "updated_at"}] ([] = ninguno) · cache: AnswerCache · reranker: TeiReranker
        (None = sin reordenar) · document_scope: la pregunta es sobre documentos elegidos: se usan sus mejores
        fragmentos sin umbral, porque "resume el documento" no se parece a ningún fragmento y el umbral los
        descartaría todos."""
        self.config, self.embeddings, self.llm, self.retrievers = config, embeddings, llm, retrievers
        self.documents, self.cache, self.reranker = documents, cache, reranker
        self.document_scope = document_scope
        # Título de cada documento: el contexto del modelo, el reranker y las referencias lo usan
        self.titles = {str(d["document_id"]): d["title"] for d in documents}
        self.fusion = RankFusion(config.rrf_k, list(config.retriever_weights) or None)
        self.validator = QuestionValidator(config)
        self.graph = self._build()

    # ===================== Grafo =====================
    def _build(self):
        graph = StateGraph(RagState)
        nodes = {"validate": self.validate, "small_talk": self.small_talk, "rewrite": self.rewrite,
                 "contextualize": self.contextualize, "cache": self.cache_lookup, "retrieve": self.retrieve,
                 "no_context": self.no_context, "retrieved": self.retrieved, "generate": self.generate,
                 "verify": self.verify,
                 "cache_store": self.cache_store, "unavailable": self.unavailable}
        for name, node in nodes.items():
            graph.add_node(name, self._timed(name, node))
        graph.set_entry_point("validate")
        graph.add_conditional_edges("validate", self._route_question, {
            "small_talk": "small_talk", "rewrite": "rewrite", "contextualize": "contextualize"})
        graph.add_edge("contextualize", "cache")
        graph.add_conditional_edges("cache", lambda s: "end" if s.get("cached") else "retrieve",
                                    {"end": END, "retrieve": "retrieve"})
        graph.add_conditional_edges("retrieve", self._route_context, {
            "no_context": "no_context", "retrieved": "retrieved", "generate": "generate",
            "unavailable": "unavailable"})
        graph.add_conditional_edges("generate", self._route_failure, {"unavailable": "unavailable", "ok": "verify"})
        graph.add_conditional_edges("verify", self._route_failure, {"unavailable": "unavailable", "ok": "cache_store"})
        for name in ("small_talk", "rewrite", "no_context", "retrieved", "unavailable", "cache_store"):
            graph.add_edge(name, END)
        return graph.compile()

    def run(self, question: str, history: List[Dict[str, str]]) -> Iterator[Dict]:
        """Eventos {"type": "token", "text": ...} mientras se genera la respuesta y, al final,
        {"type": "result", **estado final}."""
        final: RagState = {}
        for mode, data in self.graph.stream({"question": question, "history": history, "timings": {}},
                                            stream_mode=["custom", "values"]):
            if mode == "custom":
                yield data
            else:
                final = data
        yield {"type": "result", **final}

    @staticmethod
    def _timed(name: str, node: Callable[[RagState], RagState]) -> Callable[[RagState], RagState]:
        """Ejecuta el nodo y suma su duración a timings (milisegundos), para las métricas."""
        def run(state: RagState) -> RagState:
            started = time.perf_counter()
            update = node(state) or {}
            update["timings"] = {**(state.get("timings") or {}), **(update.get("timings") or {}),
                                 name: round((time.perf_counter() - started) * 1000)}
            return update
        return run

    @staticmethod
    def _route_question(state: RagState) -> str:
        if state.get("small_talk"):
            return "small_talk"
        return "contextualize" if state.get("outcome") != Outcome.REWRITE else "rewrite"

    def _route_context(self, state: RagState) -> str:
        if state.get("failure"):
            return "unavailable"
        if not state.get("contexts"):
            return "no_context"
        return "generate" if self.llm else "retrieved"

    @staticmethod
    def _route_failure(state: RagState) -> str:
        return "unavailable" if state.get("failure") else "ok"

    # ===================== Nodos =====================
    def validate(self, state: RagState) -> RagState:
        question = state["question"]
        kind = self.validator.small_talk(question)
        if kind:
            return {"small_talk": kind}
        return {} if self.validator.is_valid(question) else {"outcome": Outcome.REWRITE}

    def small_talk(self, state: RagState) -> RagState:
        reply = self.config.closing_reply if state["small_talk"] == "closing" else self.config.greeting_reply
        return self._fixed(Outcome.SMALL_TALK, reply)

    def rewrite(self, state: RagState) -> RagState:
        return self._fixed(Outcome.REWRITE, self.config.rewrite_reply)

    def no_context(self, state: RagState) -> RagState:
        return self._fixed(Outcome.NO_CONTEXT, self.config.no_context_reply)

    def retrieved(self, state: RagState) -> RagState:
        """Sin LLM: los fragmentos encontrados, del mejor al peor, como referencias (sin respuesta generada)."""
        contexts = state["contexts"]
        return {"outcome": Outcome.RETRIEVED, "answer": "", "grounded": True,
                "references": self._references("".join(f"[{n}]" for n in range(1, len(contexts) + 1)), contexts)}

    def contextualize(self, state: RagState) -> RagState:
        """Pregunta de seguimiento ("¿y la tasa?") → pregunta completa para buscar. Sin historial, la misma (y la
        respuesta se puede cachear)."""
        question, history = state["question"], self._history(state)
        has_history = any(m["role"] == "user" for m in history)
        if not (self.config.contextualize and self.llm) or not has_history:
            return {"search_query": question, "cacheable": not has_history}
        label = self.config.labels
        transcript = "\n".join(f"{label['user'] if m['role'] == 'user' else label['assistant']}: {m['content']}"
                               for m in history)
        messages = [{"role": "system", "content": self.config.contextualize_prompt},
                    {"role": "user", "content": f"{label['history']}:\n{transcript}\n\n"
                                                f"{label['last_question']}: {question}"}]
        try:
            response = self.llm.generate_chat_completion(messages, self.llm.model(),
                                                         max_tokens=self.CONTEXTUALIZE_MAX_TOKENS,
                                                         temperature=0.0, top_p=1.0)
            text = ThinkFilter.strip(response["choices"][0]["message"]["content"] or "")
            query = text.strip().strip('"«»').splitlines()[0].strip() if text.strip() else ""
        except Exception as e:  # sin reformular se puede buscar igual (peor resultado en seguimientos)
            logger.warning("No se pudo reformular la pregunta: %s", e)
            query = ""
        return {"search_query": query or question, "cacheable": False}

    def cache_lookup(self, state: RagState) -> RagState:
        """Respuesta ya generada para la misma pregunta y los mismos documentos (solo preguntas sin historial)."""
        if not (self.cache and state.get("cacheable")):
            return {"cached": False}
        hit = self.cache.get(self.documents, state["question"], self._fingerprint())
        if not hit:
            return {"cached": False}
        get_stream_writer()({"type": "token", "text": hit["answer"]})
        return {"cached": True, "outcome": Outcome.ANSWERED, "answer": hit["answer"],
                "references": hit["references"], "grounded": True, "candidates": hit.get("candidates"),
                "best_similarity": hit.get("best_similarity"), "best_rerank_score": hit.get("best_rerank_score"),
                "contexts": []}

    def retrieve(self, state: RagState) -> RagState:
        """Vectoriza la pregunta, busca con cada buscador, fusiona (RRF) y, con reranker, reordena los mejores. El
        umbral es la puntuación del reranker o, sin él (o si no responde), la similitud coseno."""
        query = state["search_query"]
        try:
            vector = self.embeddings.embed_query(query)
        except Exception as e:
            return self._failure(Component.EMBEDDINGS, "retrieve", e)
        try:
            ranked = [r.retrieve(query, vector, document_ids=list(self.titles), limit=self.config.top_k_candidates)
                      for r in self.retrievers]
        except Exception as e:
            return self._failure(Component.VECTORS, "retrieve", e)
        # Defensa adicional: la búsqueda ya filtra por documento; nada de otro documento llega al modelo
        ranked = [[{**r, "title": self.titles[str(r["document_id"])]} for r in rows
                   if str(r["document_id"]) in self.titles] for rows in ranked]
        candidates = self.fusion.fuse(ranked, [r.name for r in self.retrievers])
        update: RagState = {"candidates": len(candidates), "best_similarity":
                            round(max(c["similarity"] for c in candidates), 4) if candidates else None}
        if self.reranker and candidates:
            started = time.perf_counter()
            try:
                reranked = self.reranker.rerank(query, candidates)
            except Exception as e:  # sin reordenar se puede responder igual (con el umbral de similitud)
                logger.warning("Reranker no disponible, se sigue sin reordenar: %s", e)
                update["degraded"] = {"component": Component.RERANKER, "reason": self.failure_reason(e),
                                      "detail": f"{type(e).__name__}: {e}"[:500]}
            else:
                update["timings"] = {"rerank": round((time.perf_counter() - started) * 1000)}
                update["best_rerank_score"] = round(reranked[0]["rerank_score"], 4) if reranked else None
                update["contexts"] = [c for c in reranked if self.document_scope
                                      or c["rerank_score"] >= self.config.min_rerank_score][:self.config.max_contexts]
                return update
        update["contexts"] = [c for c in candidates if self.document_scope
                              or c["similarity"] >= self.config.min_similarity][:self.config.max_contexts]
        return update

    def generate(self, state: RagState) -> RagState:
        writer = get_stream_writer()
        think, parts, finish_reason, usage = ThinkFilter(), [], None, None
        try:
            model = self.llm.model()
            messages, contexts = self._fit(self._dialogue(self._history(state)), state["contexts"], state["question"],
                                           model, state.get("search_query"))
            for event in self.llm.generate_chat_completion_stream(messages, model,
                                                                   max_tokens=self.config.max_answer_tokens,
                                                                   top_p=self.config.top_p,
                                                                   temperature=self.config.temperature):
                if "text" in event:
                    visible = think.feed(event["text"])
                else:
                    finish_reason, usage, visible = event["finish_reason"], event["usage"], ""
                if visible:
                    parts.append(visible)
                    writer({"type": "token", "text": visible})
        except Exception as e:  # sin respuesta o cortada a la mitad (también ContextTooLarge)
            return self._failure(Component.LLM, "generate", e, partial=bool(parts))
        rest = think.flush()
        if rest:
            parts.append(rest)
            writer({"type": "token", "text": rest})
        return {"outcome": Outcome.ANSWERED, "answer": "".join(parts).strip(), "contexts": contexts,
                "finish_reason": finish_reason, "usage": usage}

    def verify(self, state: RagState) -> RagState:
        """Reglas sobre la respuesta: quita las citas a fragmentos que no existen ([9] con 3 fragmentos), marca si
        se apoya en algún fragmento (grounded) y trata una respuesta vacía como fallo del modelo. El texto ya
        enviado en streaming puede tener citas inválidas: el evento final lleva la versión corregida."""
        contexts = state.get("contexts") or []
        invalid = sorted({int(n) for n in self.CITATION.findall(state["answer"]) if not 1 <= int(n) <= len(contexts)})
        answer = self.CITATION.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(contexts) else "",
                                   state["answer"])
        answer = self.SPACE_BEFORE_PUNCTUATION.sub(r"\1", re.sub(r"[ \t]{2,}", " ", answer)).strip()
        if not answer:
            return {"failure": {"component": Component.LLM, "reason": FailureReason.EMPTY, "node": "verify",
                                "partial": False, "detail": "El modelo no generó texto"}}
        if invalid:
            logger.warning("Respuesta con citas a fragmentos inexistentes: %s", invalid)
        references = self._references(answer, contexts)
        return {"answer": answer, "references": references, "grounded": bool(references), "invalid_citations": invalid}

    def cache_store(self, state: RagState) -> RagState:
        """Guarda las respuestas que se apoyan en el contexto (solo preguntas sin historial y sin componentes
        degradados: sin reranker la respuesta puede ser peor y no debe repetirse cuando vuelva)."""
        if self.cache and state.get("cacheable") and state.get("grounded") and not state.get("degraded"):
            self.cache.set(self.documents, state["question"], self._fingerprint(), {
                "answer": state["answer"], "references": state["references"],
                "candidates": state.get("candidates"), "best_similarity": state.get("best_similarity"),
                "best_rerank_score": state.get("best_rerank_score")})
        return {}

    def unavailable(self, state: RagState) -> RagState:
        """Un componente no respondió: mensaje en palabras simples según el componente y el motivo (sin token: el
        cliente reemplaza lo que haya mostrado con el evento "error"). El detalle técnico queda en failure."""
        failure = state["failure"]
        logger.error("RAG: falló %s (%s) en el nodo %s: %s", failure["component"], failure["reason"],
                     failure["node"], failure["detail"])
        return {"outcome": Outcome.ERROR, "answer": self.config.error_message(failure["component"], failure["reason"]),
                "references": []}

    # ===================== Fallos =====================
    @staticmethod
    def failure_reason(error: Exception, partial: bool = False) -> str:
        if isinstance(error, ContextTooLarge):
            return FailureReason.CONTEXT_TOO_LARGE
        if partial:
            return FailureReason.INTERRUPTED
        name, text = type(error).__name__.lower(), str(error).lower()
        if isinstance(error, (TimeoutError, socket.timeout)) or "timeout" in name or "timed out" in text:
            return FailureReason.TIMEOUT
        return FailureReason.UNAVAILABLE

    def _failure(self, component: str, node: str, error: Exception, partial: bool = False) -> RagState:
        return {"failure": {"component": component, "reason": self.failure_reason(error, partial), "node": node,
                            "partial": partial, "detail": f"{type(error).__name__}: {error}"[:500]}}

    # ===================== Ayudas =====================
    def _fixed(self, outcome: str, reply: str) -> RagState:
        get_stream_writer()({"type": "token", "text": reply})
        return {"outcome": outcome, "answer": reply, "references": []}

    def _fingerprint(self) -> str:
        try:
            model = self.llm.model() if self.llm else ""
        except Exception:
            model = ""
        # Con o sin umbral la respuesta cambia: no comparten caché
        return self.config.fingerprint(model) + (":document" if self.document_scope else "")

    def _history(self, state: RagState) -> List[Dict[str, str]]:
        limit = self.config.history_messages
        return list(state.get("history") or [])[-limit:] if limit > 0 else []

    @staticmethod
    def _dialogue(history: List[Dict[str, str]]) -> List[Dict[str, str]]:
        """Solo pares completos pregunta → respuesta, en orden. Muchos modelos (Gemma, Mistral) exigen roles
        alternados user/assistant empezando por user: una pregunta sin respuesta (p. ej. "sin información") se usa
        para contextualizar, pero no se envía al modelo que responde."""
        dialogue = []
        for current, following in zip(history, history[1:]):
            if current["role"] == "user" and following["role"] == "assistant":
                dialogue += [current, following]
        return dialogue

    def _source(self, context: Dict) -> str:
        """Título y dónde está: páginas (PDF) o diapositivas (PowerPoint)."""
        metadata = context.get("metadata") or {}
        for key, label in (("page", self.config.labels["page"]), ("slide", self.config.labels["slide"])):
            if metadata.get(key):
                return f"{context['title']} ({label} {', '.join(map(str, metadata[key]))})"
        return context["title"]

    def _user_message(self, contexts: List[Dict], question: str, search_query: Optional[str] = None) -> str:
        """Fragmentos numerados y la pregunta. Si se reformuló con el historial, también la versión con la que se
        buscó: el modelo sabe exactamente a qué responden los fragmentos."""
        label = self.config.labels
        blocks = [f"[{n}] {self._source(c)}\n{c['content']}" for n, c in enumerate(contexts, 1)]
        message = f"{label['context']}:\n\n" + "\n\n".join(blocks) + f"\n\n{label['question']}: {question}"
        if search_query and search_query.strip() != question.strip():
            message += f"\n({label['interpreted_as']}: {search_query})"
        return message

    def _fit(self, history: List[Dict], contexts: List[Dict], question: str, model: str,
             search_query: Optional[str] = None) -> Tuple[List[Dict], List[Dict]]:
        """Mensajes que caben en el contexto del modelo dejando sitio
        a la respuesta: primero se quita el historial más antiguo (de a pares pregunta → respuesta, para mantener
        los roles alternados) y luego los fragmentos peor puntuados (los últimos)."""
        while True:
            messages = ([{"role": "system", "content": self.config.system_prompt}] + history
                        + [{"role": "user", "content": self._user_message(contexts, question, search_query)}])
            try:
                tokens = self.llm.count_tokens(messages, model)
            except Exception as e:  # sin conteo se envía igual: el LLM rechazará lo que no quepa
                logger.warning("No se pudieron contar los tokens: %s", e)
                return messages, contexts
            if tokens["count"] + self.config.max_answer_tokens <= tokens["max_model_len"]:
                return messages, contexts
            if history:
                history = history[2:]
            elif len(contexts) > 1:
                contexts = contexts[:-1]
            else:
                raise ContextTooLarge(f"{tokens['count']} tokens de entrada; máximo {tokens['max_model_len']}")

    def _excerpt(self, content: str) -> str:
        """Inicio del fragmento citado (RAG_REFERENCE_EXCERPT_CHARS, cortado en una palabra; 0 = completo), para que el
        usuario pueda comprobar de dónde sale el dato."""
        limit = self.config.reference_excerpt_chars
        text = " ".join(content.split())
        if limit <= 0 or len(text) <= limit:
            return text
        return text[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "…"

    def _references(self, answer: str, contexts: List[Dict]) -> List[Dict]:
        """Fragmentos citados en la respuesta ([n]). Sin citas (p. ej. "no encuentro esa información"), ninguna."""
        cited = {int(n) for n in self.CITATION.findall(answer)}
        references = []
        for n, c in enumerate(contexts, 1):
            if n in cited:
                metadata = c.get("metadata") or {}
                section = metadata.get("section") or []
                reference = {"n": n, "document_id": str(c["document_id"]), "collection": c["collection"],
                             "title": c["title"],
                             "pages": metadata.get("page") or [], "slides": metadata.get("slide") or [],
                             "section": section[0] if section else None, "chunk_index": c.get("chunk_index"), "excerpt": self._excerpt(c["content"]),
                             "similarity": round(float(c["similarity"]), 4)}
                if "rerank_score" in c:
                    reference["rerank_score"] = round(float(c["rerank_score"]), 4)
                references.append(reference)
        return references
