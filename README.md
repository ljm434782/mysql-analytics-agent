# MySQL Analytics Agent

一个面向 MySQL 的自然语言数据分析 Agent。输入一句中文分析需求，系统会自动完成分析规划、只读 SQL 生成与修复、多查询执行、图表生成、外部数据增强，以及 Markdown / HTML / PDF 报告导出。

当前实现是本地优先方案：

- 数据库默认连接本地 MySQL
- 模型默认连接本地 Ollama
- Web 界面、API、MCP server 使用同一套运行时能力

## 效果预览

### Web 界面

![Web UI](docs/screenshots/ui-overview.png)

### 多查询图表产出

![Analytics Output Overview](docs/screenshots/analysis-overview.png)

### 外部数据增强

![External Data Signals](docs/screenshots/external-signals.png)

> 上面的图片来自仓库当前版本的真实运行结果与产物整理图。

## 核心能力

- 自然语言分析请求转结构化分析计划
- 基于本地模型的 NL2SQL 生成与 SQL 错误修复
- 只读 SQL 校验与 `EXPLAIN`
- 单次请求拆分为多条查询并联分析
- 主图 + 辅助图切换式图表面板，避免多图平铺混乱
- 图表导出为 PNG 和 JSON Spec
- 报告导出为 Markdown / HTML / PDF
- 外部数据增强，当前接入天气和汇率
- MCP server 暴露数据库、知识库、报告和外部数据能力

## 端到端流程

1. 用户输入自然语言分析需求
2. `PlanningService` 解析时间范围、指标、维度、业务术语和是否需要外部数据
3. `SQLAgentService` 生成只读 SQL，并在失败时基于错误信息进行修复
4. `AnalyticsWorkflow` 执行主查询和拆解查询
5. `ChartService` 产出图表 spec 和 PNG
6. `ReportingService` 输出 `report.md`、`report.html`、`report.pdf`
7. 前端统一展示分析计划、关键结论、多查询面板和图表标签页

## 技术栈

- 后端: `FastAPI`, `LangGraph`, `SQLAlchemy`, `Pandas`, `PyMySQL`
- 模型调用: `Ollama`, `httpx`
- 图表与报告: `ECharts`, `matplotlib`, `Jinja2`, `reportlab`
- Agent 接口: `MCP`
- 数据增强: `Open-Meteo`, `Frankfurter`

## 目录结构

```text
backend/
  app/
    api/                 # HTTP API
    services/            # planning / sql / analytics / charts / reporting
    templates/           # report templates
  mcp_servers/           # mysql / knowledge / report / webdata
data/
  knowledge/             # knowledge base
  sql/                   # schema files
frontend/
scripts/
artifacts/               # runtime outputs: charts / datasets / reports
docs/
  screenshots/           # README preview images
```

## 快速开始

### 1. 安装依赖

```bash
pip install -e .
```

### 2. 配置环境变量

仓库已提供 `.env.example`。默认配置就是本地 MySQL + 本地 Ollama：

```env
ANALYTICS_DATABASE_URL=mysql+pymysql://root:@127.0.0.1:3306/analytics_agent
AUTO_CREATE_DATABASE=true

OLLAMA_BASE_URL=http://127.0.0.1:11435
PLANNER_MODEL=qwen2.5:14b
WRITER_MODEL=qwen2.5:14b
SQL_MODEL=qwen2.5-coder:14b
CODER_MODEL=qwen2.5-coder:14b
ANALYST_USE_LLM=true
ANALYST_FORCE_LLM=true

EXTERNAL_WEATHER_ENABLED=true
```

说明：

- `AUTO_CREATE_DATABASE=true` 时会自动创建 `analytics_agent`
- 默认演示数据会在初始化时自动种入
- `ANALYST_FORCE_LLM=true` 表示优先走模型，不退回到纯规则匹配

### 3. 确认本地模型端点可用

```bash
curl http://127.0.0.1:11435/api/tags
```

如果这里不通，`/api/health` 仍然可能正常，但实际分析请求会返回 `500`。

### 4. 启动服务

```bash
python -m scripts.start_api
```

打开：

```text
http://127.0.0.1:8000
```

## API 调用示例

```bash
curl -X POST http://127.0.0.1:8000/api/analysis/run \
  -H "Content-Type: application/json" \
  -d "{\"query\":\"分析 2026 年一季度华东区销量下降原因，输出图表、拆解查询和报告\",\"include_external_data\":true}"
```

返回结果包含：

- `plan`
- `summary`
- `queries`
- `charts`
- `external_context`
- `report_paths`

## 示例请求

- `分析 2026 年一季度华东区销量下降原因，输出图表、拆解查询和报告`
- `华东区 2026 年一季度品类销售额对比`
- `按月看 2026 年一季度华东区家电销量`
- `分析最近 90 天电商渠道订单数变化`
- `分析 2026 年一季度华东区销量下降原因，结合天气与汇率因素输出报告`

## 产物输出

每次分析会在 `artifacts/<session_code>/` 下生成：

- `charts/*.png`
- `charts/*.json`
- `datasets/*.csv`
- `report.md`
- `report.html`
- `report.pdf`

## MCP Servers

可以直接单独启动：

```bash
python -m backend.mcp_servers.mysql_server
python -m backend.mcp_servers.knowledge_server
python -m backend.mcp_servers.report_server
python -m backend.mcp_servers.webdata_server
```

对应能力：

- `mysql_server`: 表结构、只读 SQL、数据访问
- `knowledge_server`: 指标和业务知识检索
- `report_server`: 报告输出相关能力
- `webdata_server`: 天气、汇率、地区到城市映射、外部数据入库

## 当前默认模型配置

默认建议组合：

- 规划/总结: `qwen2.5:14b`
- SQL/代码: `qwen2.5-coder:14b`

如果本地模型名称不同，直接修改 `.env` 即可，不需要改代码。

## 常见问题

### 1. `/api/analysis/run` 返回 500

优先检查：

- `OLLAMA_BASE_URL` 是否正确
- `http://127.0.0.1:11435/api/tags` 是否能列出模型
- `.env` 中模型名是否真实存在

### 2. MySQL 连不上

优先检查：

- 本地 MySQL 是否已启动
- `ANALYTICS_DATABASE_URL` 是否正确
- `root` 是否允许无密码本地访问

### 3. 为什么 API 健康检查正常，但分析失败

`/api/health` 只说明 FastAPI 服务在线，不说明模型端点和数据库都可用。真正的分析请求还依赖：

- MySQL 可连接
- Ollama 模型端点可连接
- 指定模型名称存在

## 适合扩展的方向

- 接更多实时外部数据源
- 增加更多业务知识库和 RAG 检索
- 把图表和报告模板进一步产品化
- 对接更复杂的 MCP agent 编排
