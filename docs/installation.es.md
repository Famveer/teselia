# Instalación

## Requisitos

| | Versión | Comprobar |
|---|---|---|
| Linux | — | |
| Docker con Compose v2 | Compose ≥ 2.12 | `docker compose version` |
| Python | ≥ 3.9 | `python3 --version` |
| GPU NVIDIA (opcional) | driver con CUDA ≥ 12.4 | `nvidia-smi` |
| NVIDIA Container Toolkit (solo con GPU) | — | `docker run --rm --gpus all ubuntu nvidia-smi` |

Sin GPU, todo corre en CPU.

Docker sin `sudo`: `sudo usermod -aG docker $USER` y volver a iniciar sesión.

## Entorno de Python (recomendado)

Elige uno; Teselia se instala dentro y el comando `teselia` queda en ese entorno.

| Herramienta | Crear | Activar (cada terminal) |
|---|---|---|
| venv | `python3 -m venv .venv` | `source .venv/bin/activate` |
| Anaconda / Miniconda | `conda create -n teselia python=3.12` | `conda activate teselia` |
| pyenv | `pyenv install 3.12 && pyenv virtualenv 3.12 teselia` | `pyenv activate teselia` (o `pyenv local teselia` en la carpeta) |

Sin entorno se instala en el Python del sistema (o del `base` de conda).

## Versión publicada (pip / pipx)

```bash
pipx install teselia          # o: pip install teselia (dentro de un entorno)
teselia --version
```

Datos en `~/.teselia` (otro: `export TESELIA_HOME=/ruta`). Configuración opcional en `~/.teselia/.env` (variables
de [.env.example](https://github.com/Famveer/teselia/blob/main/.env.example)). Actualizar: `pipx upgrade teselia`.

## Desde el repositorio (desarrollo)

```bash
git clone https://github.com/Famveer/teselia.git && cd teselia
# activar el entorno elegido
cp .env.example .env          # todo tiene valor por defecto
make install                  # dependencias + comando teselia (pip install -e '.[dev]')
make test                     # comprobación rápida (segundos, sin contenedores)
teselia --help
```

La UI (React, en `ui/`) necesita Node ≥ 20.19 para construirse: `make install` la construye si hay
`npm` (si no, la API y la CLI funcionan igual). Para editar la UI: `make ui-dev` (http://localhost:5173, recarga en vivo,
con `teselia serve` corriendo) y `make ui` al terminar.

`-e` (editable): Teselia usa el catálogo y guarda su estado en esta carpeta. No moverla después de instalar
(si se mueve: `make install` otra vez).

## Usar

**UI y API**

```bash
teselia serve      # UI: http://127.0.0.1:8700 · API: http://127.0.0.1:8700/api/...
cat state/api.key             # token de administrador (con pipx: ~/.teselia/state/api.key)
teselia users add ana         # token de un usuario (solo ve sus despliegues); --admin: ve todo
```

Más en [Usuarios y tokens](users.md).

**CLI**

```bash
teselia hardware                         # qué tiene esta máquina
teselia catalog                          # componentes y opciones
teselia plan demo rag llm                # qué levantaría y cuánta memoria (sin desplegar)
teselia deploy demo rag llm              # despliega (agrega las dependencias)
teselia outputs demo > connection.env    # URLs y claves para tu backend
teselia destroy demo                     # baja (conserva los datos)
teselia destroy demo --purge             # baja y borra los datos
```

Con make:

```bash
make status                   # tabla de contenedores (todos y el gateway)
make status user ana          # solo los de ana
make clean user ana           # borra los despliegues de ana, sus datos y el usuario (pregunta antes)
make clean                    # borra todo Teselia y empieza de cero (quedan imágenes y modelos)
```

Sin `make install`, lo mismo con `python3 -m teselia ...`.

Idioma de la CLI: inglés, español o portugués, según el sistema (`LANG`) o `TESELIA_LANG=en|es|pt` (en `.env`).
La UI tiene su propio selector de idioma.

Opciones: `--set componente.opción=valor` (p. ej. `--set llm.users=multi`); cada componente en [Componentes](components.md).
Las URLs pasan por el gateway (`http://rag.demo.localhost:8780`): HTTPS y servidores en [Gateway y HTTPS](gateway.md).

## Dónde queda cada cosa

En `TESELIA_HOME`: la carpeta del repositorio (desarrollo) o `~/.teselia` (pip / pipx).

| Carpeta | Qué |
|---|---|
| `state/` | Base de estado, clave de cifrado, token y certificados de Let's Encrypt (`acme/`). **No borrar ni compartir.** |
| `deployments/` | Copia de los componentes de cada despliegue |
| `cache/huggingface/` | Modelos descargados (compartidos entre despliegues) |
| `gateway/` | Rutas del gateway, una por despliegue (las escribe Teselia) |
| Volúmenes de Docker `teselia-<nombre>_*` | Datos de cada despliegue |

Las imágenes propias (rag, reader) se descargan de `ghcr.io/famveer` con la versión de Teselia; si no están
publicadas (p. ej. en desarrollo), se construyen en local (unos minutos la primera vez).

## Pruebas completas (opcional)

```bash
make test-e2e cache           # uno, liviano (segundos)
make test-e2e                 # todos: descarga imágenes y modelos (~20 GB la primera vez)
make measure                  # memoria real de los modelos en caché frente a la estimación (all: todos)
```

## Desinstalar

```bash
make clean                    # despliegues, datos, gateway y estado (con pipx: teselia clean)
pip uninstall teselia         # con pipx: pipx uninstall teselia
rm -rf cache                  # modelos descargados (con pipx: rm -rf ~/.teselia)
```
Con entorno propio, también se puede borrar el entorno (`conda env remove -n teselia`, `pyenv virtualenv-delete
teselia` o `rm -rf .venv`).
