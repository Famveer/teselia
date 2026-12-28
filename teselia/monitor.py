"""Monitoreo de un despliegue: el uso de ahora de cada servicio (lo mide el driver) frente a su estimación y su límite,
con avisos. Lo usan make status (teselia status) y la API (/api/deployments/<nombre>/metrics, el panel de la UI).

ponytail: solo el momento actual, sin historial; Prometheus y Grafana si hacen falta gráficos en el tiempo.
"""
from typing import Dict, List

from teselia.budget import Budget
from teselia.catalog import Catalog
from teselia.config import Settings
from teselia.deployment import Deployment

FIELDS = ("state", "health", "cpu", "ram_gb", "limit_gb", "vram_gb", "restarts", "oom")


class Monitor:

    def __init__(self, catalog: Catalog, settings: Settings):
        self.catalog, self.settings = catalog, settings

    def usage(self, deployment: Deployment, metrics: Dict[tuple, dict]) -> Dict[str, List]:
        """{"services": [servicio, componente, estimación (en el servicio principal) y lo de FIELDS], "warnings": [...]}.
        metrics: lo de DockerDriver.metrics()."""
        services, warnings, used = [], [], {}
        for service, component in deployment.services().items():
            m = metrics.get((deployment.project, service))
            estimate = (Budget.estimate(self.catalog.get(component), deployment.components[component])
                        if service == component else None)
            services.append({"service": service, "component": component, "estimate": estimate,
                             **({k: m[k] for k in FIELDS} if m else {k: None for k in FIELDS})})
            if not m:
                continue
            if m["oom"]:
                warnings.append(f"{service}: Docker lo mató por pasar su límite de RAM ({m['limit_gb']:.1f} GB); "
                                f"súbelo con {component}.mem_limit")
            elif m["restarts"]:
                warnings.append(f"{service}: se reinició {m['restarts']} vez/veces")
            if m["ram_gb"] and m["limit_gb"] and m["ram_gb"] >= m["limit_gb"] * self.settings.monitor_limit_pct / 100:
                warnings.append(f"{service}: RAM al {m['ram_gb'] / m['limit_gb']:.0%} de su límite "
                                f"({m['ram_gb']:.1f} de {m['limit_gb']:.1f} GB): al llegar, Docker lo reinicia")
            total = used.setdefault(component, {"ram_gb": 0.0, "vram_gb": 0.0})
            for key in total:
                total[key] += m[key] or 0.0
        # Por componente (suma de sus servicios) frente a lo estimado en el plan
        for component, total in used.items():
            estimate = Budget.estimate(self.catalog.get(component), deployment.components[component])
            for key, label in (("ram_gb", "RAM"), ("vram_gb", "VRAM")):
                if estimate and estimate[key] and total[key] > estimate[key] * (1 + self.settings.monitor_margin):
                    warnings.append(f"{component}: usa {total[key]:.1f} GB de {label}, se estimaron "
                                    f"{estimate[key]:.1f}")
        return {"services": services, "warnings": warnings}

