# Usuarios y tokens

La API y la UI (`teselia serve`) piden un token. Hay dos tipos:

| Token | Dónde | Ve |
|---|---|---|
| Administrador | `state/api.key` (se genera en el primer `serve`) o `TESELIA_API_KEY` en `.env` | Todos los despliegues y los usuarios |
| Usuario | `teselia users add <nombre>` | Solo sus despliegues |

```bash
teselia users add ana            # muestra el token de ana (no se vuelve a mostrar)
teselia users add luis --admin   # un usuario que ve y maneja todo
teselia users list               # usuarios y cuántos despliegues tiene cada uno
teselia users token ana          # token nuevo para ana (el anterior deja de servir)
teselia users remove ana         # solo sin despliegues
make clean user ana              # borra los despliegues de ana con sus datos, y el usuario
```

Los despliegues de un usuario se llaman `<usuario>-<nombre>`: si ana despliega `demo`, es `ana-demo` (en la API
sirven los dos nombres), así cada uno puede tener su `demo`. Los del administrador no llevan prefijo. La CLI actúa
como administrador.

Nombres de usuario: minúsculas, números y `-`, empezando por una letra, hasta 31 caracteres; `admin` está reservado.

Los tokens se guardan como hash: si se pierde uno, crea otro con `teselia users token`. Por la API (solo
administrador): `GET/POST /api/users`, `POST /api/users/{nombre}/token`, `DELETE /api/users/{nombre}`.
