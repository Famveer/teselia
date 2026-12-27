# Teselia: ToDo

Plataforma de infraestructura de IA a demanda: el usuario elige componentes (cache, storage, vectors, embeddings,
reader, llm, rag...), Teselia los levanta y le entrega la ficha de conexión (URLs y claves) para su propio backend,
frontend y base. Cada componente es una tesela; el despliegue, el mosaico.

## Fases

| Fase | Qué se hace | Resultado |
|---|---|---|
| **0** | Monorepo, formato del catálogo y driver Docker con CLI (`teselia deploy cache storage`), probado con `cache`, `storage` y `vectors` (imágenes oficiales) | Desplegar desde la terminal y recibir URLs y claves |
| **1** | `embeddings`, `reader`, `llm` y `rag`, adaptados de SedaRAG: genéricos, idioma configurable, webhook en vez de llamar al backend | Un RAG completo desplegable |
| **2** | API del plano de control con su base de estado, y la UI con checkboxes, opciones (cpu/gpu), progreso en vivo y la ficha de conexión al final | El producto en local |
| **3** | Gateway por despliegue, API keys, monitoreo por despliegue y límites de recursos | Varios usuarios en la misma máquina |
| **4** | Driver Kubernetes (Helm), Terraform por proveedor, cuotas y facturación | La versión en la nube |

## Fase 0

- [x] Estructura del monorepo (`catalog/`, `teselia/`, `tests/`)
- [x] Formato de la ficha del componente (`catalog/<componente>/component.yaml` + `compose.yaml`)
- [x] Dependencias entre componentes (`depends_on`), parámetros (`--set`), claves generadas y puertos asignados solos
- [x] Driver Docker: `deploy`, `status`, `outputs`, `destroy` (un proyecto de compose y una red por despliegue)
- [x] Componentes: `cache` (Valkey), `storage` (SeaweedFS, S3), `vectors` (PostgreSQL + pgvector)
- [x] Probar: `make test` (sin Docker) y `make test-e2e` (levanta los tres componentes y los borra)

## Fase 1

- [x] `device` en la ficha (auto | cpu | gpu): imagen según la GPU detectada (compute capability), paso a CPU con
  aviso, `compose.gpu.yaml` con la reserva de la GPU
- [x] Caché de modelos compartida entre despliegues (`TESELIA_HF_CACHE`) y token de Hugging Face opcional
- [x] `embeddings`: TEI con token (`--api-key`), modelo como opción; API propia y compatible con OpenAI
- [x] Probar: `make test` y `make test-e2e embeddings`
- [x] Opciones con valor por defecto según el dispositivo (`default: {cpu: ..., gpu: ...}`)
- [x] `reranker`: TEI con cross-encoder (mmarco en CPU, bge-reranker-v2-m3 en GPU)
- [x] Probar: `make test` y `make test-e2e reranker`
- [x] `reader`: primera imagen propia (`build` en su compose, `deploy --build` para reconstruir) y conexión interna a
  su dependencia `storage` (servicio y claves del `.env` del despliegue); token Bearer y `GET /v1/formats`
- [x] Probar: `make test` y `make test-e2e reader`
- [x] Hardware: `teselia hardware` (CPU, RAM, GPUs con su VRAM total y libre, driver y CUDA)
- [x] Memoria en la ficha (`resources`, `models` con su memoria y `kv_gb_per_1k` para la caché del contexto):
  `teselia plan` (qué corre dónde y cuánta memoria, sin desplegar, con avisos si no entra) y `teselia models`
- [x] Imágenes de GPU por reglas de CUDA del driver (`[{min_cuda, image}]`) y `variant` (una opción que cambia el
  motor, con sus modelos y valores por defecto, y respaldo si no puede correr aquí)
- [x] `llm`: `users=single` → llama.cpp (CPU o GPU, GGUF); `users=multi` → vllm (solo GPU; sin GPU o con un driver
  viejo pasa a single). Imágenes por CUDA: llama.cpp b8580 y vllm 0.8.5 para CUDA 12.4 (driver 550), más nuevas
  con CUDA 12.8+. vllm reserva la parte de la GPU que calcula Teselia
- [x] Probar: `make test`, `make test-e2e llm` y `make test-e2e llm_multi`
- [ ] Medir la memoria real de los modelos (las cifras de la ficha son estimaciones) y ajustar la lista
- [x] Dependencias opcionales en la ficha (`optional_depends_on`): se usan si están en el despliegue
- [x] `rag`: colecciones de documentos (subir, estado, listar, borrar) y preguntas sobre una o varias; estado en la
  base y webhook firmado (HMAC) en vez de avisar a un backend; sin historial propio (lo manda quien pregunta); idioma
  configurable (es, en, pt); `reranker` y `llm` opcionales (sin llm devuelve los fragmentos)
- [x] Probar: `make test`, `make test-e2e rag` y `make test-e2e rag_full`

## Pendientes conocidos

- `storage`: sin buckets iniciales; el backend del usuario los crea con su cliente S3. Agregar un parámetro `buckets`
  si se pide.
- El estado del despliegue (con sus claves) es un archivo en `deployments/<nombre>/`: en la fase 2 pasa a la base del
  plano de control, con las claves cifradas.
- `reader`: además de leer desde el storage, aceptar el archivo directo en la petición (para quien no use S3).
- `llm`: el autoescalador de SedaRAG (varias instancias según la carga) y modelos con acceso restringido (gemma con
  vllm necesita `TESELIA_HF_TOKEN`).
- `rag`: reprocesar un documento (otro modelo de embeddings o fragmentación, o tras un error) sin volver a subirlo;
  tipos de fragmentación de LangChain; historial técnico de cada procesamiento; pruebas unitarias del grafo.
- `plan` compara con la memoria libre de ahora: al actualizar un despliegue que ya corre, su propio uso cuenta como
  ocupado y el aviso puede sobrar.
- Las imágenes oficiales van con su versión fija en cada `compose.yaml`; las propias (fase 1) se publicarán en un
  registro con el tag de la versión de Teselia.
