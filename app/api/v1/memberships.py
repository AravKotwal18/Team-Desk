"""Workspace membership routes under /api/v1/workspaces/{workspace_id}/members."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_active_user
from app.core.database import get_db
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.membership import (
    MembershipAddRequest,
    MembershipListResponse,
    MembershipResponse,
    MembershipUpdateRequest,
)
from app.services import membership_service

router = APIRouter(prefix="/workspaces/{workspace_id}/members", tags=["memberships"])


def _to_response(membership: WorkspaceMember, user: User) -> MembershipResponse:
    return MembershipResponse(
        id=membership.id,
        workspace_id=membership.workspace_id,
        user_id=user.id,
        user_name=user.name,
        user_email=user.email,
        role=membership.role,
        joined_at=membership.joined_at,
    )


@router.post(
    "",
    response_model=MembershipResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an existing user to a workspace by email (owner only)",
)
def add_member(
    workspace_id: int,
    payload: MembershipAddRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MembershipResponse:
    membership, user = membership_service.add_member(
        db, workspace_id, payload, current_user=current_user
    )
    return _to_response(membership, user)


@router.get(
    "",
    response_model=MembershipListResponse,
    status_code=status.HTTP_200_OK,
    summary="List members of an accessible workspace",
)
def list_members(
    workspace_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MembershipListResponse:
    rows, total = membership_service.list_members(
        db, workspace_id, current_user=current_user, limit=limit, offset=offset
    )
    return MembershipListResponse(
        items=[_to_response(m, u) for m, u in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{user_id}",
    response_model=MembershipResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve membership details for a specific user",
)
def get_member(
    workspace_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MembershipResponse:
    membership, user = membership_service.get_member(
        db, workspace_id, user_id, current_user=current_user
    )
    return _to_response(membership, user)


@router.patch(
    "/{user_id}",
    response_model=MembershipResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a member's workspace role (owner only)",
)
def update_member_role(
    workspace_id: int,
    user_id: int,
    payload: MembershipUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MembershipResponse:
    membership, user = membership_service.update_member_role(
        db, workspace_id, user_id, payload, current_user=current_user
    )
    return _to_response(membership, user)


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member from a workspace (owner only)",
)
def remove_member(
    workspace_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Response:
    membership_service.remove_member(
        db, workspace_id, user_id, current_user=current_user
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
