# Teselia

Infraestructura de IA a demanda: eliges componentes (cache, storage, vectors, embeddings, reranker, reader, llm,
rag), Teselia los levanta con Docker y te da las URLs y claves para tu backend.

```bash
pipx install teselia
teselia hardware              # qué tiene esta máquina
teselia deploy demo rag llm   # despliega (agrega las dependencias)
teselia serve                 # UI y API en http://127.0.0.1:8700
```

Más en [Instalación](installation.md), [Componentes](components.md), [Usar los servicios](usage.md), [Componentes propios](custom-components.md), [Usuarios y tokens](users.md), [Problemas comunes](troubleshooting.md) y [Gateway y HTTPS](gateway.md).
