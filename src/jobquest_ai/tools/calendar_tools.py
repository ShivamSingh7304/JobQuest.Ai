"""Calendar tools exposed to the authenticated career coach."""

import asyncio
import contextvars
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.tools import tool
from sqlalchemy.orm import Session

from jobquest_ai.database.models.calendar_connection import CalendarConnection
from jobquest_ai.mcp.client import (
    create_calendar_event_rest,
    delete_calendar_event_rest,
    list_calendar_events_rest,
    update_calendar_event_rest,
)

_calendar_context: contextvars.ContextVar[tuple[Session, int] | None] = contextvars.ContextVar(
    "jobquest_calendar_context", default=None
)
logger = logging.getLogger(__name__)


def resolve_calendar_datetime(
    value: str,
    time_zone: str = "Asia/Calcutta",
    now: datetime | None = None,
) -> datetime:
    """Resolve an ISO timestamp or a clear relative/local calendar time."""
    text = value.strip()
    if not text:
        raise ValueError("A calendar timestamp is required.")

    try:
        zone = ZoneInfo(time_zone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("The calendar timezone is invalid.") from exc

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=zone)
        return parsed
    except ValueError:
        pass

    current = now or datetime.now(zone)
    if current.tzinfo is None:
        current = current.replace(tzinfo=zone)
    else:
        current = current.astimezone(zone)

    relative_match = re.search(r"\b(today|tomorrow)\b", text, re.IGNORECASE)
    if relative_match:
        day_offset = 1 if relative_match.group(1).lower() == "tomorrow" else 0
        calendar_day = (current + timedelta(days=day_offset)).date()
    else:
        explicit_date = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if not explicit_date:
            raise ValueError("Use an ISO 8601 timestamp or an explicit date.")
        try:
            calendar_day = datetime.strptime(explicit_date.group(1), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("The calendar date is invalid.") from exc

    time_match = re.search(
        r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\b",
        text,
        re.IGNORECASE,
    )
    if not time_match:
        raise ValueError("Include an explicit start or end time.")

    hour = int(time_match.group(1))
    minute = int(time_match.group(2) or "0")
    meridiem = (time_match.group(3) or "").lower()
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValueError("The calendar time is invalid.")
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    elif hour > 23:
        raise ValueError("The calendar time is invalid.")
    if minute > 59:
        raise ValueError("The calendar time is invalid.")

    return datetime.combine(calendar_day, datetime.min.time(), tzinfo=zone).replace(
        hour=hour,
        minute=minute,
    )


def set_calendar_context(db: Session, user_id: int):
    return _calendar_context.set((db, user_id))


def reset_calendar_context(token: contextvars.Token):
    _calendar_context.reset(token)


def _connection():
    context = _calendar_context.get()
    if context is None:
        return None
    db, user_id = context
    return db.query(CalendarConnection).filter_by(user_id=user_id).first()


@tool
def list_calendar_events_for_chat(query: str = "") -> str:
    """Find upcoming calendar events by optional title, location, or description.

    Use this before editing or deleting an event when the user gives a name
    instead of an event ID. Return the matching event IDs to the user.
    """
    logger.info("calendar_list_started query_length=%s", len(query))
    connection = _connection()
    if connection is None:
        return json.dumps({"success": False, "error": "Connect Google Calendar first."})
    now = datetime.now(timezone.utc)
    try:
        payload = asyncio.run(list_calendar_events_rest(connection.access_token, start_time=now.isoformat(), end_time=(now.replace(year=now.year + 1)).isoformat(), time_zone="Asia/Calcutta"))
        events = payload.get("events", [])
        terms = query.lower().split()
        if terms:
            events = [event for event in events if all(term in json.dumps(event).lower() for term in terms)]
        logger.info("calendar_list_completed event_count=%s", len(events))
        return json.dumps({"success": True, "events": [{"id": e.get("id"), "title": e.get("summary"), "start": e.get("start"), "end": e.get("end")} for e in events]}, default=str)
    except Exception as exc:
        logger.exception("calendar_list_failed")
        return json.dumps({"success": False, "error": str(exc)})


@tool
def create_calendar_event(
    title: str,
    start_time: str,
    end_time: str,
    description: str = "",
    location: str = "",
    time_zone: str = "Asia/Calcutta",
) -> str:
    """Create a Google Calendar event after the user clearly requests scheduling it.

    start_time and end_time may be ISO 8601 timestamps or clear values such as
    "tomorrow 11 am". Resolve relative dates against the supplied timezone and
    never assume a missing date or time.
    """
    logger.info("calendar_create_started title=%s", title)
    context = _calendar_context.get()
    if context is None:
        return json.dumps({"success": False, "error": "Calendar context is unavailable."})
    if not title.strip() or not start_time.strip() or not end_time.strip():
        return json.dumps({"success": False, "error": "title, start_time, and end_time are required."})
    try:
        start = resolve_calendar_datetime(start_time, time_zone)
        end = resolve_calendar_datetime(end_time, time_zone)
    except ValueError as exc:
        return json.dumps({"success": False, "error": str(exc)})
    if end <= start:
        return json.dumps({"success": False, "error": "end_time must be after start_time."})

    db, user_id = context
    connection = _connection()
    if connection is None:
        return json.dumps({"success": False, "error": "Connect Google Calendar before scheduling an event."})
    try:
        result = asyncio.run(create_calendar_event_rest(
            connection.access_token,
            title=title.strip(),
            start_time=start.isoformat(),
            end_time=end.isoformat(),
            description=description.strip(),
            location=location.strip(),
            time_zone=time_zone,
        ))
    except Exception as exc:
        return json.dumps({"success": False, "error": str(exc)})
    logger.info("calendar_create_completed event_id=%s", result.get("id"))
    return json.dumps({
        "success": True,
        "event_id": result.get("id"),
        "title": result.get("summary", title.strip()),
        "start_time": result.get("start", {}).get("dateTime", start.isoformat()),
        "end_time": result.get("end", {}).get("dateTime", end.isoformat()),
        "calendar_link": result.get("htmlLink"),
    })


@tool
def update_calendar_event(
    event_id: str,
    title: str = "",
    start_time: str = "",
    end_time: str = "",
    description: str = "",
    location: str = "",
    confirmed: bool = False,
) -> str:
    """Edit a Google Calendar event after confirming the exact event and changes."""
    logger.info("calendar_update_started event_id=%s confirmed=%s", event_id, confirmed)
    connection = _connection()
    if connection is None:
        return json.dumps({"success": False, "error": "Connect Google Calendar first."})
    changes = {key: value for key, value in {"title": title, "start_time": start_time, "end_time": end_time, "description": description, "location": location}.items() if value}
    if not confirmed:
        return json.dumps({"success": False, "confirmation_required": True, "event_id": event_id, "changes": changes})
    try:
        result = asyncio.run(update_calendar_event_rest(connection.access_token, event_id=event_id, title=title or None, start_time=start_time or None, end_time=end_time or None, description=description or None, location=location or None))
        logger.info("calendar_update_completed event_id=%s", result.get("id"))
        return json.dumps({"success": True, "event_id": result.get("id"), "title": result.get("summary"), "calendar_link": result.get("htmlLink")})
    except Exception as exc:
        logger.exception("calendar_update_failed event_id=%s", event_id)
        logger.exception("calendar_create_failed")
        return json.dumps({"success": False, "error": str(exc)})


@tool
def delete_calendar_event(event_id: str, confirmed: bool = False) -> str:
    """Delete a Google Calendar event only after explicit user confirmation."""
    logger.info("calendar_delete_started event_id=%s confirmed=%s", event_id, confirmed)
    connection = _connection()
    if connection is None:
        return json.dumps({"success": False, "error": "Connect Google Calendar first."})
    if not confirmed:
        return json.dumps({"success": False, "confirmation_required": True, "event_id": event_id})
    try:
        asyncio.run(delete_calendar_event_rest(connection.access_token, event_id=event_id))
        logger.info("calendar_delete_completed event_id=%s", event_id)
        return json.dumps({"success": True, "event_id": event_id, "deleted": True})
    except Exception as exc:
        logger.exception("calendar_delete_failed event_id=%s", event_id)
        return json.dumps({"success": False, "error": str(exc)})


TOOLS = [list_calendar_events_for_chat, create_calendar_event, update_calendar_event, delete_calendar_event]
