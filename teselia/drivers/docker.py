"""Driver del Docker local: un proyecto de compose por despliegue (teselia-<nombre>), con su propia red y volúmenes.

Gateway (TESELIA_GATEWAY=on): un proyecto aparte, teselia-gateway (teselia/gateway/compose.yaml), que se levanta antes
de cada despliegue y se conecta a la red del despliegue; así llega a sus componentes HTTP sin que los despliegues
compartan una red entre ellos.

En la fase 4 se suma un driver de Kubernetes con los mismos métodos: deploy, containers y destroy.
"""
import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

import yaml

from teselia.config import Settings
from teselia.deployment import Deployment
from teselia.i18n import _

GATEWAY_DIR = Path(__file__).resolve().parent.parent / "gateway"
GATEWAY = "teselia-gateway"      # proyecto y contenedor

GB = 1024 ** 3
UNITS = {"B": 1, "KiB": 2 ** 10, "MiB": 2 ** 20, "GiB": 2 ** 30, "TiB": 2 ** 40, "kB": 1e3, "MB": 1e6, "GB": 1e9,
         "TB": 1e12}


def _bytes(text: str) -> float:
    """Bytes de un tamaño de docker stats ("1.5GiB", "300MiB")."""
    found = re.match(r"([\d.]+)\s*([A-Za-z]+)", text.strip())
    return float(found[1]) * UNITS.get(found[2], 1) if found else 0.0


# Recibe cada línea de la salida de compose (la API la guarda como evento); sin él, la salida va a la terminal
Log = Optional[Callable[[str], None]]


class DockerDriver:

    def __init__(self):
        works = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
        self.docker = ["docker"] if works else ["sudo", "docker"]

    def deploy(self, deployment: Deployment, build: bool = False, log: Log = None) -> None:
        """Levanta los componentes y espera a que todos estén sanos (healthcheck); baja los que ya no se eligieron.
        Las imágenes propias (build en su compose.yaml) se construyen si faltan; con build, siempre."""
        self.gateway(deployment.settings, log)
        if not build:
            self._pull_own(deployment, log)
        self._compose(deployment, "up", "-d", "--wait", "--remove-orphans", *(["--build"] if build else []), log=log)
        if deployment.settings.gateway:
            self._network(deployment, "connect")

    def _pull_own(self, deployment: Deployment, log: Log) -> None:
        """Imágenes propias (las que tienen build) que no están en la máquina: se descargan del registro; si no están
        publicadas (p. ej. la versión dev), compose up las construye."""
        with deployment.env_file() as env_file:
            config = json.loads(subprocess.run(self.command(deployment, env_file, "config", "--format", "json"),
                                               capture_output=True, text=True, check=True).stdout)
        say = log or print
        for image in sorted({s["image"] for s in config["services"].values() if s.get("build") and s.get("image")}):
            if subprocess.run(self.docker + ["image", "inspect", image], capture_output=True).returncode == 0:
                continue
            say(_("Descargando {image}", image=image))
            if subprocess.run(self.docker + ["pull", "-q", image], capture_output=True).returncode != 0:
                say(_("{image} no está publicada: se construye en local (unos minutos la primera vez)", image=image))

    def containers(self, deployment: Deployment) -> List[dict]:
        """Contenedores del despliegue: servicio, estado (running, exited...) y salud (healthy, starting...)."""
        with deployment.env_file() as env_file:
            out = subprocess.run(self.command(deployment, env_file, "ps", "-a", "--format", "json"),
                                 capture_output=True, text=True, check=True).stdout.strip()
        rows = json.loads(out) if out.startswith("[") else [json.loads(line) for line in out.splitlines() if line]
        return [{"service": r.get("Service"), "state": r.get("State"), "health": r.get("Health") or None}
                for r in rows]

    def projects(self) -> Dict[str, List[dict]]:
        """Contenedores de Teselia (proyectos teselia-*), por proyecto: servicio, estado, texto de docker y puertos."""
        out = self._docker("ps", "-a", "--filter", "label=com.docker.compose.project", "--format",
                           '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.service"}}\t'
                           '{{.State}}\t{{.Status}}\t{{.Ports}}')
        result = {}
        for line in out.splitlines():
            project, service, state, status, ports = line.split("\t")
            if project.startswith("teselia-"):
                result.setdefault(project, []).append({"service": service, "state": state, "status": status,
                                                       "ports": ports.replace("->", "→").replace("/tcp", "")})
        return result

    def purge(self) -> None:
        """Borra contenedores, volúmenes y redes de todos los proyectos teselia-* (gateway incluido), estén o no en el
        estado de Teselia (p. ej. restos de un e2e cortado). Las imágenes y los modelos descargados quedan."""
        for listing, field, remove in ((["ps", "-a"], ".ID", ["rm", "-f"]), (["volume", "ls"], ".Name", ["volume", "rm"]),
                                       (["network", "ls"], ".ID", ["network", "rm"])):
            out = self._docker(*listing, "--filter", "label=com.docker.compose.project", "--format",
                               '{{' + field + '}} {{.Label "com.docker.compose.project"}}')
            ids = [i for i, _sep, project in (line.partition(" ") for line in out.splitlines())
                   if project.startswith("teselia-")]
            if ids:
                self._docker(*remove, *ids)

    def metrics(self, project: str = "") -> Dict[tuple, dict]:
        """Uso de ahora de los contenedores teselia-* (o solo los de project), por (proyecto, servicio): estado, salud, CPU (% de un núcleo),
        RAM y su límite (GB), VRAM (GB; None sin nvidia-smi), reinicios y si Docker lo mató por memoria (OOMKilled)."""
        label = "label=com.docker.compose.project" + (f"={project}" if project else "")
        ids = self._docker("ps", "-aq", "--filter", label).split()
        found = {}
        for c in json.loads(self._docker("inspect", *ids)) if ids else []:
            labels = c["Config"]["Labels"]
            if labels.get("com.docker.compose.project", "").startswith("teselia-"):
                found[c["Id"]] = {"project": labels["com.docker.compose.project"],
                                  "service": labels.get("com.docker.compose.service"), "state": c["State"]["Status"],
                                  "health": (c["State"].get("Health") or {}).get("Status"),
                                  "restarts": c["RestartCount"], "oom": c["State"]["OOMKilled"],
                                  "limit_gb": c["HostConfig"]["Memory"] / GB or None, "cpu": None, "ram_gb": None,
                                  "vram_gb": None}
        running = [i for i, m in found.items() if m["state"] == "running"]
        if running:
            for line in self._docker("stats", "--no-stream", "--format", "{{.ID}}\t{{.CPUPerc}}\t{{.MemUsage}}",
                                     *running).splitlines():
                short, cpu, memory = line.split("\t")
                m = next(m for i, m in found.items() if i.startswith(short))
                m["cpu"], m["ram_gb"] = float(cpu.rstrip("%") or 0), _bytes(memory.split("/")[0]) / GB
        # VRAM: nvidia-smi da el PID (del host) de cada proceso en la GPU; su cgroup lleva el id del contenedor
        try:
            gpu = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            return {(m["project"], m["service"]): m for m in found.values()}
        for m in found.values():
            m["vram_gb"] = 0.0
        for line in gpu.splitlines():
            pid, mib = (x.strip() for x in line.split(","))
            try:
                cgroup = Path(f"/proc/{pid}/cgroup").read_text()
            except OSError:
                continue
            for i, m in found.items():
                if i in cgroup:
                    m["vram_gb"] += float(mib) / 1024
        return {(m["project"], m["service"]): m for m in found.values()}

    def _docker(self, *args: str) -> str:
        return subprocess.run(self.docker + list(args), capture_output=True, text=True, check=True).stdout

    def destroy(self, deployment: Deployment, purge: bool = False, log: Log = None) -> None:
        """Baja contenedores y red; con purge también borra los volúmenes (los datos)."""
        # La red no se puede borrar con el gateway conectado
        self._network(deployment, "disconnect")
        self._compose(deployment, "down", "--remove-orphans", *(["-v"] if purge else []), log=log)

    def gateway(self, settings: Settings, log: Log = None) -> None:
        """Levanta (o actualiza) el gateway si está activo. Con certificado, HTTPS."""
        if not settings.gateway:
            return
        settings.gateway_dir.mkdir(parents=True, exist_ok=True)
        tls, files = settings.gateway_dir / "_tls.yaml", ["-f", str(GATEWAY_DIR / "compose.yaml")]
        acme = settings.state_dir / "acme"
        acme.mkdir(parents=True, exist_ok=True)
        acme.chmod(0o700)
        env = {"GATEWAY_BIND": settings.gateway_bind, "GATEWAY_PORT": str(settings.gateway_port),
               "GATEWAY_ROUTES": str(settings.gateway_dir), "GATEWAY_ACME_DIR": str(acme),
               "GATEWAY_ACME_EMAIL": settings.gateway_acme_email, "GATEWAY_ACME_CA": settings.gateway_acme_ca}
        if settings.gateway_cert:
            env.update(GATEWAY_CERT=settings.gateway_cert, GATEWAY_KEY=settings.gateway_key)
            files += ["-f", str(GATEWAY_DIR / "compose.tls.yaml")]
            tls.write_text("tls:\n  stores:\n    default:\n      defaultCertificate:\n"
                           "        certFile: /certs/cert.pem\n        keyFile: /certs/key.pem\n")
        else:
            tls.unlink(missing_ok=True)
        # En un archivo (sin claves) y no en el entorno: sudo docker no pasa el entorno. Traefik solo lee los .yaml
        # La UI y la API (teselia serve, en el host) por teselia.<dominio>
        (settings.gateway_dir / "_api.yaml").write_text(yaml.safe_dump(self.api_routes(settings), sort_keys=False))
        env_file = settings.gateway_dir / "gateway.env"
        env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
        self._run([*self.docker, "compose", "-p", GATEWAY, "--env-file", str(env_file), *files, "up", "-d", "--wait"],
                  log)

    @staticmethod
    def api_routes(settings: Settings) -> dict:
        """Ruta del gateway a teselia serve: corre en el host, al que el contenedor llega como host.docker.internal
        (la API también escucha en la IP del puente de Docker: bridge_ip)."""
        return {"http": {
            "routers": {"teselia-api": {"rule": f"Host(`{settings.api_host}`)", "service": "teselia-api",
                                        "entryPoints": ["web"], **settings.gateway_route_tls()}},
            "services": {"teselia-api": {"loadBalancer": {"servers": [
                {"url": f"http://host.docker.internal:{settings.api_port}"}]}}}}}

    def bridge_ip(self) -> Optional[str]:
        """IP del host en el puente de Docker (docker0, p. ej. 172.17.0.1): host.docker.internal desde un contenedor."""
        try:
            return self._docker("network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}").strip() or None
        except (OSError, subprocess.CalledProcessError):
            return None

    def _network(self, deployment: Deployment, action: str) -> None:
        """Conecta o desconecta el gateway de la red del despliegue (sin error si ya lo estaba o no existe)."""
        subprocess.run([*self.docker, "network", action, f"{deployment.project}_default", GATEWAY],
                       capture_output=True)

    def command(self, deployment: Deployment, env_file, *args: str) -> list:
        files = [arg for path in deployment.compose_files() for arg in ("-f", path)]
        return [*self.docker, "compose", "-p", deployment.project, "--project-directory", str(deployment.dir),
                "--env-file", str(env_file), *files, *args]

    def _compose(self, deployment: Deployment, *args: str, log: Log = None) -> None:
        with deployment.env_file() as env_file:
            self._run(self.command(deployment, env_file, *args), log)

    @staticmethod
    def _run(command: list, log: Log) -> None:
        if not log:
            subprocess.run(command, check=True)
            return
        # Sin animaciones: una línea por cambio
        command.insert(command.index("compose") + 1, "--ansi=never")
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
            for line in process.stdout:
                if line.strip():
                    log(line.rstrip())
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)
