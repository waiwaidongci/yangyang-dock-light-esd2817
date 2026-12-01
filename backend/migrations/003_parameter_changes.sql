CREATE TABLE parameter_changes (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    base_parameters jsonb NOT NULL,
    proposed_parameters jsonb NOT NULL,
    state text NOT NULL DEFAULT 'locked' CHECK (state IN ('locked','certified','void')),
    baseline_screening jsonb NOT NULL,
    proposed_screening jsonb NOT NULL,
    retest_verdicts jsonb,
    retest_recorded_by uuid REFERENCES users(id),
    retest_recorded_at timestamptz,
    unblinded_by uuid REFERENCES users(id),
    unblinded_at timestamptz,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    certified_at timestamptz,
    voided_at timestamptz,
    CHECK ((state='certified') = (certified_at IS NOT NULL)),
    CHECK ((state='void') = (voided_at IS NOT NULL)),
    CHECK ((retest_verdicts IS NULL) = (retest_recorded_at IS NULL))
);
-- At most one locked change may exist; certification or voiding frees the slot.
CREATE UNIQUE INDEX parameter_changes_single_locked ON parameter_changes (state) WHERE state='locked';
CREATE INDEX parameter_changes_recent ON parameter_changes (created_at DESC, id DESC);
CREATE INDEX parameter_changes_effective ON parameter_changes (certified_at DESC, id DESC) WHERE state='certified';
CREATE TABLE parameter_certificates (
    id uuid PRIMARY KEY,
    change_id uuid NOT NULL UNIQUE REFERENCES parameter_changes(id),
    evidence jsonb NOT NULL,
    issued_by uuid NOT NULL REFERENCES users(id),
    issued_at timestamptz NOT NULL DEFAULT now()
);
-- Lamp barcodes ever unblinded stay unblinded across later batches.
CREATE TABLE unblinded_lamps (
    sample_id text PRIMARY KEY,
    change_id uuid NOT NULL REFERENCES parameter_changes(id),
    unblinded_at timestamptz NOT NULL DEFAULT now()
);
