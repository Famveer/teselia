# Gateway e HTTPS

O Teselia sobe um gateway por máquina (Traefik, contêiner `teselia-gateway`). Os componentes HTTP (rag, llm,
embeddings, reranker, reader, storage) são acessados por ele, por subdomínio:

```
http://<componente>.<deploy>.<TESELIA_DOMAIN>:<TESELIA_GATEWAY_PORT>
```

## Local (padrão)

Nada a configurar: `http://rag.demo.localhost:8780` (`*.localhost` é esta máquina). `vectors` e `cache` continuam
com sua própria porta em `127.0.0.1` (sem TLS não podem ser roteados por nome). A ficha de conexão
(`teselia outputs demo`) sempre traz as URLs certas.

`TESELIA_GATEWAY=off`: sem gateway, cada componente com sua porta.

## Em um servidor com domínio

1. DNS: um registro curinga `*.exemplo.com` apontando para o IP do servidor.
2. No `.env`:

    ```bash
    TESELIA_DOMAIN=exemplo.com
    TESELIA_GATEWAY_BIND=0.0.0.0
    TESELIA_GATEWAY_PORT=443
    ```

3. HTTPS, uma das duas:
    - **Let's Encrypt:** `TESELIA_GATEWAY_ACME_EMAIL=voce@exemplo.com`. Um certificado por subdomínio, pedido no
      primeiro deploy (desafio TLS-ALPN: a Internet deve chegar à porta 443 do gateway; a 80 não é necessária).
      Para testar sem gastar os limites do Let's Encrypt:
      `TESELIA_GATEWAY_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory`.
    - **Um certificado próprio** (p. ex. curinga): `TESELIA_GATEWAY_CERT` e `TESELIA_GATEWAY_KEY` (arquivos PEM).

Com HTTPS:

- As URLs são `https://rag.demo.exemplo.com` (sem porta com a 443).
- `vectors` e `cache` também passam pelo gateway (TLS, por SNI) e perdem sua porta direta:
  `postgresql://…@vectors.demo.exemplo.com:443/vectors?sslmode=require` e
  `rediss://…@cache.demo.exemplo.com:443/0`. Os clientes de PostgreSQL devem enviar SNI (libpq ≥ 14).
- A primeira requisição a um subdomínio novo pode levar alguns segundos (o certificado está sendo emitido).
- Os certificados do Let's Encrypt ficam em `state/acme/` (`make clean` os apaga).

O que passa pelo gateway não publica sua porta direta no host.

## Testar TLS localmente (opcional)

Não é necessário para usar o Teselia; só para testar o modo HTTPS sem um servidor. Crie um certificado próprio:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout state/key.pem -out state/cert.pem \
  -subj "/CN=*.demo.localhost" -addext "subjectAltName=DNS:*.demo.localhost"
```

Adicione `TESELIA_GATEWAY_CERT=state/cert.pem` e `TESELIA_GATEWAY_KEY=state/key.pem` ao `.env`, rode
`teselia deploy demo cache vectors` e, com as senhas da ficha de conexão:

```bash
docker run --rm --network host pgvector/pgvector:0.8.6-pg16 \
  psql "postgresql://teselia:<senha>@vectors.demo.localhost:8780/vectors?sslmode=require" -c "select 1"
docker run --rm --network host valkey/valkey:8.1.10-alpine \
  valkey-cli --tls --insecure --sni cache.demo.localhost -h 127.0.0.1 -p 8780 -a <senha> ping
```

O Let's Encrypt de verdade só funciona em um servidor com domínio.

## UI e API

`teselia serve` também as publica pelo gateway: `http://teselia.localhost:8780` localmente,
`https://teselia.exemplo.com` em um servidor (com o mesmo HTTPS). Sobe o gateway e, além de
`127.0.0.1:8700`, escuta no IP da ponte do Docker (normalmente `172.17.0.1`, acessível só desta máquina e de seus
contêineres), por onde o gateway chega. Com um firewall que bloqueie o tráfego de entrada (ex.: `ufw`),
libere-o a partir das redes do Docker: `sudo ufw allow from 172.16.0.0/12 to any port 8700`.
