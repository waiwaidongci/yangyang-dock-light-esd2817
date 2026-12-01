from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.principal import current_user, require
from src.schemas.parameter_changes import (
    CertificateView,
    ParameterChangeDetail,
    ParameterChangeInput,
    ParameterChangeItem,
    RetestInput,
)
from src.services import parameter_changes


router = APIRouter(prefix="/parameter-changes", tags=["Parameter revalidation"])


@router.post("", response_model=ParameterChangeDetail, status_code=201)
def lock(data: ParameterChangeInput, user=Depends(require(Role.ANALYST))):
    """Lock base and proposed parameters and screen one blind batch with both."""
    if not write_allowed(f"change:{user['id']}", 12):
        raise Problem(429, "change_limited", "Parameter change quota reached.")
    return parameter_changes.create(data, user["id"])


@router.get("", response_model=list[ParameterChangeItem])
def list_changes(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return parameter_changes.list_changes(limit, offset)


@router.get("/{change_id}", response_model=ParameterChangeDetail)
def read(change_id: UUID, _user=Depends(current_user)):
    return parameter_changes.read(change_id)


@router.put("/{change_id}/retest-verdicts", response_model=ParameterChangeDetail)
def record_retest(change_id: UUID, data: RetestInput, user=Depends(require(Role.ANALYST))):
    """Record the independent retest conclusion for every blind sample once."""
    if not write_allowed(f"retest:{user['id']}", 20):
        raise Problem(429, "retest_limited", "Retest recording quota reached.")
    return parameter_changes.record_retest(change_id, data, user["id"])


@router.post("/{change_id}/unblind", response_model=ParameterChangeDetail)
def unblind(change_id: UUID, user=Depends(require(Role.ANALYST))):
    """Register that maintenance collected the retest conclusions (unblinding)."""
    if not write_allowed(f"unblind:{user['id']}", 20):
        raise Problem(429, "unblind_limited", "Unblinding quota reached.")
    return parameter_changes.unblind(change_id, user["id"])


@router.post("/{change_id}/certify", response_model=CertificateView)
def certify(change_id: UUID, user=Depends(require(Role.REVIEWER))):
    """Certify the change for subsequent batches; safe to retry."""
    if not write_allowed(f"certify:{user['id']}", 20):
        raise Problem(429, "certify_limited", "Certification quota reached.")
    return parameter_changes.certify(change_id, user["id"])


@router.get("/{change_id}/certificate", response_model=CertificateView)
def certificate(change_id: UUID, _user=Depends(current_user)):
    """Read back the blind-validation evidence behind a certificate."""
    return parameter_changes.certificate(change_id)
