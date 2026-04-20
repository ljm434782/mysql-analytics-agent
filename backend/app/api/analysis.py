from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.runtime import get_runtime
from backend.app.schemas import AnalysisRequest, AnalysisResponse, SessionBundleResponse


router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/analysis/run", response_model=AnalysisResponse)
def run_analysis(request: AnalysisRequest) -> AnalysisResponse:
    runtime = get_runtime()
    try:
        result = runtime.workflow.run(
            query=request.query,
            include_external_data=request.include_external_data,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return AnalysisResponse.model_validate(result)


@router.get("/sessions/{session_code}", response_model=SessionBundleResponse)
def get_session(session_code: str) -> SessionBundleResponse:
    runtime = get_runtime()
    try:
        bundle = runtime.database.get_session_bundle(session_code)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found") from exc
    return SessionBundleResponse.model_validate(bundle)

