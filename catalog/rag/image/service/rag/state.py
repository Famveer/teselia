from typing import Dict, List, Optional, TypedDict


class Outcome:
    """Cómo terminó cada pregunta."""
    ANSWERED = "answered"        # respuesta del modelo con referencias
    REWRITE = "rewrite"          # pregunta no válida: "por favor, reescribe tu pregunta"
    SMALL_TALK = "small_talk"    # saludo o despedida: respuesta corta, sin buscar
    NO_CONTEXT = "no_context"    # ningún fragmento supera la similitud mínima
    RETRIEVED = "retrieved"      # sin LLM en el despliegue: los fragmentos encontrados, sin respuesta generada
    ERROR = "error"              # un componente no respondió (detalle en RagState.failure)


class Component:
    """Componente que falló (RagState.failure["component"]; en la respuesta, failed_component)."""
    EMBEDDINGS = "embeddings"    # servicio de embeddings (TEI): no se pudo vectorizar la pregunta
    VECTORS = "vectors"          # base de vectores (PostgreSQL + pgvector): no se pudo buscar
    LLM = "llm"                  # LLM (llama.cpp o vllm): no se pudo generar la respuesta
    RERANKER = "reranker"        # reranker (TEI): no falla la pregunta, se sigue sin reordenar (degraded)
    RAG = "rag"                  # error inesperado en el servicio RAG, fuera del grafo


class FailureReason:
    """Por qué falló el componente (RagState.failure["reason"]): elige el mensaje para el usuario."""
    UNAVAILABLE = "unavailable"              # no responde (caído, sin instancias)
    TIMEOUT = "timeout"                      # tardó más de lo permitido
    INTERRUPTED = "interrupted"              # la respuesta se cortó a mitad del streaming
    CONTEXT_TOO_LARGE = "context_too_large"  # la conversación no cabe en el contexto del modelo
    EMPTY = "empty"                          # el modelo no generó texto
    UNEXPECTED = "unexpected"                # error inesperado


class RagState(TypedDict, total=False):
    # Entrada
    question: str
    # Mensajes anteriores [{"role": "user" | "assistant", "content": str}], del más antiguo al más reciente
    history: List[Dict[str, str]]
    # Calculado por el grafo
    small_talk: Optional[str]          # "greeting" | "closing"
    search_query: str                  # pregunta usada para buscar (reformulada si hay historial)
    candidates: int                    # candidatos recuperados y fusionados (antes del reranker y del umbral)
    best_similarity: Optional[float]
    best_rerank_score: Optional[float]
    contexts: List[Dict]               # fragmentos que superan el umbral, del mejor al peor
    # Salida
    outcome: str
    answer: str
    references: List[Dict]
    finish_reason: Optional[str]
    usage: Optional[Dict]
    # Fallo de un componente: {"component": Component.*, "reason": FailureReason.*, "node": nodo, "detail": mensaje
    # técnico (solo para logs y la base), "partial": si ya se habían enviado fragmentos de la respuesta}
    failure: Optional[Dict]
    # Componente opcional que no respondió y se omitió: {"component", "reason", "detail"} (p. ej. el reranker)
    degraded: Optional[Dict]
    # Verificación (reglas): la respuesta cita al menos un fragmento válido; citas a fragmentos inexistentes quitadas
    grounded: bool
    invalid_citations: List[int]
    # Caché: la pregunta se puede cachear (sin historial) y si la respuesta salió de la caché
    cacheable: bool
    cached: bool
    # Milisegundos de cada nodo
    timings: Dict[str, int]
