# Teselia: ToDo

Plataforma de infraestructura de IA a demanda: el usuario elige componentes (cache, storage, vectors, embeddings,
reader, llm, rag...), Teselia los levanta y le entrega la ficha de conexión (URLs y claves) para su propio backend,
frontend y base. Cada componente es una tesela; el despliegue, el mosaico.

## Fases

| Fase | Qué se hace | Resultado |
|---|---|---|
| **0** | Monorepo, formato del catálogo y driver Docker con CLI (`teselia deploy cache storage`), probado con `cache`, `storage` y `vectors` (imágenes oficiales) | Desplegar desde la terminal y recibir URLs y claves |
| **1** | `embeddings`, `reader`, `llm` y `rag`: genéricos, idioma configurable, webhook en vez de llamar al backend | Un RAG completo desplegable |
| **2** | API del plano de control con su base de estado, y la UI con checkboxes, opciones (cpu/gpu), progreso en vivo y la ficha de conexión al final | El producto en local |
| **3** | Gateway por despliegue, API keys, monitoreo por despliegue y límites de recursos | Varios usuarios en la misma máquina |
| **4** | Driver Kubernetes (Helm), Terraform por proveedor, cuotas y facturación | La versión en la nube |

## Fase 0

- [x] Estructura del monorepo (`teselia/components/` = el catálogo, `teselia/`, `tests/`)
- [x] Formato de la ficha del componente (`teselia/components/<componente>/component.yaml` + `compose.yaml`)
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
- [ ] Medir la memoria real de los modelos (las cifras de la ficha son estimaciones) y ajustar la lista:
  `make measure [componente...] [all]` (un despliegue por modelo y dispositivo)
- [x] Dependencias opcionales en la ficha (`optional_depends_on`): se usan si están en el despliegue
- [x] `rag`: colecciones de documentos (subir, estado, listar, borrar) y preguntas sobre una o varias; estado en la
  base y webhook firmado (HMAC) en vez de avisar a un backend; sin historial propio (lo manda quien pregunta); idioma
  configurable (es, en, pt); `reranker` y `llm` opcionales (sin llm devuelve los fragmentos)
- [x] Probar: `make test`, `make test-e2e rag` y `make test-e2e rag_full`

## Fase 2

- [x] Base de estado (SQLite, `TESELIA_STATE_DIR`) para la CLI y la API: despliegues con su estado y sus claves
  cifradas (`TESELIA_SECRET_KEY`), eventos; el `.env` de compose existe solo mientras corre cada comando; los puertos
  no se repiten entre despliegues
- [x] Probar: `make test` y `make test-e2e`
- [x] API del plano de control (`teselia serve`, FastAPI en el host, token de administrador): hardware, catálogo,
  plan, despliegues en segundo plano (una operación a la vez) con su progreso (SSE), contenedores, ficha de conexión
  y destroy
- [x] Probar: `make install` (agrega fastapi, uvicorn y httpx) y `make test`
- [x] UI en HTML y JavaScript simple (servida por la API): hardware, casillas con dependencias, opciones, memoria en
  vivo, progreso, ficha de conexión y lista de despliegues
- [x] Probar: `make test` y desplegar `cache` desde la UI
- [x] UI con React + Mantine + Vite (código en `ui/`, construida en `teselia/ui/`; `make ui`, `make ui-dev`; la Action
  la construye para el paquete), en inglés, español y portugués, con modo oscuro
- [x] Probar: `make ui` (crea `ui/package-lock.json`: subirlo, la Action usa `npm ci`), `teselia serve` y la UI
- [x] CLI y mensajes y errores de la API en inglés, español y portugués (`teselia/i18n.py`, `teselia/locales/`):
  la CLI según `TESELIA_LANG` o `LANG`; la API según `Accept-Language` (la UI manda el elegido)
- [x] Probar: `make test` (test_15_languages: todos los textos traducidos) y `teselia --help` en cada idioma
- [x] Textos del catálogo (título, descripción, opciones y modelos) en los tres idiomas (`locales/catalog.*.json`;
  se traducen al mostrarlos; la UI los vuelve a pedir al cambiar de idioma)
- [x] El LLM (llama.cpp `--offline`, vllm `HF_HUB_OFFLINE`) arranca sin consultar Hugging Face si el modelo ya está
  en la caché (el 429 de Hugging Face no lo tumba)
- [x] RAM en GPU de embeddings y reranker según lo medido (~1.3 GB)
- [x] Probar: `make test` y `make ui`
- [x] Probar el e2e del LLM sin conexión (`tests.test_e2e_llm`, `llm_multi`, `rag_full`)

## Fase 3

- [x] Límites por contenedor (`compose.limits.yaml` del despliegue): RAM = estimada × `TESELIA_MEM_LIMIT_FACTOR`
  (mínimo 0,5 GB; 4 GB con GPU), CPU con `TESELIA_CPUS_LIMIT`; opciones `mem_limit` y `cpus` en cada componente
  (0 = sin límite); el plan los muestra
- [x] Probar: `make test` y `make test-e2e` (TEI con 4 tokenizadores: con 24, el reranker pasaba su límite)
- [x] API keys y usuarios: un token por usuario (`teselia users`, `/api/users`; guardado como hash), cada uno ve y
  maneja sus despliegues; los usuarios admin ven todo
- [x] Probar: `make test` y entrar a la UI con el token de un usuario
- [x] Paquete pip/pipx: catálogo dentro del paquete (`teselia/components/`), datos en `TESELIA_HOME` (el repositorio
  en desarrollo, `~/.teselia` instalado), `teselia --version`, `make dist`; GitHub Actions: PyPI al subir un tag
  `vX.Y.Z` (trusted publishing) y docs con MkDocs en GitHub Pages
- [x] Publicado en PyPI (0.1.0, licencia Apache-2.0): publicador de confianza y entorno `pypi` con aprobación
- [x] Probar la versión publicada en un entorno limpio: `pipx install teselia`, `teselia deploy demo cache` (datos en
  `~/.teselia`) y la UI; activar GitHub Pages (rama `gh-pages`) para las docs
- [x] Imágenes propias (rag, reader) en GHCR (`ghcr.io/famveer/teselia-<componente>:<versión>`, `TESELIA_REGISTRY`):
  publish.yml las sube antes de PyPI; DockerDriver las descarga y, si no están publicadas, las construye
- [x] Docs y Readme en inglés (PyPI), docs también en español y portugués (mkdocs-static-i18n, selector de idioma)
- [x] Probar: `make test`, versión 0.1.1 (release `v0.1.1`: imágenes en GHCR públicas, Readme en PyPI), docs en
  https://famveer.github.io/teselia/ (GitHub Pages: rama `gh-pages`) y `pipx install teselia` + `teselia deploy demo
  rag` sin construir (0.1.3: los paquetes de GHCR eran privados; la organización tenía bloqueados los públicos)
- [x] Nombres `<usuario>-<nombre>` para los despliegues de cada usuario
- [x] Gateway (Traefik, `teselia-gateway`): una sola entrada para los componentes HTTP por subdominio
  (`<componente>.<despliegue>.<TESELIA_DOMAIN>`), conectado a la red de cada despliegue; HTTPS con
  `TESELIA_GATEWAY_CERT`; `TESELIA_GATEWAY=off` para los puertos directos
- [x] Probar: `make test` y `make test-e2e` (las URLs HTTP pasan por el gateway; sin keep-alive a los contenedores:
  reusaba la conexión al contenedor anterior del mismo nombre)
- [x] `make status [user <u>]`, `make clean [user <u>] [y]` y tabla de resultados en `make test` / `make test-e2e`
- [x] Gateway en un servidor: Let's Encrypt (`TESELIA_GATEWAY_ACME_EMAIL`, desafío TLS-ALPN por el 443, un
  certificado por subdominio); con TLS, vectors y cache por el gateway (TCP con SNI: `gateway_tcp` y `outputs_tls`
  en la ficha); lo que pasa por el gateway ya no publica su puerto directo (se quita de la copia de su compose)
- [x] Probar: `make test`, `make test-e2e` (sin puertos directos)
- [ ] Probar TLS en local con un certificado propio (vectors con `psql` y cache con `valkey-cli --tls`, ver
  docs/gateway.md); Let's Encrypt en un servidor con dominio
- [x] API y UI por el gateway (`teselia.<dominio>`): `teselia serve` levanta el gateway y escucha también en la IP
  del puente de Docker (host.docker.internal desde el gateway)
- [x] Probar: `make test` y `teselia serve` → http://teselia.localhost:8780 (login y un despliegue)
- [x] La UI retoma el progreso de un despliegue si se corta la conexión (Traefik la corta al recargar rutas):
  `/events?after=<último id>`, hasta 10 reintentos
- [x] `storage.buckets`: buckets que se crean al desplegar (en su healthcheck, antes de que arranquen los demás)
- [x] `reader` sin S3: `POST /v1/read/file?filename=…` con el archivo en el cuerpo (`reader.max_file_mb`);
  storage pasa a opcional
- [x] Probar: `make test`, `make test-e2e` (test_e2e_reader: bucket inicial con weed shell y archivo directo)
- [x] Monitoreo por despliegue (`teselia/monitor.py`): CPU, RAM/límite, VRAM (nvidia-smi → contenedor) y
  reinicios por contenedor; avisos si pasa la estimación (`TESELIA_MONITOR_MARGIN`), si la RAM pasa
  `TESELIA_MONITOR_LIMIT_PCT` del límite o si Docker lo mató por memoria. En `make status`, la API
  (`/metrics`) y la UI (cada 5 s). Solo el momento actual: historial con Prometheus/Grafana si hace falta
- [x] Probar: `make test`, `make test-e2e` (test_00_metrics: VRAM del llm en GPU) y el panel "Uso ahora" de la UI
- [x] Docs (en/es/pt): usar los servicios (curl, Python, JavaScript), componentes propios (ejemplo Meilisearch),
  usuarios y tokens, problemas comunes
- [x] `reader` `?format=text | pages` (en /v1/read y /v1/read/file): solo el texto, o por página; responde al
  terminar (sin pings). Docs de uso: 7 lenguajes y ejemplos de respuesta
- [x] Probar: `make test-e2e reader storage` (test_08_format)
- [x] `embeddings.max_texts` (32, `--max-client-batch-size` de TEI, como `reranker.max_texts`); rag manda lotes
  de ese tamaño (`EMBEDDINGS_BATCH_SIZE`)
- [x] Estimación del reader según workers y ocr_workers (`scale` en resources: GB × el producto de unas
  opciones); `make measure reader`: pico de RAM con un PDF escaneado en 3 combinaciones

## Fase 4

La versión en la nube: el mismo catálogo y la misma CLI/API/UI, pero los despliegues en Kubernetes. Lo de Docker
queda como está (local y un servidor).

Decisiones antes de empezar:

- Primer destino: Kubernetes genérico, probado en k3s/k3d en una máquina propia (con la GPU), antes que un proveedor.
  Después, un proveedor (GKE, EKS, AKS o uno con GPUs más baratas) con Terraform.
- GPUs: una GPU entera por pod (NVIDIA device plugin) o compartida (time-slicing / MIG).
- Cobro: por recurso reservado × tiempo (la estimación del plan, ya la tenemos) o por uso medido.

Etapas (en este orden; cada una se prueba antes de la siguiente):

- [ ] 4.1 Contrato del driver: lo que usan la CLI y la API de DockerDriver (deploy, destroy, projects, containers,
  metrics, gateway, purge) como interfaz; `TESELIA_DRIVER=docker | kubernetes`
- [ ] 4.2 Componentes en Kubernetes: un chart de Helm genérico (Deployment, Service, PVC por volumen, readiness
  probe desde el healthcheck, requests/limits desde la estimación, `nvidia.com/gpu` con GPU) y, por componente, lo
  que cambia (`k8s.yaml` en su carpeta: imagen, puertos, variables, volúmenes). Un namespace por despliegue,
  `helm upgrade --install`
- [ ] 4.3 Gateway: Traefik como ingress del clúster, una ruta por componente (`<componente>.<despliegue>.<dominio>`),
  TCP con SNI para vectors y cache, certificados con Let's Encrypt (Traefik o cert-manager)
- [ ] 4.4 Modelos: caché compartida (PVC ReadWriteMany, p. ej. NFS) para descargar cada modelo una vez, y el
  arranque sin conexión si ya está
- [ ] 4.5 Usuarios y cuotas: un namespace por usuario con ResourceQuota (CPU, RAM, GPUs) y NetworkPolicy (un
  usuario no llega a los servicios de otro); el plan avisa si no entra en su cuota
- [ ] 4.6 Monitoreo: metrics-server (CPU y RAM) y DCGM exporter (VRAM) detrás de `driver.metrics()`: Monitor, make
  status y la UI quedan igual
- [ ] 4.7 Terraform por proveedor: clúster, grupo de nodos con GPU, Traefik y el almacenamiento; devuelve el
  kubeconfig que usa Teselia. Uno primero
- [ ] 4.8 Facturación: horas de cada componente × recursos (desde los eventos del estado), tabla de precios en la
  configuración y un resumen por usuario (API y UI); un cobro real (p. ej. Stripe) después
- [ ] 4.9 Pruebas: e2e en un clúster kind/k3d sin GPU (cache, vectors, storage) en la Action, y con GPU a mano


- `llm`: el autoescalador de SedaRAG (varias instancias según la carga) y modelos con acceso restringido (gemma con
  vllm necesita `TESELIA_HF_TOKEN`).
- `rag`: reprocesar un documento (otro modelo de embeddings o fragmentación, o tras un error) sin volver a subirlo;
  tipos de fragmentación de LangChain; historial técnico de cada procesamiento; pruebas unitarias del grafo.
- `plan` compara con la memoria libre de ahora: al actualizar un despliegue que ya corre, su propio uso cuenta como
  ocupado y el aviso puede sobrar.
- Las imágenes oficiales van con su versión fija en cada `compose.yaml`; las propias (fase 1) se publicarán en un
  registro con el tag de la versión de Teselia.
