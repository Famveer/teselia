"""Un despliegue: componentes elegidos, con sus opciones, claves y puertos.

El estado (lo que se eligió, las claves generadas y los puertos asignados) está en la base de estado
(teselia/state.py, claves cifradas). En deployments/<nombre>/components/ queda la copia de cada componente del
catálogo (lo que se levantó). El .env que leen los compose.yaml (<COMPONENTE>_<CLAVE>, con las claves) se escribe solo
mientras corre cada comando de compose (env_file).

compose.limits.yaml (en deployments/<nombre>/, se suma al final): límite de RAM y CPU de cada contenedor.
<TESELIA_GATEWAY_DIR>/<nombre>.yaml: rutas del gateway (Traefik) a los componentes HTTP del despliegue.

Componentes con device (cpu/gpu): la imagen sale de la GPU detectada (arquitectura y CUDA del driver). Archivos de
compose que se suman si existen: compose.<opción de la variante>.yaml, compose.gpu.yaml (con GPU) y
compose.<opción>.gpu.yaml.
"""
import os
import re
import secrets
import shutil
import socket
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

import yaml

from teselia import __version__
from teselia.budget import Budget
from teselia.catalog import Catalog, Component
from teselia.config import Settings
from teselia.hardware import Hardware
from teselia.i18n import _
from teselia.state import StateStore

# Hasta 63: los de un usuario llevan su nombre delante (ana-demo)
NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
# Mínimo del límite de RAM (GB): con GPU, el runtime de CUDA y la carga del modelo usan RAM del host aunque la
# estimación (lo que queda al correr) sea baja
MIN_MEM_GB = {"cpu": 0.5, "gpu": 4.0}


class Unavailable(ValueError):
    """El componente (o una opción de su variante) no puede correr en este hardware."""


def version(text: str) -> tuple:
    return tuple(int(part) for part in str(text).split(".") if part.isdigit())


class Deployment:

    def __init__(self, name: str, settings: Settings, store: Optional[StateStore] = None):
        if not NAME.match(name):
            raise ValueError(_("Nombre de despliegue no válido: {name!r} (minúsculas, números y guiones; "
                               "empieza por letra; hasta 63)", name=name))
        self.name, self.settings = name, settings
        self.dir = settings.deployments_dir / name
        self.store = store or StateStore(settings)
        saved = self.store.get(name)
        self.components: Dict[str, dict] = saved["components"] if saved else {}
        # Avisos del último plan (p. ej. "no hay GPU: corre en CPU")
        self.notes: List[str] = []

    @property
    def project(self) -> str:
        """Proyecto de compose (y prefijo de contenedores, red y volúmenes)."""
        return f"teselia-{self.name}"

    def exists(self) -> bool:
        return self.store.get(self.name) is not None

    def plan(self, components: List[Component], sets: Dict[str, str]) -> None:
        """Fija los componentes del despliegue: conserva las claves, puertos y opciones de los que ya estaban, genera
        los de los nuevos y aplica las opciones de --set (componente.opción=valor)."""
        chosen = {c.name: c for c in components}
        for key in sets:
            name, _sep, param = key.partition(".")
            if name not in chosen or param not in chosen[name].params:
                raise ValueError(_("Opción desconocida: {key} (opciones: {known})", key=key, known=self._known_params(components)))
        used = self.store.ports()
        planned = {}
        for c in components:
            old = self.components.get(c.name, {})
            kept = {k: v for k, v in old.get("params", {}).items() if k in c.params}
            chosen_now = {k.partition(".")[2]: v for k, v in sets.items() if k.partition(".")[0] == c.name}
            params = {k: spec["default"] for k, spec in c.params.items()}
            params.update(kept)
            params.update(chosen_now)
            for key, value in params.items():
                choices = c.params[key].get("choices")
                if choices and value not in choices:
                    raise ValueError(_("{option}={value} no válido ({choices})", option=f"{c.name}.{key}", value=value,
                                       choices=" | ".join(choices)))
            runtime = self._resolve(c, params)
            # Valores por defecto de la opción de la variante que corre: donde no hay valor propio, o todos si cambió
            # de opción (los de la anterior, p. ej. su modelo, no sirven en el otro motor)
            changed = runtime.get("variant") != old.get("runtime", {}).get("variant")
            for key, default in c.profile(runtime.get("variant"))["params"].items():
                if key not in chosen_now and (key not in kept or changed):
                    params[key] = default
            # Por defecto según el dispositivo ({cpu: ..., gpu: ...}): se resuelve al crearse y luego se conserva
            device = runtime.get("device", "cpu")
            params = {k: str(v[device] if isinstance(v, dict) else v) for k, v in params.items()}
            state = {
                "params": params,
                "secrets": {s: old.get("secrets", {}).get(s) or secrets.token_hex(24) for s in c.secrets},
                "ports": {p: old.get("ports", {}).get(p) or self._free_port(used) for p in c.ports},
                "runtime": runtime,
            }
            # Solo para quien reserva la GPU por adelantado (vllm: ${LLM_VRAM_FRACTION} en su compose)
            if device == "gpu" and any("_VRAM_FRACTION}" in f.read_text() for f in c.path.glob("compose*.yaml")):
                runtime["vram_fraction"] = self._vram_fraction(c, state)
            self._limits(c, state)
            planned[c.name] = state
        self.components = planned

    def _limits(self, c: Component, state: dict) -> None:
        """runtime mem_limit_gb y cpus (None = sin límite): de las opciones, o auto (estimación × factor y
        TESELIA_CPUS_LIMIT)."""
        params, runtime = state["params"], state["runtime"]
        for key in ("mem_limit", "cpus"):
            value = params[key]
            if value != "auto":
                try:
                    if float(value) < 0:
                        raise ValueError
                except ValueError:
                    raise ValueError(_("{option}={value} no válido (auto, 0 o un número)", option=f"{c.name}.{key}",
                                       value=value)) from None
        device = runtime.get("device", "cpu")
        if params["mem_limit"] == "auto":
            est = Budget.estimate(c, state)
            if est is None:
                self.notes.append(_("{name}: sin límite de RAM (memoria desconocida; --set {name}.mem_limit=GB)", name=c.name))
                runtime["mem_limit_gb"] = None
            else:
                runtime["mem_limit_gb"] = round(max(MIN_MEM_GB[device], est["ram_gb"] * self.settings.mem_limit_factor),
                                                1)
        else:
            runtime["mem_limit_gb"] = float(params["mem_limit"]) or None
        cpus = self.settings.cpus_limit if params["cpus"] == "auto" else params["cpus"]
        runtime["cpus"] = float(cpus) if cpus and float(cpus) else None

    def limits(self) -> dict:
        """compose.limits.yaml: mem_limit y cpus de cada servicio de cada componente (los nombres salen de sus
        compose).

        ponytail: un componente con varios servicios (rag: API y worker) da a cada uno el límite del componente
        entero; una cifra por servicio en la ficha si hace falta."""
        services = {}
        for service, name in self.services().items():
            runtime = self.components[name].get("runtime", {})
            limit = {}
            if runtime.get("mem_limit_gb"):
                limit["mem_limit"] = f"{int(runtime['mem_limit_gb'] * 1024)}m"
            if runtime.get("cpus"):
                limit["cpus"] = runtime["cpus"]
            if limit:
                services[service] = limit
        return {"services": services}

    def services(self) -> Dict[str, str]:
        """Servicio de compose → componente (rag tiene dos: rag y rag-worker)."""
        return {service: name for name in self.components for file in self._component_files(name)
                for service in (yaml.safe_load(Path(file).read_text()) or {}).get("services", {})}

    def env(self) -> Dict[str, str]:
        """Variables de los compose.yaml: <COMPONENTE>_<CLAVE> de opciones, claves y puertos, y <COMPONENTE>_DIR."""
        env = {"TESELIA_BIND": self.settings.bind, "TESELIA_HF_CACHE": str(self.settings.hf_cache),
               "TESELIA_HF_TOKEN": self.settings.hf_token, "TESELIA_REGISTRY": self.settings.registry,
               "TESELIA_VERSION": __version__}
        for name, state in self.components.items():
            prefix = name.upper().replace("-", "_")
            for key, value in {**state["params"], **state["secrets"], **state["ports"],
                               **state.get("runtime", {})}.items():
                env[f"{prefix}_{key.upper()}"] = str(value)
            env[f"{prefix}_DIR"] = str(self.dir / "components" / name)
        return env

    def url(self, c: Component) -> str:
        """URL del puerto HTTP del componente: por el gateway (<componente>.<despliegue>.<dominio>) o el puerto directo."""
        s = self.settings
        if not s.gateway:
            return f"http://{s.public_host}:{self.components[c.name]['ports'][c.gateway]}"
        return s.gateway_url(self.host(c))

    def host(self, c: Component) -> str:
        return f"{c.name}.{self.name}.{self.settings.domain}"

    def routed(self, c: Component) -> bool:
        """Si el componente pasa por el gateway: HTTP siempre; TCP solo con TLS (enruta por SNI)."""
        return self.settings.gateway and bool(c.gateway or (c.gateway_tcp and self.settings.gateway_tls))

    def routes(self, catalog: Catalog) -> dict:
        """Rutas de Traefik (proveedor de archivos): subdominio → contenedor (<proyecto>-<componente>-1), al que el
        gateway llega por la red del despliegue (DockerDriver lo conecta)."""
        routes, tls = {}, self.settings.gateway_route_tls()
        for name in self.components:
            c, key = catalog.get(name), f"{self.name}-{name}"
            if not self.routed(c):
                continue
            target = f"{self.project}-{name}-1:{c.ports[c.gateway or c.gateway_tcp]}"
            # TCP: Traefik termina el TLS (PostgreSQL con su STARTTLS) y pasa el resto tal cual al contenedor
            protocol, rule, server = (("http", "Host", {"url": f"http://{target}"}) if c.gateway else
                                      ("tcp", "HostSNI", {"address": target}))
            part = routes.setdefault(protocol, {"routers": {}, "services": {}})
            part["routers"][key] = {"rule": f"{rule}(`{self.host(c)}`)", "service": key, "entryPoints": ["web"], **tls}
            part["services"][key] = {"loadBalancer": {"servers": [server]}}
        return routes

    def outputs(self, catalog: Catalog) -> Dict[str, str]:
        """Ficha de conexión: las plantillas de outputs de cada componente, con sus valores."""
        outputs = {}
        for name, state in self.components.items():
            c = catalog.get(name)
            values = {"host": self.settings.public_host, **state["params"], **state["secrets"], **state["ports"],
                      **({"url": self.url(c)} if c.gateway else {})}
            templates = c.outputs
            if c.gateway_tcp and self.routed(c):
                values.update({"host": self.host(c), c.gateway_tcp: self.settings.gateway_port})
                templates = c.outputs_tls or c.outputs
            for key, template in templates.items():
                outputs[key] = template.format(**values)
        return outputs

    def compose_files(self) -> List[str]:
        files = [file for name in self.components for file in self._component_files(name)]
        limits = self.dir / "compose.limits.yaml"
        return files + ([str(limits)] if limits.is_file() else [])

    def _component_files(self, name: str) -> List[str]:
        folder = self.dir / "components" / name
        runtime = self.components[name].get("runtime", {})
        variant, gpu = runtime.get("variant"), runtime.get("device") == "gpu"
        return [str(folder / file) for file in ("compose.yaml", variant and f"compose.{variant}.yaml",
                                                gpu and "compose.gpu.yaml",
                                                variant and gpu and f"compose.{variant}.gpu.yaml")
                if file and (folder / file).is_file()]

    def save(self, catalog: Catalog, owner: Optional[str] = None) -> None:
        """Guarda el estado en la base y copia los componentes."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        # Antes del up: si Docker la crea, queda de root (los componentes montan <caché>/hub)
        (self.settings.hf_cache / "hub").mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.dir / "components", ignore_errors=True)
        for name in self.components:
            shutil.copytree(catalog.get(name).path, self.dir / "components" / name)
            if self.routed(catalog.get(name)):
                self._drop_ports(name)
        # Límites de cada contenedor (sin claves: puede quedar en disco)
        (self.dir / "compose.limits.yaml").write_text(yaml.safe_dump(self.limits(), sort_keys=False))
        routes, path = self.routes(catalog), self.settings.gateway_dir / f"{self.name}.yaml"
        if self.settings.gateway and routes:
            self.settings.gateway_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(yaml.safe_dump(routes, sort_keys=False))
        else:
            path.unlink(missing_ok=True)
        self.store.save(self.name, self.components, owner)

    def _drop_ports(self, name: str) -> None:
        """Sin puerto directo en el host para lo que pasa por el gateway: se quita ports del servicio del componente en
        la copia de sus compose (Compose 2.12 no tiene !reset para quitarlo con otro archivo)."""
        for path in (self.dir / "components" / name).glob("compose*.yaml"):
            data = yaml.safe_load(path.read_text()) or {}
            service = data.get("services", {}).get(name, {})
            if service.pop("ports", None) is not None:
                path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))

    @contextmanager
    def env_file(self) -> Iterator[Path]:
        """.env de compose (con las claves; solo legible por el dueño) mientras dura el bloque; luego se borra."""
        fd, path = tempfile.mkstemp(prefix=".env.", dir=self.dir)
        try:
            with os.fdopen(fd, "w") as f:
                f.write("".join(f"{k}={v}\n" for k, v in self.env().items()))
            yield Path(path)
        finally:
            os.unlink(path)

    def delete(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        (self.settings.gateway_dir / f"{self.name}.yaml").unlink(missing_ok=True)
        self.store.delete(self.name)

    def _resolve(self, c: Component, params: Dict[str, str]) -> Dict[str, str]:
        """Dispositivo, imagen y opción de la variante con que corre el componente. Si la opción elegida no puede
        correr aquí (p. ej. vllm sin GPU o con un driver viejo), pasa a su respaldo con aviso."""
        option = params.get(c.variant["param"]) if c.variant else None
        tried = []
        while True:
            profile = c.profile(option)
            try:
                runtime = self._device(c.name, profile["device"], params)
            except Unavailable as e:
                if not profile["fallback"] or profile["fallback"] in tried:
                    raise Unavailable(_("{name} no puede correr aquí: {reason}", reason=e,
                                        name=f"{c.name} ({option})" if option else c.name))
                self.notes.append(_("{name}: {param}={option} no disponible ({reason}), usa {fallback}", name=c.name,
                                    param=c.variant["param"], option=option, reason=e, fallback=profile["fallback"]))
                tried.append(option)
                option = profile["fallback"]
                continue
            return {**runtime, **({"variant": option} if c.variant else {})}

    def _device(self, name: str, spec: dict, params: Dict[str, str]) -> Dict[str, str]:
        """GPU si se pide (o auto) y hay una imagen para su arquitectura y su driver; si no, CPU (con aviso si se
        pidió gpu o la GPU no tiene imagen). Sin imagen de CPU: Unavailable."""
        if not spec:
            return {}
        wanted, images = params["device"], spec["images"]
        cap, reason = None, ""
        if wanted in ("auto", "gpu") and "gpu" in images:
            gpu_id = params["gpu_id"]
            cap = Hardware.gpus().get(gpu_id)
            if cap:
                image, reason = self._gpu_image(images["gpu"], cap)
                if image:
                    return {"device": "gpu", "image": image}
                reason = f"GPU {gpu_id}: {reason}"
            else:
                reason = _("no se detecta la GPU {id} (nvidia-smi)", id=gpu_id)
        if "cpu" not in images:
            raise Unavailable(reason or _("necesita GPU"))
        if reason and (wanted == "gpu" or cap):
            self.notes.append(_("{name}: {reason}, corre en CPU", name=name, reason=reason))
        return {"device": "cpu", "image": images["cpu"]}

    @staticmethod
    def _gpu_image(spec, cap: str) -> Tuple[Optional[str], str]:
        """(imagen, motivo si no hay): una imagen fija, una por compute capability o la primera regla cuyo min_cuda
        soporte el driver."""
        if isinstance(spec, str):
            return spec, ""
        if isinstance(spec, dict):
            return spec.get(cap), _("sin imagen para compute capability {cap} (hay: {list})", cap=cap,
                                    list=", ".join(spec))
        cuda = Hardware.detect().cuda
        for rule in spec:
            if cuda and version(cuda) >= version(rule["min_cuda"]):
                return rule["image"], ""
        return None, _("el driver soporta CUDA {cuda} y hace falta al menos {needed}", cuda=cuda or "?",
                       needed=min((str(r["min_cuda"]) for r in spec), key=version))

    def _vram_fraction(self, c: Component, state: dict) -> str:
        """Parte de la VRAM total de su GPU que usaría (vllm la reserva por adelantado: --gpu-memory-utilization)."""
        gpu = next((g for g in Hardware.detect().gpus if g.index == state["params"]["gpu_id"]), None)
        est = Budget.estimate(c, state)
        if not (gpu and est and gpu.vram_total_gb):
            self.notes.append(_("{name}: sin estimación de memoria, se reserva el 85% de la GPU", name=c.name))
            return "0.85"
        return f"{min(0.95, est['vram_gb'] / gpu.vram_total_gb + 0.03):.2f}"

    def _free_port(self, used: set) -> int:
        """Un puerto libre del host que no tenga asignado ningún despliegue."""
        # ponytail: libre al planear, no reservado; si otro proceso lo toma antes del up, compose falla y basta con
        # volver a desplegar (no se reasigna solo)
        while True:
            with socket.socket() as s:
                s.bind((self.settings.bind, 0))
                port = s.getsockname()[1]
            if port not in used:
                used.add(port)
                return port

    @staticmethod
    def _known_params(components: List[Component]) -> str:
        return ", ".join(f"{c.name}.{p}" for c in components for p in c.params) or "ninguna"
