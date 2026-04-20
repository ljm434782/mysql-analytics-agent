from __future__ import annotations

import json
import re
from typing import Any

import httpx

from backend.app.config import Settings


class LLMServiceError(RuntimeError):
    pass


class OllamaLLMService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def available_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=10, trust_env=False) as client:
                response = client.get(f"{self.settings.ollama_base_url}/api/tags")
                response.raise_for_status()
            payload = response.json()
            return [item["name"] for item in payload.get("models", [])]
        except Exception as exc:
            raise LLMServiceError(str(exc)) from exc

    def chat(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        *,
        json_mode: bool = False,
        temperature: float = 0.2,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {
                "temperature": temperature,
            },
        }
        if json_mode:
            payload["format"] = "json"

        try:
            with httpx.Client(timeout=self.settings.request_timeout_seconds, trust_env=False) as client:
                response = client.post(f"{self.settings.ollama_base_url}/api/chat", json=payload)
                response.raise_for_status()
        except Exception as exc:
            raise LLMServiceError(str(exc)) from exc

        return response.json().get("message", {}).get("content", "").strip()

    def chat_json(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        *,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        raw = self.chat(model, system_prompt, user_prompt, json_mode=True)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            extracted = self._extract_json(raw)
            if extracted:
                return extracted
        return fallback

    def generate(self, model: str, prompt: str, *, temperature: float = 0.0) -> str:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
            },
        }
        try:
            with httpx.Client(timeout=self.settings.request_timeout_seconds, trust_env=False) as client:
                response = client.post(f"{self.settings.ollama_base_url}/api/generate", json=payload)
                response.raise_for_status()
        except Exception as exc:
            raise LLMServiceError(str(exc)) from exc
        return response.json().get("response", "").strip()

    @staticmethod
    def _extract_json(raw: str) -> dict[str, Any] | None:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
