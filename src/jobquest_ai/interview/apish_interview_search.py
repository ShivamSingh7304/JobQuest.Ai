"""API.SH client for AmbitionBox interview experiences."""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.api.sh"
DEFAULT_TIMEOUT = 120.0


class ApishInterviewSearchError(Exception):
    """Raised when API.SH interview retrieval fails."""


def _clean(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _first_text(data: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = _clean(data.get(key))
        if value:
            return value
    return None


def _question_record(
    value: Any,
    context: dict[str, Any],
    *,
    company: str,
    designation: str | None,
) -> dict[str, Any] | None:
    if isinstance(value, str):
        question = value.strip()
        answer = None
        metadata = {}
    elif isinstance(value, dict):
        question = _first_text(
            value,
            "question",
            "question_text",
            "asked_question",
            "text",
        )
        answer = _first_text(value, "answer", "answer_text", "response")
        metadata = value
    else:
        return None

    if not question:
        return None

    source_url = _first_text(
        metadata,
        "source_url",
        "url",
        "link",
        "interview_url",
    ) or _first_text(context, "source_url", "url", "link")

    return {
        "question": question,
        "answer": answer,
        "difficulty": _first_text(metadata, "difficulty")
        or _first_text(context, "difficulty"),
        "category": _first_text(metadata, "category", "type")
        or _first_text(context, "category", "type"),
        "preparation_tips": _first_text(
            metadata, "preparation_tips", "preparation", "tips"
        ) or _first_text(context, "preparation_tips", "preparation", "tips"),
        "skills": metadata.get("skills") or context.get("skills") or [],
        "company": company,
        "designation": designation,
        "source": "ambitionbox",
        "source_url": source_url,
    }


def _extract_questions(
    payload: Any,
    *,
    company: str,
    designation: str | None,
) -> list[dict[str, Any]]:
    """Extract question-shaped records from API.SH's response."""

    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def visit(value: Any, context: dict[str, Any] | None = None) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item, context)
            return
        if not isinstance(value, dict):
            return

        current_context = {**(context or {}), **value}
        for key in ("question", "question_text", "asked_question"):
            if key in value:
                record = _question_record(
                    value,
                    current_context,
                    company=company,
                    designation=designation,
                )
                if record:
                    fingerprint = re.sub(r"\W+", " ", record["question"].lower()).strip()
                    if fingerprint and fingerprint not in seen:
                        seen.add(fingerprint)
                        found.append(record)

        for key in ("questions", "interview_questions", "top_questions"):
            child = value.get(key)
            if isinstance(child, list):
                for item in child:
                    record = _question_record(
                        item,
                        value,
                        company=company,
                        designation=designation,
                    )
                    if record:
                        fingerprint = re.sub(r"\W+", " ", record["question"].lower()).strip()
                        if fingerprint and fingerprint not in seen:
                            seen.add(fingerprint)
                            found.append(record)
                    visit(item, value)

        for key, child in value.items():
            if key not in {"questions", "interview_questions", "top_questions"}:
                if isinstance(child, (dict, list)):
                    visit(child, current_context)

    visit(payload)
    return found


class ApishInterviewSearch:
    """Retrieve public AmbitionBox interview experiences through API.SH."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        client: httpx.Client | None = None,
    ):
        self.api_key = api_key or os.getenv("APISH_API_KEY")
        self.base_url = (base_url or os.getenv("APISH_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "ApishInterviewSearch":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def search_interviews(
        self,
        company: str,
        designation: str | None = None,
        experience: str | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise ApishInterviewSearchError("APISH_API_KEY is not configured.")
        if not isinstance(company, str) or not company.strip():
            raise ValueError("company must be a non-empty string")
        if experience is not None and experience not in {"fresher", "experienced"}:
            raise ValueError("experience must be fresher or experienced")

        params: dict[str, str] = {"company": company.strip()}
        if designation and designation.strip():
            params["designation"] = designation.strip()
        if experience:
            params["experience"] = experience

        try:
            response = self._client.get(
                f"{self.base_url}/ambitionbox/v1/interviews",
                params=params,
                headers={"x-api-key": self.api_key},
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            raise ApishInterviewSearchError("API.SH interview request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                message = "API.SH rejected the API key."
            elif status == 402:
                message = "API.SH credits are insufficient."
            elif status == 404:
                message = "No AmbitionBox interview data was found."
            else:
                message = f"API.SH returned HTTP {status}."
            raise ApishInterviewSearchError(message) from exc
        except httpx.RequestError as exc:
            raise ApishInterviewSearchError("Could not connect to API.SH.") from exc
        except ValueError as exc:
            raise ApishInterviewSearchError("API.SH returned invalid JSON.") from exc

        if not isinstance(payload, dict):
            raise ApishInterviewSearchError("API.SH returned an invalid response.")
        if payload.get("success") is False:
            raise ApishInterviewSearchError(
                _clean(payload.get("error")) or "API.SH interview lookup failed."
            )

        questions = _extract_questions(
            payload,
            company=company.strip(),
            designation=designation.strip() if designation else None,
        )
        logger.info(
            "apish_ambitionbox_interviews_fetched company=%s designation=%s count=%s",
            company.strip(),
            designation,
            len(questions),
        )
        return {
            "company": company.strip(),
            "designation": designation.strip() if designation else None,
            "questions": questions,
            "fetched_at": payload.get("fetched_at"),
            "credits_used": payload.get("credits_used"),
        }
