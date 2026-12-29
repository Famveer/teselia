# Users and tokens

The API and the UI (`teselia serve`) ask for a token. There are two kinds:

| Token | Where | Sees |
|---|---|---|
| Admin | `state/api.key` (generated on the first `serve`) or `TESELIA_API_KEY` in `.env` | Every deployment and the users |
| User | `teselia users add <name>` | Only their deployments |

```bash
teselia users add ana            # prints ana's token (it is not shown again)
teselia users add luis --admin   # a user who sees and manages everything
teselia users list               # users and how many deployments each one has
teselia users token ana          # new token for ana (the old one stops working)
teselia users remove ana         # only without deployments
make clean user ana              # deletes ana's deployments with their data, and the user
```

A user's deployments are named `<user>-<name>`: if ana deploys `demo`, it is `ana-demo` (in the API both names
work), so each user can have their own `demo`. The admin's have no prefix. The CLI acts as the admin.

User names: lowercase, numbers and `-`, starting with a letter, up to 31 characters; `admin` is reserved.

Tokens are stored as hashes: if one is lost, create a new one with `teselia users token`. Over the API (admin
only): `GET/POST /api/users`, `POST /api/users/{name}/token`, `DELETE /api/users/{name}`.
