from enum import StrEnum


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    READER = "reader"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Verdict(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class ChangeState(StrEnum):
    LOCKED = "locked"
    CERTIFIED = "certified"
    VOID = "void"


class RetestVerdict(StrEnum):
    FAULTY = "faulty"
    SOUND = "sound"
