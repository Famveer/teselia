"""Hardware de la máquina donde se despliega: CPU, RAM y GPUs NVIDIA (nvidia-smi)."""
import os
import re
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class GPU:
    index: str
    name: str
    vram_total_gb: float
    vram_free_gb: float
    compute_cap: str          # sin punto: "86" = 8.6 (arquitectura: elige la imagen)


@dataclass
class Host:
    cpu: str
    cpus: int
    ram_total_gb: float
    ram_free_gb: float
    driver: Optional[str] = None      # versión del driver NVIDIA
    cuda: Optional[str] = None        # CUDA máximo que soporta el driver ("12.4")
    gpus: List[GPU] = field(default_factory=list)


class Hardware:

    @staticmethod
    @lru_cache(maxsize=1)
    def detect() -> Host:
        host = Host(cpu=Hardware._cpu_model(), cpus=os.cpu_count() or 1, **Hardware._ram())
        try:
            query = subprocess.run(["nvidia-smi", "--format=csv,noheader,nounits",
                                    "--query-gpu=index,name,memory.total,memory.free,driver_version,compute_cap"],
                                   capture_output=True, text=True, timeout=10)
            summary = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return host
        if query.returncode != 0:
            return host
        for line in query.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) != 6:
                continue
            index, name, total, free, host.driver, cap = parts
            host.gpus.append(GPU(index, name, round(int(total) / 1024, 1), round(int(free) / 1024, 1),
                                 cap.replace(".", "")))
        found = re.search(r"CUDA Version:\s*([\d.]+)", summary.stdout)
        host.cuda = found.group(1) if found else None
        return host

    @staticmethod
    def gpus() -> Dict[str, str]:
        """GPUs: índice → compute capability ("86"). Vacío si no hay o nvidia-smi falla."""
        return {g.index: g.compute_cap for g in Hardware.detect().gpus}

    @staticmethod
    def _ram() -> Dict[str, float]:
        info = {}
        meminfo = Path("/proc/meminfo")
        for line in meminfo.read_text().splitlines() if meminfo.is_file() else []:
            key, _, value = line.partition(":")
            info[key] = int(value.split()[0]) / 1024 / 1024   # kB → GB
        return {"ram_total_gb": round(info.get("MemTotal", 0), 1), "ram_free_gb": round(info.get("MemAvailable", 0), 1)}

    @staticmethod
    def _cpu_model() -> str:
        cpuinfo = Path("/proc/cpuinfo")
        for line in cpuinfo.read_text().splitlines() if cpuinfo.is_file() else []:
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
        return "desconocida"
