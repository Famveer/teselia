# Problemas comuns

## Ver o que acontece

```bash
make status                                  # todos os contêineres: estado, CPU, RAM, VRAM, reinícios e avisos
docker logs --tail 50 teselia-demo-llm-1     # as últimas linhas de um contêiner (teselia-<deploy>-<componente>-1)
teselia plan demo rag llm                    # memória que precisaria, sem fazer o deploy
```

## A GPU não é detectada

- `nvidia-smi` tem que funcionar no host, e `docker run --rm --gpus all ubuntu nvidia-smi` dentro do Docker
  (NVIDIA Container Toolkit).
- `teselia hardware` mostra o que o Teselia vê. Sem GPU, ou com um driver anterior ao CUDA 12.4, tudo roda na CPU.

## Um modelo não baixa (Hugging Face)

- `429 ... rate limit`: o Hugging Face limita os downloads anônimos; espere um pouco e faça o deploy de novo. Os
  modelos que já estão no cache iniciam sem consultar o Hugging Face.
- Modelos privados ou com acesso restrito precisam de `TESELIA_HF_TOKEN` no `.env`.
- O primeiro deploy demora: imagens e modelos são baixados (ficam no cache).

## Um contêiner reinicia ou é morto por memória

`make status` avisa "o Docker o matou por passar do limite de RAM". O limite é a estimativa ×
`TESELIA_MEM_LIMIT_FACTOR` (2); aumente-o para esse componente:

```bash
teselia deploy demo rag --set embeddings.mem_limit=8    # GB; 0 = sem limite
```

## Não cabe na memória

`teselia plan` avisa quando a RAM ou a VRAM não bastam. Opções: um modelo menor (`teselia models llm`), menos
`llm.context` ou `llm.slots`, ou `--set <componente>.device=cpu`.

## Uma URL não responde

- `*.localhost` tem que resolver para esta máquina (com systemd resolve). Se não: adicione os nomes ao `/etc/hosts`,
  ou use `TESELIA_GATEWAY=off` (portas diretas).
- Num servidor, verifique o DNS, o firewall e [Gateway e HTTPS](gateway.md).

## Um deploy fica em erro

- Se `teselia serve` reiniciar no meio de um deploy, ele fica em erro: faça o deploy de novo.
- 409 "... espere terminar": já está fazendo o deploy ou parando.

## Começar do zero

```bash
make clean          # apaga todos os deploys, seus dados, o gateway e o estado (ficam imagens e modelos)
```
