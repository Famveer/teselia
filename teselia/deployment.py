"""Un despliegue: componentes elegidos, con sus opciones, claves y puertos.

Todo queda en deployments/<nombre>/ para poder revisarlo:
  deployment.yaml   estado (lo que se eligió, las claves generadas y los puertos asignados)
  .env              variables que leen los compose.yaml (<COMPONENTE>_<CLAVE>)
  connection.env    ficha de conexión para el backend del usuario
  components/       copia de cada componente del catálogo (lo que se levantó)
"""
import re
import secrets
import shutil
import socket
from typing import Dict, List

import yaml

from teselia.catalog import Catalog, Component
from teselia.config import Settings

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
            params = {k: str(spec["default"]) for k, spec in c.params.items()}
            params.update({k: v for k, v in old.get("params", {}).items() if k in c.params})
            params.update({k.partition(".")[2]: v for k, v in sets.items() if k.partition(".")[0] == c.name})
            planned[c.name] = {
                "params": params,
                "secrets": {s: old.get("secrets", {}).get(s) or secrets.token_hex(24) for s in c.secrets},
                "ports": {p: old.get("ports", {}).get(p) or self._free_port(used) for p in c.ports},
            }
        self.components = planned

    def env(self) -> Dict[str, str]:
        """Variables de los compose.yaml: <COMPONENTE>_<CLAVE> de opciones, claves y puertos, y <COMPONENTE>_DIR."""
        env = {"TESELIA_BIND": self.settings.bind}
        for name, state in self.components.items():
            prefix = name.upper().replace("-", "_")
            for key, value in {**state["params"], **state["secrets"], **state["ports"]}.items():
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
        return [str(self.dir / "components" / name / "compose.yaml") for name in self.components]

    def save(self, catalog: Catalog) -> None:
        """Escribe el estado, el .env, la ficha de conexión y la copia de los componentes (solo legibles por el
        dueño: llevan las claves)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self.dir.chmod(0o700)
        shutil.rmtree(self.dir / "components", ignore_errors=True)
        for name in self.components:
            shutil.copytree(catalog.get(name).path, self.dir / "components" / name)
        self._write(self.state_file, yaml.safe_dump({"name": self.name, "components": self.components},
                                                    sort_keys=False, allow_unicode=True))
        self._write(self.dir / ".env", "".join(f"{k}={v}\n" for k, v in self.env().items()))
        self._write(self.dir / "connection.env", "".join(f"{k}={v}\n" for k, v in self.outputs(catalog).items()))

    def delete(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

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
