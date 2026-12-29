# Componentes

`teselia catalog` lista todas las opciones; `teselia models <componente>`, los modelos elegibles con su memoria.
Opciones: `--set componente.opción=valor`. Cada uno da su parte de la ficha de conexión (`teselia outputs <despliegue>`).

| Componente | Qué es | Necesita | Ficha de conexión |
|---|---|---|---|
| `cache` | Valkey (compatible con Redis): caché, sesiones, colas | — | `CACHE_URL` |
| `storage` | S3 (SeaweedFS) para archivos | — | `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`, `S3_BUCKETS` |
| `vectors` | PostgreSQL + pgvector | — | `VECTORS_URL` |
| `embeddings` | Textos a vectores (TEI, compatible con OpenAI) | — | `EMBEDDINGS_URL`, `_API_KEY`, `_MODEL` |
| `reranker` | Reordena textos por relevancia (TEI) | — | `RERANKER_URL`, `_API_KEY`, `_MODEL` |
| `reader` | Texto de PDF (con OCR), Word, PowerPoint, Excel, CSV | storage (opcional) | `READER_URL`, `READER_API_KEY` |
| `llm` | Modelo de lenguaje compatible con OpenAI (llama.cpp o vllm) | — | `LLM_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| `rag` | Documentos por colección y respuestas con sus fuentes | vectors, cache, storage, reader, embeddings (reranker y llm si están) | `RAG_URL`, `RAG_API_KEY`, `RAG_WEBHOOK_SECRET` |

Los que tienen imagen de GPU suman `device` (`auto`, `cpu`, `gpu`) y `gpu_id`. Todos suman `mem_limit` y `cpus`
(límites del contenedor; `auto` por defecto).

## Detalles

**storage**: `--set storage.buckets=docs,imagenes` crea esos buckets al desplegar.

**reader**: el archivo directo en la petición, o uno del storage del despliegue:

```bash
curl -H "Authorization: Bearer $READER_API_KEY" --data-binary @informe.pdf "$READER_URL/v1/read/file?filename=informe.pdf"
curl -H "Authorization: Bearer $READER_API_KEY" -H "Content-Type: application/json" \
  -d '{"bucket": "docs", "key": "informe.pdf", "filename": "informe.pdf"}' "$READER_URL/v1/read"
```

La respuesta es NDJSON: líneas de progreso y, al final, `{"result": {...}}` o `{"error": {...}}`. Con `&format=text`, solo el texto; con `&format=pages`, el texto por página (ver [Usar los servicios](usage.md#reader)). Tamaño máximo:
`reader.max_file_mb` (100).

**llm**: `users=single` (por defecto: llama.cpp, CPU o GPU, modelos GGUF) o `users=multi` (vllm, solo GPU, más
peticiones a la vez). `context` (tokens por petición) y `slots` (peticiones a la vez) fijan la memoria que reserva.
Si el modelo ya está en la caché, arranca sin consultar Hugging Face.

**rag**:

```
POST   /v1/collections/{colección}/documents        sube un documento (multipart: file, title)
GET    /v1/collections/{colección}/documents        documentos con su estado
GET    /v1/collections/{colección}/documents/{id}   estado (pending | processing | ready | error)
DELETE /v1/collections/{colección}/documents/{id}   lo borra con sus fragmentos
POST   /v1/answer                                   pregunta sobre una o varias colecciones (JSON o SSE)
```

`webhook_url`: recibe cada cambio de estado de un documento (POST), con la cabecera
`X-Teselia-Signature: sha256=<HMAC-SHA256 del cuerpo con RAG_WEBHOOK_SECRET>`.
