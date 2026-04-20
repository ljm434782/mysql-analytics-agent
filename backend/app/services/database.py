from __future__ import annotations

import json
import random
import re
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Iterator
from uuid import uuid4

import pandas as pd
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import Settings
from backend.app.models import (
    AgentArtifact,
    AgentLog,
    AgentReport,
    AgentSQLRun,
    AgentSession,
    Base,
    ExtFxDaily,
    ExtWeatherDaily,
    BizCustomer,
    BizOrder,
    BizOrderItem,
    BizProduct,
    BizRegion,
)


DANGEROUS_SQL_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|replace|grant|revoke|attach|detach|pragma)\b",
    re.IGNORECASE,
)
READ_ONLY_PREFIX_RE = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


class DatabaseService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._ensure_database_exists(settings.analytics_database_url)
        self.engine = self._build_engine(settings.analytics_database_url)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=False)

    def _ensure_database_exists(self, database_url: str) -> None:
        if not self.settings.auto_create_database:
            return
        url = make_url(database_url)
        backend_name = url.get_backend_name()
        if backend_name not in {"mysql", "mariadb"}:
            return
        database_name = url.database
        if not database_name:
            return

        admin_url = url.set(database="mysql")
        admin_engine = create_engine(admin_url, future=True)
        with admin_engine.connect() as connection:
            connection.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
                )
            )
            connection.commit()
        admin_engine.dispose()

    @staticmethod
    def _build_engine(database_url: str):
        connect_args: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        return create_engine(database_url, future=True, connect_args=connect_args)

    @property
    def dialect(self) -> str:
        return self.engine.dialect.name

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)
        if self.settings.demo_seed_enabled:
            self.seed_demo_data(force=False)

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def seed_demo_data(self, force: bool = False) -> None:
        with self.session_scope() as session:
            has_orders = session.scalar(select(func.count()).select_from(BizOrder)) or 0
            has_regions = session.scalar(select(func.count()).select_from(BizRegion)) or 0
            if has_orders and not force:
                return
            if force or has_regions:
                for model in (BizOrderItem, BizOrder, BizCustomer, BizProduct, BizRegion):
                    session.query(model).delete()

            rng = random.Random(self.settings.demo_random_seed)

            region_names = ["华东", "华南", "华北", "华中", "西南"]
            regions = [BizRegion(name=name) for name in region_names]
            session.add_all(regions)
            session.flush()

            products = [
                BizProduct(product_name="智能冰箱 A1", category="家电", brand="Aether", price_band="高端"),
                BizProduct(product_name="扫地机器人 X2", category="家电", brand="Aether", price_band="中高端"),
                BizProduct(product_name="营养粉礼盒", category="快消", brand="Harvest", price_band="中端"),
                BizProduct(product_name="保温杯 Pro", category="家居", brand="Northwind", price_band="中端"),
                BizProduct(product_name="便携榨汁杯", category="家电", brand="Northwind", price_band="中端"),
                BizProduct(product_name="护眼台灯 Lite", category="家居", brand="Lumina", price_band="中低端"),
                BizProduct(product_name="坚果组合装", category="快消", brand="Harvest", price_band="中低端"),
            ]
            session.add_all(products)
            session.flush()

            tiers = ["A", "B", "C"]
            customers: list[BizCustomer] = []
            for idx in range(80):
                region = regions[idx % len(regions)]
                customers.append(
                    BizCustomer(
                        customer_name=f"客户{idx + 1:03d}",
                        tier=tiers[idx % len(tiers)],
                        region_id=region.id,
                    )
                )
            session.add_all(customers)
            session.flush()

            channels = ["电商", "线下", "分销"]
            start_day = date(2025, 10, 1)
            end_day = date(2026, 3, 31)
            order_index = 1
            items: list[BizOrderItem] = []

            current_day = start_day
            while current_day <= end_day:
                base_orders = 12 + (current_day.day % 5)
                for region in regions:
                    for channel in channels:
                        intensity = 1.0
                        if region.name == "华东" and channel == "电商" and current_day >= date(2026, 1, 1):
                            if current_day.month == 1:
                                intensity *= 0.82
                            elif current_day.month == 2:
                                intensity *= 0.66
                            elif current_day.month == 3:
                                intensity *= 0.52
                        if current_day.month in {11, 12}:
                            intensity *= 1.18
                        if current_day.month == 2:
                            intensity *= 0.92
                        order_count = max(1, int(base_orders * intensity / len(regions)))
                        for _ in range(order_count):
                            customer = rng.choice([c for c in customers if c.region_id == region.id])
                            order = BizOrder(
                                order_no=f"SO{order_index:07d}",
                                customer_id=customer.id,
                                region_id=region.id,
                                order_date=current_day,
                                order_status="paid",
                                channel=channel,
                                total_amount=0.0,
                                created_at=datetime.combine(current_day, datetime.min.time()),
                            )
                            session.add(order)
                            session.flush()
                            order_total = 0.0

                            for _line in range(rng.randint(1, 3)):
                                product = rng.choice(products)
                                qty = rng.randint(1, 4)
                                unit_price = {
                                    "高端": rng.uniform(780, 980),
                                    "中高端": rng.uniform(380, 620),
                                    "中端": rng.uniform(150, 320),
                                    "中低端": rng.uniform(60, 140),
                                }[product.price_band]
                                discount = rng.uniform(0, 18)

                                if (
                                    region.name == "华东"
                                    and product.category == "家电"
                                    and current_day >= date(2026, 1, 1)
                                ):
                                    if current_day.month == 1:
                                        qty = max(1, qty - 1)
                                        discount += 8
                                    elif current_day.month == 2:
                                        qty = max(1, qty - 1)
                                        discount += 15
                                    elif current_day.month == 3:
                                        qty = max(1, qty - 2)
                                        discount += 24

                                item_amount = max(10.0, qty * unit_price - discount)
                                order_total += item_amount
                                items.append(
                                    BizOrderItem(
                                        order_id=order.id,
                                        product_id=product.id,
                                        quantity=qty,
                                        unit_price=round(unit_price, 2),
                                        discount_amount=round(discount, 2),
                                        item_amount=round(item_amount, 2),
                                    )
                                )
                            order.total_amount = round(order_total, 2)
                            order_index += 1
                current_day += timedelta(days=1)

            session.add_all(items)

    def create_session(self, user_query: str, normalized_query: str) -> str:
        session_code = uuid4().hex[:16]
        now = datetime.utcnow()
        with self.session_scope() as session:
            session.add(
                AgentSession(
                    session_code=session_code,
                    user_query=user_query,
                    normalized_query=normalized_query,
                    status="running",
                    created_at=now,
                    updated_at=now,
                )
            )
        return session_code

    def update_session(
        self,
        session_code: str,
        *,
        status: str | None = None,
        analysis_plan: dict[str, Any] | None = None,
        summary_text: str | None = None,
    ) -> None:
        with self.session_scope() as session:
            record = session.scalar(select(AgentSession).where(AgentSession.session_code == session_code))
            if not record:
                return
            if status:
                record.status = status
            if analysis_plan is not None:
                record.analysis_plan_json = analysis_plan
            if summary_text is not None:
                record.summary_text = summary_text
            record.updated_at = datetime.utcnow()

    def log_event(
        self,
        session_code: str,
        agent_name: str,
        event_type: str,
        *,
        input_snapshot: Any = None,
        output_snapshot: Any = None,
        status: str = "ok",
    ) -> None:
        with self.session_scope() as session:
            session.add(
                AgentLog(
                    session_code=session_code,
                    agent_name=agent_name,
                    event_type=event_type,
                    input_snapshot=self._to_json_text(input_snapshot),
                    output_snapshot=self._to_json_text(output_snapshot),
                    status=status,
                    created_at=datetime.utcnow(),
                )
            )

    def save_sql_run(
        self,
        session_code: str,
        step_name: str,
        sql_text: str,
        *,
        sql_explain: str | None,
        row_count: int,
        exec_ms: int,
        status: str,
        error_message: str | None = None,
    ) -> None:
        with self.session_scope() as session:
            session.add(
                AgentSQLRun(
                    session_code=session_code,
                    step_name=step_name,
                    sql_text=sql_text,
                    sql_explain=sql_explain,
                    row_count=row_count,
                    exec_ms=exec_ms,
                    status=status,
                    error_message=error_message,
                    created_at=datetime.utcnow(),
                )
            )

    def save_artifact(
        self,
        session_code: str,
        artifact_type: str,
        artifact_path: str,
        artifact_format: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self.session_scope() as session:
            session.add(
                AgentArtifact(
                    session_code=session_code,
                    artifact_type=artifact_type,
                    artifact_path=artifact_path,
                    artifact_format=artifact_format,
                    metadata_json=metadata or {},
                    created_at=datetime.utcnow(),
                )
            )

    def save_report(
        self,
        session_code: str,
        report_title: str,
        markdown_path: str,
        html_path: str,
        pdf_path: str,
        summary_text: str,
    ) -> None:
        with self.session_scope() as session:
            session.add(
                AgentReport(
                    session_code=session_code,
                    report_title=report_title,
                    markdown_path=markdown_path,
                    html_path=html_path,
                    pdf_path=pdf_path,
                    summary_text=summary_text,
                    created_at=datetime.utcnow(),
                )
            )

    def replace_ext_weather_daily(self, city: str, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        start_date = min(row["dt"] for row in rows)
        end_date = max(row["dt"] for row in rows)
        with self.session_scope() as session:
            session.query(ExtWeatherDaily).filter(
                ExtWeatherDaily.city == city,
                ExtWeatherDaily.dt >= start_date,
                ExtWeatherDaily.dt <= end_date,
            ).delete()
            session.add_all(
                [
                    ExtWeatherDaily(
                        city=city,
                        dt=row["dt"],
                        temperature_mean=row.get("temperature_mean"),
                        precipitation_sum=row.get("precipitation_sum"),
                        source_name=row.get("source_name", "open-meteo"),
                        fetched_at=row["fetched_at"],
                    )
                    for row in rows
                ]
            )
        return len(rows)

    def get_ext_weather_daily(self, city: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
        with self.session_scope() as session:
            records = session.scalars(
                select(ExtWeatherDaily)
                .where(
                    ExtWeatherDaily.city == city,
                    ExtWeatherDaily.dt >= start_date,
                    ExtWeatherDaily.dt <= end_date,
                )
                .order_by(ExtWeatherDaily.dt)
            ).all()
        return [self._row_to_dict(row) for row in records]

    def replace_ext_fx_daily(self, base_currency: str, target_currency: str, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        start_date = min(row["dt"] for row in rows)
        end_date = max(row["dt"] for row in rows)
        with self.session_scope() as session:
            session.query(ExtFxDaily).filter(
                ExtFxDaily.base_currency == base_currency,
                ExtFxDaily.target_currency == target_currency,
                ExtFxDaily.dt >= start_date,
                ExtFxDaily.dt <= end_date,
            ).delete()
            session.add_all(
                [
                    ExtFxDaily(
                        base_currency=base_currency,
                        target_currency=target_currency,
                        dt=row["dt"],
                        rate_value=row["rate_value"],
                        source_name=row.get("source_name", "frankfurter"),
                        fetched_at=row["fetched_at"],
                    )
                    for row in rows
                ]
            )
        return len(rows)

    def get_ext_fx_daily(self, base_currency: str, target_currency: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
        with self.session_scope() as session:
            records = session.scalars(
                select(ExtFxDaily)
                .where(
                    ExtFxDaily.base_currency == base_currency,
                    ExtFxDaily.target_currency == target_currency,
                    ExtFxDaily.dt >= start_date,
                    ExtFxDaily.dt <= end_date,
                )
                .order_by(ExtFxDaily.dt)
            ).all()
        return [self._row_to_dict(row) for row in records]

    def list_tables(self) -> list[str]:
        return inspect(self.engine).get_table_names()

    def describe_table(self, table_name: str) -> list[dict[str, Any]]:
        columns = inspect(self.engine).get_columns(table_name)
        return [
            {
                "name": column["name"],
                "type": str(column["type"]),
                "nullable": column.get("nullable", True),
                "default": column.get("default"),
            }
            for column in columns
        ]

    def get_schema_catalog(self) -> dict[str, list[dict[str, Any]]]:
        catalog: dict[str, list[dict[str, Any]]] = {}
        for table_name in self.list_tables():
            if table_name.startswith("biz_"):
                catalog[table_name] = self.describe_table(table_name)
        return catalog

    def preview_sql(self, sql_text: str) -> dict[str, Any]:
        sql_text = sql_text.strip().rstrip(";")
        issues: list[str] = []
        if DANGEROUS_SQL_RE.search(sql_text):
            issues.append("SQL contains write or DDL statements.")
        if not READ_ONLY_PREFIX_RE.search(sql_text):
            issues.append("SQL must start with SELECT or WITH.")
        return {
            "safe": not issues,
            "issues": issues,
        }

    def explain_sql(self, sql_text: str) -> str:
        statement = sql_text.strip().rstrip(";")
        if self.dialect == "sqlite":
            explain_sql = f"EXPLAIN QUERY PLAN {statement}"
        else:
            explain_sql = f"EXPLAIN {statement}"

        with self.engine.connect() as connection:
            rows = connection.execute(text(explain_sql)).all()
        return "\n".join(str(row) for row in rows)

    def run_readonly_sql(self, sql_text: str) -> tuple[pd.DataFrame, str, int]:
        sql_text = sql_text.strip().rstrip(";")
        preview = self.preview_sql(sql_text)
        if not preview["safe"]:
            raise ValueError("; ".join(preview["issues"]))

        explain_output = self.explain_sql(sql_text)
        started_at = time.perf_counter()
        with self.engine.connect() as connection:
            frame = pd.read_sql_query(text(sql_text), connection)
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        return frame, explain_output, elapsed_ms

    def get_session_bundle(self, session_code: str) -> dict[str, Any]:
        with self.session_scope() as session:
            session_record = session.scalar(select(AgentSession).where(AgentSession.session_code == session_code))
            if not session_record:
                raise KeyError(session_code)

            sql_runs = session.scalars(
                select(AgentSQLRun).where(AgentSQLRun.session_code == session_code).order_by(AgentSQLRun.created_at)
            ).all()
            artifacts = session.scalars(
                select(AgentArtifact).where(AgentArtifact.session_code == session_code).order_by(AgentArtifact.created_at)
            ).all()
            reports = session.scalars(
                select(AgentReport).where(AgentReport.session_code == session_code).order_by(AgentReport.created_at)
            ).all()
            logs = session.scalars(
                select(AgentLog).where(AgentLog.session_code == session_code).order_by(AgentLog.created_at)
            ).all()

        return {
            "session_code": session_record.session_code,
            "status": session_record.status,
            "user_query": session_record.user_query,
            "normalized_query": session_record.normalized_query,
            "analysis_plan": session_record.analysis_plan_json,
            "summary_text": session_record.summary_text,
            "sql_runs": [self._row_to_dict(item) for item in sql_runs],
            "artifacts": [self._row_to_dict(item) for item in artifacts],
            "reports": [self._row_to_dict(item) for item in reports],
            "logs": [self._row_to_dict(item) for item in logs],
        }

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        output: dict[str, Any] = {}
        for key, value in row.__dict__.items():
            if key.startswith("_"):
                continue
            if isinstance(value, (datetime, date)):
                output[key] = value.isoformat()
            else:
                output[key] = value
        return output

    @staticmethod
    def _to_json_text(payload: Any) -> str | None:
        if payload is None:
            return None
        return json.dumps(payload, ensure_ascii=False, indent=2, default=str)
