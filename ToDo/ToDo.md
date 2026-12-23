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
- [ ] `llm`: una instancia (vllm en GPU, llama.cpp en CPU); el autoescalador, después
- [ ] `rag`: webhook y endpoint de estado en vez de avisar a un backend; idioma configurable; dependencias
  opcionales (`reranker` y `llm`: si no se eligen, rag funciona sin reordenar / sin generar)

## Pendientes conocidos

- `storage`: sin buckets iniciales; el backend del usuario los crea con su cliente S3. Agregar un parámetro `buckets`
  si se pide.
- El estado del despliegue (con sus claves) es un archivo en `deployments/<nombre>/`: en la fase 2 pasa a la base del
  plano de control, con las claves cifradas.
- `reader`: además de leer desde el storage, aceptar el archivo directo en la petición (para quien no use S3).
- Las imágenes oficiales van con su versión fija en cada `compose.yaml`; las propias (fase 1) se publicarán en un
  registro con el tag de la versión de Teselia.
