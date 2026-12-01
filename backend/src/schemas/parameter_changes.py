import re
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from src.domain.contract import Parameters
from src.enums import ChangeState, RetestVerdict


SAMPLE_ID = re.compile(r"^[A-Za-z0-9._-]{1,48}$")


class ParameterChangeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: UUID
    proposed_parameters: Parameters


class RetestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdicts: dict[str, RetestVerdict]

    @field_validator("verdicts")
    @classmethod
    def check_coverage_size(cls, value):
        if not 1 <= len(value) <= 5000:
            raise ValueError("Verdicts must cover between 1 and 5000 samples.")
        for sample_id in value:
            if not SAMPLE_ID.fullmatch(sample_id):
                raise ValueError("Verdict keys must be valid observation IDs.")
        return value


class ParameterChangeItem(BaseModel):
    id: UUID
    dataset_id: UUID
    state: ChangeState
    base_parameters: Parameters
    proposed_parameters: Parameters
    retest_recorded_at: datetime | None
    unblinded_at: datetime | None
    created_at: datetime
    certified_at: datetime | None
    voided_at: datetime | None


class ParameterChangeDetail(ParameterChangeItem):
    dataset_sha256: str
    sample_count: int
    created_by: str
    screening: dict[str, Any]
    comparison: dict[str, Any] | None
    certificate_id: UUID | None


class CertificateView(BaseModel):
    id: UUID
    change_id: UUID
    issued_by: str
    issued_at: datetime
    evidence: dict[str, Any]
