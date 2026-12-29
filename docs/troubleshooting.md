# Troubleshooting

## See what is happening

```bash
make status                                  # every container: state, CPU, RAM, VRAM, restarts and warnings
docker logs --tail 50 teselia-demo-llm-1     # the last lines of a container (teselia-<deployment>-<component>-1)
teselia plan demo rag llm                    # memory it would need, without deploying
```

## The GPU is not detected

- `nvidia-smi` must work on the host, and `docker run --rm --gpus all ubuntu nvidia-smi` inside Docker (NVIDIA
  Container Toolkit).
- `teselia hardware` shows what Teselia sees. Without a GPU, or with a driver older than CUDA 12.4, everything runs
  on CPU.

## A model does not download (Hugging Face)

- `429 ... rate limit`: Hugging Face limits anonymous downloads; wait a while and deploy again. Models already in the
  cache start without contacting Hugging Face.
- Private or gated models need `TESELIA_HF_TOKEN` in `.env`.
- The first deploy takes a while: images and models are downloaded (they stay in the cache).

## A container restarts or is killed for memory

`make status` warns "Docker killed it for going over its RAM limit". The limit is the estimate ×
`TESELIA_MEM_LIMIT_FACTOR` (2); raise it for that component:

```bash
teselia deploy demo rag --set embeddings.mem_limit=8    # GB; 0 = no limit
```

## It does not fit in memory

`teselia plan` warns when RAM or VRAM is not enough. Options: a smaller model (`teselia models llm`), less
`llm.context` or `llm.slots`, or `--set <component>.device=cpu`.

## A URL does not respond

- `*.localhost` must resolve to this machine (it does with systemd). If not: add the names to `/etc/hosts`, or use
  `TESELIA_GATEWAY=off` (direct ports).
- On a server, check the DNS, the firewall and [Gateway and HTTPS](gateway.md).

## A deployment stays in error

- After restarting `teselia serve` in the middle of a deploy, it stays in error: deploy it again.
- 409 "... wait for it to finish": it is already deploying or stopping.

## Start from scratch

```bash
make clean          # deletes every deployment, its data, the gateway and the state (images and models stay)
```
