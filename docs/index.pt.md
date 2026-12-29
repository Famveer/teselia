# Teselia

Infraestrutura de IA sob demanda: você escolhe componentes (cache, storage, vectors, embeddings, reranker, reader,
llm, rag), o Teselia os sobe com Docker e entrega as URLs e chaves para o seu backend.

```bash
pipx install teselia
teselia hardware              # o que esta máquina tem
teselia deploy demo rag llm   # implanta (adiciona as dependências)
teselia serve                 # UI e API em http://127.0.0.1:8700
```

Mais em [Instalação](installation.md), [Componentes](components.md), [Usar os serviços](usage.md), [Componentes próprios](custom-components.md), [Usuários e tokens](users.md), [Problemas comuns](troubleshooting.md) e [Gateway e HTTPS](gateway.md).
