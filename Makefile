# Teselia. Uso de la CLI: python3 -m teselia --help
PY ?= python3

.PHONY: install catalog test test-e2e

install:
	$(PY) -m pip install -r requirements.txt

catalog:
	$(PY) -m teselia catalog

# Núcleo (catálogo, dependencias, estado): sin Docker, en segundos
test:
	$(PY) -m unittest tests.test_core -v

# make test-e2e [componente...]: levanta cada componente (con sus dependencias) en un despliegue temporal, lo prueba
# con su ficha de conexión y lo borra. Sin componentes, todos (tests/test_e2e_<componente>.py). La primera vez:
#   embeddings / reranker: imagen de TEI (CPU ~1 GB, GPU ~2-4 GB) y el modelo (~0,5-2,3 GB, queda en TESELIA_HF_CACHE)
#   reader: construye la imagen teselia/reader (~3-5 min: Tesseract y librerías)
#   llm: llama.cpp (imagen ~1-3 GB) y el modelo GGUF (~1-3 GB)
#   llm_multi: vllm (imagen ~10 GB), el modelo (~8 GB) y la primera compilación (varios minutos)
#   rag: construye teselia/rag (~2 min) y levanta 7 contenedores (vectors, cache, storage, reader, embeddings, API y
#        worker); sin reranker ni llm
#   rag_full: lo mismo con reranker y llm (llama.cpp): el más completo (~5 GB de descargas la primera vez)
E2E_ALL := $(patsubst tests/test_e2e_%.py,%,$(wildcard tests/test_e2e_*.py))
ifeq (test-e2e,$(firstword $(MAKECMDGOALS)))
  E2E := $(wordlist 2,$(words $(MAKECMDGOALS)),$(MAKECMDGOALS))
  $(foreach c,$(E2E),$(if $(filter $(c),$(E2E_ALL)),,$(error No hay prueba e2e de '$(c)' (hay: $(E2E_ALL)))))
  # Los componentes son argumentos, no objetivos (PHONY: cache también es una carpeta)
  .PHONY: $(E2E)
  $(eval $(E2E):;@:)
endif

test-e2e:
	$(PY) -m unittest $(addprefix tests.test_e2e_,$(or $(E2E),$(E2E_ALL))) -v
