# Teselia. Uso de la CLI: teselia --help (tras make install; o python3 -m teselia --help)
#   make help                este resumen (también make, sin nada)
#   make install             dependencias y el comando teselia (editable) y la UI si hay Node
#   make status [user <u>]   tabla de contenedores: todos (y el gateway) o los de un usuario
#   make clean [user <u>] [y] borra todo de un usuario (despliegues, datos y el usuario) o, sin user, todo Teselia
#                            para empezar de cero (quedan imágenes y modelos); y = sin preguntar
#   make test / make test-e2e [componente...]  tabla de resultados
#   make measure [componente...] [all]  memoria real de los modelos (y del reader con OCR) frente a su estimación (sin all: solo los que
#                            ya están en la caché)
#   make ui / make ui-dev     construye la UI (React) / la abre con recarga en vivo mientras se edita (necesita Node)
#   make catalog             componentes y sus opciones (teselia catalog)
#   make dist                el paquete de pip (dist/*.whl) con la UI, para revisarlo
PY ?= python3

.PHONY: help install ui ui-dev dist catalog test test-e2e status clean measure

# Sin objetivo: la ayuda (y no install)
.DEFAULT_GOAL := help

# Los argumentos después del comando (user ana, y, componentes del e2e) no son objetivos de make
ARGS := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
# user <u> → --user <u> · y → --yes
CLI_ARGS := $(patsubst y,--yes,$(subst user ,--user ,$(ARGS)))

help:
	@sed -n '/^[^#]/q; s/^#   //p' $(firstword $(MAKEFILE_LIST))

# Editable (-e) y con lo de las pruebas (httpx): crea el comando teselia, que usa esta carpeta como TESELIA_HOME
install:
	$(PY) -m pip install -e '.[dev]'
	@if command -v npm >/dev/null; then $(MAKE) ui; else echo "⚠ Sin Node (npm): la UI no se construye (make ui); la API y la CLI funcionan igual"; fi

# UI (React + Mantine, código en ui/): make ui la construye en teselia/ui/ (la sirve teselia serve); make ui-dev la abre
# en http://localhost:5173 con recarga en vivo mientras se edita (con teselia serve corriendo, para la API)
ui:
	cd ui && npm install --no-fund --no-audit && npm run build

ui-dev:
	cd ui && npm install --no-fund --no-audit && npm run dev

# Paquete para pip (dist/*.whl), con la UI construida: para revisar qué lleva; la versión publicada la arma GitHub
# (publish.yml)
dist: ui
	find . -name __pycache__ -prune -exec rm -r {} \;
	rm -rf dist build
	$(PY) -m pip wheel --no-deps -w dist .

catalog:
	$(PY) -m teselia catalog

# Núcleo (catálogo, dependencias, estado) y API (con Docker simulado): sin contenedores, en segundos
test:
	$(PY) -m tests.runner --quiet tests.test_core tests.test_api

status:
	$(PY) -m teselia status $(CLI_ARGS)

clean:
	$(PY) -m teselia clean $(CLI_ARGS)
	find . -name __pycache__ -prune -exec rm -r {} \;

# make test-e2e [componente...]: levanta cada componente (con sus dependencias) en un despliegue temporal, lo prueba
# con su ficha de conexión y lo borra. Sin componentes, todos (tests/test_e2e_<componente>.py). La primera vez:
#   embeddings / reranker: imagen de TEI (CPU ~1 GB, GPU ~2-4 GB) y el modelo (~0,5-2,3 GB, queda en TESELIA_HF_CACHE)
#   reader: construye la imagen de reader (~3-5 min: Tesseract y librerías)
#   llm: llama.cpp (imagen ~1-3 GB) y el modelo GGUF (~1-3 GB)
#   llm_multi: vllm (imagen ~10 GB), el modelo (~8 GB) y la primera compilación (varios minutos)
#   rag: construye la imagen de rag (~2 min) y levanta 7 contenedores (vectors, cache, storage, reader, embeddings, API y
#        worker); sin reranker ni llm
#   rag_full: lo mismo con reranker y llm (llama.cpp): el más completo (~5 GB de descargas la primera vez)
E2E_ALL := $(patsubst tests/test_e2e_%.py,%,$(wildcard tests/test_e2e_*.py))
ifeq (test-e2e,$(firstword $(MAKECMDGOALS)))
  E2E := $(ARGS)
  $(foreach c,$(E2E),$(if $(filter $(c),$(E2E_ALL)),,$(error No hay prueba e2e de '$(c)' (hay: $(E2E_ALL)))))
endif

# La salida de compose se ve mientras corre; la tabla, al final
test-e2e:
	$(PY) -m tests.runner $(addprefix tests.test_e2e_,$(or $(E2E),$(E2E_ALL)))

# make measure [componente...] [all]: levanta cada modelo de su lista solo (un despliegue por modelo y dispositivo),
# mide su RAM y VRAM y lo compara con lo estimado en su component.yaml. Pesado (GPU, unos minutos); con all, también
# descarga los que faltan (decenas de GB). Por defecto: llm, embeddings y reranker
ifeq (measure,$(firstword $(MAKECMDGOALS)))
  MEASURE := $(filter-out all,$(ARGS))
endif

measure:
	$(PY) -m tests.measure $(if $(filter all,$(ARGS)),,--cached) $(or $(MEASURE),llm embeddings reranker)

# PHONY: cache también es una carpeta
ifneq ($(ARGS),)
.PHONY: $(ARGS)
$(eval $(ARGS):;@:)
endif
