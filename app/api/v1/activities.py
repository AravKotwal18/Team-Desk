"""Read-only workspace activity routes under /api/v1/workspaces/{workspace_id}/activities."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_active_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.activity import ActivityListResponse, ActivityResponse
from app.services import activity_service

router = APIRouter(prefix="/workspaces/{workspace_id}/activities", tags=["activities"])


@router.get(
    "",
    response_model=ActivityListResponse,
    status_code=status.HTTP_200_OK,
    summary="List activity logs for an accessible workspace (newest first)",
)
def list_workspace_activities(
    workspace_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> ActivityListResponse:
    items, total = activity_service.list_workspace_activities(
        db, workspace_id, current_user=current_user, limit=limit, offset=offset
    )
    return ActivityListResponse(
        items=[ActivityResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
