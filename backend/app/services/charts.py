from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd

from backend.app.config import Settings
from backend.app.schemas import AnalysisPlan, ChartArtifact
from backend.app.services.database import DatabaseService


matplotlib.use("Agg")
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


class ChartService:
    def __init__(self, settings: Settings, database: DatabaseService) -> None:
        self.settings = settings
        self.database = database

    def build_charts(
        self,
        session_code: str,
        plan: AnalysisPlan,
        query_results: list[dict[str, Any]],
    ) -> list[ChartArtifact]:
        session_dir = self.settings.artifacts_dir / session_code
        charts_dir = session_dir / "charts"
        charts_dir.mkdir(parents=True, exist_ok=True)

        charts: list[ChartArtifact] = []
        for index, query_result in enumerate(query_results, start=1):
            frame = query_result.get("frame")
            if frame is None or frame.empty:
                continue

            chart_name = query_result["name"]
            title = query_result["title"]
            spec = self._build_echarts_spec(plan, query_result, frame)

            spec_filename = f"{index:02d}_{chart_name}.json"
            image_filename = f"{index:02d}_{chart_name}.png"
            spec_path = charts_dir / spec_filename
            image_path = charts_dir / image_filename
            spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            self._render_matplotlib(query_result, frame, title, image_path)

            self.database.save_artifact(
                session_code,
                artifact_type="chart_spec",
                artifact_path=str(spec_path.relative_to(self.settings.artifacts_dir.parent)),
                artifact_format="json",
                metadata={"title": title, "query_name": chart_name},
            )
            self.database.save_artifact(
                session_code,
                artifact_type="chart_image",
                artifact_path=str(image_path.relative_to(self.settings.artifacts_dir.parent)),
                artifact_format="png",
                metadata={"title": title, "query_name": chart_name},
            )

            charts.append(
                ChartArtifact(
                    query_name=chart_name,
                    title=title,
                    spec=spec,
                    spec_path=f"/artifacts/{session_code}/charts/{spec_filename}",
                    image_path=f"/artifacts/{session_code}/charts/{image_filename}",
                )
            )
        return charts

    def _build_echarts_spec(
        self,
        plan: AnalysisPlan,
        query_result: dict[str, Any],
        frame: pd.DataFrame,
    ) -> dict[str, Any]:
        chart_hint = query_result.get("chart_hint")

        if chart_hint == "weather" and {"day", "temperature_mean", "precipitation_sum"} <= set(frame.columns):
            data = frame.copy()
            return {
                "tooltip": {"trigger": "axis"},
                "legend": {"top": 10, "left": "center"},
                "grid": {"left": 56, "right": 56, "top": 68, "bottom": 44, "containLabel": True},
                "xAxis": {
                    "type": "category",
                    "data": data["day"].astype(str).tolist(),
                    "axisLabel": {"hideOverlap": True},
                },
                "yAxis": [
                    {"type": "value", "name": "均温"},
                    {"type": "value", "name": "降水"},
                ],
                "series": [
                    {
                        "name": "均温",
                        "type": "line",
                        "smooth": True,
                        "data": pd.to_numeric(data["temperature_mean"], errors="coerce").fillna(0).round(2).tolist(),
                        "itemStyle": {"color": "#0f766e"},
                    },
                    {
                        "name": "降水",
                        "type": "bar",
                        "yAxisIndex": 1,
                        "data": pd.to_numeric(data["precipitation_sum"], errors="coerce").fillna(0).round(2).tolist(),
                        "itemStyle": {"color": "#b45309"},
                    },
                ],
            }

        if chart_hint == "delta_compare" and {"dimension_value", "current_value", "previous_value", "delta_value"} <= set(frame.columns):
            data = frame.copy()
            return {
                "tooltip": {"trigger": "axis"},
                "legend": {"top": 10, "left": "center"},
                "grid": {"left": 56, "right": 56, "top": 68, "bottom": 44, "containLabel": True},
                "xAxis": {
                    "type": "category",
                    "data": data["dimension_value"].astype(str).tolist(),
                    "axisLabel": {"hideOverlap": True, "interval": 0, "rotate": 18},
                },
                "yAxis": [
                    {"type": "value", "name": "本期/上期"},
                    {"type": "value", "name": "变化值"},
                ],
                "series": [
                    {
                        "name": "本期",
                        "type": "bar",
                        "data": pd.to_numeric(data["current_value"], errors="coerce").fillna(0).round(2).tolist(),
                        "itemStyle": {"color": "#0f766e"},
                    },
                    {
                        "name": "上期",
                        "type": "bar",
                        "data": pd.to_numeric(data["previous_value"], errors="coerce").fillna(0).round(2).tolist(),
                        "itemStyle": {"color": "#b45309"},
                    },
                    {
                        "name": "变化值",
                        "type": "line",
                        "smooth": True,
                        "yAxisIndex": 1,
                        "data": pd.to_numeric(data["delta_value"], errors="coerce").fillna(0).round(2).tolist(),
                        "itemStyle": {"color": "#7c3aed"},
                    },
                ],
            }

        if {"day", "rate_value"} <= set(frame.columns):
            data = frame.copy()
            return {
                "tooltip": {"trigger": "axis"},
                "grid": {"left": 56, "right": 32, "top": 28, "bottom": 44, "containLabel": True},
                "xAxis": {
                    "type": "category",
                    "data": data["day"].astype(str).tolist(),
                    "axisLabel": {"hideOverlap": True},
                },
                "yAxis": {"type": "value"},
                "series": [
                    {
                        "name": "汇率",
                        "type": "line",
                        "smooth": True,
                        "data": pd.to_numeric(data["rate_value"], errors="coerce").fillna(0).round(4).tolist(),
                        "itemStyle": {"color": "#0f766e"},
                    }
                ],
            }

        data = frame.copy()
        dimension_cols = [column for column in data.columns if column != "metric_value"]
        x_axis = dimension_cols[0] if dimension_cols else "metric_value"
        if x_axis == "metric_value":
            data = data.assign(metric_label=["total"])
            x_axis = "metric_label"
        chart_type = "line" if x_axis in {"month", "day"} or query_result.get("chart_hint") == "line" else "bar"
        return {
            "tooltip": {"trigger": "axis"},
            "grid": {"left": 56, "right": 32, "top": 28, "bottom": 44, "containLabel": True},
            "xAxis": {
                "type": "category",
                "data": data[x_axis].astype(str).tolist(),
                "axisLabel": {"hideOverlap": True, "rotate": 0 if x_axis in {"month", "day"} else 18},
            },
            "yAxis": {"type": "value"},
            "series": [
                {
                    "name": "指标值",
                    "type": chart_type,
                    "smooth": chart_type == "line",
                    "data": pd.to_numeric(data["metric_value"], errors="coerce").fillna(0).round(2).tolist(),
                    "itemStyle": {"color": "#0f766e"},
                }
            ],
        }

    def _render_matplotlib(
        self,
        query_result: dict[str, Any],
        frame: pd.DataFrame,
        title: str,
        output_path: Path,
    ) -> None:
        chart_hint = query_result.get("chart_hint")
        data = frame.copy()
        plt.figure(figsize=(10, 4.8))

        if chart_hint == "weather" and {"day", "temperature_mean", "precipitation_sum"} <= set(data.columns):
            ax = plt.gca()
            ax.plot(data["day"].astype(str), data["temperature_mean"], color="#0f766e", linewidth=2.2)
            ax.set_ylabel("Temp")
            ax2 = ax.twinx()
            ax2.bar(data["day"].astype(str), data["precipitation_sum"], alpha=0.35, color="#b45309")
            ax2.set_ylabel("Rain")
        elif chart_hint == "delta_compare" and {"dimension_value", "current_value", "previous_value"} <= set(data.columns):
            positions = range(len(data))
            ax = plt.gca()
            ax.bar([pos - 0.2 for pos in positions], data["current_value"], width=0.4, color="#0f766e", label="current")
            ax.bar([pos + 0.2 for pos in positions], data["previous_value"], width=0.4, color="#b45309", label="previous")
            if "delta_value" in data.columns:
                ax.plot(list(positions), data["delta_value"], color="#7c3aed", marker="o", linewidth=2.0, label="delta")
            ax.set_xticks(list(positions))
            ax.set_xticklabels(data["dimension_value"].astype(str).tolist(), rotation=20, ha="right")
            ax.legend()
        elif {"day", "rate_value"} <= set(data.columns):
            plt.plot(data["day"].astype(str), data["rate_value"], color="#0f766e", linewidth=2.4)
        else:
            dimension_cols = [column for column in data.columns if column != "metric_value"]
            x_axis = dimension_cols[0] if dimension_cols else "metric_value"
            if x_axis == "metric_value":
                data = data.assign(metric_label=["total"])
                x_axis = "metric_label"
            if x_axis in {"month", "day"} or chart_hint == "line":
                plt.plot(data[x_axis].astype(str), data["metric_value"], color="#0f766e", linewidth=2.4)
            else:
                plt.bar(data[x_axis].astype(str), data["metric_value"], color="#b45309")

        plt.title(title)
        plt.xticks(rotation=25, ha="right")
        plt.tight_layout()
        plt.savefig(output_path, dpi=160)
        plt.close()
