"""Hardware de la máquina donde se despliega."""
import subprocess
from functools import lru_cache
from typing import Dict


class Hardware:

    @staticmethod
    @lru_cache(maxsize=1)
    def gpus() -> Dict[str, str]:
        """GPUs NVIDIA: índice → compute capability sin punto ("86" = 8.6). Vacío si no hay o nvidia-smi falla."""
        try:
            result = subprocess.run(["nvidia-smi", "--query-gpu=index,compute_cap", "--format=csv,noheader"],
                                    capture_output=True, text=True, timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return {}
        if result.returncode != 0:
            return {}
        rows = (line.split(",") for line in result.stdout.splitlines() if line.count(",") == 1)
        return {index.strip(): cap.strip().replace(".", "") for index, cap in rows}
