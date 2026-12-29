# Teselia

On-demand AI infrastructure: pick components (cache, storage, vectors, embeddings, reranker, reader, llm, rag),
Teselia brings them up with Docker and gives you the URLs and keys for your backend.

```bash
pipx install teselia
teselia hardware              # what this machine has
teselia deploy demo rag llm   # deploys (adds the dependencies)
teselia serve                 # UI and API at http://127.0.0.1:8700
```

More in [Installation](installation.md), [Components](components.md), [Using the services](usage.md), [Your own components](custom-components.md), [Users and tokens](users.md), [Troubleshooting](troubleshooting.md) and [Gateway and HTTPS](gateway.md).
