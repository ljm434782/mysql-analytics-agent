from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from backend.app.runtime import get_runtime


runtime = get_runtime()
mcp = FastMCP("mysql-analytics-mcp")


@mcp.tool()
def list_tables() -> list[str]:
    return runtime.database.list_tables()


@mcp.tool()
def describe_table(table_name: str) -> list[dict]:
    return runtime.database.describe_table(table_name)


@mcp.tool()
def preview_sql(sql_text: str) -> dict:
    return runtime.database.preview_sql(sql_text)


@mcp.tool()
def explain_sql(sql_text: str) -> str:
    return runtime.database.explain_sql(sql_text)


@mcp.tool()
def run_readonly_sql(sql_text: str) -> dict:
    frame, explain_output, elapsed_ms = runtime.database.run_readonly_sql(sql_text)
    return {
        "rows": frame.to_dict(orient="records"),
        "columns": frame.columns.tolist(),
        "row_count": len(frame),
        "elapsed_ms": elapsed_ms,
        "explain": explain_output,
    }


@mcp.resource("mysql://schema/catalog")
def schema_catalog() -> str:
    return json.dumps(runtime.database.get_schema_catalog(), ensure_ascii=False, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

