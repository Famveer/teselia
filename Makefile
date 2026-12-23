# Teselia. Uso de la CLI: python3 -m teselia --help
PY ?= python3

.PHONY: install catalog test test-e2e test-e2e-embeddings test-e2e-reranker

install:
	$(PY) -m pip install -r requirements.txt

catalog:
	$(PY) -m teselia catalog

# Núcleo (catálogo, dependencias, estado): sin Docker, en segundos
test:
	$(PY) -m unittest tests.test_core -v

# Levanta cache, storage y vectors en un despliegue temporal, los prueba y los borra (descarga las imágenes la
# primera vez)
test-e2e:
	$(PY) -m unittest tests.test_e2e -v

# Embeddings con auto (GPU si hay): la primera vez descarga la imagen de TEI (CPU ~1 GB, GPU ~2-4 GB) y el modelo
# (~1 GB, queda en TESELIA_HF_CACHE)
test-e2e-embeddings:
	$(PY) -m unittest tests.test_e2e_embeddings -v

# Reranker con auto: en GPU el modelo es BAAI/bge-reranker-v2-m3 (~2,3 GB la primera vez); en CPU, mmarco (~0,5 GB)
test-e2e-reranker:
	$(PY) -m unittest tests.test_e2e_reranker -v
