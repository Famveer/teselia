from typing import Dict, List, Optional


class RankFusion:
    """Reciprocal Rank Fusion: une las listas de varios buscadores en una sola, por posición (no por puntuación,
    que no son comparables entre buscadores):

        rrf_score(fragmento) = Σ peso_buscador / (k + posición + 1)

    Un fragmento que aparece arriba en varias listas sube; uno que solo encuentra un buscador también entra."""

    def __init__(self, k: int = 60, weights: Optional[List[float]] = None):
        self.k, self.weights = k, weights

    def fuse(self, ranked_lists: List[List[Dict]], names: Optional[List[str]] = None) -> List[Dict]:
        """Fragmentos únicos (por id) de mejor a peor, con rrf_score y retrievers (qué buscadores lo encontraron)."""
        weights = self.weights or [1.0] * len(ranked_lists)
        if len(weights) != len(ranked_lists):
            raise ValueError(f"{len(weights)} pesos para {len(ranked_lists)} buscadores (RAG_RETRIEVER_WEIGHTS)")
        names = names or [str(i) for i in range(len(ranked_lists))]
        fused: Dict[str, Dict] = {}
        for weight, name, ranked in zip(weights, names, ranked_lists):
            for position, row in enumerate(ranked):
                key = str(row["id"])
                entry = fused.setdefault(key, {**row, "rrf_score": 0.0, "retrievers": []})
                entry["rrf_score"] += weight / (self.k + position + 1)
                entry["retrievers"].append(name)
        return sorted(fused.values(), key=lambda r: r["rrf_score"], reverse=True)
