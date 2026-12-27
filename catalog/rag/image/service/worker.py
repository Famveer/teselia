"""Worker de ingesta: procesa la cola con INGEST_WORKERS procesos (esa cantidad de documentos a la vez).

Al arrancar crea las tablas si faltan, comprueba que los fragmentos quepan en el modelo de embeddings y precarga
el tokenizador: cada trabajo corre en un proceso hijo que lo hereda ya cargado.
"""
import logging
import sys

from rq.worker_pool import WorkerPool

from service.chunks import Chunker
from service.clients import EmbeddingsClient
from service.config import settings
from service.ingest import IngestJob, IngestQueue
from service.store import Store

logger = logging.getLogger("worker")


class IngestWorker:

    def check_chunking(self, embeddings: EmbeddingsClient) -> None:
        """chunk_size + prefijo + tokens especiales deben caber en el máximo del modelo: TEI recortaría sin avisar."""
        if settings.CHUNK_TYPE not in Chunker.available_types():
            sys.exit(f"CHUNK_TYPE desconocido: {settings.CHUNK_TYPE} "
                     f"(disponibles: {', '.join(Chunker.available_types())})")
        counter = IngestJob.token_counter()  # también precarga el tokenizador
        needed = settings.CHUNK_SIZE + counter.count(embeddings.passage_prefix) + counter.special_tokens()
        maximum = embeddings.info()["max_input_length"]
        if needed > maximum:
            sys.exit(f"chunk_size={settings.CHUNK_SIZE} no cabe en {settings.EMBEDDINGS_MODEL}: con el prefijo "
                     f"'{embeddings.passage_prefix}' son {needed} tokens y el máximo es {maximum}")
        logger.info("Fragmentación: %s, %d tokens (+%d de prefijo y especiales, máximo %d), solapamiento %d",
                    settings.CHUNK_TYPE, settings.CHUNK_SIZE, needed - settings.CHUNK_SIZE, maximum,
                    settings.CHUNK_OVERLAP)

    def run(self) -> None:
        logging.basicConfig(level=settings.LOG_LEVEL.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        embeddings = EmbeddingsClient()
        store = Store.connect()
        try:
            store.ensure_schema(len(embeddings.embed_query("dimensión")))
        finally:
            store.close()
        self.check_chunking(embeddings)
        queue = IngestQueue().queue
        logger.info("Procesando %d documento(s) a la vez", settings.INGEST_WORKERS)
        WorkerPool([queue], connection=queue.connection, num_workers=settings.INGEST_WORKERS).start(
            logging_level=settings.LOG_LEVEL.upper())


if __name__ == "__main__":
    IngestWorker().run()
