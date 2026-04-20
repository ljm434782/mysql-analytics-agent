from __future__ import annotations

import json

from backend.app.runtime import get_runtime


def main() -> None:
    runtime = get_runtime()
    result = runtime.workflow.run(
        query="分析 2026 年一季度华东区销量下降原因，输出图表和报告",
        include_external_data=False,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
