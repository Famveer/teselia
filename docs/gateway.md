# Gateway and HTTPS

Teselia brings up one gateway per machine (Traefik, container `teselia-gateway`). HTTP components (rag, llm,
embeddings, reranker, reader, storage) are reached through it by subdomain:

```
http://<component>.<deployment>.<TESELIA_DOMAIN>:<TESELIA_GATEWAY_PORT>
```

## Local (default)

Nothing to configure: `http://rag.demo.localhost:8780` (`*.localhost` is this machine). `vectors` and `cache` keep
their own port on `127.0.0.1` (without TLS they cannot be routed by name). The connection sheet
(`teselia outputs demo`) always has the right URLs.

`TESELIA_GATEWAY=off`: no gateway, every component with its own port.

## On a server with a domain

1. DNS: a wildcard record `*.example.com` pointing to the server's IP.
2. In `.env`:

    ```bash
    TESELIA_DOMAIN=example.com
    TESELIA_GATEWAY_BIND=0.0.0.0
    TESELIA_GATEWAY_PORT=443
    ```

3. HTTPS, one of the two:
    - **Let's Encrypt:** `TESELIA_GATEWAY_ACME_EMAIL=you@example.com`. One certificate per subdomain, requested on
      the first deploy (TLS-ALPN challenge: the Internet must reach port 443 of the gateway; port 80 is not needed).
      To try it without spending Let's Encrypt's limits:
      `TESELIA_GATEWAY_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory`.
    - **Your own certificate** (e.g. a wildcard): `TESELIA_GATEWAY_CERT` and `TESELIA_GATEWAY_KEY` (PEM files).

With HTTPS:

- URLs are `https://rag.demo.example.com` (no port with 443).
- `vectors` and `cache` also go through the gateway (TLS, by SNI) and lose their direct port:
  `postgresql://…@vectors.demo.example.com:443/vectors?sslmode=require` and
  `rediss://…@cache.demo.example.com:443/0`. PostgreSQL clients must send SNI (libpq ≥ 14).
- The first request to a new subdomain may take a few seconds (its certificate is being issued).
- Let's Encrypt certificates are kept in `state/acme/` (`make clean` deletes them).

What goes through the gateway does not publish its direct port on the host.

## Trying TLS locally (optional)

Not needed to use Teselia; only to try the HTTPS mode without a server. Create a certificate of your own:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout state/key.pem -out state/cert.pem \
  -subj "/CN=*.demo.localhost" -addext "subjectAltName=DNS:*.demo.localhost"
```

Add `TESELIA_GATEWAY_CERT=state/cert.pem` and `TESELIA_GATEWAY_KEY=state/key.pem` to `.env`, run
`teselia deploy demo cache vectors` and, with the passwords from the connection sheet:

```bash
docker run --rm --network host pgvector/pgvector:0.8.6-pg16 \
  psql "postgresql://teselia:<password>@vectors.demo.localhost:8780/vectors?sslmode=require" -c "select 1"
docker run --rm --network host valkey/valkey:8.1.10-alpine \
  valkey-cli --tls --insecure --sni cache.demo.localhost -h 127.0.0.1 -p 8780 -a <password> ping
```

The real Let's Encrypt only works on a server with a domain.

## UI and API

`teselia serve` also publishes them through the gateway: `http://teselia.localhost:8780` locally,
`https://teselia.example.com` on a server (with the same HTTPS). It brings up the gateway and, besides
`127.0.0.1:8700`, listens on the Docker bridge IP (usually `172.17.0.1`, only reachable from this machine and its
containers), where the gateway reaches it. With a firewall that blocks incoming traffic (e.g. `ufw`), allow it
from the Docker networks: `sudo ufw allow from 172.16.0.0/12 to any port 8700`.
