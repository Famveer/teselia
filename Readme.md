# Teselia

On-demand AI infrastructure: pick components (cache, storage, vectors, embeddings, reranker, reader, llm, rag),
Teselia brings them up with Docker and gives you the URLs and keys for your backend.

Docs: [English](https://famveer.github.io/teselia/) · [Español](https://famveer.github.io/teselia/es/) ·
[Português](https://famveer.github.io/teselia/pt/)

## Quick start

```bash
pipx install teselia          # data in ~/.teselia
teselia hardware              # what this machine has
teselia deploy demo rag llm   # deploys (adds the dependencies)
teselia outputs demo          # URLs and keys for your backend
teselia serve                 # UI and API at http://127.0.0.1:8700
```

Requirements: Linux, Docker with Compose v2, Python ≥ 3.9; NVIDIA GPU optional
([installation](https://famveer.github.io/teselia/installation/)).

## Development

```bash
git clone https://github.com/Famveer/teselia.git && cd teselia
cp .env.example .env
make install          # editable install + teselia command
make test             # quick tests (seconds, no containers)
```

Roadmap and pending work (Spanish): [ToDo/ToDo.md](https://github.com/Famveer/teselia/blob/main/ToDo/ToDo.md)

License: [Apache-2.0](https://github.com/Famveer/teselia/blob/main/LICENSE)
