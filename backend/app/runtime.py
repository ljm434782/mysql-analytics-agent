from __future__ import annotations

from functools import lru_cache

from backend.app.config import Settings, get_settings
from backend.app.services.analytics import AnalyticsService
from backend.app.services.charts import ChartService
from backend.app.services.database import DatabaseService
from backend.app.services.external import ExternalDataService
from backend.app.services.knowledge import KnowledgeService
from backend.app.services.llm import OllamaLLMService
from backend.app.services.planning import PlanningService
from backend.app.services.reporting import ReportingService
from backend.app.services.sql_agent import SQLAgentService
from backend.app.services.workflow import AnalyticsWorkflow


class AppRuntime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = DatabaseService(settings)
        self.knowledge = KnowledgeService(settings)
        self.llm = OllamaLLMService(settings)
        self.planning = PlanningService(settings, self.knowledge, self.llm)
        self.sql_agent = SQLAgentService(settings, self.database, self.knowledge, self.llm)
        self.analytics = AnalyticsService(settings, self.llm)
        self.charts = ChartService(settings, self.database)
        self.reporting = ReportingService(settings, self.database)
        self.external = ExternalDataService(settings, self.database)
        self.workflow = AnalyticsWorkflow(self)

    def initialize(self) -> None:
        self.database.initialize()


@lru_cache(maxsize=1)
def get_runtime() -> AppRuntime:
    runtime = AppRuntime(get_settings())
    runtime.initialize()
    return runtime
