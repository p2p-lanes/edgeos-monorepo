import uuid

from fastapi import APIRouter, HTTPException, status
from loguru import logger
from sqlalchemy.exc import IntegrityError

from app.api.audit_log.access import (
    record_user_created,
    record_user_deleted,
    record_user_updated,
    user_snapshot,
)
from app.api.audit_log.actor import actor_from_user
from app.api.shared.enums import UserRole
from app.api.shared.response import ListModel, PaginationLimit, PaginationSkip, Paging
from app.api.user import crud
from app.api.user.crud import USER_EMAIL_TAKEN_DETAIL, is_user_email_conflict
from app.api.user.schemas import UserCreate, UserPublic, UserUpdate
from app.core.dependencies.users import (
    CurrentOperatorJwtOnly,
    CurrentUser,
    SessionDep,
    invalidate_user_cache,
)
from app.core.logging import recipient_ref

router = APIRouter(prefix="/users", tags=["users"])

ROLE_HIERARCHY = {
    UserRole.SUPERADMIN: [
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
        UserRole.OPERATOR,
        UserRole.VIEWER,
        UserRole.CHECK_IN_CONTROLLER,
    ],
    UserRole.ADMIN: [
        UserRole.ADMIN,
        UserRole.OPERATOR,
        UserRole.VIEWER,
        UserRole.CHECK_IN_CONTROLLER,
    ],
    UserRole.OPERATOR: [
        UserRole.VIEWER,
        UserRole.CHECK_IN_CONTROLLER,
    ],
    UserRole.VIEWER: [],
    UserRole.CHECK_IN_CONTROLLER: [],  # controllers create no one
}


@router.get("", response_model=ListModel[UserPublic])
def list_users(
    db: SessionDep,
    current_user: CurrentOperatorJwtOnly,
    skip: PaginationSkip = 0,
    limit: PaginationLimit = 100,
    tenant_id: uuid.UUID | None = None,
    role: UserRole | None = None,
    search: str | None = None,
) -> ListModel[UserPublic]:
    # Non-superadmins are scoped to their own tenant
    if current_user.role != UserRole.SUPERADMIN:
        tenant_id = current_user.tenant_id

    # Operators only see users they're allowed to manage (strictly lower roles)
    roles_in: list[UserRole] | None = None
    if current_user.role == UserRole.OPERATOR:
        roles_in = ROLE_HIERARCHY[UserRole.OPERATOR]
        if role is not None and role not in roles_in:
            return ListModel[UserPublic](
                results=[],
                paging=Paging(offset=skip, limit=limit, total=0),
            )

    users, total = crud.find_filtered(
        db,
        tenant_id=tenant_id,
        role=role,
        skip=skip,
        limit=limit,
        search=search,
        roles_in=roles_in,
    )

    return ListModel[UserPublic](
        results=[UserPublic.model_validate(u) for u in users],
        paging=Paging(
            offset=skip,
            limit=limit,
            total=total,
        ),
    )


@router.get("/me", response_model=UserPublic)
def get_current_user_info(
    current_user: CurrentUser,
) -> UserPublic:
    return current_user


@router.get("/{user_id}", response_model=UserPublic)
def get_user(
    user_id: uuid.UUID,
    db: SessionDep,
    current_user: CurrentOperatorJwtOnly,
) -> UserPublic:
    user = crud.get(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Non-superadmins can only view users in their tenant
    if (
        current_user.role != UserRole.SUPERADMIN
        and user.tenant_id != current_user.tenant_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access users from other tenants",
        )

    # Operators can only view users whose role is within their hierarchy
    if (
        current_user.role == UserRole.OPERATOR
        and user.role not in ROLE_HIERARCHY[UserRole.OPERATOR]
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot access this user",
        )

    return UserPublic.model_validate(user)


@router.post("", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def create_user(
    user_in: UserCreate,
    db: SessionDep,
    current_user: CurrentOperatorJwtOnly,
) -> UserPublic:
    allowed_roles = ROLE_HIERARCHY.get(current_user.role, [])
    if user_in.role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cannot create user with role '{user_in.role.value}'",
        )

    if current_user.role == UserRole.SUPERADMIN:
        # Superadmins can create superadmins (no tenant) or must provide tenant_id for others
        if user_in.role != UserRole.SUPERADMIN and user_in.tenant_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Superadmin must provide tenant_id for non-superadmin users",
            )
        # Superadmins creating other superadmins should not have tenant_id
        if user_in.role == UserRole.SUPERADMIN:
            user_in.tenant_id = None
    else:
        # Non-superadmins: derive tenant_id from current user (ignore any provided value)
        user_in.tenant_id = current_user.tenant_id

    # Backoffice emails are unique across all tenants.
    crud.ensure_email_available(db, user_in.email)

    try:
        user = crud.create(db, user_in, commit=False)
        record_user_created(db, actor=actor_from_user(current_user), user=user)
        db.commit()
    except IntegrityError as exc:
        # A concurrent request took the email between the check and the insert.
        db.rollback()
        if is_user_email_conflict(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=USER_EMAIL_TAKEN_DETAIL,
            ) from exc
        raise
    db.refresh(user)
    logger.info(
        "User created: {} by {}",
        recipient_ref(user.email),
        recipient_ref(current_user.email),
    )

    return UserPublic.model_validate(user)


@router.patch("/{user_id}", response_model=UserPublic)
def update_user(
    user_id: uuid.UUID,
    user_in: UserUpdate,
    db: SessionDep,
    current_user: CurrentOperatorJwtOnly,
) -> UserPublic:
    user = crud.get(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Non-superadmins can only update users in their tenant
    if (
        current_user.role != UserRole.SUPERADMIN
        and user.tenant_id != current_user.tenant_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot update users from other tenants",
        )

    # Nobody can change their own role, superadmins included (mirrors the
    # backoffice, which disables the role field when editing yourself).
    # Re-sending the current role is allowed so full-form saves keep working.
    if (
        user.id == current_user.id
        and user_in.role is not None
        and user_in.role != user.role
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot change your own role",
        )

    # Operators can only update users whose role is within their hierarchy
    if (
        current_user.role == UserRole.OPERATOR
        and user.role not in ROLE_HIERARCHY[UserRole.OPERATOR]
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot update this user",
        )

    # Non-superadmins cannot assign roles outside their hierarchy
    if current_user.role != UserRole.SUPERADMIN and user_in.role:
        allowed_roles = ROLE_HIERARCHY.get(current_user.role, [])
        if user_in.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cannot assign role '{user_in.role.value}'",
            )

    if user_in.email and user_in.email != user.email:
        # Backoffice emails are unique across all tenants.
        crud.ensure_email_available(db, user_in.email, exclude_user_id=user.id)

    before = user_snapshot(user)
    try:
        updated = crud.update(db, user, user_in, commit=False)
        record_user_updated(
            db, actor=actor_from_user(current_user), user=updated, before=before
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if is_user_email_conflict(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=USER_EMAIL_TAKEN_DETAIL,
            ) from exc
        raise
    db.refresh(updated)
    invalidate_user_cache(updated.id)
    logger.info(
        "User updated: {} by {}",
        recipient_ref(updated.email),
        recipient_ref(current_user.email),
    )

    return UserPublic.model_validate(updated)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: uuid.UUID,
    db: SessionDep,
    current_user: CurrentOperatorJwtOnly,
) -> None:
    user = crud.get(db, user_id)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    # Non-superadmins can only delete users in their tenant
    if (
        current_user.role != UserRole.SUPERADMIN
        and user.tenant_id != current_user.tenant_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete users from other tenants",
        )

    # Admins cannot delete admins (only themselves, which is blocked below)
    if (
        current_user.role == UserRole.ADMIN
        and user.role == UserRole.ADMIN
        and user.id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete other admins",
        )

    # Operators can only delete users whose role is within their hierarchy
    if (
        current_user.role == UserRole.OPERATOR
        and user.role not in ROLE_HIERARCHY[UserRole.OPERATOR]
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete this user",
        )

    if user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete yourself",
        )

    crud.soft_delete(db, user, commit=False)
    record_user_deleted(db, actor=actor_from_user(current_user), user=user)
    db.commit()
    logger.info(
        "User deleted: {} by {}",
        recipient_ref(user.email),
        recipient_ref(current_user.email),
    )
