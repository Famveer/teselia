# Problemas comunes

## Ver qué pasa

```bash
make status                                  # todos los contenedores: estado, CPU, RAM, VRAM, reinicios y avisos
docker logs --tail 50 teselia-demo-llm-1     # las últimas líneas de un contenedor (teselia-<despliegue>-<componente>-1)
teselia plan demo rag llm                    # memoria que necesitaría, sin desplegar
```

## No se detecta la GPU

- `nvidia-smi` tiene que funcionar en el host, y `docker run --rm --gpus all ubuntu nvidia-smi` dentro de Docker
  (NVIDIA Container Toolkit).
- `teselia hardware` muestra lo que ve Teselia. Sin GPU, o con un driver anterior a CUDA 12.4, todo corre en CPU.

## Un modelo no se descarga (Hugging Face)

- `429 ... rate limit`: Hugging Face limita las descargas anónimas; espera un rato y despliega otra vez. Los modelos
  que ya están en la caché arrancan sin consultar Hugging Face.
- Los modelos privados o con acceso restringido necesitan `TESELIA_HF_TOKEN` en `.env`.
- El primer despliegue tarda: se descargan imágenes y modelos (quedan en la caché).

## Un contenedor se reinicia o lo mata la memoria

`make status` avisa "Docker lo mató por pasar su límite de RAM". El límite es la estimación ×
`TESELIA_MEM_LIMIT_FACTOR` (2); súbelo para ese componente:

```bash
teselia deploy demo rag --set embeddings.mem_limit=8    # GB; 0 = sin límite
```

## No entra en la memoria

`teselia plan` avisa cuando no alcanza la RAM o la VRAM. Opciones: un modelo más chico (`teselia models llm`), menos
`llm.context` o `llm.slots`, o `--set <componente>.device=cpu`.

## Una URL no responde

- `*.localhost` tiene que resolver a esta máquina (con systemd lo hace). Si no: agrega los nombres a `/etc/hosts`, o
  usa `TESELIA_GATEWAY=off` (puertos directos).
- En un servidor, revisa el DNS, el firewall y [Gateway y HTTPS](gateway.md).

## Un despliegue queda en error

- Si se reinicia `teselia serve` a mitad de un despliegue, queda en error: despliégalo otra vez.
- 409 "... espera a que termine": ya se está desplegando o bajando.

## Empezar de cero

```bash
make clean          # borra todos los despliegues, sus datos, el gateway y el estado (quedan imágenes y modelos)
```
