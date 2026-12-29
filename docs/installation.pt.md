# Instalação

## Requisitos

| | Versão | Verificar |
|---|---|---|
| Linux | — | |
| Docker com Compose v2 | Compose ≥ 2.12 | `docker compose version` |
| Python | ≥ 3.9 | `python3 --version` |
| GPU NVIDIA (opcional) | driver com CUDA ≥ 12.4 | `nvidia-smi` |
| NVIDIA Container Toolkit (só com GPU) | — | `docker run --rm --gpus all ubuntu nvidia-smi` |

Sem GPU, tudo roda na CPU.

Docker sem `sudo`: `sudo usermod -aG docker $USER` e entrar de novo na sessão.

## Ambiente Python (recomendado)

Escolha um; o Teselia é instalado dentro dele e o comando `teselia` fica nesse ambiente.

| Ferramenta | Criar | Ativar (cada terminal) |
|---|---|---|
| venv | `python3 -m venv .venv` | `source .venv/bin/activate` |
| Anaconda / Miniconda | `conda create -n teselia python=3.12` | `conda activate teselia` |
| pyenv | `pyenv install 3.12 && pyenv virtualenv 3.12 teselia` | `pyenv activate teselia` (ou `pyenv local teselia` na pasta) |

Sem ambiente, é instalado no Python do sistema (ou no `base` do conda).

## Versão publicada (pip / pipx)

```bash
pipx install teselia          # ou: pip install teselia (dentro de um ambiente)
teselia --version
```

Dados em `~/.teselia` (outra pasta: `export TESELIA_HOME=/caminho`). Configuração opcional em `~/.teselia/.env`
(variáveis de [.env.example](https://github.com/Famveer/teselia/blob/main/.env.example)). Atualizar:
`pipx upgrade teselia`.

## A partir do repositório (desenvolvimento)

```bash
git clone https://github.com/Famveer/teselia.git && cd teselia
# ativar o ambiente escolhido
cp .env.example .env          # tudo tem valor padrão
make install                  # dependências + comando teselia (pip install -e '.[dev]')
make test                     # verificação rápida (segundos, sem contêineres)
teselia --help
```

A UI (React, em `ui/`) precisa de Node ≥ 20.19 para ser construída: `make install` a constrói se houver
`npm` (senão, a API e a CLI funcionam igual). Para editar a UI: `make ui-dev` (http://localhost:5173, recarga ao vivo,
com `teselia serve` rodando) e `make ui` ao terminar.

`-e` (editável): o Teselia usa o catálogo e guarda seu estado nesta pasta. Não a mova depois de instalar
(se mover: `make install` de novo).

## Uso

**UI e API**

```bash
teselia serve      # UI: http://127.0.0.1:8700 · API: http://127.0.0.1:8700/api/...
cat state/api.key             # token de administrador (com pipx: ~/.teselia/state/api.key)
teselia users add ana         # token de um usuário (vê só os seus deploys); --admin: vê tudo
```

Mais em [Usuários e tokens](users.md).

**CLI**

```bash
teselia hardware                         # o que esta máquina tem
teselia catalog                          # componentes e opções
teselia plan demo rag llm                # o que subiria e quanta memória (sem implantar)
teselia deploy demo rag llm              # implanta (adiciona as dependências)
teselia outputs demo > connection.env    # URLs e chaves para o seu backend
teselia destroy demo                     # derruba (mantém os dados)
teselia destroy demo --purge             # derruba e apaga os dados
```

Com make:

```bash
make status                   # tabela de contêineres (todos e o gateway)
make status user ana          # só os da ana
make clean user ana           # apaga os deploys da ana, seus dados e o usuário (pergunta antes)
make clean                    # apaga todo o Teselia e começa do zero (ficam imagens e modelos)
```

Sem `make install`, o mesmo com `python3 -m teselia ...`.

Idioma da CLI: inglês, espanhol ou português, conforme o sistema (`LANG`) ou `TESELIA_LANG=en|es|pt` (no `.env`).
A UI tem seu próprio seletor de idioma.

Opções: `--set componente.opção=valor` (ex.: `--set llm.users=multi`); cada componente em [Componentes](components.md).
As URLs passam pelo gateway (`http://rag.demo.localhost:8780`): HTTPS e servidores em [Gateway e HTTPS](gateway.md).

## Onde fica cada coisa

Em `TESELIA_HOME`: a pasta do repositório (desenvolvimento) ou `~/.teselia` (pip / pipx).

| Pasta | O quê |
|---|---|
| `state/` | Base de estado, chave de criptografia, token e certificados do Let's Encrypt (`acme/`). **Não apagar nem compartilhar.** |
| `deployments/` | Cópia dos componentes de cada deploy |
| `cache/huggingface/` | Modelos baixados (compartilhados entre deploys) |
| `gateway/` | Rotas do gateway, uma por deploy (escritas pelo Teselia) |
| Volumes do Docker `teselia-<nome>_*` | Dados de cada deploy |

As imagens próprias (rag, reader) são baixadas de `ghcr.io/famveer` com a versão do Teselia; se não estiverem
publicadas (ex.: em desenvolvimento), são construídas localmente (alguns minutos na primeira vez).

## Testes completos (opcional)

```bash
make test-e2e cache           # um, leve (segundos)
make test-e2e                 # todos: baixa imagens e modelos (~20 GB na primeira vez)
make measure                  # memória real dos modelos em cache frente à estimativa (all: todos)
```

## Desinstalar

```bash
make clean                    # deploys, dados, gateway e estado (com pipx: teselia clean)
pip uninstall teselia         # com pipx: pipx uninstall teselia
rm -rf cache                  # modelos baixados (com pipx: rm -rf ~/.teselia)
```
Com ambiente próprio, também dá para apagar o ambiente (`conda env remove -n teselia`, `pyenv virtualenv-delete
teselia` ou `rm -rf .venv`).
