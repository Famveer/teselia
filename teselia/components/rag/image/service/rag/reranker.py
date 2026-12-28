from typing import Dict, List


class TeiReranker:
    """Reordena candidatos ya fusionados leyendo pregunta y fragmento juntos (más preciso que la similitud de
    vectores, pero más lento: solo se aplica a los top_k mejores), con el cross-encoder del componente reranker
    (TEI, RerankerClient). La puntuación no se normaliza respecto de los demás candidatos (min-max, softmax):
    se mantiene absoluta para que RAG_MIN_RERANK_SCORE signifique lo mismo en cada pregunta y sirva para decidir
    "no hay información"."""

    def __init__(self, client, top_k: int):
        self.client, self.top_k = client, top_k

    def rerank(self, query: str, candidates: List[Dict]) -> List[Dict]:
        """Los top_k primeros candidatos con rerank_score (0-1), de mayor a menor."""
        pool = candidates[:self.top_k]
        scores = self.score(query, [f"{c['title']}\n{c['content']}" for c in pool])
        reranked = [{**c, "rerank_score": float(s)} for c, s in zip(pool, scores)]
        return sorted(reranked, key=lambda c: c["rerank_score"], reverse=True)

    def score(self, query: str, texts: List[str]) -> List[float]:
        return self.client.rerank(query, texts)
