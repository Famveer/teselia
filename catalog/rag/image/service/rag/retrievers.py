from abc import ABC, abstractmethod
from typing import Dict, List

from service.store import Store


class BaseRetriever(ABC):
    """Una forma de buscar fragmentos, con una conexión del pool solo mientras dura la búsqueda (no durante la
    generación, que puede tardar). El filtro de documentos se aplica dentro de la consulta. Devuelve los fragmentos
    de mejor a peor, cada uno con su similitud coseno con la pregunta."""

    name = ""

    def __init__(self, pool):
        self.pool = pool

    @classmethod
    def create(cls, names: List[str], pool) -> List["BaseRetriever"]:
        """Buscadores por nombre (RAG_RETRIEVERS), en el mismo orden."""
        unknown = [n for n in names if n not in RETRIEVERS]
        if unknown or not names:
            raise ValueError(f"RAG_RETRIEVERS no válido: {names} (disponibles: {', '.join(RETRIEVERS)})")
        return [RETRIEVERS[n](pool) for n in names]

    def retrieve(self, query: str, query_vector: List[float], *, document_ids: List[str], limit: int) -> List[Dict]:
        if not document_ids:
            return []
        with self.pool.store() as store:
            return self._search(store, query, query_vector, document_ids=document_ids, limit=limit)

    @abstractmethod
    def _search(self, store: Store, query: str, query_vector: List[float], *, document_ids: List[str],
                limit: int) -> List[Dict]:
        ...


class SemanticRetriever(BaseRetriever):
    """Por significado: los vectores más parecidos al de la pregunta (pgvector)."""

    name = "semantic"

    def _search(self, store, query, query_vector, *, document_ids, limit):
        return store.search(query_vector, document_ids=document_ids, limit=limit)


class LexicalRetriever(BaseRetriever):
    """Por palabras: texto completo de PostgreSQL en el idioma del despliegue (encuentra códigos, siglas, nombres
    propios y números que los vectores pasan por alto)."""

    name = "lexical"

    def _search(self, store, query, query_vector, *, document_ids, limit):
        return store.search_lexical(query, query_vector, document_ids=document_ids, limit=limit)


RETRIEVERS = {r.name: r for r in (SemanticRetriever, LexicalRetriever)}
