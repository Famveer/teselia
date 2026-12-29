# Componentes

`teselia catalog` lista todas as opções; `teselia models <componente>`, os modelos elegíveis com sua memória.
Opções: `--set componente.opção=valor`. Cada um dá sua parte da ficha de conexão (`teselia outputs <deploy>`).

| Componente | O que é | Precisa de | Ficha de conexão |
|---|---|---|---|
| `cache` | Valkey (compatível com Redis): cache, sessões, filas | — | `CACHE_URL` |
| `storage` | S3 (SeaweedFS) para arquivos | — | `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`, `S3_BUCKETS` |
| `vectors` | PostgreSQL + pgvector | — | `VECTORS_URL` |
| `embeddings` | Textos em vetores (TEI, compatível com OpenAI) | — | `EMBEDDINGS_URL`, `_API_KEY`, `_MODEL` |
| `reranker` | Reordena textos por relevância (TEI) | — | `RERANKER_URL`, `_API_KEY`, `_MODEL` |
| `reader` | Texto de PDF (com OCR), Word, PowerPoint, Excel, CSV | storage (opcional) | `READER_URL`, `READER_API_KEY` |
| `llm` | Modelo de linguagem compatível com OpenAI (llama.cpp ou vllm) | — | `LLM_URL`, `LLM_API_KEY`, `LLM_MODEL` |
| `rag` | Documentos por coleção e respostas com as fontes | vectors, cache, storage, reader, embeddings (reranker e llm se houver) | `RAG_URL`, `RAG_API_KEY`, `RAG_WEBHOOK_SECRET` |

Os que têm imagem de GPU somam `device` (`auto`, `cpu`, `gpu`) e `gpu_id`. Todos somam `mem_limit` e `cpus`
(limites do contêiner; `auto` por padrão).

## Detalhes

**storage**: `--set storage.buckets=docs,imagens` cria esses buckets no deploy.

**reader**: o arquivo direto na requisição, ou um do storage do deploy:

```bash
curl -H "Authorization: Bearer $READER_API_KEY" --data-binary @relatorio.pdf "$READER_URL/v1/read/file?filename=relatorio.pdf"
curl -H "Authorization: Bearer $READER_API_KEY" -H "Content-Type: application/json" \
  -d '{"bucket": "docs", "key": "relatorio.pdf", "filename": "relatorio.pdf"}' "$READER_URL/v1/read"
```

A resposta é NDJSON: linhas de progresso e, no fim, `{"result": {...}}` ou `{"error": {...}}`. Com `&format=text`, só o texto; com `&format=pages`, o texto por página (veja [Usar os serviços](usage.md#reader)). Tamanho máximo:
`reader.max_file_mb` (100).

**llm**: `users=single` (padrão: llama.cpp, CPU ou GPU, modelos GGUF) ou `users=multi` (vllm, só GPU, mais
requisições ao mesmo tempo). `context` (tokens por requisição) e `slots` (requisições ao mesmo tempo) definem a
memória que reserva. Se o modelo já está no cache, sobe sem consultar o Hugging Face.

**rag**:

```
POST   /v1/collections/{coleção}/documents        envia um documento (multipart: file, title)
GET    /v1/collections/{coleção}/documents        documentos com seu estado
GET    /v1/collections/{coleção}/documents/{id}   estado (pending | processing | ready | error)
DELETE /v1/collections/{coleção}/documents/{id}   apaga-o com seus fragmentos
POST   /v1/answer                                 pergunta sobre uma ou várias coleções (JSON ou SSE)
```

`webhook_url`: recebe cada mudança de estado de um documento (POST), com o cabeçalho
`X-Teselia-Signature: sha256=<HMAC-SHA256 do corpo com RAG_WEBHOOK_SECRET>`.
