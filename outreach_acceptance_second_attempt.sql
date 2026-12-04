-- Keep both invitations under the original Connect job and target.
-- This migration records attempts. It does not queue or send invitations.
CREATE TABLE IF NOT EXISTS public.outreach_connect_attempts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL REFERENCES public.outreach_jobs(id) ON DELETE CASCADE,
    target_id uuid NOT NULL REFERENCES public.outreach_job_targets(id) ON DELETE CASCADE,
    prospect_id uuid NOT NULL REFERENCES public.outreach_prospects(id),
    attempt_number smallint NOT NULL CHECK (attempt_number IN (1, 2)),
    account_id text NOT NULL,
    connect_status text NOT NULL DEFAULT 'pending'
        CHECK (connect_status IN ('pending', 'running', 'invitation_sent', 'failed')),
    acceptance_status text NOT NULL DEFAULT 'not_checked'
        CHECK (acceptance_status IN ('not_checked', 'pending', 'accepted', 'declined_or_unknown', 'check_failed')),
    connect_error text,
    checked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (target_id, attempt_number)
);

CREATE INDEX IF NOT EXISTS outreach_connect_attempts_job_idx
    ON public.outreach_connect_attempts (job_id, attempt_number);

CREATE INDEX IF NOT EXISTS outreach_connect_attempts_queue_idx
    ON public.outreach_connect_attempts (connect_status, created_at)
    WHERE attempt_number = 2 AND connect_status IN ('pending', 'running');
