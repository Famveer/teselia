"""Catálogo de componentes: una carpeta por componente en catalog/, con su ficha (component.yaml) y su compose.yaml."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

import yaml


@dataclass
class Component:
    name: str
    title: str
    description: str
    path: Path
    depends_on: List[str] = field(default_factory=list)
    ports: Dict[str, int] = field(default_factory=dict)        # nombre: puerto del contenedor
    params: Dict[str, dict] = field(default_factory=dict)      # nombre: {default, description}
    secrets: List[str] = field(default_factory=list)
    outputs: Dict[str, str] = field(default_factory=dict)      # variable: plantilla ({host}, {port}, {password}...)
    device: Dict = field(default_factory=dict)                 # {default, images: {cpu, gpu}}: dónde puede correr

    @classmethod
    def load(cls, folder: Path) -> "Component":
        data = yaml.safe_load((folder / "component.yaml").read_text())
        if data.get("name") != folder.name:
            raise ValueError(f"{folder}/component.yaml: name debe ser {folder.name!r}")
        if not (folder / "compose.yaml").is_file():
            raise ValueError(f"{folder}: falta compose.yaml")
        component = cls(path=folder, **{k: v for k, v in data.items() if v is not None})
        devices = set(component.device.get("images", {}))
        for param, spec in component.params.items():
            if isinstance(spec["default"], dict) and set(spec["default"]) != devices:
                raise ValueError(f"{folder}/component.yaml: {param}.default por dispositivo necesita "
                                 f"{' y '.join(sorted(devices)) or 'la sección device'}")
        if component.device:
            images = component.device.get("images", {})
            if not set(images) & {"cpu", "gpu"}:
                raise ValueError(f"{folder}/component.yaml: device.images necesita cpu, gpu o ambos")
            # Opciones de todo componente con device (van primero en el catálogo)
            component.params = {
                "device": {"default": component.device.get("default", "auto"), "choices": ["auto", *images],
                           "description": "Dónde corre (auto = GPU si hay, si no CPU)"},
                **({"gpu_id": {"default": "0", "description": "Índice de la GPU (nvidia-smi)"}} if "gpu" in images
                   else {}),
                **component.params}
        return component


class Catalog:

    def __init__(self, folder: Path):
        self.components = {f.name: Component.load(f) for f in sorted(folder.iterdir())
                           if (f / "component.yaml").is_file()}

    def get(self, name: str) -> Component:
        if name not in self.components:
            raise ValueError(f"Componente desconocido: {name} (hay: {', '.join(self.components)})")
        return self.components[name]

    def resolve(self, names: List[str]) -> List[Component]:
        """Los componentes pedidos más sus dependencias, cada dependencia antes de quien la usa."""
        order: List[Component] = []
        done, visiting = set(), []

        def visit(name: str) -> None:
            if name in done:
                return
            if name in visiting:
                raise ValueError(f"Dependencia circular: {' → '.join(visiting + [name])}")
            visiting.append(name)
            component = self.get(name)
            for dependency in component.depends_on:
                visit(dependency)
            visiting.pop()
            done.add(name)
            order.append(component)

        for name in names:
            visit(name)
        return order
