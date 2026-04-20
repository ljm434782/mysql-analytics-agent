from __future__ import annotations

from typing import Any, TypedDict

import pandas as pd
from langgraph.graph import END, START, StateGraph

from backend.app.schemas import (
    AnalysisPlan,
    AnalysisResponse,
    ChartArtifact,
    ExternalContextPayload,
    QueryArtifact,
    SummaryPayload,
)


class WorkflowState(TypedDict, total=False):
    query: str
    include_external_data: bool
    session_code: str
    normalized_query: str
    plan: dict[str, Any]
    context: list[dict[str, Any]]
    external_context: dict[str, Any]
    query_specs: list[dict[str, Any]]
    query_results: list[dict[str, Any]]
    findings: dict[str, Any]
    charts: list[dict[str, Any]]
    report_paths: dict[str, str]


class AnalyticsWorkflow:
    def __init__(self, runtime: Any) -> None:
        self.runtime = runtime
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(WorkflowState)
        graph.add_node("intake", self._intake)
        graph.add_node("retrieve_context", self._retrieve_context)
        graph.add_node("plan_analysis", self._plan_analysis)
        graph.add_node("fetch_external_data", self._fetch_external_data)
        graph.add_node("build_queries", self._build_queries)
        graph.add_node("run_queries", self._run_queries)
        graph.add_node("analyze_data", self._analyze_data)
        graph.add_node("build_charts", self._build_charts)
        graph.add_node("write_report", self._write_report)

        graph.add_edge(START, "intake")
        graph.add_edge("intake", "retrieve_context")
        graph.add_edge("retrieve_context", "plan_analysis")
        graph.add_edge("plan_analysis", "fetch_external_data")
        graph.add_edge("fetch_external_data", "build_queries")
        graph.add_edge("build_queries", "run_queries")
        graph.add_edge("run_queries", "analyze_data")
        graph.add_edge("analyze_data", "build_charts")
        graph.add_edge("build_charts", "write_report")
        graph.add_edge("write_report", END)
        return graph.compile()

    def run(self, query: str, include_external_data: bool) -> dict[str, Any]:
        state = self.graph.invoke({"query": query, "include_external_data": include_external_data})
        plan = AnalysisPlan.model_validate(state["plan"])
        charts = [ChartArtifact.model_validate(item) for item in state.get("charts", [])]
        queries = [QueryArtifact.model_validate(item) for item in state.get("query_results", [])]
        external_context = ExternalContextPayload.model_validate(state.get("external_context", {}))
        response = AnalysisResponse(
            session_code=state["session_code"],
            status="completed",
            plan=plan,
            summary=SummaryPayload(**state["findings"]),
            queries=queries,
            charts=charts,
            external_context=external_context,
            report_paths=state["report_paths"],
        )
        return response.model_dump(mode="json")

    def _intake(self, state: WorkflowState) -> WorkflowState:
        normalized_query = state["query"].strip()
        session_code = self.runtime.database.create_session(state["query"], normalized_query)
        self.runtime.database.log_event(
            session_code,
            "intake",
            "query_received",
            input_snapshot={"query": state["query"], "include_external_data": state["include_external_data"]},
            output_snapshot={"normalized_query": normalized_query},
        )
        return {
            "session_code": session_code,
            "normalized_query": normalized_query,
        }

    def _retrieve_context(self, state: WorkflowState) -> WorkflowState:
        hits = self.runtime.knowledge.search_knowledge(state["normalized_query"])
        payload = [item.payload | {"score": item.score} for item in hits]
        self.runtime.database.log_event(
            state["session_code"],
            "semantic_rag",
            "knowledge_retrieved",
            input_snapshot={"query": state["normalized_query"]},
            output_snapshot=payload,
        )
        return {"context": payload}

    def _plan_analysis(self, state: WorkflowState) -> WorkflowState:
        plan = self.runtime.planning.build_plan(state["normalized_query"])
        plan_payload = plan.model_dump(mode="json")
        self.runtime.database.update_session(
            state["session_code"],
            analysis_plan=plan_payload,
        )
        self.runtime.database.log_event(
            state["session_code"],
            "planner",
            "analysis_plan_created",
            input_snapshot={"query": state["normalized_query"], "context": state["context"]},
            output_snapshot=plan_payload,
        )
        return {"plan": plan_payload}

    def _fetch_external_data(self, state: WorkflowState) -> WorkflowState:
        external_context = self.runtime.external.collect_context(
            state["normalized_query"],
            state["plan"],
            state["include_external_data"],
        )
        for dataset in external_context.get("datasets", []):
            rows = dataset.get("rows") or []
            if not rows:
                dataset["preview_rows"] = dataset.get("preview_rows", [])
                continue
            frame = pd.DataFrame(rows)
            dataset_path = self._save_dataset_artifact(
                state["session_code"],
                frame,
                dataset["name"],
                artifact_type="external_dataset",
                metadata={
                    "title": dataset["title"],
                    "source": dataset["source"],
                },
            )
            dataset["dataset_path"] = dataset_path
            dataset["preview_rows"] = frame.head(5).to_dict(orient="records")

        self.runtime.database.log_event(
            state["session_code"],
            "external_data_agent",
            "external_context_built",
            input_snapshot={"enabled": state["include_external_data"]},
            output_snapshot={
                "summary": external_context.get("summary", []),
                "warnings": external_context.get("warnings", []),
                "datasets": [
                    {
                        "name": item["name"],
                        "title": item["title"],
                        "row_count": item["row_count"],
                        "dataset_path": item.get("dataset_path"),
                    }
                    for item in external_context.get("datasets", [])
                ],
            },
        )
        return {"external_context": external_context}

    def _build_queries(self, state: WorkflowState) -> WorkflowState:
        plan = AnalysisPlan.model_validate(state["plan"])
        query_specs = self.runtime.sql_agent.build_query_specs(plan, state.get("external_context", {}))
        self.runtime.database.log_event(
            state["session_code"],
            "sql_agent",
            "query_specs_built",
            input_snapshot={"plan": plan.model_dump(mode="json")},
            output_snapshot=query_specs,
        )
        return {"query_specs": query_specs}

    def _run_queries(self, state: WorkflowState) -> WorkflowState:
        query_results: list[dict[str, Any]] = []
        for query_spec in state["query_specs"]:
            try:
                preview = self.runtime.database.preview_sql(query_spec["sql_text"])
                if not preview["safe"]:
                    raise ValueError("; ".join(preview["issues"]))
                frame, explain_output, elapsed_ms = self.runtime.database.run_readonly_sql(query_spec["sql_text"])
                if query_spec["name"] == "main_query" and frame.empty and self.runtime.settings.analyst_use_llm:
                    plan = AnalysisPlan.model_validate(state["plan"])
                    repaired_sql = self.runtime.sql_agent.repair_sql_from_error(
                        plan,
                        query_spec["sql_text"],
                        "Query returned zero rows. Rebuild it using business value filters, paid orders, and valid MySQL syntax.",
                    )
                    frame, explain_output, elapsed_ms = self.runtime.database.run_readonly_sql(repaired_sql)
                    query_spec["sql_text"] = repaired_sql
                frame = self._normalize_query_frame(query_spec["name"], frame)
                self.runtime.database.save_sql_run(
                    state["session_code"],
                    query_spec["name"],
                    query_spec["sql_text"],
                    sql_explain=explain_output,
                    row_count=len(frame),
                    exec_ms=elapsed_ms,
                    status="success",
                )
                dataset_path = self._save_dataset_artifact(
                    state["session_code"],
                    frame,
                    query_spec["name"],
                    artifact_type="dataset",
                    metadata={"title": query_spec["title"], "row_count": len(frame)},
                )
                query_results.append(
                    {
                        "name": query_spec["name"],
                        "title": query_spec["title"],
                        "sql_text": query_spec["sql_text"],
                        "sql_explain": explain_output,
                        "row_count": len(frame),
                        "exec_ms": elapsed_ms,
                        "columns": frame.columns.tolist(),
                        "preview_rows": frame.head(8).to_dict(orient="records"),
                        "dataset_path": dataset_path,
                        "chart_hint": query_spec.get("chart_hint"),
                        "frame": frame,
                    }
                )
            except Exception as exc:
                repaired = False
                if query_spec["name"] == "main_query" and self.runtime.settings.analyst_use_llm:
                    try:
                        plan = AnalysisPlan.model_validate(state["plan"])
                        repaired_sql = self.runtime.sql_agent.repair_sql_from_error(plan, query_spec["sql_text"], str(exc))
                        frame, explain_output, elapsed_ms = self.runtime.database.run_readonly_sql(repaired_sql)
                        frame = self._normalize_query_frame(query_spec["name"], frame)
                        query_spec["sql_text"] = repaired_sql
                        self.runtime.database.save_sql_run(
                            state["session_code"],
                            f"{query_spec['name']}_repair",
                            repaired_sql,
                            sql_explain=explain_output,
                            row_count=len(frame),
                            exec_ms=elapsed_ms,
                            status="success",
                        )
                        dataset_path = self._save_dataset_artifact(
                            state["session_code"],
                            frame,
                            query_spec["name"],
                            artifact_type="dataset",
                            metadata={"title": query_spec["title"], "row_count": len(frame)},
                        )
                        query_results.append(
                            {
                                "name": query_spec["name"],
                                "title": query_spec["title"],
                                "sql_text": repaired_sql,
                                "sql_explain": explain_output,
                                "row_count": len(frame),
                                "exec_ms": elapsed_ms,
                                "columns": frame.columns.tolist(),
                                "preview_rows": frame.head(8).to_dict(orient="records"),
                                "dataset_path": dataset_path,
                                "chart_hint": query_spec.get("chart_hint"),
                                "frame": frame,
                            }
                        )
                        repaired = True
                    except Exception as repair_exc:
                        exc = repair_exc

                if repaired:
                    continue

                self.runtime.database.save_sql_run(
                    state["session_code"],
                    query_spec["name"],
                    query_spec["sql_text"],
                    sql_explain=None,
                    row_count=0,
                    exec_ms=0,
                    status="error",
                    error_message=str(exc),
                )
                self.runtime.database.log_event(
                    state["session_code"],
                    "mysql_runner",
                    f"{query_spec['name']}_failed",
                    input_snapshot={"sql_text": query_spec["sql_text"]},
                    output_snapshot={"error": str(exc)},
                    status="error",
                )
                if query_spec["name"] == "main_query":
                    raise

        self.runtime.database.log_event(
            state["session_code"],
            "mysql_runner",
            "queries_executed",
            input_snapshot={"query_count": len(state["query_specs"])},
            output_snapshot=[
                {
                    "name": item["name"],
                    "row_count": item["row_count"],
                    "exec_ms": item["exec_ms"],
                }
                for item in query_results
            ],
        )
        return {"query_results": query_results}

    def _normalize_query_frame(self, query_name: str, frame: pd.DataFrame) -> pd.DataFrame:
        normalized = frame.copy()
        rename_map: dict[str, str] = {}
        columns_lower = {column.lower(): column for column in normalized.columns}

        if query_name == "main_query":
            if "metric_value" not in normalized.columns:
                preferred = [
                    "metric_value",
                    "revenue",
                    "units_sold",
                    "order_count",
                    "avg_order_value",
                    "sales",
                    "value",
                ]
                chosen = next((columns_lower[name] for name in preferred if name in columns_lower), None)
                if not chosen:
                    numeric_columns = [
                        column
                        for column in normalized.columns
                        if pd.api.types.is_numeric_dtype(normalized[column])
                    ]
                    if numeric_columns:
                        chosen = numeric_columns[-1]
                if chosen and chosen != "metric_value":
                    rename_map[chosen] = "metric_value"

            if "month" not in normalized.columns:
                chosen = next((column for column in normalized.columns if "month" in column.lower()), None)
                if chosen:
                    rename_map[chosen] = "month"
            if "day" not in normalized.columns:
                chosen = next(
                    (column for column in normalized.columns if column.lower() in {"day", "date", "order_date"} or "day" in column.lower()),
                    None,
                )
                if chosen:
                    rename_map[chosen] = "day"

        if rename_map:
            normalized = normalized.rename(columns=rename_map)
        return normalized

    def _analyze_data(self, state: WorkflowState) -> WorkflowState:
        plan = AnalysisPlan.model_validate(state["plan"])
        query_map = {item["name"]: item["frame"] for item in state["query_results"] if "frame" in item}
        main_frame = query_map.get("main_query", pd.DataFrame())
        breakdowns = {
            key.replace("_breakdown", ""): value
            for key, value in query_map.items()
            if key.endswith("_breakdown")
        }
        findings = self.runtime.analytics.summarize(
            plan,
            main_frame,
            breakdowns=breakdowns,
            external_context=state.get("external_context", {}),
            query_results=state["query_results"],
        )
        summary_text = "\n".join(findings["key_findings"])
        self.runtime.database.update_session(
            state["session_code"],
            status="analyzed",
            summary_text=summary_text,
        )
        self.runtime.database.log_event(
            state["session_code"],
            "analysis_agent",
            "findings_generated",
            input_snapshot={"query_count": len(state["query_results"])},
            output_snapshot=findings,
        )
        return {"findings": findings}

    def _build_charts(self, state: WorkflowState) -> WorkflowState:
        plan = AnalysisPlan.model_validate(state["plan"])
        charts = self.runtime.charts.build_charts(state["session_code"], plan, state["query_results"])
        payload = [chart.model_dump(mode="json") for chart in charts]
        self.runtime.database.log_event(
            state["session_code"],
            "visualization_agent",
            "charts_built",
            input_snapshot={"plan": plan.model_dump(mode="json")},
            output_snapshot=payload,
        )
        return {"charts": payload}

    def _write_report(self, state: WorkflowState) -> WorkflowState:
        plan = AnalysisPlan.model_validate(state["plan"])
        sql_runs = self.runtime.database.get_session_bundle(state["session_code"])["sql_runs"]
        charts = [ChartArtifact.model_validate(item) for item in state["charts"]]
        report_paths = self.runtime.reporting.build_report(
            state["session_code"],
            plan,
            state["findings"],
            charts,
            sql_runs,
            state["query_results"],
            state.get("external_context", {}),
        )
        self.runtime.database.update_session(state["session_code"], status="completed")
        self.runtime.database.log_event(
            state["session_code"],
            "report_agent",
            "report_generated",
            input_snapshot={"findings": state["findings"]},
            output_snapshot=report_paths,
        )
        return {"report_paths": report_paths}

    def _save_dataset_artifact(
        self,
        session_code: str,
        frame: pd.DataFrame,
        base_name: str,
        *,
        artifact_type: str,
        metadata: dict[str, Any],
    ) -> str:
        session_dir = self.runtime.settings.artifacts_dir / session_code
        datasets_dir = session_dir / "datasets"
        datasets_dir.mkdir(parents=True, exist_ok=True)
        file_path = datasets_dir / f"{base_name}.csv"
        frame.to_csv(file_path, index=False, encoding="utf-8-sig")
        relative_path = str(file_path.relative_to(self.runtime.settings.artifacts_dir.parent))
        self.runtime.database.save_artifact(
            session_code,
            artifact_type=artifact_type,
            artifact_path=relative_path,
            artifact_format="csv",
            metadata=metadata,
        )
        return f"/artifacts/{session_code}/datasets/{base_name}.csv"
