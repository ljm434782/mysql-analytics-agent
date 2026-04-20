from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import httpx

from backend.app.config import Settings
from backend.app.services.database import DatabaseService


REGION_CITY_MAP = {
    "华东": "上海",
    "华南": "广州",
    "华北": "北京",
    "华中": "武汉",
    "西南": "成都",
}


class ExternalDataService:
    def __init__(self, settings: Settings, database: DatabaseService) -> None:
        self.settings = settings
        self.database = database

    def collect_context(
        self,
        query: str,
        plan: dict[str, Any],
        include_external_data: bool,
    ) -> dict[str, Any]:
        enabled = include_external_data or bool(plan.get("needs_external_data"))
        if not enabled:
            return {
                "enabled": False,
                "summary": [],
                "datasets": [],
                "warnings": [],
            }

        start_date = self._coerce_date(plan.get("start_date")) or date.today().replace(day=1)
        end_date = self._coerce_date(plan.get("end_date")) or date.today()
        external_context = {
            "enabled": True,
            "summary": [],
            "datasets": [],
            "warnings": [],
        }

        city = self.resolve_city(plan)
        if city:
            weather_payload = self.load_weather_to_staging(city, start_date, end_date)
            if weather_payload["rows"]:
                external_context["datasets"].append(
                    {
                        "name": "weather_daily",
                        "title": f"{city}天气日序列",
                        "source": weather_payload["source"],
                        "row_count": weather_payload["row_count"],
                        "rows": weather_payload["rows"],
                        "preview_rows": weather_payload["rows"][:5],
                        "metadata": {
                            "city": city,
                            "avg_temperature": weather_payload["avg_temperature"],
                            "total_precipitation": weather_payload["total_precipitation"],
                            "start_date": start_date.isoformat(),
                            "end_date": end_date.isoformat(),
                        },
                    }
                )
                external_context["summary"].append(
                    f"{city}天气已入库，均温 {weather_payload['avg_temperature']}°C，累计降水 {weather_payload['total_precipitation']} mm。"
                )
            elif weather_payload.get("warning"):
                external_context["warnings"].append(weather_payload["warning"])

        wants_fx = include_external_data or ("汇率" in query)
        if wants_fx:
            fx_payload = self.load_fx_to_staging("USD", "CNY", start_date, end_date)
            if fx_payload["rows"]:
                external_context["datasets"].append(
                    {
                        "name": "usd_cny_fx",
                        "title": "USD/CNY 汇率日序列",
                        "source": fx_payload["source"],
                        "row_count": fx_payload["row_count"],
                        "rows": fx_payload["rows"],
                        "preview_rows": fx_payload["rows"][:5],
                        "metadata": {
                            "base_currency": "USD",
                            "target_currency": "CNY",
                            "first_rate": fx_payload["first_rate"],
                            "last_rate": fx_payload["last_rate"],
                            "start_date": start_date.isoformat(),
                            "end_date": end_date.isoformat(),
                        },
                    }
                )
                external_context["summary"].append(
                    f"USD/CNY 汇率已入库，区间起点 {fx_payload['first_rate']}，终点 {fx_payload['last_rate']}。"
                )
            elif fx_payload.get("warning"):
                external_context["warnings"].append(fx_payload["warning"])

        if not external_context["summary"] and not external_context["warnings"]:
            external_context["warnings"].append("外部数据未返回有效结果。")
        return external_context

    def resolve_city(self, plan: dict[str, Any]) -> str | None:
        filters = plan.get("filters") or {}
        region = filters.get("region")
        if region and region in REGION_CITY_MAP:
            return REGION_CITY_MAP[region]
        return "上海"

    def fetch_weather_daily(self, city: str, start_date: date, end_date: date) -> dict[str, Any]:
        if not self.settings.external_weather_enabled:
            return {
                "source": "open-meteo",
                "rows": [],
                "warning": "External weather integration is disabled.",
            }

        today = date.today()
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        if start_date > today:
            return {
                "source": "open-meteo",
                "rows": [],
                "warning": f"Weather API does not provide future history for {start_date.isoformat()} to {end_date.isoformat()}.",
            }

        effective_end = min(end_date, today)
        endpoint = "https://archive-api.open-meteo.com/v1/archive"

        try:
            with httpx.Client(timeout=20, follow_redirects=True, verify=False) as client:
                geo = client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": city, "count": 1, "language": "zh", "format": "json"},
                )
                geo.raise_for_status()
                results = geo.json().get("results") or []
                if not results:
                    return {
                        "source": "open-meteo",
                        "rows": [],
                        "warning": f"No geocoding result for {city}.",
                    }
                latitude = results[0]["latitude"]
                longitude = results[0]["longitude"]

                weather = client.get(
                    endpoint,
                    params={
                        "latitude": latitude,
                        "longitude": longitude,
                        "start_date": start_date.isoformat(),
                        "end_date": effective_end.isoformat(),
                        "daily": "temperature_2m_mean,precipitation_sum",
                        "timezone": "Asia/Shanghai",
                    },
                )
                weather.raise_for_status()
                payload = weather.json()
        except httpx.HTTPError as exc:
            return {
                "source": "open-meteo",
                "rows": [],
                "warning": f"Weather fetch failed: {exc}",
            }

        daily = payload.get("daily") or {}
        times = daily.get("time") or []
        temps = daily.get("temperature_2m_mean") or []
        precipitation = daily.get("precipitation_sum") or []
        fetched_at = datetime.now(UTC).replace(tzinfo=None)
        rows = []
        for index, day_iso in enumerate(times):
            rows.append(
                {
                    "dt": date.fromisoformat(day_iso),
                    "temperature_mean": temps[index] if index < len(temps) else None,
                    "precipitation_sum": precipitation[index] if index < len(precipitation) else None,
                    "source_name": "open-meteo",
                    "fetched_at": fetched_at,
                }
            )
        return {
            "source": "open-meteo",
            "rows": rows,
        }

    def load_weather_to_staging(self, city: str, start_date: date, end_date: date) -> dict[str, Any]:
        payload = self.fetch_weather_daily(city, start_date, end_date)
        rows = payload.get("rows", [])
        if not rows:
            return {
                "source": payload.get("source", "open-meteo"),
                "rows": [],
                "row_count": 0,
                "avg_temperature": None,
                "total_precipitation": None,
                "warning": payload.get("warning"),
            }
        self.database.replace_ext_weather_daily(city, rows)
        staged_rows = self.database.get_ext_weather_daily(city, start_date, end_date)
        temperatures = [row["temperature_mean"] for row in staged_rows if row.get("temperature_mean") is not None]
        precipitation = [row["precipitation_sum"] for row in staged_rows if row.get("precipitation_sum") is not None]
        return {
            "source": payload.get("source", "open-meteo"),
            "rows": staged_rows,
            "row_count": len(staged_rows),
            "avg_temperature": round(sum(temperatures) / len(temperatures), 2) if temperatures else None,
            "total_precipitation": round(sum(precipitation), 2) if precipitation else None,
        }

    def fetch_fx_series(
        self,
        base_currency: str,
        target_currency: str,
        start_date: date,
        end_date: date,
    ) -> dict[str, Any]:
        if start_date > end_date:
            start_date, end_date = end_date, start_date

        try:
            with httpx.Client(timeout=20, follow_redirects=True, verify=False) as client:
                response = client.get(
                    f"https://api.frankfurter.app/{start_date.isoformat()}..{end_date.isoformat()}",
                    params={
                        "from": base_currency.upper(),
                        "to": target_currency.upper(),
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            return {
                "source": "frankfurter",
                "rows": [],
                "warning": f"FX fetch failed: {exc}",
            }

        rates = payload.get("rates") or {}
        fetched_at = datetime.now(UTC).replace(tzinfo=None)
        rows = []
        for day_iso in sorted(rates.keys()):
            rate_value = rates[day_iso].get(target_currency.upper())
            if rate_value is None:
                continue
            rows.append(
                {
                    "dt": date.fromisoformat(day_iso),
                    "rate_value": float(rate_value),
                    "source_name": "frankfurter",
                    "fetched_at": fetched_at,
                }
            )
        return {
            "source": "frankfurter",
            "rows": rows,
        }

    def load_fx_to_staging(
        self,
        base_currency: str,
        target_currency: str,
        start_date: date,
        end_date: date,
    ) -> dict[str, Any]:
        payload = self.fetch_fx_series(base_currency, target_currency, start_date, end_date)
        rows = payload.get("rows", [])
        if not rows:
            return {
                "source": payload.get("source", "frankfurter"),
                "rows": [],
                "row_count": 0,
                "first_rate": None,
                "last_rate": None,
                "warning": payload.get("warning"),
            }
        self.database.replace_ext_fx_daily(base_currency, target_currency, rows)
        staged_rows = self.database.get_ext_fx_daily(base_currency, target_currency, start_date, end_date)
        rates = [row["rate_value"] for row in staged_rows if row.get("rate_value") is not None]
        return {
            "source": payload.get("source", "frankfurter"),
            "rows": staged_rows,
            "row_count": len(staged_rows),
            "first_rate": round(rates[0], 4) if rates else None,
            "last_rate": round(rates[-1], 4) if rates else None,
        }

    @staticmethod
    def _coerce_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value)
        return None
