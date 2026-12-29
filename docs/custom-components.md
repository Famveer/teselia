# Your own components

A component is a folder with `component.yaml` (what it is, its options and its connection sheet) and `compose.yaml`
(how it runs). To add yours, copy the catalog and point Teselia to the copy:

```bash
cp -r "$(python3 -c 'import teselia, os; print(os.path.dirname(teselia.__file__))')/components" my-catalog
echo "TESELIA_CATALOG_DIR=$PWD/my-catalog" >> .env     # with pipx: ~/.teselia/.env
```

## Example: a search engine (Meilisearch)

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
teselia catalog                 # it shows up (or an error saying what is wrong)
teselia deploy demo search
teselia outputs demo            # SEARCH_URL=http://search.demo.localhost:8780 and SEARCH_KEY
```

## Rules

- The folder, `name` and the compose service have the same name.
- Each part of `component.yaml` becomes a variable `<COMPONENT>_<KEY>` for `compose.yaml`:
  `params` (`--set search.max_indexing_memory=2Gb`), `secrets` (random, generated once and kept, encrypted) and
  `ports` (the host port that Teselia assigns). Also `TESELIA_BIND`, `TESELIA_HF_CACHE` and `<COMPONENT>_DIR` (the
  component's folder, to mount files or build an image).
- `gateway`: the port that speaks HTTP; it goes through the gateway and `{url}` is its URL. Teselia removes its
  direct port. `gateway_tcp` (TCP, with HTTPS only) and `outputs_tls`: see `vectors` and `cache`.
- `outputs`: the connection sheet, with `{host}`, `{url}`, the ports, the options and the secrets.
- `depends_on`: they are added and started first; their variables can be used (e.g. `${STORAGE_ACCESS_KEY}`) and
  they are reached by service name (`http://storage:8333`). `optional_depends_on`: only if present (use `${VAR:-}`).
- `healthcheck`: the deploy waits until it is healthy.
- Named volumes keep the data; `teselia destroy --purge` deletes them.
- `resources` or `models`: approximate memory (GB), for the plan and the containers' limits.
- GPU: `device.images` (one image for CPU and one for GPU), `${<COMPONENT>_IMAGE}` in `compose.yaml` and a
  `compose.gpu.yaml` that is added with GPU. `variant`: options that change the engine, with `compose.<option>.yaml`.
  Examples: `embeddings` and `llm`.

Texts are shown as written (the translations cover the built-in catalog only).
