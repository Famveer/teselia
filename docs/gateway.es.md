# Gateway y HTTPS

Teselia levanta un gateway por máquina (Traefik, contenedor `teselia-gateway`). A los componentes HTTP (rag, llm,
embeddings, reranker, reader, storage) se llega por él, por subdominio:

```
http://<componente>.<despliegue>.<TESELIA_DOMAIN>:<TESELIA_GATEWAY_PORT>
```

## En local (por defecto)

No hay que configurar nada: `http://rag.demo.localhost:8780` (`*.localhost` es esta máquina). `vectors` y `cache`
siguen con su propio puerto en `127.0.0.1` (sin TLS no se pueden enrutar por nombre). La ficha de conexión
(`teselia outputs demo`) siempre trae las URLs correctas.

`TESELIA_GATEWAY=off`: sin gateway, cada componente con su puerto.

## En un servidor con dominio

1. DNS: un registro comodín `*.ejemplo.com` que apunte a la IP del servidor.
2. En el `.env`:

    ```bash
    TESELIA_DOMAIN=ejemplo.com
    TESELIA_GATEWAY_BIND=0.0.0.0
    TESELIA_GATEWAY_PORT=443
    ```

3. HTTPS, una de las dos:
    - **Let's Encrypt:** `TESELIA_GATEWAY_ACME_EMAIL=tu@ejemplo.com`. Un certificado por subdominio, pedido al
      desplegar por primera vez (desafío TLS-ALPN: Internet debe llegar al puerto 443 del gateway; el 80 no hace
      falta). Para probar sin gastar los límites de Let's Encrypt:
      `TESELIA_GATEWAY_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory`.
    - **Un certificado propio** (p. ej. comodín): `TESELIA_GATEWAY_CERT` y `TESELIA_GATEWAY_KEY` (archivos PEM).

Con HTTPS:

- Las URLs son `https://rag.demo.ejemplo.com` (sin puerto con el 443).
- `vectors` y `cache` también pasan por el gateway (TLS, por SNI) y pierden su puerto directo:
  `postgresql://…@vectors.demo.ejemplo.com:443/vectors?sslmode=require` y
  `rediss://…@cache.demo.ejemplo.com:443/0`. Los clientes de PostgreSQL deben mandar SNI (libpq ≥ 14).
- La primera petición a un subdominio nuevo puede tardar unos segundos (se está emitiendo su certificado).
- Los certificados de Let's Encrypt quedan en `state/acme/` (`make clean` los borra).

Lo que pasa por el gateway no publica su puerto directo en el host.

## Probar TLS en local (opcional)

No hace falta para usar Teselia; solo para probar el modo HTTPS sin un servidor. Crea un certificado propio:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout state/key.pem -out state/cert.pem \
  -subj "/CN=*.demo.localhost" -addext "subjectAltName=DNS:*.demo.localhost"
```

Agrega `TESELIA_GATEWAY_CERT=state/cert.pem` y `TESELIA_GATEWAY_KEY=state/key.pem` en el `.env`, corre
`teselia deploy demo cache vectors` y, con las claves de la ficha de conexión:

```bash
docker run --rm --network host pgvector/pgvector:0.8.6-pg16 \
  psql "postgresql://teselia:<clave>@vectors.demo.localhost:8780/vectors?sslmode=require" -c "select 1"
docker run --rm --network host valkey/valkey:8.1.10-alpine \
  valkey-cli --tls --insecure --sni cache.demo.localhost -h 127.0.0.1 -p 8780 -a <clave> ping
```

Let's Encrypt de verdad solo funciona en un servidor con dominio.

## UI y API

`teselia serve` también las publica por el gateway: `http://teselia.localhost:8780` en local,
`https://teselia.ejemplo.com` en un servidor (con el mismo HTTPS). Levanta el gateway y, además de
`127.0.0.1:8700`, escucha en la IP del puente de Docker (normalmente `172.17.0.1`, accesible solo desde esta
máquina y sus contenedores), por donde llega el gateway. Con un firewall que bloquee lo entrante (p. ej. `ufw`),
permítelo desde las redes de Docker: `sudo ufw allow from 172.16.0.0/12 to any port 8700`.
