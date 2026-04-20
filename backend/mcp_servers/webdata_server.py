from __future__ import annotations

from datetime import date

from mcp.server.fastmcp import FastMCP

from backend.app.runtime import get_runtime


runtime = get_runtime()
mcp = FastMCP("webdata-analytics-mcp")


@mcp.tool()
def fetch_weather_daily(city: str, start_date_iso: str, end_date_iso: str) -> dict:
    return runtime.external.fetch_weather_daily(
        city,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def load_weather_to_staging(city: str, start_date_iso: str, end_date_iso: str) -> dict:
    return runtime.external.load_weather_to_staging(
        city,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def get_staged_weather(city: str, start_date_iso: str, end_date_iso: str) -> list[dict]:
    return runtime.database.get_ext_weather_daily(
        city,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def fetch_fx_series(base_currency: str, target_currency: str, start_date_iso: str, end_date_iso: str) -> dict:
    return runtime.external.fetch_fx_series(
        base_currency,
        target_currency,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def load_fx_to_staging(base_currency: str, target_currency: str, start_date_iso: str, end_date_iso: str) -> dict:
    return runtime.external.load_fx_to_staging(
        base_currency,
        target_currency,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def get_staged_fx(base_currency: str, target_currency: str, start_date_iso: str, end_date_iso: str) -> list[dict]:
    return runtime.database.get_ext_fx_daily(
        base_currency,
        target_currency,
        date.fromisoformat(start_date_iso),
        date.fromisoformat(end_date_iso),
    )


@mcp.tool()
def resolve_region_city(region: str) -> dict:
    city = runtime.external.resolve_city({"filters": {"region": region}})
    return {"region": region, "city": city}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
