"""Caché de respuestas del RAG en Valkey (componente cache).

Solo para preguntas sin historial (la primera de una conversación): una pregunta de seguimiento depende de la
conversación. La clave incluye los documentos en los que se busca (id, título y fecha del último cambio: al subir,
borrar o volver a procesar uno cambia la lista y con ella la clave; las respuestas anteriores dejan de encontrarse
y caducan solas), la pregunta normalizada y una "huella" de la configuración (prompt, modelos, umbral...). Si
Valkey no responde, no se usa la caché.
"""
import hashlib
import json
import logging
import re
from typing import Dict, List, Optional

import redis

logger = logging.getLogger(__name__)


class AnswerCache:

    PREFIX = "rag"
    # Signos de puntuación que no cambian la pregunta ("¿Tasa?" = "tasa")
    EDGE_PUNCTUATION = "¿?¡!.,;: "

    def __init__(self, client: Optional[redis.Redis], ttl_minutes: int, enabled: bool = True,
                 key_prefix: str = "teselia:"):
        self.client, self.ttl, self.enabled = client, ttl_minutes * 60, enabled and client is not None
        self.key_prefix = key_prefix

    @classmethod
    def from_settings(cls, client: Optional[redis.Redis]) -> "AnswerCache":
        # Import local: la caché se puede probar sin la configuración del RAG
        from service.config import settings
        return cls(client, settings.RAG_CACHE_TTL_MINUTES, settings.RAG_CACHE_ENABLED)

    @classmethod
    def normalize(cls, question: str) -> str:
        return re.sub(r"\s+", " ", question.lower()).strip(cls.EDGE_PUNCTUATION)

    def _key(self, documents: List[Dict], question: str, fingerprint: str) -> str:
        scope = sorted((str(d["document_id"]), d["title"], str(d["updated_at"])) for d in documents)
        digest = hashlib.sha256("|".join([json.dumps(scope, ensure_ascii=False), self.normalize(question),
                                          fingerprint]).encode()).hexdigest()
        return f"{self.key_prefix}{self.PREFIX}:answer:{digest}"

    def get(self, documents: List[Dict], question: str, fingerprint: str) -> Optional[Dict]:
        if not self.enabled:
            return None
        try:
            value = self.client.get(self._key(documents, question, fingerprint))
            return json.loads(value) if value else None
        except (redis.RedisError, ValueError) as e:
            logger.warning("Caché de respuestas no disponible: %s", e)
            return None

    def set(self, documents: List[Dict], question: str, fingerprint: str, answer: Dict) -> None:
        if not self.enabled:
            return
        try:
            self.client.set(self._key(documents, question, fingerprint), json.dumps(answer, ensure_ascii=False),
                           ex=self.ttl)
        except redis.RedisError as e:
            logger.warning("No se pudo guardar la respuesta en la caché: %s", e)
