from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from backend.app.runtime import get_runtime


runtime = get_runtime()
mcp = FastMCP("report-analytics-mcp")


@mcp.tool()
def get_session_bundle(session_code: str) -> dict:
    return runtime.database.get_session_bundle(session_code)


@mcp.tool()
def list_artifacts(session_code: str) -> list[dict]:
    return runtime.database.get_session_bundle(session_code)["artifacts"]


@mcp.resource("report://template/default")
def report_template() -> str:
    return runtime.settings.report_template_path.read_text(encoding="utf-8")


@mcp.prompt()
def report_brief(session_code: str) -> str:
    bundle = runtime.database.get_session_bundle(session_code)
    return (
        f"请基于以下会话信息审阅报告是否可信。\n"
        f"会话编号: {session_code}\n"
        f"分析计划: {json.dumps(bundle.get('analysis_plan'), ensure_ascii=False)}\n"
        f"摘要: {bundle.get('summary_text')}\n"
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

