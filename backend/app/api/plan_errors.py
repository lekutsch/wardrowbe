"""HTTP answers for the plan rules (app/services/plan_service.py), shared by every endpoint."""

from fastapi import status

from app.services.plan_service import (
    PlanDayOutOfRangeError,
    PlanDayTakenError,
    PlanLookEmptyError,
    PlanLookNotFoundError,
    PlanNotDueError,
    PlanNotFoundError,
    WearInFutureError,
)
from app.services.studio_service import ItemOwnershipError
from app.utils.errors import CodedHTTPException, http_error


def plan_error(exc: Exception) -> CodedHTTPException:
    """The HTTP answer for a plan rule that was not met."""
    if isinstance(exc, (PlanNotFoundError, PlanLookNotFoundError)):
        return http_error(status.HTTP_404_NOT_FOUND, exc, "PLAN_NOT_FOUND")
    if isinstance(exc, (PlanDayTakenError, PlanLookEmptyError, PlanNotDueError)):
        return http_error(status.HTTP_409_CONFLICT, exc, "PLAN_CONFLICT")
    if isinstance(exc, (PlanDayOutOfRangeError, WearInFutureError)):
        return http_error(status.HTTP_400_BAD_REQUEST, exc, "INVALID_INPUT")
    if isinstance(exc, ItemOwnershipError):
        return CodedHTTPException(
            status.HTTP_403_FORBIDDEN,
            "OUTFIT_ITEM_OWNERSHIP",
            "One or more items do not belong to you",
        )
    return http_error(status.HTTP_400_BAD_REQUEST, exc, "INVALID_INPUT")


PLAN_ERRORS = (
    PlanNotFoundError,
    PlanLookNotFoundError,
    PlanDayTakenError,
    PlanLookEmptyError,
    PlanNotDueError,
    PlanDayOutOfRangeError,
    WearInFutureError,
    ItemOwnershipError,
)
