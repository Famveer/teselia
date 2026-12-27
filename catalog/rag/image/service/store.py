"""Base de vectores (componente vectors): documentos con su estado y sus fragmentos con embeddings.

Las tablas las crea el RAG al arrancar (rag_documents, rag_chunks). La columna de vectores toma la dimensión del
modelo de embeddings del despliegue; si después se cambia a un modelo con otra dimensión, el RAG no arranca y lo dice
(hay que borrar los datos del despliegue o volver al modelo anterior). Cada documento guarda con qué modelo se
procesó: la búsqueda solo compara vectores del modelo actual.
"""
import threading
import time
from contextlib import contextmanager
from typing import Dict, Iterable, List, Optional

import psycopg2
from psycopg2.extras import Json, RealDictCursor, execute_values
from psycopg2.pool import ThreadedConnectionPool

from service.config import settings

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE IF NOT EXISTS rag_documents (
    id UUID PRIMARY KEY,
    collection VARCHAR(64) NOT NULL,
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    size_bytes BIGINT,
    -- pending | processing | ready | error
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    -- extraction | chunking | embedding | indexing
    stage VARCHAR(16),
    message TEXT,
    error_code VARCHAR(32),
    chunk_count INTEGER,
    embedding_model TEXT,
    -- lectura (páginas, OCR), fragmentación y duración
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_rag_documents_collection ON rag_documents (collection, status);
CREATE TABLE IF NOT EXISTS rag_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES rag_documents (id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    token_count INTEGER,
    -- origen: páginas, diapositivas, hojas...
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding VECTOR({dim}) NOT NULL,
    -- búsqueda por palabras, con el idioma del despliegue al guardar
    content_tsv TSVECTOR NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_document ON rag_chunks (document_id);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_embedding ON rag_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_tsv ON rag_chunks USING gin (content_tsv);
"""

DOCUMENT_COLUMNS = ("id, collection, title, filename, size_bytes, status, stage, message, error_code, chunk_count, "
                    "embedding_model, details, created_at, updated_at")
CHUNK_COLUMNS = ("c.id, c.document_id, d.collection, d.title, c.chunk_index, c.content, c.metadata, "
                 "1 - (c.embedding <=> %(vector)s::vector) AS similarity")


class Deleted(Exception):
    """El documento se borró mientras se procesaba."""


def to_vector(values: Iterable[float]) -> str:
    return "[" + ",".join(f"{float(v):.8g}" for v in values) + "]"


class Store:
    """Consultas sobre una conexión (del pool de la API o propia del worker)."""

    def __init__(self, conn):
        self.conn = conn
        self.conn.autocommit = True
        with conn.cursor() as cur:
            # Con el filtro de documentos, el índice HNSW sigue buscando hasta completar LIMIT resultados
            cur.execute("SET hnsw.iterative_scan = strict_order")

    @classmethod
    def connect(cls) -> "Store":
        return cls(psycopg2.connect(settings.VECTORS_URL))

    def close(self) -> None:
        self.conn.close()

    def _rows(self, sql: str, params=None) -> List[Dict]:
        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def _execute(self, sql: str, params=None) -> int:
        with self.conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount

    # ===================== Esquema =====================
    def ensure_schema(self, dim: int) -> None:
        """Crea las tablas si faltan (con un candado: la API y el worker arrancan a la vez) y comprueba la dimensión."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(hashtext('teselia_rag_schema'))")
            try:
                cur.execute(SCHEMA.replace("{dim}", str(int(dim))))
                cur.execute("SELECT atttypmod FROM pg_attribute WHERE attrelid = 'rag_chunks'::regclass "
                            "AND attname = 'embedding'")
                current = cur.fetchone()[0]
            finally:
                cur.execute("SELECT pg_advisory_unlock(hashtext('teselia_rag_schema'))")
        if current != dim:
            raise RuntimeError(f"La base tiene vectores de {current} dimensiones y el modelo {settings.EMBEDDINGS_MODEL} "
                               f"da {dim}: vuelve al modelo anterior o borra los datos del despliegue "
                               "(teselia destroy --purge)")

    # ===================== Documentos =====================
    def create_document(self, document: Dict) -> Dict:
        return self._rows(
            f"""INSERT INTO rag_documents (id, collection, title, filename, storage_key, size_bytes)
                VALUES (%(id)s, %(collection)s, %(title)s, %(filename)s, %(storage_key)s, %(size_bytes)s)
                RETURNING {DOCUMENT_COLUMNS}""", document)[0]

    def get_document(self, collection: Optional[str], document_id: str, storage: bool = False) -> Optional[Dict]:
        columns = DOCUMENT_COLUMNS + (", storage_key" if storage else "")
        rows = self._rows(f"SELECT {columns} FROM rag_documents WHERE id = %s"
                          + (" AND collection = %s" if collection else ""),
                          (document_id, collection) if collection else (document_id,))
        return rows[0] if rows else None

    def list_documents(self, collection: str) -> List[Dict]:
        return self._rows(f"SELECT {DOCUMENT_COLUMNS} FROM rag_documents WHERE collection = %s ORDER BY created_at",
                          (collection,))

    def update_document(self, document_id: str, **fields) -> None:
        """Cambia campos del documento (status, stage, message...). Deleted si ya no existe."""
        if "details" in fields:
            fields["details"] = Json(fields["details"])
        assignments = ", ".join(f"{k} = %({k})s" for k in fields)
        if not self._execute(f"UPDATE rag_documents SET {assignments}, updated_at = now() WHERE id = %(id)s",
                             {**fields, "id": document_id}):
            raise Deleted(document_id)

    def delete_document(self, document_id: str) -> None:
        """Con sus fragmentos (ON DELETE CASCADE)."""
        self._execute("DELETE FROM rag_documents WHERE id = %s", (document_id,))

    def ready_documents(self, collections: List[str], document_ids: Optional[List[str]] = None) -> List[Dict]:
        """Documentos listos de las colecciones (y de document_ids, si vienen) procesados con el modelo actual:
        en los que se busca."""
        sql = ("SELECT id AS document_id, title, updated_at FROM rag_documents WHERE status = 'ready' "
               "AND embedding_model = %s AND collection = ANY(%s)")
        params = [settings.EMBEDDINGS_MODEL, list(collections)]
        if document_ids is not None:
            sql += " AND id = ANY(%s::uuid[])"
            params.append(list(document_ids))
        return [{**r, "document_id": str(r["document_id"])} for r in self._rows(sql, params)]

    # ===================== Fragmentos =====================
    def replace_chunks(self, document_id: str, chunks: List[Dict]) -> None:
        """Fragmentos del documento ({content, embedding, token_count, metadata}); borra los de un intento anterior."""
        self.conn.autocommit = False  # una transacción: borrar y guardar juntos
        try:
            with self.conn, self.conn.cursor() as cur:
                cur.execute("DELETE FROM rag_chunks WHERE document_id = %s", (document_id,))
                execute_values(cur, """INSERT INTO rag_chunks (document_id, chunk_index, content, token_count,
                                       metadata, embedding, content_tsv) VALUES %s""",
                               [(document_id, i, c["content"], c.get("token_count"), Json(c.get("metadata", {})),
                                 to_vector(c["embedding"]), c["content"]) for i, c in enumerate(chunks)],
                               template=f"(%s, %s, %s, %s, %s, %s::vector, to_tsvector('{self.text_search()}', %s))")
        finally:
            self.conn.autocommit = True

    def delete_chunks(self, document_id: str) -> None:
        self._execute("DELETE FROM rag_chunks WHERE document_id = %s", (document_id,))

    @staticmethod
    def text_search() -> str:
        """Configuración de PostgreSQL de la búsqueda por palabras (spanish, english...) del idioma."""
        from service.rag.config import RagConfig
        return RagConfig.language(settings.RAG_LANGUAGE)["text_search"]

    def search(self, vector: List[float], *, document_ids: List[str], limit: int) -> List[Dict]:
        """Fragmentos más parecidos (similitud coseno), solo de document_ids."""
        if not document_ids:
            return []
        return self._rows(
            f"""SELECT {CHUNK_COLUMNS} FROM rag_chunks c JOIN rag_documents d ON d.id = c.document_id
                WHERE c.document_id = ANY(%(ids)s::uuid[])
                ORDER BY c.embedding <=> %(vector)s::vector LIMIT %(limit)s""",
            {"vector": to_vector(vector), "ids": list(document_ids), "limit": limit})

    def search_lexical(self, query: str, vector: List[float], *, document_ids: List[str], limit: int) -> List[Dict]:
        """Fragmentos que comparten palabras con la pregunta (basta una), de más a menos coincidencias, con su
        similitud coseno para aplicar el mismo umbral."""
        if not document_ids:
            return []
        return self._rows(
            f"""WITH q AS (SELECT replace(plainto_tsquery(%(config)s::regconfig, %(query)s)::text, ' & ', ' | ')::tsquery
                           AS query)
                SELECT {CHUNK_COLUMNS}, ts_rank_cd(c.content_tsv, q.query) AS lexical_score
                FROM rag_chunks c JOIN rag_documents d ON d.id = c.document_id CROSS JOIN q
                WHERE c.content_tsv @@ q.query AND c.document_id = ANY(%(ids)s::uuid[])
                ORDER BY lexical_score DESC, c.id LIMIT %(limit)s""",
            {"config": self.text_search(), "query": query, "vector": to_vector(vector), "ids": list(document_ids),
             "limit": limit})


class StorePool:
    """Pool de conexiones de un proceso de la API, compartido por sus hilos."""

    def __init__(self):
        self.pool = self._connect()
        # ThreadedConnectionPool falla (no espera) cuando se agota: el semáforo hace esperar a los hilos
        self.slots = threading.BoundedSemaphore(settings.DB_POOL_MAX)

    @staticmethod
    def _connect(wait_seconds: float = 60.0) -> ThreadedConnectionPool:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                return ThreadedConnectionPool(settings.DB_POOL_MIN, settings.DB_POOL_MAX, settings.VECTORS_URL)
            except psycopg2.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(2)

    @contextmanager
    def store(self):
        """Store sobre una conexión comprobada del pool (tras un reinicio de la base, las del pool quedan rotas)."""
        if not self.slots.acquire(timeout=settings.DB_POOL_TIMEOUT_SECONDS):
            raise TimeoutError("Base de vectores ocupada")
        conn, broken = None, False
        try:
            conn = self.pool.getconn()
            try:
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            except psycopg2.Error:
                self.pool.putconn(conn, close=True)
                conn = self.pool.getconn()
            yield Store(conn)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            broken = True
            raise
        finally:
            if conn is not None:
                self.pool.putconn(conn, close=broken or bool(conn.closed))
            self.slots.release()

    def close(self) -> None:
        self.pool.closeall()
