"""Presupuesto de memoria: lo que usaría cada componente (aprox.) y el total, frente a lo libre en la máquina."""
import math
from typing import Dict, List, Optional, Tuple

from teselia.catalog import Catalog, Component
from teselia.hardware import Host
from teselia.i18n import _


class Budget:

    def __init__(self, catalog: Catalog, host: Host):
        self.catalog, self.host = catalog, host

    @staticmethod
    def estimate(c: Component, state: dict) -> Optional[Dict[str, float]]:
        """{"vram_gb", "ram_gb"} de un componente planeado; None si no se sabe (p. ej. un modelo fuera de la lista)."""
        runtime, params = state.get("runtime", {}), state["params"]
        device = runtime.get("device", "cpu")
        models = c.profile(runtime.get("variant"))["models"]
        entry = models.get(params.get("model"), {}).get(device) if models else c.resources.get(device)
        if entry is None:
            return None
        # Caché del contexto: crece con los tokens por petición y las peticiones simultáneas
        extra = entry.get("kv_gb_per_1k", 0) * float(params.get("context", 0)) / 1000 * float(params.get("slots", 1))
        # scale: GB por unidad de unas opciones (p. ej. por cada worker × ocr_workers)
        for term in entry.get("scale", []):
            extra += term["gb"] * math.prod(float(params[p]) for p in term["by"])
        return {"vram_gb": round(entry.get("vram_gb", 0) + (extra if device == "gpu" else 0), 1),
                "ram_gb": round(entry.get("ram_gb", 0) + (extra if device == "cpu" else 0), 1)}

    def report(self, components: Dict[str, dict]) -> Tuple[List[tuple], List[str]]:
        """Filas (componente, dispositivo, estimación) y avisos: memoria desconocida o que no entra en lo libre.

        ponytail: compara con lo libre ahora; al actualizar un despliegue que ya corre, su propio uso cuenta como
        ocupado y el aviso puede sobrar."""
        rows, warnings, vram, ram = [], [], {}, 0.0
        for name, state in components.items():
            runtime = state.get("runtime", {})
            device = runtime.get("device", "cpu")
            where = f"gpu {state['params'].get('gpu_id', '0')}" if device == "gpu" else "cpu"
            est = self.estimate(self.catalog.get(name), state)
            rows.append((name, where, est))
            if est is None:
                warnings.append(_("{name}: memoria desconocida (modelo {model!r} fuera de la lista)", name=name,
                                  model=state["params"].get("model")))
                continue
            ram += est["ram_gb"]
            if device == "gpu":
                vram[state["params"]["gpu_id"]] = vram.get(state["params"]["gpu_id"], 0) + est["vram_gb"]
        for gpu in self.host.gpus:
            if vram.get(gpu.index, 0) > gpu.vram_free_gb:
                warnings.append(_("GPU {index}: se necesitan ~{need:.1f} GB de VRAM y hay {free:.1f} GB libres",
                                  index=gpu.index, need=vram[gpu.index], free=gpu.vram_free_gb))
        if ram > self.host.ram_free_gb:
            warnings.append(_("RAM: se necesitan ~{need:.1f} GB y hay {free:.1f} GB libres", need=ram, free=self.host.ram_free_gb))
        rows.append(("total", "", {"vram_gb": round(sum(vram.values()), 1), "ram_gb": round(ram, 1)}))
        return rows, warnings

    def describe(self, components: Dict[str, dict]) -> Tuple[List[dict], List[str]]:
        """report() con los detalles de cada componente (para la CLI y la API): dónde corre, opción de la variante,
        imagen, modelo y memoria."""
        rows, warnings = self.report(components)
        described = []
        for name, where, est in rows:
            state = components.get(name, {})
            runtime, params = state.get("runtime", {}), state.get("params", {})
            variant = runtime.get("variant")
            described.append({
                "name": name, "where": where, "memory": est, "image": runtime.get("image"),
                "variant": variant and _(self.catalog.get(name).variant["options"][variant].get("title", variant)),
                "model": params.get("model"), "mem_limit_gb": runtime.get("mem_limit_gb"),
                "cpus": runtime.get("cpus")})
        return described, warnings
