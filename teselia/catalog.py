"""Catálogo de componentes: una carpeta por componente en teselia/components/ (TESELIA_CATALOG_DIR para otro), con su ficha (component.yaml) y su compose.yaml.

Partes opcionales de la ficha:
  optional_depends_on  componentes que usa si están en el despliegue (no se agregan solos): su compose.yaml lee sus
             variables con ${VAR:-} y no los pone en depends_on
  device     dónde puede correr: {default, images: {cpu: imagen, gpu: imagen | {compute capability: imagen} |
             [{min_cuda, image}, ...]}} (la primera regla cuyo min_cuda soporte el driver)
  resources  memoria aproximada si no elige modelo: {cpu: {ram_gb}, gpu: {vram_gb, ram_gb}}; scale suma GB por
             unidad de unas opciones: [{gb, by: [opción, ...]}] (gb × el producto de esas opciones)
  models     modelos elegibles (opción model) con su memoria por dispositivo; kv_gb_per_1k se multiplica por las
             opciones context (tokens) y slots: {modelo: {description, cpu: {...}, gpu: {...}}}
  variant    una opción que cambia el motor: {param, default, description, options: {opción: {title, device,
             models, params (valores por defecto propios), fallback (opción si esta no puede correr aquí)}}}
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from teselia.i18n import _


@dataclass
class Component:
    name: str
    title: str
    description: str
    path: Path
    depends_on: List[str] = field(default_factory=list)
    optional_depends_on: List[str] = field(default_factory=list)
    ports: Dict[str, int] = field(default_factory=dict)        # nombre: puerto del contenedor
    # Puerto (de ports) que habla HTTP: pasa por el gateway; su URL va en outputs como {url}. El servicio del compose
    # se llama como el componente
    gateway: str = ""
    # Puerto (de ports) que habla TCP (p. ej. PostgreSQL, Redis): pasa por el gateway solo con TLS (TESELIA_GATEWAY_CERT
    # o Let's Encrypt), por SNI; entonces la ficha usa outputs_tls (si está) con {host} y el puerto del gateway
    gateway_tcp: str = ""
    outputs_tls: Dict[str, str] = field(default_factory=dict)
    params: Dict[str, dict] = field(default_factory=dict)      # nombre: {default, description, choices}
    secrets: List[str] = field(default_factory=list)
    outputs: Dict[str, str] = field(default_factory=dict)      # variable: plantilla ({host}, {port}, {password}...)
    device: Dict = field(default_factory=dict)
    resources: Dict = field(default_factory=dict)
    models: Dict = field(default_factory=dict)
    variant: Dict = field(default_factory=dict)

    def profile(self, option: Optional[str] = None) -> dict:
        """device, models, valores por defecto y respaldo de una opción de la variante (sin opción: los del
        componente)."""
        o = self.variant.get("options", {}).get(option, {}) if option else {}
        return {"device": o.get("device", self.device), "models": o.get("models", self.models),
                "params": o.get("params", {}), "fallback": o.get("fallback")}

    @classmethod
    def load(cls, folder: Path) -> "Component":
        data = yaml.safe_load((folder / "component.yaml").read_text())
        if data.get("name") != folder.name:
            raise ValueError(_("{file}: name debe ser {name!r}", file=f"{folder}/component.yaml", name=folder.name))
        if not (folder / "compose.yaml").is_file():
            raise ValueError(_("{folder}: falta compose.yaml", folder=folder))
        c = cls(path=folder, **{k: v for k, v in data.items() if v is not None})
        for port in (c.gateway, c.gateway_tcp):
            if port and port not in c.ports:
                raise ValueError(_("{file}: gateway {port!r} no está en ports", file=f"{folder}/component.yaml", port=port))
        options = list(c.variant.get("options", {}))
        profiles = [c.profile(o) for o in options] or [c.profile()]
        devices = set().union(*(p["device"].get("images", {}) for p in profiles))
        if any(p["device"] for p in profiles) and not devices & {"cpu", "gpu"}:
            raise ValueError(_("{file}: device.images necesita cpu, gpu o ambos", file=f"{folder}/component.yaml"))
        for where, defaults in [("params", {k: s["default"] for k, s in c.params.items()}),
                                *((f"variant.options.{o}.params", c.profile(o)["params"]) for o in options)]:
            for param, default in defaults.items():
                if isinstance(default, dict) and not set(default) <= devices:
                    raise ValueError(_("{file}: {param} por dispositivo: {devices} (hay: {available})",
                                       file=f"{folder}/component.yaml", param=f"{where}.{param}",
                                       devices=", ".join(default), available=", ".join(sorted(devices)) or "-"))
        # Opciones agregadas por Teselia (van primero en el catálogo)
        added = {}
        if devices:
            added["device"] = {"default": profiles[0]["device"].get("default", "auto"),
                               "choices": ["auto", *sorted(devices)],
                               "description": "Dónde corre (auto = GPU si hay, si no CPU)"}
            if "gpu" in devices:
                added["gpu_id"] = {"default": "0", "description": "Índice de la GPU (nvidia-smi)"}
        if c.variant:
            added[c.variant["param"]] = {"default": c.variant.get("default", options[0]), "choices": options,
                                         "description": c.variant.get("description", "")}
        limits = {"mem_limit": {"default": "auto", "description": "Límite de RAM por contenedor en GB (auto = estimada "
                                                                 "× TESELIA_MEM_LIMIT_FACTOR; 0 = sin límite)"},
                  "cpus": {"default": "auto", "description": "Límite de CPU por contenedor en núcleos (auto = "
                                                             "TESELIA_CPUS_LIMIT; 0 = sin límite)"}}
        c.params = {**added, **c.params, **limits}
        return c


class Catalog:

    def __init__(self, folder: Path):
        self.components = {f.name: Component.load(f) for f in sorted(folder.iterdir())
                           if (f / "component.yaml").is_file()}

    def get(self, name: str) -> Component:
        if name not in self.components:
            raise ValueError(_("Componente desconocido: {name} (hay: {list})", name=name, list=", ".join(self.components)))
        return self.components[name]

    def resolve(self, names: List[str]) -> List[Component]:
        """Los componentes pedidos más sus dependencias, cada dependencia antes de quien la usa (también las
        opcionales que se pidieron)."""
        order: List[Component] = []
        done, visiting = set(), []

        def visit(name: str) -> None:
            if name in done:
                return
            if name in visiting:
                raise ValueError(_("Dependencia circular: {cycle}", cycle=" → ".join(visiting + [name])))
            visiting.append(name)
            component = self.get(name)
            for dependency in component.depends_on + [o for o in component.optional_depends_on if o in names]:
                visit(dependency)
            visiting.pop()
            done.add(name)
            order.append(component)

        for name in names:
            visit(name)
        return order
