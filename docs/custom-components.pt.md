# Componentes próprios

Um componente é uma pasta com `component.yaml` (o que é, suas opções e sua ficha de conexão) e `compose.yaml`
(como roda). Para adicionar um, copie o catálogo e aponte o Teselia para a cópia:

```bash
cp -r "$(python3 -c 'import teselia, os; print(os.path.dirname(teselia.__file__))')/components" my-catalog
echo "TESELIA_CATALOG_DIR=$PWD/my-catalog" >> .env     # com pipx: ~/.teselia/.env
```

## Exemplo: um buscador (Meilisearch)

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
teselia catalog                 # aparece (ou um erro dizendo o que está errado)
teselia deploy demo search
teselia outputs demo            # SEARCH_URL=http://search.demo.localhost:8780 and SEARCH_KEY
```

## Regras

- A pasta, `name` e o serviço do compose têm o mesmo nome.
- Cada parte do `component.yaml` vira uma variável `<COMPONENTE>_<CHAVE>` para o `compose.yaml`:
  `params` (`--set search.max_indexing_memory=2Gb`), `secrets` (aleatórias, geradas uma vez e mantidas,
  criptografadas) e `ports` (a porta do host que o Teselia atribui). Também `TESELIA_BIND`, `TESELIA_HF_CACHE` e
  `<COMPONENTE>_DIR` (a pasta do componente, para montar arquivos ou construir uma imagem).
- `gateway`: a porta que fala HTTP; passa pelo gateway e `{url}` é sua URL. O Teselia remove a porta direta.
  `gateway_tcp` (TCP, só com HTTPS) e `outputs_tls`: veja `vectors` e `cache`.
- `outputs`: a ficha de conexão, com `{host}`, `{url}`, as portas, as opções e as chaves.
- `depends_on`: são adicionados e iniciados antes; suas variáveis podem ser usadas (p. ex. `${STORAGE_ACCESS_KEY}`)
  e são acessados pelo nome do serviço (`http://storage:8333`). `optional_depends_on`: só se estiverem (use
  `${VAR:-}`).
- `healthcheck`: o deploy espera até que esteja saudável.
- Os volumes nomeados guardam os dados; `teselia destroy --purge` os apaga.
- `resources` ou `models`: memória aproximada (GB), para o plano e os limites dos contêineres.
- GPU: `device.images` (uma imagem para CPU e outra para GPU), `${<COMPONENTE>_IMAGE}` no `compose.yaml` e um
  `compose.gpu.yaml` que é somado com GPU. `variant`: opções que mudam o motor, com `compose.<opção>.yaml`.
  Exemplos: `embeddings` e `llm`.

Os textos aparecem como foram escritos (as traduções cobrem só o catálogo incluído).
