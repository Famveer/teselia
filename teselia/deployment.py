"""Un despliegue: componentes elegidos, con sus opciones, claves y puertos.

Todo queda en deployments/<nombre>/ para poder revisarlo:
  deployment.yaml   estado (lo que se eligió, las claves generadas y los puertos asignados)
  .env              variables que leen los compose.yaml (<COMPONENTE>_<CLAVE>)
  connection.env    ficha de conexión para el backend del usuario
  components/       copia de cada componente del catálogo (lo que se levantó)

Componentes con device (cpu/gpu): la imagen sale de la GPU detectada (arquitectura y CUDA del driver). Archivos de
compose que se suman si existen: compose.<opción de la variante>.yaml, compose.gpu.yaml (con GPU) y
compose.<opción>.gpu.yaml.
"""
import re
import secrets
import shutil
import socket
from typing import Dict, List, Optional, Tuple

import yaml

from teselia.budget import Budget
from teselia.catalog import Catalog, Component
from teselia.config import Settings
from teselia.hardware import Hardware

NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


class Unavailable(ValueError):
    """El componente (o una opción de su variante) no puede correr en este hardware."""


def version(text: str) -> tuple:
    return tuple(int(part) for part in str(text).split(".") if part.isdigit())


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
            kept = {k: v for k, v in old.get("params", {}).items() if k in c.params}
            chosen_now = {k.partition(".")[2]: v for k, v in sets.items() if k.partition(".")[0] == c.name}
            params = {k: spec["default"] for k, spec in c.params.items()}
            params.update(kept)
            params.update(chosen_now)
            for key, value in params.items():
                choices = c.params[key].get("choices")
                if choices and value not in choices:
                    raise ValueError(f"{c.name}.{key}={value} no válido ({' | '.join(choices)})")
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
            planned[c.name] = state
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
            runtime = state.get("runtime", {})
            variant, gpu = runtime.get("variant"), runtime.get("device") == "gpu"
            for file in ("compose.yaml", variant and f"compose.{variant}.yaml", gpu and "compose.gpu.yaml",
                         variant and gpu and f"compose.{variant}.gpu.yaml"):
                if file and (folder / file).is_file():
                    files.append(str(folder / file))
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
                    raise Unavailable(f"{c.name}{f' ({option})' if option else ''} no puede correr aquí: {e}")
                self.notes.append(f"{c.name}: {c.variant['param']}={option} no disponible ({e}), "
                                  f"usa {profile['fallback']}")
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
                reason = f"no se detecta la GPU {gpu_id} (nvidia-smi)"
        if "cpu" not in images:
            raise Unavailable(reason or "necesita GPU")
        if reason and (wanted == "gpu" or cap):
            self.notes.append(f"{name}: {reason}, corre en CPU")
        return {"device": "cpu", "image": images["cpu"]}

    @staticmethod
    def _gpu_image(spec, cap: str) -> Tuple[Optional[str], str]:
        """(imagen, motivo si no hay): una imagen fija, una por compute capability o la primera regla cuyo min_cuda
        soporte el driver."""
        if isinstance(spec, str):
            return spec, ""
        if isinstance(spec, dict):
            return spec.get(cap), f"sin imagen para compute capability {cap} (hay: {', '.join(spec)})"
        cuda = Hardware.detect().cuda
        for rule in spec:
            if cuda and version(cuda) >= version(rule["min_cuda"]):
                return rule["image"], ""
        return None, (f"el driver soporta CUDA {cuda or '?'} y hace falta al menos "
                      f"{min((str(r['min_cuda']) for r in spec), key=version)}")

    def _vram_fraction(self, c: Component, state: dict) -> str:
        """Parte de la VRAM total de su GPU que usaría (vllm la reserva por adelantado: --gpu-memory-utilization)."""
        gpu = next((g for g in Hardware.detect().gpus if g.index == state["params"]["gpu_id"]), None)
        est = Budget.estimate(c, state)
        if not (gpu and est and gpu.vram_total_gb):
            self.notes.append(f"{c.name}: sin estimación de memoria, se reserva el 85% de la GPU")
            return "0.85"
        return f"{min(0.95, est['vram_gb'] / gpu.vram_total_gb + 0.03):.2f}"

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
