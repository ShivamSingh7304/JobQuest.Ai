"""Authenticated dashboard data for the current user's Overview page."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from jobquest_ai.api.schemas import OverviewResponse
from jobquest_ai.auth.dependencies import get_current_user
from jobquest_ai.database.connection import get_db
from jobquest_ai.database.models.user import User
from jobquest_ai.database.repositories.application_repository import ApplicationRepository
from jobquest_ai.database.repositories.resume_repository import ResumeRepository

router = APIRouter(prefix="/overview", tags=["Overview"])


@router.get("", response_model=OverviewResponse)
def get_overview(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> OverviewResponse:
    applications = ApplicationRepository(db).list_by_user(current_user.id, limit=100)
    resumes = ResumeRepository(db).list_by_user(current_user.id, limit=100)
    period_start = (datetime.now(timezone.utc) - timedelta(days=30)).replace(tzinfo=None)
    active_statuses = {"saved", "pending_approval", "approved", "submitted", "interviewing"}
    submitted_statuses = {"submitted", "interviewing", "offer", "rejected"}
    responded_statuses = {"interviewing", "offer", "rejected"}
    recent = [
        {
            "id": item.id,
            "role": item.job.title if item.job else "Unknown role",
            "company": item.job.company if item.job else "Unknown company",
            "stage": {
                "pending_approval": "In review",
                "approved": "Approved",
                "submitted": "Applied",
                "interviewing": "Interview",
            }.get(item.status, item.status.replace("_", " ").title()),
            "status": item.status,
            "updated_at": item.updated_at,
        }
        for item in applications[:5]
    ]
    return OverviewResponse(
        active_applications=sum(item.status in active_statuses for item in applications),
        interviewing_applications=sum(item.status == "interviewing" for item in applications),
        saved_opportunities=sum(item.status == "saved" for item in applications),
        resume_count=len(resumes),
        applications_this_period=sum(
            item.created_at and item.created_at >= period_start for item in applications
        ),
        pending_reviews=sum(item.status == "pending_approval" for item in applications),
        response_rate=round(
            sum(item.status in responded_statuses for item in applications)
            / max(sum(item.status in submitted_statuses for item in applications), 1),
            2,
        ),
        last_updated_at=datetime.now(timezone.utc),
        funnel={
            "saved": sum(item.status == "saved" for item in applications),
            "applied": sum(item.status in {"approved", "submitted"} for item in applications),
            "in_review": sum(item.status == "pending_approval" for item in applications),
            "interviewing": sum(item.status == "interviewing" for item in applications),
            "offers": sum(item.status == "offer" for item in applications),
        },
        recent_applications=recent,
    )
