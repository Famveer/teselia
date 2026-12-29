# Installation

## Requirements

| | Version | Check |
|---|---|---|
| Linux | — | |
| Docker with Compose v2 | Compose ≥ 2.12 | `docker compose version` |
| Python | ≥ 3.9 | `python3 --version` |
| NVIDIA GPU (optional) | driver with CUDA ≥ 12.4 | `nvidia-smi` |
| NVIDIA Container Toolkit (GPU only) | — | `docker run --rm --gpus all ubuntu nvidia-smi` |

Without a GPU, everything runs on CPU.

Docker without `sudo`: `sudo usermod -aG docker $USER` and log in again.

## Python environment (recommended)

Pick one; Teselia is installed inside it and the `teselia` command lives in that environment.

| Tool | Create | Activate (each terminal) |
|---|---|---|
| venv | `python3 -m venv .venv` | `source .venv/bin/activate` |
| Anaconda / Miniconda | `conda create -n teselia python=3.12` | `conda activate teselia` |
| pyenv | `pyenv install 3.12 && pyenv virtualenv 3.12 teselia` | `pyenv activate teselia` (or `pyenv local teselia` in the folder) |

Without an environment it is installed in the system Python (or conda's `base`).

## Released version (pip / pipx)

```bash
pipx install teselia          # or: pip install teselia (inside an environment)
teselia --version
```

Data in `~/.teselia` (another folder: `export TESELIA_HOME=/path`). Optional settings in `~/.teselia/.env` (variables
from [.env.example](https://github.com/Famveer/teselia/blob/main/.env.example)). Upgrade: `pipx upgrade teselia`.

## From the repository (development)

```bash
git clone https://github.com/Famveer/teselia.git && cd teselia
# activate the chosen environment
cp .env.example .env          # everything has a default value
make install                  # dependencies + teselia command (pip install -e '.[dev]')
make test                     # quick check (seconds, no containers)
teselia --help
```

The UI (React, in `ui/`) needs Node ≥ 20.19 to build: `make install` builds it if `npm` is
there (otherwise the API and the CLI work the same). Editing the UI: `make ui-dev` (http://localhost:5173, live reload,
with `teselia serve` running) and `make ui` when done.

`-e` (editable): Teselia uses the catalog and keeps its state in this folder. Do not move it after installing
(if moved: `make install` again).

## Usage

**UI and API**

```bash
teselia serve      # UI: http://127.0.0.1:8700 · API: http://127.0.0.1:8700/api/...
cat state/api.key             # admin token (with pipx: ~/.teselia/state/api.key)
teselia users add ana         # a user's token (sees only their deployments); --admin: sees everything
```

More in [Users and tokens](users.md).

**CLI**

```bash
teselia hardware                         # what this machine has
teselia catalog                          # components and options
teselia plan demo rag llm                # what would run and how much memory (without deploying)
teselia deploy demo rag llm              # deploys (adds the dependencies)
teselia outputs demo > connection.env    # URLs and keys for your backend
teselia destroy demo                     # stops it (keeps the data)
teselia destroy demo --purge             # stops it and deletes the data
```

With make:

```bash
make status                   # container table (all of them and the gateway)
make status user ana          # only ana's
make clean user ana           # deletes ana's deployments, their data and the user (asks first)
make clean                    # deletes all of Teselia and starts from scratch (images and models stay)
```

Without `make install`, the same with `python3 -m teselia ...`.

Language of the CLI: English, Spanish or Portuguese, from the system (`LANG`) or `TESELIA_LANG=en|es|pt` (in `.env`).
The UI has its own language selector.

Options: `--set component.option=value` (e.g. `--set llm.users=multi`); each component in [Components](components.md).
The URLs go through the gateway (`http://rag.demo.localhost:8780`): HTTPS and servers in [Gateway and HTTPS](gateway.md).

## Where things are

In `TESELIA_HOME`: the repository folder (development) or `~/.teselia` (pip / pipx).

| Folder | What |
|---|---|
| `state/` | State database, encryption key, token and Let's Encrypt certificates (`acme/`). **Do not delete or share.** |
| `deployments/` | Copy of the components of each deployment |
| `cache/huggingface/` | Downloaded models (shared between deployments) |
| `gateway/` | Gateway routes, one per deployment (written by Teselia) |
| Docker volumes `teselia-<name>_*` | Data of each deployment |

The own images (rag, reader) are downloaded from `ghcr.io/famveer` with the Teselia version; if they are not
published (e.g. in development), they are built locally (a few minutes the first time).

## Full tests (optional)

```bash
make test-e2e cache           # one, light (seconds)
make test-e2e                 # all: downloads images and models (~20 GB the first time)
make measure                  # real memory of the cached models vs. the estimate (all: all of them)
```

## Uninstall

```bash
make clean                    # deployments, data, gateway and state (with pipx: teselia clean)
pip uninstall teselia         # with pipx: pipx uninstall teselia
rm -rf cache                  # downloaded models (with pipx: rm -rf ~/.teselia)
```
With your own environment, you can also delete it (`conda env remove -n teselia`, `pyenv virtualenv-delete
teselia` or `rm -rf .venv`).
