"""Un despliegue: componentes elegidos, con sus opciones, claves y puertos.

Todo queda en deployments/<nombre>/ para poder revisarlo:
  deployment.yaml   estado (lo que se eligió, las claves generadas y los puertos asignados)
  .env              variables que leen los compose.yaml (<COMPONENTE>_<CLAVE>)
  connection.env    ficha de conexión para el backend del usuario
  components/       copia de cada componente del catálogo (lo que se levantó)

Componentes con device (cpu/gpu): la imagen sale de la GPU detectada; compose.gpu.yaml, si existe, se suma con GPU.
"""
import re
import secrets
import shutil
import socket
from typing import Dict, List

import yaml

from teselia.catalog import Catalog, Component
from teselia.config import Settings
from teselia.hardware import Hardware

NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


class Deployment:

    def __init__(self, name: str, settings: Settings):
        if not NAME.match(name):
            raise ValueError(f"Nombre de despliegue no válido: {name!r} (minúsculas, números y guiones; "
                             f"empieza por letra; hasta 31)")
        self.name, self.settings = name, settings
        self.dir = settings.deployments_dir / name
        self.state_file = self.dir / "deployment.yaml"
        self.components: Dict[str, dict] = (yaml.safe_load(self.state_file.read_text())["components"]
                                            if self.state_file.is_file() else {})
        # Avisos del último plan (p. ej. "no hay GPU: corre en CPU")
        self.notes: List[str] = []

    @property
    def project(self) -> str:
        """Proyecto de compose (y prefijo de contenedores, red y volúmenes)."""
        return f"teselia-{self.name}"

    def exists(self) -> bool:
        return self.state_file.is_file()

    def plan(self, components: List[Component], sets: Dict[str, str]) -> None:
        """Fija los componentes del despliegue: conserva las claves, puertos y opciones de los que ya estaban, genera
        los de los nuevos y aplica las opciones de --set (componente.opción=valor)."""
        chosen = {c.name: c for c in components}
        for key in sets:
            name, _, param = key.partition(".")
            if name not in chosen or param not in chosen[name].params:
                raise ValueError(f"Opción desconocida: {key} (opciones: {self._known_params(components)})")
        used = {port for state in self.components.values() for port in state["ports"].values()}
        planned = {}
        for c in components:
            old = self.components.get(c.name, {})
            params = {k: spec["default"] for k, spec in c.params.items()}
            params.update({k: v for k, v in old.get("params", {}).items() if k in c.params})
            params.update({k.partition(".")[2]: v for k, v in sets.items() if k.partition(".")[0] == c.name})
            for key, value in params.items():
                choices = c.params[key].get("choices")
                if choices and value not in choices:
                    raise ValueError(f"{c.name}.{key}={value} no válido ({' | '.join(choices)})")
            runtime = self._runtime(c, params)
            # Por defecto según el dispositivo ({cpu: ..., gpu: ...}): se resuelve al crearse y luego se conserva
            params = {k: str(v[runtime["device"]] if isinstance(v, dict) else v) for k, v in params.items()}
            planned[c.name] = {
                "params": params,
                "secrets": {s: old.get("secrets", {}).get(s) or secrets.token_hex(24) for s in c.secrets},
                "ports": {p: old.get("ports", {}).get(p) or self._free_port(used) for p in c.ports},
                "runtime": runtime,
            }
        self.components = planned

    def env(self) -> Dict[str, str]:
        """Variables de los compose.yaml: <COMPONENTE>_<CLAVE> de opciones, claves y puertos, y <COMPONENTE>_DIR."""
        env = {"TESELIA_BIND": self.settings.bind, "TESELIA_HF_CACHE": str(self.settings.hf_cache),
               "TESELIA_HF_TOKEN": self.settings.hf_token}
        for name, state in self.components.items():
            prefix = name.upper().replace("-", "_")
            for key, value in {**state["params"], **state["secrets"], **state["ports"],
                               **state.get("runtime", {})}.items():
                env[f"{prefix}_{key.upper()}"] = str(value)
            env[f"{prefix}_DIR"] = str(self.dir / "components" / name)
        return env

    def outputs(self, catalog: Catalog) -> Dict[str, str]:
        """Ficha de conexión: las plantillas de outputs de cada componente, con sus valores."""
        outputs = {}
        for name, state in self.components.items():
            values = {"host": self.settings.public_host, **state["params"], **state["secrets"], **state["ports"]}
            for key, template in catalog.get(name).outputs.items():
                outputs[key] = template.format(**values)
        return outputs

    def compose_files(self) -> List[str]:
        files = []
        for name, state in self.components.items():
            folder = self.dir / "components" / name
            files.append(str(folder / "compose.yaml"))
            if state.get("runtime", {}).get("device") == "gpu" and (folder / "compose.gpu.yaml").is_file():
                files.append(str(folder / "compose.gpu.yaml"))
        return files

    def save(self, catalog: Catalog) -> None:
        """Escribe el estado, el .env, la ficha de conexión y la copia de los componentes (solo legibles por el
        dueño: llevan las claves)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        # Antes del up: si Docker la crea, queda de root (los componentes montan <caché>/hub)
        (self.settings.hf_cache / "hub").mkdir(parents=True, exist_ok=True)
        shutil.rmtree(self.dir / "components", ignore_errors=True)
        for name in self.components:
            shutil.copytree(catalog.get(name).path, self.dir / "components" / name)
        self._write(self.state_file, yaml.safe_dump({"name": self.name, "components": self.components},
                                                    sort_keys=False, allow_unicode=True))
        self._write(self.dir / ".env", "".join(f"{k}={v}\n" for k, v in self.env().items()))
        self._write(self.dir / "connection.env", "".join(f"{k}={v}\n" for k, v in self.outputs(catalog).items()))

    def delete(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def _runtime(self, c: Component, params: Dict[str, str]) -> Dict[str, str]:
        """Dispositivo e imagen de un componente con device: GPU si se pide (o auto) y hay una con imagen para su
        arquitectura; si no, CPU (con aviso si se pidió gpu o la GPU no tiene imagen). Sin imagen de CPU: error."""
        if not c.device:
            return {}
        wanted, images = params["device"], c.device["images"]
        cap, reason = None, ""
        if wanted in ("auto", "gpu") and "gpu" in images:
            gpu_id = params["gpu_id"]
            cap = Hardware.gpus().get(gpu_id)
            image = images["gpu"].get(cap) if isinstance(images["gpu"], dict) else images["gpu"]
            if cap and image:
                return {"device": "gpu", "image": image}
            reason = (f"sin imagen para la GPU {gpu_id} (compute capability {cap}; hay: {', '.join(images['gpu'])})"
                      if cap else f"no se detecta la GPU {gpu_id} (nvidia-smi)")
        if "cpu" not in images:
            raise ValueError(f"{c.name} necesita GPU: {reason}")
        if reason and (wanted == "gpu" or cap):
            self.notes.append(f"{c.name}: {reason}, corre en CPU")
        return {"device": "cpu", "image": images["cpu"]}

    @staticmethod
    def _write(path, text: str) -> None:
        path.write_text(text)
        path.chmod(0o600)

    def _free_port(self, used: set) -> int:
        """Un puerto libre del host que no use otro componente de este despliegue."""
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
