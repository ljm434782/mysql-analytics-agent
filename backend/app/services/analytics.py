from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from backend.app.config import Settings
from backend.app.schemas import AnalysisPlan
from backend.app.services.llm import LLMServiceError, OllamaLLMService


class AnalyticsService:
    def __init__(self, settings: Settings, llm: OllamaLLMService) -> None:
        self.settings = settings
        self.llm = llm

    def summarize(
        self,
        plan: AnalysisPlan,
        frame: pd.DataFrame,
        *,
        breakdowns: dict[str, pd.DataFrame] | None = None,
        external_context: dict[str, Any] | None = None,
        query_results: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if frame.empty:
            return {
                "key_findings": ["查询成功，但当前口径下没有可分析的数据。"],
                "structured_points": ["请检查筛选条件、时间范围或指标定义。"],
                "recommendations": ["缩小时间范围，或改用区域、渠道、品类等维度重新分析。"],
            }

        metric_column = "metric_value" if "metric_value" in frame.columns else self._infer_metric_column(frame)
        metric_series = pd.to_numeric(frame[metric_column], errors="coerce").fillna(0)
        dimensions = [column for column in frame.columns if column != metric_column]

        key_findings: list[str] = []
        structured_points = [
            f"主查询返回 {len(frame)} 行，指标 `{plan.metric}` 合计 {metric_series.sum():,.2f}。",
            f"最大值 {metric_series.max():,.2f}，最小值 {metric_series.min():,.2f}。",
        ]

        if dimensions:
            top_row = frame.loc[metric_series.idxmax()].to_dict()
            dim_desc = " / ".join(str(top_row[dimension]) for dimension in dimensions)
            key_findings.append(f"最高贡献维度为 {dim_desc}，对应指标值 {float(top_row[metric_column]):.2f}。")

        if "month" in frame.columns or "day" in frame.columns:
            time_axis = "month" if "month" in frame.columns else "day"
            ordered = frame.sort_values(by=time_axis)
            first_value = float(pd.to_numeric(ordered[metric_column], errors="coerce").fillna(0).iloc[0])
            last_value = float(pd.to_numeric(ordered[metric_column], errors="coerce").fillna(0).iloc[-1])
            delta = last_value - first_value
            pct = 0.0 if first_value == 0 else (delta / first_value) * 100
            trend_word = "上升" if delta >= 0 else "下降"
            key_findings.append(f"时间序列整体{trend_word} {abs(delta):.2f}，相对变化 {pct:.2f}%。")

        if breakdowns:
            channel_df = breakdowns.get("channel")
            if channel_df is not None and not channel_df.empty:
                worst = channel_df.sort_values("delta_value").iloc[0]
                key_findings.append(
                    f"渠道 `{worst['dimension_value']}` 变化最弱，较上一周期减少 {abs(float(worst['delta_value'])):.2f}。"
                )
            category_df = breakdowns.get("category")
            if category_df is not None and not category_df.empty:
                worst = category_df.sort_values("delta_value").iloc[0]
                key_findings.append(
                    f"品类 `{worst['dimension_value']}` 对下滑拖累最大，变化值 {float(worst['delta_value']):.2f}。"
                )
            region_df = breakdowns.get("region")
            if region_df is not None and not region_df.empty and not plan.filters.get("region"):
                worst = region_df.sort_values("delta_value").iloc[0]
                key_findings.append(f"区域 `{worst['dimension_value']}` 的变化最弱，需要单独复盘。")

        if query_results:
            supporting = [item for item in query_results if item["name"] != "main_query"]
            if supporting:
                structured_points.append(f"已执行 {len(query_results)} 条查询，其中辅助查询 {len(supporting)} 条。")

        zscores = np.abs((metric_series - metric_series.mean()) / (metric_series.std() or 1))
        anomaly_count = int((zscores > 2).sum())
        structured_points.append(f"检测到 {anomaly_count} 个偏离均值较大的异常点。")

        if external_context:
            structured_points.extend(external_context.get("summary", []))
            if external_context.get("warnings"):
                structured_points.extend([f"外部数据提示: {item}" for item in external_context["warnings"]])

        recommendations = [
            "优先按渠道、区域、品类继续下钻，确认下滑是否集中在单一结构。",
            "联动订单数与客单价，区分需求收缩、流量变化和转化率下滑。",
            "将本次结论沉淀为固定报表模板，便于后续按周自动复盘。",
        ]

        if self.settings.analyst_use_llm:
            try:
                return self._refine_with_llm(plan, frame, key_findings, structured_points, recommendations)
            except LLMServiceError:
                if self.settings.analyst_force_llm:
                    raise

        return {
            "key_findings": key_findings[:5] or ["数据已完成汇总，请查看图表和报告。"],
            "structured_points": structured_points,
            "recommendations": recommendations,
        }

    def _refine_with_llm(
        self,
        plan: AnalysisPlan,
        frame: pd.DataFrame,
        key_findings: list[str],
        structured_points: list[str],
        recommendations: list[str],
    ) -> dict[str, Any]:
        sample_rows = frame.head(10).to_dict(orient="records")
        prompt = (
            "将下面的结构化分析结果压缩成中文 JSON。\n"
            "返回字段: key_findings, structured_points, recommendations。\n"
            f"分析计划: {plan.model_dump_json()}\n"
            f"初稿结论: {key_findings}\n"
            f"结构化点: {structured_points}\n"
            f"建议: {recommendations}\n"
            f"结果样例: {sample_rows}"
        )
        payload = self.llm.chat_json(
            self.settings.writer_model,
            "You are a senior business analyst. Return concise Chinese JSON only.",
            prompt,
            fallback={
                "key_findings": key_findings,
                "structured_points": structured_points,
                "recommendations": recommendations,
            },
        )
        return {
            "key_findings": self._coerce_list(payload.get("key_findings", key_findings), key_findings),
            "structured_points": self._coerce_list(payload.get("structured_points", structured_points), structured_points),
            "recommendations": self._coerce_list(payload.get("recommendations", recommendations), recommendations),
        }

    @staticmethod
    def _infer_metric_column(frame: pd.DataFrame) -> str:
        preferred = ["metric_value", "revenue", "units_sold", "order_count", "avg_order_value", "value"]
        for column in preferred:
            if column in frame.columns:
                return column
        numeric_columns = [column for column in frame.columns if pd.api.types.is_numeric_dtype(frame[column])]
        if numeric_columns:
            return numeric_columns[-1]
        raise KeyError("No numeric metric column found in query result.")

    @staticmethod
    def _coerce_list(value: Any, fallback: list[str]) -> list[str]:
        if isinstance(value, list):
            return [str(item) for item in value]
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return fallback
            parts = [segment.strip(" ;；。") for segment in re.split(r"[;；。\n]+", text) if segment.strip(" ;；。\n")]
            return parts or fallback
        return fallback
