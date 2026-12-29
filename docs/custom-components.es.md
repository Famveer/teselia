# Componentes propios

Un componente es una carpeta con `component.yaml` (qué es, sus opciones y su ficha de conexión) y `compose.yaml`
(cómo corre). Para agregar uno, copia el catálogo y apunta Teselia a la copia:

```bash
cp -r "$(python3 -c 'import teselia, os; print(os.path.dirname(teselia.__file__))')/components" my-catalog
echo "TESELIA_CATALOG_DIR=$PWD/my-catalog" >> .env     # con pipx: ~/.teselia/.env
```

## Ejemplo: un buscador (Meilisearch)

`my-catalog/search/component.yaml`:

```yaml
name: search
title: Search (Meilisearch)
description: Full-text search engine with an HTTP API.
depends_on: []
ports:
  port: 7700
gateway: port
params:
  max_indexing_memory: {default: 1Gb, description: Memory for indexing}
resources:
  cpu: {ram_gb: 0.5}
secrets: [master_key]
outputs:
  SEARCH_URL: "{url}"
  SEARCH_KEY: "{master_key}"
```

`my-catalog/search/compose.yaml`:

```yaml
services:
  search:
    image: getmeili/meilisearch:v1.12
    restart: unless-stopped
    environment:
      MEILI_MASTER_KEY: "${SEARCH_MASTER_KEY}"
      MEILI_ENV: production
      MEILI_MAX_INDEXING_MEMORY: "${SEARCH_MAX_INDEXING_MEMORY}"
    ports:
      - "${TESELIA_BIND}:${SEARCH_PORT}:7700"
    volumes:
      - search_data:/meili_data
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:7700/health"]
      interval: 5s
      timeout: 3s
      retries: 20

volumes:
  search_data:
```

```bash
teselia catalog                 # aparece (o un error que dice qué está mal)
teselia deploy demo search
teselia outputs demo            # SEARCH_URL=http://search.demo.localhost:8780 and SEARCH_KEY
```

## Reglas

- La carpeta, `name` y el servicio de compose se llaman igual.
- Cada parte de `component.yaml` pasa a una variable `<COMPONENTE>_<CLAVE>` para `compose.yaml`:
  `params` (`--set search.max_indexing_memory=2Gb`), `secrets` (aleatorias, se generan una vez y se conservan,
  cifradas) y `ports` (el puerto del host que asigna Teselia). También `TESELIA_BIND`, `TESELIA_HF_CACHE` y
  `<COMPONENTE>_DIR` (la carpeta del componente, para montar archivos o construir una imagen).
- `gateway`: el puerto que habla HTTP; va por el gateway y `{url}` es su URL. Teselia le quita el puerto directo.
  `gateway_tcp` (TCP, solo con HTTPS) y `outputs_tls`: ver `vectors` y `cache`.
- `outputs`: la ficha de conexión, con `{host}`, `{url}`, los puertos, las opciones y las claves.
- `depends_on`: se agregan y arrancan antes; se pueden usar sus variables (p. ej. `${STORAGE_ACCESS_KEY}`) y se
  llega a ellos por el nombre del servicio (`http://storage:8333`). `optional_depends_on`: solo si están (usa
  `${VAR:-}`).
- `healthcheck`: el despliegue espera a que esté sano.
- Los volúmenes con nombre guardan los datos; `teselia destroy --purge` los borra.
- `resources` o `models`: memoria aproximada (GB), para el plan y los límites de los contenedores.
- GPU: `device.images` (una imagen para CPU y otra para GPU), `${<COMPONENTE>_IMAGE}` en `compose.yaml` y un
  `compose.gpu.yaml` que se suma con GPU. `variant`: opciones que cambian el motor, con `compose.<opción>.yaml`.
  Ejemplos: `embeddings` y `llm`.

Los textos se muestran como se escriben (las traducciones cubren solo el catálogo incluido).
