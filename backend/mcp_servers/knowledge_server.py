from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from backend.app.runtime import get_runtime


runtime = get_runtime()
mcp = FastMCP("knowledge-analytics-mcp")


@mcp.tool()
def search_knowledge(query: str, top_k: int = 4) -> list[dict]:
    hits = runtime.knowledge.search_knowledge(query, top_k=top_k)
    return [item.payload | {"score": item.score} for item in hits]


@mcp.tool()
def resolve_business_term(term: str) -> dict | None:
    return runtime.knowledge.resolve_business_term(term)


@mcp.tool()
def get_metric_definition(metric_name: str) -> dict | None:
    return runtime.knowledge.get_metric_definition(metric_name)


@mcp.resource("kb://metrics/catalog")
def metric_catalog() -> str:
    return json.dumps(runtime.knowledge.list_metrics(), ensure_ascii=False, indent=2)


@mcp.resource("kb://dimensions/catalog")
def dimension_catalog() -> str:
    return json.dumps(runtime.knowledge.list_dimensions(), ensure_ascii=False, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

