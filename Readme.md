# Teselia

Infraestructura de IA a demanda: eliges componentes (cache, storage, vectors, embeddings, reranker, reader, llm,
rag), Teselia los levanta y te da las URLs y claves para tu backend.

- [Instalación](docs/installation.md)
- [Fases y pendientes](ToDo/ToDo.md)

## Inicio rápido

Versión publicada: `pipx install teselia` (datos en `~/.teselia`). Desde el repositorio:

```bash
# opcional: un entorno propio (conda create -n teselia python=3.12 && conda activate teselia,
# o pyenv / python3 -m venv .venv; ver la guía)
cp .env.example .env
make install          # crea el comando teselia
teselia hardware
teselia deploy demo rag llm
```
