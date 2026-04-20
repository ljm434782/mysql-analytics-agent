from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.analysis import router as api_router
from backend.app.config import get_settings
from backend.app.runtime import get_runtime


settings = get_settings()
runtime = get_runtime()

app = FastAPI(title=settings.app_name)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.mount("/artifacts", StaticFiles(directory=settings.artifacts_dir), name="artifacts")


@app.on_event("startup")
def on_startup() -> None:
    runtime.initialize()


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    return FileResponse(settings.frontend_path)

