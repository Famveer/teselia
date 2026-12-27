"""API del RAG (Authorization: Bearer en /v1):

  POST   /v1/collections/{colección}/documents        sube un documento (multipart: file, title): se procesa aparte
  GET    /v1/collections/{colección}/documents        documentos de la colección con su estado
  GET    /v1/collections/{colección}/documents/{id}   estado de un documento (pending | processing | ready | error)
  DELETE /v1/collections/{colección}/documents/{id}   lo borra con su archivo y sus fragmentos
  POST   /v1/answer                                   pregunta sobre una o varias colecciones (JSON o streaming SSE)
  GET    /health

El historial de la conversación no se guarda aquí: lo manda quien pregunta en cada petición (history).
"""
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Literal, Optional
from uuid import UUID

import redis
from fastapi import (Depends, FastAPI, File, Form, HTTPException, Path as PathParam, Request, Response, UploadFile,
                     status)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from service.answer import AnswerService
from service.clients import (EmbeddingsClient, LLMClient, RerankerClient, StorageClient, cache_client,
                             reader_formats)
from service.config import settings
from service.ingest import IngestQueue
from service.store import StorePool

logger = logging.getLogger("rag")

COLLECTION = PathParam(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Nombre de la colección (letras, números, _ y -)")


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AnswerRequest(BaseModel):
    question: str = Field(min_length=1, max_length=20000)
    collections: List[str] = Field(min_length=1, description="Colecciones en las que se busca")
    document_ids: Optional[List[UUID]] = Field(default=None, description="Solo estos documentos de las colecciones")
    document_scope: bool = Field(default=False, description="Pregunta sobre los documentos de document_ids (p. ej. "
                                                            "\"resume el documento\"): sus mejores fragmentos sin umbral")
    history: List[HistoryMessage] = Field(default=[], description="Mensajes anteriores, del más antiguo al último")
    stream: bool = Field(default=False, description="true = Server-Sent Events (token, done | error)")


class AnswerResult(BaseModel):
    """outcome: answered | retrieved (sin LLM: los fragmentos en references) | no_context | rewrite | small_talk |
    error (failed_component: embeddings | vectors | llm | rag)."""
    outcome: str
    answer: str
    references: List[Dict] = []
    grounded: Optional[bool] = None
    cached: bool = False
    failed_component: Optional[str] = None
    failure_reason: Optional[str] = None
    metadata: Dict = {}
    finish_reason: Optional[str] = None
    tokens: Optional[int] = None
    model: Optional[str] = None


class RagAPI:

    def create(self) -> FastAPI:
        logging.basicConfig(level=settings.LOG_LEVEL.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        app = FastAPI(title=settings.APP_NAME, version=settings.VERSION, lifespan=self.lifespan, redoc_url=None)
        auth = [Depends(self.require_token)]
        documents = "/v1/collections/{collection}/documents"
        app.add_api_route(documents, self.upload, methods=["POST"], dependencies=auth, status_code=202,
                          tags=["Documentos"])
        app.add_api_route(documents, self.list_documents, methods=["GET"], dependencies=auth, tags=["Documentos"])
        app.add_api_route(documents + "/{document_id}", self.get_document, methods=["GET"], dependencies=auth,
                          tags=["Documentos"])
        app.add_api_route(documents + "/{document_id}", self.delete_document, methods=["DELETE"], dependencies=auth,
                          status_code=204, tags=["Documentos"])
        app.add_api_route("/v1/answer", self.answer, methods=["POST"], dependencies=auth, response_model=AnswerResult,
                          tags=["Preguntas"])
        app.add_api_route("/health", self.health, methods=["GET"], tags=["Estado"])
        return app

    @staticmethod
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Recursos de cada proceso: pool de la base (y las tablas, si faltan), Valkey, cola, S3 y clientes."""
        app.state.embeddings = EmbeddingsClient()
        app.state.pool = await run_in_threadpool(StorePool)
        dim = len(await run_in_threadpool(app.state.embeddings.embed_query, "dimensión"))
        with app.state.pool.store() as store:
            await run_in_threadpool(store.ensure_schema, dim)
        app.state.storage = StorageClient()
        await run_in_threadpool(app.state.storage.ensure_bucket)
        app.state.cache = cache_client()
        app.state.queue = IngestQueue()
        app.state.reranker = RerankerClient.create()
        app.state.llm = LLMClient.create()
        logger.info("Reranker: %s · LLM: %s", "sí" if app.state.reranker else "no (sin reordenar)",
                    settings.LLM_MODEL if app.state.llm else "no (devuelve los fragmentos)")
        yield
        app.state.queue.close()
        app.state.cache.close()
        app.state.pool.close()

    @staticmethod
    def require_token(credentials: HTTPAuthorizationCredentials = Depends(HTTPBearer(auto_error=False))) -> None:
        token = credentials.credentials if credentials else ""
        if not secrets.compare_digest(token.encode(), settings.RAG_API_KEY.encode()):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token no válido",
                                headers={"WWW-Authenticate": "Bearer"})

    # ===================== Documentos =====================
    @staticmethod
    def upload(request: Request, collection: str = COLLECTION, file: UploadFile = File(...),
               title: Optional[str] = Form(None)):
        """202 con el documento en pending · 413 demasiado grande · 415 formato no soportado · 503 sin cola."""
        extension = Path(file.filename or "").suffix.lower()
        try:
            formats = reader_formats()
        except Exception as e:
            raise HTTPException(status_code=503, detail="El reader no responde") from e
        if extension not in formats:
            raise HTTPException(status_code=415, detail=f"Formato no soportado: {extension or '(sin extensión)'} "
                                                        f"(soportados: {', '.join(formats)})")
        if file.size is not None and file.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"El archivo supera {settings.MAX_UPLOAD_MB} MB")
        state = request.app.state
        document_id = str(uuid.uuid4())
        key = StorageClient.key(collection, document_id, file.filename)
        state.storage.upload(key, file.file, file.content_type or "application/octet-stream")
        with state.pool.store() as store:
            document = store.create_document({"id": document_id, "collection": collection, "filename": file.filename,
                                              "title": (title or "").strip() or Path(file.filename).stem,
                                              "storage_key": key, "size_bytes": file.size})
            try:
                state.queue.enqueue(document_id)
            except redis.RedisError as e:
                store.delete_document(document_id)
                state.storage.delete(key)
                raise HTTPException(status_code=503, detail="Cola de procesamiento (cache) no disponible") from e
        return document

    @staticmethod
    def list_documents(request: Request, collection: str = COLLECTION):
        with request.app.state.pool.store() as store:
            return store.list_documents(collection)

    @staticmethod
    def get_document(request: Request, document_id: UUID, collection: str = COLLECTION):
        with request.app.state.pool.store() as store:
            document = store.get_document(collection, str(document_id))
        if not document:
            raise HTTPException(status_code=404, detail="Documento no encontrado")
        return document

    @staticmethod
    def delete_document(request: Request, document_id: UUID, collection: str = COLLECTION):
        """Si se está procesando, el worker se detiene en el siguiente paso."""
        state = request.app.state
        with state.pool.store() as store:
            document = store.get_document(collection, str(document_id), storage=True)
            if not document:
                raise HTTPException(status_code=404, detail="Documento no encontrado")
            store.delete_document(str(document_id))
        state.storage.delete(document["storage_key"])
        return Response(status_code=204)

    # ===================== Preguntas =====================
    @staticmethod
    def answer(body: AnswerRequest, request: Request):
        """stream=false → JSON con el resultado (también si un componente falla: failed_component). stream=true →
        Server-Sent Events: "token" ({"text"}) mientras se genera y al final "done" o "error" con el resultado."""
        state = request.app.state
        try:
            with state.pool.store() as store:
                documents = store.ready_documents(body.collections, [str(d) for d in body.document_ids]
                                                  if body.document_ids is not None else None)
        except Exception as e:
            logger.error("Base de vectores no disponible: %s", e)
            raise HTTPException(status_code=503, detail="Base de vectores no disponible") from e
        events = AnswerService(state).answer(body.question.strip(), [m.model_dump() for m in body.history], documents,
                                             document_scope=body.document_scope and body.document_ids is not None)
        if body.stream:
            return StreamingResponse(AnswerService.sse(events), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        final = next(e for e in events if e["event"] in ("done", "error"))
        return AnswerResult(**{k: v for k, v in final.items() if k != "event"})

    @staticmethod
    def health(request: Request):
        try:
            with request.app.state.pool.store() as store:
                store.conn.cursor().execute("SELECT 1")
        except Exception as e:
            logger.error("Health: base de vectores no disponible: %s", e)
            return JSONResponse(status_code=503, content={"status": "error"})
        return {"status": "ok", "version": settings.VERSION}
