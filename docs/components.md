# Components

`teselia catalog` lists every option; `teselia models <component>` the eligible models with their memory. Options:
`--set component.option=value`. Each one gives its part of the connection sheet (`teselia outputs <deployment>`).

| Component | What | Needs | Connection sheet |
|---|---|---|---|
| `cache` | Valkey (Redis-compatible): cache, sessions, queues | — | `CACHE_URL` |
| `storage` | S3 (SeaweedFS) for files | — | `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`, `S3_BUCKETS` |
| `vectors` | PostgreSQL + pgvector | — | `VECTORS_URL` |
| `embeddings` | Text to vectors (TEI, OpenAI-compatible) | — | `EMBEDDINGS_URL`, `_API_KEY`, `_MODEL` |
| `reranker` | Reorders texts by relevance (TEI) | — | `RERANKER_URL`, `_API_KEY`, `_MODEL` |
| `reader` | Text of PDF (with OCR), Word, PowerPoint, Excel, CSV | storage (optional) | `READER_URL`, `READER_API_KEY` |
| `llm` | Language model, OpenAI-compatible (llama.cpp or vllm) | — | `LLM_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| `rag` | Documents by collection and answers with sources | vectors, cache, storage, reader, embeddings (reranker and llm if present) | `RAG_URL`, `RAG_API_KEY`, `RAG_WEBHOOK_SECRET` |

Components with a GPU image add `device` (`auto`, `cpu`, `gpu`) and `gpu_id`. All of them add `mem_limit` and `cpus`
(container limits; `auto` by default).

## Highlights

**storage**: `--set storage.buckets=docs,images` creates those buckets on deploy.

**reader**: the file directly in the request, or one from the deployment's storage:

```bash
curl -H "Authorization: Bearer $READER_API_KEY" --data-binary @report.pdf "$READER_URL/v1/read/file?filename=report.pdf"
curl -H "Authorization: Bearer $READER_API_KEY" -H "Content-Type: application/json" \
  -d '{"bucket": "docs", "key": "report.pdf", "filename": "report.pdf"}' "$READER_URL/v1/read"
```

The answer is NDJSON: progress lines and, at the end, `{"result": {...}}` or `{"error": {...}}`. With `&format=text`, only the text; with `&format=pages`, the text per page (see [Using the services](usage.md#reader)). Maximum size:
`reader.max_file_mb` (100).

**llm**: `users=single` (default: llama.cpp, CPU or GPU, GGUF models) or `users=multi` (vllm, GPU only, more
requests at a time). `context` (tokens per request) and `slots` (requests at a time) set the memory it reserves. If
the model is already in the cache, it starts without contacting Hugging Face.

**rag**:

```
POST   /v1/collections/{collection}/documents        upload a document (multipart: file, title)
GET    /v1/collections/{collection}/documents        documents with their status
GET    /v1/collections/{collection}/documents/{id}   status (pending | processing | ready | error)
DELETE /v1/collections/{collection}/documents/{id}   delete it with its chunks
POST   /v1/answer                                    question about one or more collections (JSON or SSE)
```

`webhook_url`: receives each status change of a document (POST), with the header
`X-Teselia-Signature: sha256=<HMAC-SHA256 of the body with RAG_WEBHOOK_SECRET>`.
