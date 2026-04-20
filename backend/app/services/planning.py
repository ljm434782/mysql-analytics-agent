from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from backend.app.config import Settings
from backend.app.schemas import AnalysisPlan
from backend.app.services.knowledge import KnowledgeService
from backend.app.services.llm import LLMServiceError, OllamaLLMService


class PlanningService:
    def __init__(self, settings: Settings, knowledge: KnowledgeService, llm: OllamaLLMService) -> None:
        self.settings = settings
        self.knowledge = knowledge
        self.llm = llm

    def build_plan(self, query: str) -> AnalysisPlan:
        heuristic = self._heuristic_plan(query)
        if not self.settings.analyst_use_llm:
            return heuristic

        metric_names = [item["name"] for item in self.knowledge.list_metrics()]
        dimension_names = [item["name"] for item in self.knowledge.list_dimensions()]
        business_terms = self.knowledge.payload.get("business_terms", [])
        system_prompt = (
            "你是一个数据分析规划器。你必须只返回一个 JSON 对象，不要输出任何解释。\n"
            "要求：\n"
            f"- metric 只能从 {metric_names} 中选择。\n"
            f"- group_bys 只能从 {dimension_names} 中选择。\n"
            "- analysis_scene 只能是 trend_analysis, comparison_analysis, ranking_analysis, sales_drop_analysis。\n"
            "- filters 只保留能够从原始请求明确识别出的条件，例如 region、channel、category、brand、product。\n"
            "- 如果请求提到“下降”“下滑”“原因”，优先使用 sales_drop_analysis。\n"
            "- 如果请求提到“销量”，优先用 units_sold；提到“销售额”“收入”“营收”，优先用 revenue；"
            "提到“订单数”，优先用 order_count；提到“客单价”，优先用 avg_order_value。\n"
            "- 必须尽量保留用户原始目标，不要把“销量下降原因”改写成“收入趋势”。\n"
            "- start_date 和 end_date 使用 YYYY-MM-DD；未知时可根据用户请求合理补全。\n"
            "- 只返回 JSON，不要 markdown，不要代码块。"
        )
        user_prompt = (
            f"用户请求：{query}\n"
            f"可用业务词映射：{business_terms}\n"
            f"参考计划：{heuristic.model_dump(mode='json')}\n"
            "请输出最终 JSON。"
        )
        try:
            payload = self.llm.chat_json(
                self.settings.planner_model,
                system_prompt,
                user_prompt,
                fallback=heuristic.model_dump(mode="json"),
            )
            merged = heuristic.model_dump(mode="json")
            merged.update(payload)
            repaired = self._repair_plan_if_needed(query, merged)
            normalized = self._post_normalize_plan(query, repaired, heuristic.model_dump(mode="json"))
            return AnalysisPlan.model_validate(normalized)
        except (LLMServiceError, ValueError):
            if self.settings.analyst_force_llm:
                raise
            return heuristic

    def _heuristic_plan(self, query: str) -> AnalysisPlan:
        metric = self.knowledge.resolve_metric(query)
        group_bys = self.knowledge.resolve_dimensions(query)
        if not group_bys:
            if any(token in query for token in ("趋势", "按月", "月度", "季度", "最近")):
                group_bys = ["month"]
            elif any(token in query for token in ("区域", "地区", "大区")):
                group_bys = ["region"]
            elif "渠道" in query:
                group_bys = ["channel"]
            else:
                group_bys = ["month"]

        analysis_scene = "trend_analysis"
        if any(token in query for token in ("原因", "下降", "下滑")):
            analysis_scene = "sales_drop_analysis"
        elif "对比" in query:
            analysis_scene = "comparison_analysis"
        elif re.search(r"(?:top|前)\s*\d+", query.lower()):
            analysis_scene = "ranking_analysis"

        filters: dict[str, Any] = {}
        business_terms: list[str] = []
        for term in ("华东", "华南", "华北", "华中", "西南", "电商", "线下", "分销", "家电", "快消", "家居", "Aether", "Harvest", "Northwind", "Lumina"):
            if term in query:
                resolved = self.knowledge.resolve_business_term(term)
                if resolved:
                    filters[resolved["mapped_dimension"]] = resolved["mapped_value"]
                    business_terms.append(term)

        start_date, end_date = self._parse_date_range(query)
        needs_external_data = any(token in query for token in ("天气", "汇率", "节假日", "实时", "外部"))
        chart_preference = "line" if "month" in group_bys or "day" in group_bys else "bar"

        top_match = re.search(r"(?:top|前)\s*(\d+)", query.lower())
        top_k = int(top_match.group(1)) if top_match else None

        return AnalysisPlan(
            goal=query.strip(),
            analysis_scene=analysis_scene,
            metric=metric,
            group_bys=group_bys,
            filters=filters,
            start_date=start_date,
            end_date=end_date,
            chart_preference=chart_preference,
            top_k=top_k,
            compare_to="同比" if "同比" in query else ("环比" if "环比" in query else None),
            needs_external_data=needs_external_data,
            business_terms=business_terms,
        )

    @staticmethod
    def _parse_date_range(query: str) -> tuple[date | None, date | None]:
        today = date.today()
        normalized_query = re.sub(r"\s+", "", query)
        if "最近30天" in normalized_query:
            return today - timedelta(days=29), today
        if "最近90天" in normalized_query:
            return today - timedelta(days=89), today

        month_range_match = re.search(r"(20\d{2})\s*年?\s*(\d{1,2})\s*(?:月)?\s*(?:到|-|至)\s*(\d{1,2})\s*月", query)
        if month_range_match:
            year = int(month_range_match.group(1))
            start_month = int(month_range_match.group(2))
            end_month = int(month_range_match.group(3))
            start_date = date(year, start_month, 1)
            if end_month == 12:
                end_date = date(year, 12, 31)
            else:
                end_date = date(year, end_month + 1, 1) - timedelta(days=1)
            return start_date, end_date

        quarter_match_cn = re.search(r"(20\d{2})\s*年?\s*([一二三四1234])季度", query)
        if quarter_match_cn:
            year = int(quarter_match_cn.group(1))
            quarter_token = quarter_match_cn.group(2)
            quarter_map = {"一": 1, "二": 2, "三": 3, "四": 4, "1": 1, "2": 2, "3": 3, "4": 4}
            quarter = quarter_map[quarter_token]
            return PlanningService._quarter_to_range(year, quarter)

        quarter_match = re.search(r"(20\d{2})\s*年?\s*[Qq](\d)", query)
        if quarter_match:
            year = int(quarter_match.group(1))
            quarter = int(quarter_match.group(2))
            return PlanningService._quarter_to_range(year, quarter)

        year_match = re.search(r"(20\d{2})\s*年", query)
        if year_match:
            year = int(year_match.group(1))
            return date(year, 1, 1), date(year, 12, 31)

        return today - timedelta(days=90), today

    @staticmethod
    def _quarter_to_range(year: int, quarter: int) -> tuple[date, date]:
        month_start = (quarter - 1) * 3 + 1
        start_date = date(year, month_start, 1)
        if month_start + 3 > 12:
            return start_date, date(year, 12, 31)
        next_month = date(year, month_start + 3, 1)
        return start_date, next_month - timedelta(days=1)

    def _repair_plan_if_needed(self, query: str, payload: dict[str, Any]) -> dict[str, Any]:
        needs_repair = False
        if "销量" in query and payload.get("metric") != "units_sold":
            needs_repair = True
        if any(token in query for token in ("销售额", "收入", "营收")) and payload.get("metric") != "revenue":
            needs_repair = True
        if any(token in query for token in ("下降", "下滑", "原因")) and payload.get("analysis_scene") != "sales_drop_analysis":
            needs_repair = True
        if "华东" in query and (payload.get("filters") or {}).get("region") != "华东":
            needs_repair = True

        if not needs_repair:
            return payload

        system_prompt = (
            "你是一个数据分析计划修正器。你必须只返回 JSON。"
            "根据原始用户请求修正错误的 metric、analysis_scene、filters、时间范围和 goal。"
        )
        user_prompt = (
            f"用户请求：{query}\n"
            f"当前计划：{payload}\n"
            "请修正明显错误，保持字段结构不变，只返回 JSON。"
        )
        repaired = self.llm.chat_json(
            self.settings.planner_model,
            system_prompt,
            user_prompt,
            fallback=payload,
        )
        merged = dict(payload)
        merged.update(repaired)
        return merged

    def _post_normalize_plan(
        self,
        query: str,
        payload: dict[str, Any],
        heuristic: dict[str, Any],
    ) -> dict[str, Any]:
        normalized = dict(heuristic)
        normalized.update(payload)
        normalized["goal"] = query.strip()

        if "销量" in query:
            normalized["metric"] = "units_sold"
        elif any(token in query for token in ("销售额", "收入", "营收")):
            normalized["metric"] = "revenue"
        elif "订单数" in query:
            normalized["metric"] = "order_count"
        elif "客单价" in query:
            normalized["metric"] = "avg_order_value"

        if any(token in query for token in ("下降", "下滑", "原因")):
            normalized["analysis_scene"] = "sales_drop_analysis"
        elif "对比" in query:
            normalized["analysis_scene"] = "comparison_analysis"

        filters = dict(normalized.get("filters") or {})
        for term in ("华东", "华南", "华北", "华中", "西南", "电商", "线下", "分销", "家电", "快消", "家居", "Aether", "Harvest", "Northwind", "Lumina"):
            if term in query:
                resolved = self.knowledge.resolve_business_term(term)
                if resolved:
                    filters[resolved["mapped_dimension"]] = resolved["mapped_value"]
        normalized["filters"] = filters

        parsed_start, parsed_end = self._parse_date_range(query)
        normalized["start_date"] = parsed_start.isoformat() if parsed_start else normalized.get("start_date")
        normalized["end_date"] = parsed_end.isoformat() if parsed_end else normalized.get("end_date")

        group_bys = [item for item in normalized.get("group_bys", []) if item in {d["name"] for d in self.knowledge.list_dimensions()}]
        if not group_bys:
            group_bys = heuristic.get("group_bys", ["month"])
        if any(token in query for token in ("变化", "趋势", "按月", "月度")) and not any(item in group_bys for item in ("month", "day")):
            group_bys = ["month"] + group_bys
        normalized["group_bys"] = group_bys
        normalized["chart_preference"] = "line" if any(item in group_bys for item in ("month", "day")) else "bar"
        normalized["business_terms"] = [
            term
            for term in ("华东", "华南", "华北", "华中", "西南", "电商", "线下", "分销", "家电", "快消", "家居", "Aether", "Harvest", "Northwind", "Lumina")
            if term in query
        ]
        normalized["needs_external_data"] = any(token in query for token in ("天气", "汇率", "节假日", "实时", "外部"))
        return normalized
