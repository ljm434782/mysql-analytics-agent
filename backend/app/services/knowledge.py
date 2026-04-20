from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.app.config import Settings


@dataclass
class KnowledgeHit:
    score: float
    payload: dict[str, Any]


class KnowledgeService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.payload = self._load_payload(settings.knowledge_base_path)
        self.documents = self.payload.get("documents", [])
        texts = [doc["text"] for doc in self.documents] or [""]
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2))
        self.matrix = self.vectorizer.fit_transform(texts)

    @staticmethod
    def _load_payload(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    def search_knowledge(self, query: str, top_k: int = 4) -> list[KnowledgeHit]:
        if not self.documents:
            return []
        query_vector = self.vectorizer.transform([query])
        scores = cosine_similarity(query_vector, self.matrix).flatten()
        top_indices = scores.argsort()[::-1][:top_k]
        return [KnowledgeHit(score=float(scores[idx]), payload=self.documents[idx]) for idx in top_indices]

    def resolve_business_term(self, term: str) -> dict[str, Any] | None:
        normalized = term.strip().lower()
        for item in self.payload.get("business_terms", []):
            if item["term"].lower() == normalized:
                return item
        return None

    def get_metric_definition(self, metric_name: str) -> dict[str, Any] | None:
        normalized = metric_name.strip().lower()
        for metric in self.payload.get("metrics", []):
            aliases = [alias.lower() for alias in metric.get("aliases", [])]
            if metric["name"].lower() == normalized or normalized in aliases:
                return metric
        return None

    def get_report_template(self, scene: str) -> dict[str, Any]:
        for template in self.payload.get("report_templates", []):
            if template["scene"] == scene:
                return template
        for template in self.payload.get("report_templates", []):
            if template["scene"] == "default":
                return template
        return {"scene": "default", "title_pattern": "分析报告", "sections": []}

    def resolve_metric(self, query: str) -> str:
        lowered = query.lower()
        for metric in self.payload.get("metrics", []):
            aliases = [alias.lower() for alias in metric.get("aliases", [])]
            if metric["name"].lower() in lowered or any(alias in lowered for alias in aliases):
                return metric["name"]
        return "revenue"

    def resolve_dimensions(self, query: str) -> list[str]:
        lowered = query.lower()
        resolved: list[str] = []
        for item in self.payload.get("dimensions", []):
            aliases = [alias.lower() for alias in item.get("aliases", [])]
            if item["name"].lower() in lowered or any(alias in lowered for alias in aliases):
                resolved.append(item["name"])
        return resolved

    def list_metrics(self) -> list[dict[str, Any]]:
        return self.payload.get("metrics", [])

    def list_dimensions(self) -> list[dict[str, Any]]:
        return self.payload.get("dimensions", [])

