# Usar los servicios

Cada ejemplo lee la ficha de conexión del despliegue como variables de entorno:

```bash
teselia outputs demo > connection.env
set -a; source connection.env; set +a
```

Python: `pip install openai requests boto3 "psycopg[binary]" redis` (solo lo que uses).

## API de Teselia

Lo mismo que la CLI, por HTTP (`teselia serve`). Token de administrador en `state/api.key`, o el de un usuario de `teselia users add`.

```bash
TOKEN=$(cat state/api.key)
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "demo", "components": ["llm"]}' http://127.0.0.1:8700/api/deployments
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8700/api/deployments/demo
curl -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8700/api/deployments/demo/outputs?format=env"
```

Todos los endpoints, con sus campos: http://127.0.0.1:8700/docs.

## llm

Compatible con OpenAI: cualquier cliente de OpenAI sirve con `LLM_URL` y `LLM_API_KEY`.

```bash
curl $LLM_URL/chat/completions -H "Authorization: Bearer $LLM_API_KEY" -H "Content-Type: application/json" \
  -d "{\"model\": \"$LLM_MODEL\", \"messages\": [{\"role\": \"user\", \"content\": \"Hello\"}]}"
```

```python
import os
from openai import OpenAI

client = OpenAI(base_url=os.environ["LLM_URL"], api_key=os.environ["LLM_API_KEY"])
reply = client.chat.completions.create(model=os.environ["LLM_MODEL"],
                                       messages=[{"role": "user", "content": "Hello"}])
print(reply.choices[0].message.content)
```

```javascript
const reply = await fetch(`${process.env.LLM_URL}/chat/completions`, {
  method: "POST",
  headers: { Authorization: `Bearer ${process.env.LLM_API_KEY}`, "Content-Type": "application/json" },
  body: JSON.stringify({ model: process.env.LLM_MODEL, messages: [{ role: "user", content: "Hello" }] }),
}).then((r) => r.json());
console.log(reply.choices[0].message.content);
```

## embeddings

Los modelos e5 esperan los prefijos `query: ` (preguntas) y `passage: ` (documentos).

```bash
curl $EMBEDDINGS_URL/embed -H "Authorization: Bearer $EMBEDDINGS_API_KEY" -H "Content-Type: application/json" \
  -d '{"inputs": ["query: what is a reservoir?"]}'
```

```python
import os
from openai import OpenAI

client = OpenAI(base_url=os.environ["EMBEDDINGS_URL"] + "/v1", api_key=os.environ["EMBEDDINGS_API_KEY"])
vector = client.embeddings.create(model=os.environ["EMBEDDINGS_MODEL"], input="query: what is a reservoir?")
print(len(vector.data[0].embedding))
```

## reranker

```bash
curl $RERANKER_URL/rerank -H "Authorization: Bearer $RERANKER_API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}'
```

La respuesta: `[{"index": 0, "score": 0.98}, ...]`, el más relevante primero.

## rag

```bash
curl $RAG_URL/v1/collections/manuals/documents -H "Authorization: Bearer $RAG_API_KEY" \
  -F file=@manual.pdf -F title="Manual"
curl $RAG_URL/v1/answer -H "Authorization: Bearer $RAG_API_KEY" -H "Content-Type: application/json" \
  -d '{"question": "What are the office hours?", "collections": ["manuals"]}'
```

```python
import os
import requests

rag, headers = os.environ["RAG_URL"], {"Authorization": f"Bearer {os.environ['RAG_API_KEY']}"}
with open("manual.pdf", "rb") as f:
    document = requests.post(f"{rag}/v1/collections/manuals/documents", headers=headers,
                             files={"file": f}, data={"title": "Manual"}).json()
# Cuando su estado sea "ready" (GET .../documents/{id}):
answer = requests.post(f"{rag}/v1/answer", headers=headers,
                       json={"question": "What are the office hours?", "collections": ["manuals"]}).json()
print(answer["answer"], answer["references"])
```

## reader

```python
import os
import requests

with open("report.pdf", "rb") as f:
    lines = requests.post(f"{os.environ['READER_URL']}/v1/read/file", params={"filename": "report.pdf"},
                          headers={"Authorization": f"Bearer {os.environ['READER_API_KEY']}"}, data=f).text
print(lines.splitlines()[-1])
```

La última línea trae `{"result": {"sections": [...]}}` (o `{"error": ...}`). Con curl, en [Componentes](components.md).

## storage

```python
import os
import boto3

s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], region_name=os.environ["S3_REGION"],
                  aws_access_key_id=os.environ["S3_ACCESS_KEY"], aws_secret_access_key=os.environ["S3_SECRET_KEY"])
s3.create_bucket(Bucket="docs")
s3.upload_file("report.pdf", "docs", "report.pdf")
print([o["Key"] for o in s3.list_objects_v2(Bucket="docs").get("Contents", [])])
```

## vectors

```python
import os
import psycopg

with psycopg.connect(os.environ["VECTORS_URL"]) as db:
    db.execute("CREATE TABLE IF NOT EXISTS items (id serial PRIMARY KEY, embedding vector(3))")
    db.execute("INSERT INTO items (embedding) VALUES ('[1,2,3]'), ('[3,2,1]')")
    print(db.execute("SELECT id FROM items ORDER BY embedding <=> '[1,2,2]' LIMIT 1").fetchone())
```

## cache

```bash
redis-cli -u "$CACHE_URL" ping
```

```python
import os
import redis

cache = redis.from_url(os.environ["CACHE_URL"])
cache.set("greeting", "hello", ex=60)
print(cache.get("greeting"))
```
