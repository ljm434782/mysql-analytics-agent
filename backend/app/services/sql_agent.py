from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from backend.app.config import Settings
from backend.app.schemas import AnalysisPlan
from backend.app.services.database import DatabaseService
from backend.app.services.knowledge import KnowledgeService
from backend.app.services.llm import LLMServiceError, OllamaLLMService


class SQLAgentService:
    def __init__(
        self,
        settings: Settings,
        database: DatabaseService,
        knowledge: KnowledgeService,
        llm: OllamaLLMService,
    ) -> None:
        self.settings = settings
        self.database = database
        self.knowledge = knowledge
        self.llm = llm

    def build_query_specs(self, plan: AnalysisPlan, external_context: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        query_specs = [
            {
                "name": "main_query",
                "title": self._default_title(plan),
                "chart_hint": plan.chart_preference or "bar",
                "sql_text": self.generate_sql(plan),
            }
        ]

        if plan.analysis_scene == "sales_drop_analysis":
            for dimension, title in (
                ("channel", "渠道变化拆解"),
                ("category", "品类变化拆解"),
                ("region", "区域变化拆解"),
            ):
                if dimension == "region" and plan.filters.get("region"):
                    continue
                query_specs.append(
                    {
                        "name": f"{dimension}_breakdown",
                        "title": title,
                        "chart_hint": "delta_compare",
                        "sql_text": self.generate_change_breakdown_sql(plan, dimension),
                    }
                )

        external_datasets = {item["name"]: item for item in (external_context or {}).get("datasets", [])}
        weather_dataset = external_datasets.get("weather_daily")
        if weather_dataset:
            metadata = weather_dataset.get("metadata", {})
            city = metadata.get("city", "上海")
            query_specs.append(
                {
                    "name": "weather_daily",
                    "title": f"{city}天气趋势",
                    "chart_hint": "weather",
                    "sql_text": self.generate_weather_daily_sql(
                        city,
                        self._coerce_date(metadata.get("start_date")) or plan.start_date,
                        self._coerce_date(metadata.get("end_date")) or plan.end_date,
                    ),
                }
            )

        fx_dataset = external_datasets.get("usd_cny_fx")
        if fx_dataset:
            metadata = fx_dataset.get("metadata", {})
            query_specs.append(
                {
                    "name": "usd_cny_fx",
                    "title": "USD/CNY 汇率趋势",
                    "chart_hint": "line",
                    "sql_text": self.generate_fx_daily_sql(
                        metadata.get("base_currency", "USD"),
                        metadata.get("target_currency", "CNY"),
                        self._coerce_date(metadata.get("start_date")) or plan.start_date,
                        self._coerce_date(metadata.get("end_date")) or plan.end_date,
                    ),
                }
            )

        return query_specs

    def generate_sql(self, plan: AnalysisPlan) -> str:
        fallback_sql = self._build_template_sql(plan)
        if not self.settings.analyst_use_llm:
            return fallback_sql

        prompt = self._build_generation_prompt(plan)
        try:
            candidate = self._clean_sql(self.llm.generate(self.settings.sql_model, prompt))
            if self.database.preview_sql(candidate)["safe"]:
                return candidate
            repaired = self._repair_sql(plan, candidate, self.database.preview_sql(candidate)["issues"])
            if self.database.preview_sql(repaired)["safe"]:
                return repaired
            if self.settings.analyst_force_llm:
                raise ValueError("LLM generated unsafe or invalid SQL.")
        except LLMServiceError:
            if self.settings.analyst_force_llm:
                raise
        return fallback_sql

    def repair_sql_from_error(self, plan: AnalysisPlan, candidate: str, error_message: str) -> str:
        system_prompt = (
            "You repair SQL after a database execution error. "
            "Return SQL only. No markdown. No explanation. "
            "The final query must be valid for MySQL/MariaDB and must remain read-only."
        )
        user_prompt = (
            f"Analysis plan: {plan.model_dump_json()}\n"
            f"Current SQL: {candidate}\n"
            f"Database error: {error_message}\n"
            f"Schema: {self._schema_prompt()}\n"
            "Fix dialect issues and invalid syntax. Ensure the measure alias is metric_value and dimensions use the standard aliases. "
            "Do not guess numeric ids for region or channel filters. Use paid orders."
        )
        repaired = self._clean_sql(self.llm.chat(self.settings.coder_model, system_prompt, user_prompt))
        preview = self.database.preview_sql(repaired)
        if not preview["safe"]:
            raise ValueError("; ".join(preview["issues"]))
        return repaired

    def generate_change_breakdown_sql(self, plan: AnalysisPlan, dimension: str) -> str:
        if not plan.start_date or not plan.end_date:
            raise ValueError("Breakdown SQL requires a bounded date range.")

        span_days = (plan.end_date - plan.start_date).days + 1
        previous_end = plan.start_date - timedelta(days=1)
        previous_start = previous_end - timedelta(days=span_days - 1)

        dimension_sql = {
            "channel": "o.channel",
            "category": "p.category",
            "region": "r.name",
            "brand": "p.brand",
        }.get(dimension)
        if not dimension_sql:
            raise ValueError(f"Unsupported breakdown dimension: {dimension}")

        metric_case = {
            "revenue": "oi.item_amount",
            "order_count": "CASE WHEN o.id IS NOT NULL THEN 1 ELSE 0 END",
            "units_sold": "oi.quantity",
            "avg_order_value": "oi.item_amount",
        }[plan.metric]

        where_parts = [
            "o.order_status = 'paid'",
            f"o.order_date >= '{previous_start.isoformat()}'",
            f"o.order_date <= '{plan.end_date.isoformat()}'",
        ]
        if plan.filters.get("region"):
            where_parts.append(f"r.name = '{self._escape(plan.filters['region'])}'")
        if plan.filters.get("channel"):
            where_parts.append(f"o.channel = '{self._escape(plan.filters['channel'])}'")

        sql = f"""
SELECT
  {dimension_sql} AS dimension_value,
  ROUND(SUM(CASE WHEN o.order_date >= '{plan.start_date.isoformat()}' AND o.order_date <= '{plan.end_date.isoformat()}' THEN {metric_case} ELSE 0 END), 2) AS current_value,
  ROUND(SUM(CASE WHEN o.order_date >= '{previous_start.isoformat()}' AND o.order_date <= '{previous_end.isoformat()}' THEN {metric_case} ELSE 0 END), 2) AS previous_value,
  ROUND(
    SUM(CASE WHEN o.order_date >= '{plan.start_date.isoformat()}' AND o.order_date <= '{plan.end_date.isoformat()}' THEN {metric_case} ELSE 0 END) -
    SUM(CASE WHEN o.order_date >= '{previous_start.isoformat()}' AND o.order_date <= '{previous_end.isoformat()}' THEN {metric_case} ELSE 0 END),
    2
  ) AS delta_value
FROM biz_orders o
JOIN biz_regions r ON r.id = o.region_id
JOIN biz_order_items oi ON oi.order_id = o.id
JOIN biz_products p ON p.id = oi.product_id
WHERE {" AND ".join(where_parts)}
GROUP BY {dimension_sql}
ORDER BY delta_value ASC
"""
        return sql.strip()

    def generate_weather_daily_sql(self, city: str, start_date: date | None, end_date: date | None) -> str:
        city_sql = self._escape(city)
        day_expr = "DATE_FORMAT(dt, '%Y-%m-%d')" if self.database.dialect != "sqlite" else "date(dt)"
        where_parts = [f"city = '{city_sql}'"]
        if start_date:
            where_parts.append(f"dt >= '{start_date.isoformat()}'")
        if end_date:
            where_parts.append(f"dt <= '{end_date.isoformat()}'")
        return (
            f"SELECT {day_expr} AS day, temperature_mean, precipitation_sum "
            "FROM ext_weather_daily "
            f"WHERE {' AND '.join(where_parts)} "
            "ORDER BY dt"
        )

    def generate_fx_daily_sql(
        self,
        base_currency: str,
        target_currency: str,
        start_date: date | None,
        end_date: date | None,
    ) -> str:
        day_expr = "DATE_FORMAT(dt, '%Y-%m-%d')" if self.database.dialect != "sqlite" else "date(dt)"
        where_parts = [
            f"base_currency = '{self._escape(base_currency.upper())}'",
            f"target_currency = '{self._escape(target_currency.upper())}'",
        ]
        if start_date:
            where_parts.append(f"dt >= '{start_date.isoformat()}'")
        if end_date:
            where_parts.append(f"dt <= '{end_date.isoformat()}'")
        return (
            f"SELECT {day_expr} AS day, rate_value "
            "FROM ext_fx_daily "
            f"WHERE {' AND '.join(where_parts)} "
            "ORDER BY dt"
        )

    def _build_generation_prompt(self, plan: AnalysisPlan) -> str:
        metric_def = self.knowledge.get_metric_definition(plan.metric) or {}
        schema_prompt = self._schema_prompt()
        return (
            "### Task\n"
            "Generate one MySQL read-only SQL query for the analytics request.\n\n"
            "### Rules\n"
            "- Output SQL only.\n"
            "- Use one SELECT or WITH query only.\n"
            "- Never output explanations, bullets, comments, or markdown fences.\n"
            "- Use only the tables and columns provided in the schema.\n"
            "- Respect the analysis plan exactly.\n"
            "- The final aggregated metric column must be aliased as metric_value.\n"
            "- Time dimensions must be aliased as month or day.\n"
            "- Region must be aliased as region, channel as channel, category as category, product as product_name, brand as brand.\n"
            "- For business filters such as 华东 or 电商, filter by business value via joined tables. Do not guess numeric ids.\n"
            "- Only paid orders are valid, so include o.order_status = 'paid' in business order queries.\n"
            "- If metric is revenue, use biz_order_items.item_amount for aggregation to avoid header duplication.\n"
            "- If metric is units_sold, use biz_order_items.quantity.\n"
            "- If metric is order_count, use COUNT(DISTINCT o.id).\n"
            "- If metric is avg_order_value, divide revenue by distinct order count or use AVG(o.total_amount) when no item join is needed.\n\n"
            f"### SQL Dialect\n{self.database.dialect}\n\n"
            f"### Analysis Plan\n{plan.model_dump_json()}\n\n"
            f"### Metric Definition\n{metric_def}\n\n"
            f"### Database Schema\n{schema_prompt}\n\n"
            "### SQL\n"
        )

    def _repair_sql(self, plan: AnalysisPlan, candidate: str, issues: list[str]) -> str:
        system_prompt = (
            "You repair SQL. Return SQL only. "
            "Do not explain. Do not output markdown. "
            "The repaired SQL must be a single safe read-only MySQL query."
        )
        user_prompt = (
            f"Analysis plan: {plan.model_dump_json()}\n"
            f"Current SQL: {candidate}\n"
            f"Validation issues: {issues}\n"
            f"Schema: {self._schema_prompt()}\n"
            "Repair the SQL. Ensure the measure alias is metric_value and dimensions use the standard aliases. "
            "Do not guess numeric ids for region or channel filters. Use paid orders."
        )
        return self._clean_sql(self.llm.chat(self.settings.coder_model, system_prompt, user_prompt))

    def _build_template_sql(self, plan: AnalysisPlan) -> str:
        time_expr = {
            "sqlite": {
                "month": "strftime('%Y-%m', o.order_date)",
                "day": "date(o.order_date)",
            },
            "mysql": {
                "month": "DATE_FORMAT(o.order_date, '%Y-%m')",
                "day": "DATE(o.order_date)",
            },
        }
        dialect_group = time_expr["sqlite"] if self.database.dialect == "sqlite" else time_expr["mysql"]

        needs_product_join = any(dimension in {"category", "product", "brand"} for dimension in plan.group_bys)
        needs_item_join = needs_product_join or plan.metric in {"revenue", "units_sold"}

        joins = ["JOIN biz_regions r ON r.id = o.region_id"]
        if needs_item_join:
            joins.append("JOIN biz_order_items oi ON oi.order_id = o.id")
        if needs_product_join:
            joins.append("JOIN biz_products p ON p.id = oi.product_id")
        elif plan.filters.get("category") or plan.filters.get("brand"):
            joins.append("JOIN biz_order_items oi ON oi.order_id = o.id")
            joins.append("JOIN biz_products p ON p.id = oi.product_id")

        dimension_map = {
            "region": "r.name AS region",
            "channel": "o.channel AS channel",
            "category": "p.category AS category",
            "product": "p.product_name AS product_name",
            "brand": "p.brand AS brand",
            "month": f"{dialect_group['month']} AS month",
            "day": f"{dialect_group['day']} AS day",
        }
        group_ref_map = {
            "region": "region",
            "channel": "channel",
            "category": "category",
            "product": "product_name",
            "brand": "brand",
            "month": "month",
            "day": "day",
        }

        select_parts: list[str] = []
        group_parts: list[str] = []
        for dimension in plan.group_bys:
            if dimension in dimension_map:
                select_parts.append(dimension_map[dimension])
                group_parts.append(group_ref_map[dimension])

        metric_sql = {
            "revenue": "ROUND(SUM(oi.item_amount), 2) AS metric_value" if needs_item_join else "ROUND(SUM(o.total_amount), 2) AS metric_value",
            "order_count": "COUNT(DISTINCT o.id) AS metric_value",
            "units_sold": "SUM(oi.quantity) AS metric_value",
            "avg_order_value": (
                "ROUND(SUM(oi.item_amount) / NULLIF(COUNT(DISTINCT o.id), 0), 2) AS metric_value"
                if needs_item_join
                else "ROUND(AVG(o.total_amount), 2) AS metric_value"
            ),
        }[plan.metric]
        select_parts.append(metric_sql)

        where_parts = ["o.order_status = 'paid'"]
        if plan.start_date:
            where_parts.append(f"o.order_date >= '{plan.start_date.isoformat()}'")
        if plan.end_date:
            where_parts.append(f"o.order_date <= '{plan.end_date.isoformat()}'")
        if plan.filters.get("region"):
            where_parts.append(f"r.name = '{self._escape(plan.filters['region'])}'")
        if plan.filters.get("channel"):
            where_parts.append(f"o.channel = '{self._escape(plan.filters['channel'])}'")
        if plan.filters.get("category"):
            where_parts.append(f"p.category = '{self._escape(plan.filters['category'])}'")
        if plan.filters.get("brand"):
            where_parts.append(f"p.brand = '{self._escape(plan.filters['brand'])}'")

        order_by = "metric_value DESC"
        if "month" in group_parts or "day" in group_parts:
            order_by = ", ".join(group_parts)

        sql = (
            "SELECT\n  "
            + ",\n  ".join(select_parts)
            + "\nFROM biz_orders o\n"
            + "\n".join(joins)
            + "\nWHERE "
            + " AND ".join(where_parts)
        )
        if group_parts:
            sql += "\nGROUP BY " + ", ".join(group_parts)
        sql += "\nORDER BY " + order_by
        if plan.top_k:
            sql += f"\nLIMIT {int(plan.top_k)}"
        return sql

    def _schema_prompt(self) -> str:
        catalog = self.database.get_schema_catalog()
        blocks: list[str] = []
        for table_name, columns in catalog.items():
            column_defs = ", ".join(f"{column['name']} {column['type']}" for column in columns)
            blocks.append(f"TABLE {table_name} ({column_defs})")
        return "\n".join(blocks)

    @staticmethod
    def _default_title(plan: AnalysisPlan) -> str:
        scene_title = {
            "sales_drop_analysis": "销量下滑主查询",
            "comparison_analysis": "对比分析主查询",
            "ranking_analysis": "排序分析主查询",
            "trend_analysis": "趋势分析主查询",
        }
        return scene_title.get(plan.analysis_scene, "分析主查询")

    @staticmethod
    def _escape(value: str) -> str:
        return value.replace("'", "''")

    @staticmethod
    def _clean_sql(raw: str) -> str:
        cleaned = raw.strip()
        cleaned = cleaned.replace("```sql", "").replace("```", "").strip()
        cleaned = re.sub(r"^SQL\s*:\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", cleaned)
        return cleaned.strip()

    @staticmethod
    def _coerce_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value)
        return None
