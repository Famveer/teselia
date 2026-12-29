# Usuários e tokens

A API e a UI (`teselia serve`) pedem um token. Há dois tipos:

| Token | Onde | Vê |
|---|---|---|
| Administrador | `state/api.key` (gerado no primeiro `serve`) ou `TESELIA_API_KEY` no `.env` | Todos os deploys e os usuários |
| Usuário | `teselia users add <nome>` | Só os seus deploys |

```bash
teselia users add ana            # mostra o token da ana (não é mostrado de novo)
teselia users add luis --admin   # um usuário que vê e gerencia tudo
teselia users list               # usuários e quantos deploys cada um tem
teselia users token ana          # token novo para a ana (o anterior deixa de funcionar)
teselia users remove ana         # só sem deploys
make clean user ana              # apaga os deploys da ana com seus dados, e o usuário
```

Os deploys de um usuário se chamam `<usuário>-<nome>`: se a ana faz o deploy de `demo`, ele é `ana-demo` (na API
os dois nomes funcionam), assim cada um pode ter o seu `demo`. Os do administrador não têm prefixo. A CLI age como
administrador.

Nomes de usuário: minúsculas, números e `-`, começando por uma letra, até 31 caracteres; `admin` é reservado.

Os tokens são guardados como hash: se perder um, crie outro com `teselia users token`. Pela API (só administrador):
`GET/POST /api/users`, `POST /api/users/{nome}/token`, `DELETE /api/users/{nome}`.
