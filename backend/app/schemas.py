from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class AnalysisRequest(BaseModel):
    query: str = Field(min_length=3)
    include_external_data: bool = False


class AnalysisPlan(BaseModel):
    goal: str
    analysis_scene: str
    metric: str
    group_bys: list[str] = Field(default_factory=list)
    filters: dict[str, Any] = Field(default_factory=dict)
    start_date: date | None = None
    end_date: date | None = None
    chart_preference: str | None = None
    top_k: int | None = None
    compare_to: str | None = None
    needs_external_data: bool = False
    business_terms: list[str] = Field(default_factory=list)


class ChartArtifact(BaseModel):
    query_name: str
    title: str
    spec: dict[str, Any]
    spec_path: str
    image_path: str | None = None


class QueryArtifact(BaseModel):
    name: str
    title: str
    sql_text: str
    sql_explain: str | None = None
    row_count: int
    exec_ms: int
    columns: list[str] = Field(default_factory=list)
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    dataset_path: str | None = None


class ExternalDatasetArtifact(BaseModel):
    name: str
    title: str
    source: str
    row_count: int
    dataset_path: str | None = None
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExternalContextPayload(BaseModel):
    enabled: bool = False
    summary: list[str] = Field(default_factory=list)
    datasets: list[ExternalDatasetArtifact] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SummaryPayload(BaseModel):
    key_findings: list[str]
    structured_points: list[str]
    recommendations: list[str]


class AnalysisResponse(BaseModel):
    session_code: str
    status: str
    plan: AnalysisPlan
    summary: SummaryPayload
    queries: list[QueryArtifact] = Field(default_factory=list)
    charts: list[ChartArtifact]
    external_context: ExternalContextPayload = Field(default_factory=ExternalContextPayload)
    report_paths: dict[str, str]


class SessionBundleResponse(BaseModel):
    session_code: str
    status: str
    user_query: str
    normalized_query: str | None = None
    analysis_plan: dict[str, Any] | None = None
    summary_text: str | None = None
    sql_runs: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    reports: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[dict[str, Any]] = Field(default_factory=list)
