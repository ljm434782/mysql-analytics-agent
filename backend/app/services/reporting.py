from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Template
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer

from backend.app.config import Settings
from backend.app.schemas import AnalysisPlan, ChartArtifact
from backend.app.services.database import DatabaseService


class ReportingService:
    def __init__(self, settings: Settings, database: DatabaseService) -> None:
        self.settings = settings
        self.database = database
        self.template = Template(settings.report_template_path.read_text(encoding="utf-8"))

    def build_report(
        self,
        session_code: str,
        plan: AnalysisPlan,
        findings: dict[str, Any],
        charts: list[ChartArtifact],
        sql_runs: list[dict[str, Any]],
        query_results: list[dict[str, Any]],
        external_context: dict[str, Any],
    ) -> dict[str, str]:
        session_dir = self.settings.artifacts_dir / session_code
        session_dir.mkdir(parents=True, exist_ok=True)

        title = "数据分析报告"
        markdown_path = session_dir / "report.md"
        html_path = session_dir / "report.html"
        pdf_path = session_dir / "report.pdf"

        markdown = self._render_markdown(
            title,
            session_code,
            plan,
            findings,
            charts,
            sql_runs,
            query_results,
            external_context,
        )
        markdown_path.write_text(markdown, encoding="utf-8")

        html = self.template.render(
            title=title,
            session_code=session_code,
            generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
            plan=plan,
            key_findings=findings["key_findings"],
            structured_points=findings["structured_points"],
            recommendations=findings["recommendations"],
            charts=[
                {
                    "title": chart.title,
                    "image_url": chart.image_path,
                    "commentary": findings["structured_points"][index] if index < len(findings["structured_points"]) else "",
                }
                for index, chart in enumerate(charts)
            ],
            query_results=query_results,
            external_context=external_context,
            sql_runs=sql_runs,
        )
        html_path.write_text(html, encoding="utf-8")
        self._render_pdf(title, markdown, charts, pdf_path)

        self.database.save_report(
            session_code,
            title,
            markdown_path=str(markdown_path.relative_to(self.settings.artifacts_dir.parent)),
            html_path=str(html_path.relative_to(self.settings.artifacts_dir.parent)),
            pdf_path=str(pdf_path.relative_to(self.settings.artifacts_dir.parent)),
            summary_text="\n".join(findings["key_findings"]),
        )
        for artifact_path, artifact_format in (
            (markdown_path, "md"),
            (html_path, "html"),
            (pdf_path, "pdf"),
        ):
            self.database.save_artifact(
                session_code,
                artifact_type="report",
                artifact_path=str(artifact_path.relative_to(self.settings.artifacts_dir.parent)),
                artifact_format=artifact_format,
                metadata={"title": title},
            )

        return {
            "markdown": f"/artifacts/{session_code}/report.md",
            "html": f"/artifacts/{session_code}/report.html",
            "pdf": f"/artifacts/{session_code}/report.pdf",
        }

    @staticmethod
    def _render_markdown(
        title: str,
        session_code: str,
        plan: AnalysisPlan,
        findings: dict[str, Any],
        charts: list[ChartArtifact],
        sql_runs: list[dict[str, Any]],
        query_results: list[dict[str, Any]],
        external_context: dict[str, Any],
    ) -> str:
        lines = [
            f"# {title}",
            "",
            f"- 会话编号: {session_code}",
            f"- 分析目标: {plan.goal}",
            f"- 指标: {plan.metric}",
            f"- 时间范围: {plan.start_date} ~ {plan.end_date}",
            "",
            "## 关键结论",
        ]
        lines.extend([f"- {item}" for item in findings["key_findings"]])
        lines.append("")
        lines.append("## 结构化发现")
        lines.extend([f"- {item}" for item in findings["structured_points"]])
        lines.append("")
        lines.append("## 建议动作")
        lines.extend([f"- {item}" for item in findings["recommendations"]])
        lines.append("")

        if external_context.get("datasets"):
            lines.append("## 外部数据")
            for dataset in external_context["datasets"]:
                lines.append(f"- {dataset['title']} ({dataset['source']}): {dataset['row_count']} rows")
            lines.append("")

        lines.append("## 图表")
        for chart in charts:
            lines.append(f"- {chart.title}: {chart.image_path or chart.spec_path}")
        lines.append("")

        lines.append("## 查询摘要")
        for query in query_results:
            lines.append(f"### {query['title']}")
            lines.append(f"- rows: {query['row_count']}, exec_ms: {query['exec_ms']}")
            if query["preview_rows"]:
                lines.append("- preview:")
                for row in query["preview_rows"][:3]:
                    lines.append(f"  - {row}")
            lines.append("")

        lines.append("## SQL 摘要")
        for run in sql_runs:
            lines.append(f"### {run['step_name']}")
            lines.append("```sql")
            lines.append(run["sql_text"])
            lines.append("```")
        return "\n".join(lines) + "\n"

    def _render_pdf(self, title: str, markdown: str, charts: list[ChartArtifact], output_path: Path) -> None:
        doc = SimpleDocTemplate(str(output_path), pagesize=A4)
        styles = getSampleStyleSheet()
        story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
        for paragraph in markdown.split("\n\n"):
            if not paragraph.strip():
                continue
            text = paragraph.replace("\n", "<br/>")
            story.append(Paragraph(text, styles["BodyText"]))
            story.append(Spacer(1, 10))

        for chart in charts:
            if chart.image_path:
                chart_file = self.settings.artifacts_dir.parent / chart.image_path.lstrip("/")
                if chart_file.exists():
                    story.append(Image(str(chart_file), width=500, height=240))
                    story.append(Spacer(1, 12))
        doc.build(story)
