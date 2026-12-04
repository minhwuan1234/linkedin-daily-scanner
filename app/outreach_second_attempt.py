"""Rules and storage for a second Connect invitation in the original batch."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path


class SecondAttemptUnavailable(ValueError):
    pass


@lru_cache(maxsize=1)
def ensure_second_attempt_schema() -> None:
    from app.postgres_client import Client
    migration = Path(__file__).resolve().parent.parent / 'outreach_acceptance_second_attempt.sql'
    with Client().connect() as conn:
        with conn.cursor() as cur:
            for statement in migration.read_text().split(';'):
                if statement.strip():
                    cur.execute(statement)


def list_second_attempt_candidates(*, client, job_id: str) -> list[dict]:
    """List first-round Pending targets and any existing second-round record."""
    ensure_second_attempt_schema()
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT t.id AS target_id, t.job_id, t.prospect_id,
                       p.linkedin_url,
                       COALESCE(a1.account_id, t.assigned_account_id) AS first_account_id,
                       t.acceptance_status AS first_acceptance_status,
                       a.id AS second_attempt_id, a.account_id AS second_account_id,
                       a.connect_status AS second_connect_status,
                       a.acceptance_status AS second_acceptance_status
                FROM public.outreach_job_targets AS t
                JOIN public.outreach_prospects AS p ON p.id = t.prospect_id
                LEFT JOIN public.outreach_connect_attempts AS a
                    ON a.target_id = t.id AND a.attempt_number = 2
                LEFT JOIN public.outreach_connect_attempts AS a1
                    ON a1.target_id = t.id AND a1.attempt_number = 1
                WHERE t.job_id = %s AND t.status = 'completed'
                  AND (t.acceptance_status = 'pending' OR a.id IS NOT NULL)
                ORDER BY t.id
            """, (job_id,))
            return cur.fetchall()


def next_account_id(previous_account_id: str, active_account_ids: tuple[str, ...], configured_account_ids: tuple[str, ...] | None = None) -> str:
    """Pick the next configured account, wrapping once; never reuse the first."""
    accounts = tuple(dict.fromkeys(configured_account_ids or active_account_ids))
    active = frozenset(active_account_ids)
    if previous_account_id not in accounts:
        raise SecondAttemptUnavailable("The original account is not configured")
    if not active or (len(active) == 1 and previous_account_id in active):
        raise SecondAttemptUnavailable("A second active account is required")
    index = accounts.index(previous_account_id)
    for step in range(1, len(accounts)):
        candidate = accounts[(index + step) % len(accounts)]
        if candidate in active:
            return candidate
    raise SecondAttemptUnavailable("No different active account is available")


def eligible_for_second_attempt(
    *, first_connect_status: str, first_acceptance_status: str,
    second_attempt_exists: bool,
) -> bool:
    """Only a confirmed pending first invitation may enter the second queue."""
    return (
        first_connect_status == "invitation_sent"
        and first_acceptance_status == "pending"
        and not second_attempt_exists
    )


def should_delete_after_second_check(
    *, second_connect_status: str, second_acceptance_status: str,
) -> bool:
    """An inconclusive check must not remove the person's data."""
    return (
        second_connect_status == "invitation_sent"
        and second_acceptance_status == "pending"
    )


def queue_second_attempt(*, client, target_id: str, active_account_ids: tuple[str, ...], configured_account_ids: tuple[str, ...] | None = None) -> dict:
    """Queue exactly one second invitation under the original job and target.

    The worker must consume this queue through the normal account usage limits.
    This function never changes the first invitation's state or counters.
    """
    ensure_second_attempt_schema()
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT t.id, t.job_id, t.prospect_id, t.status,
                       t.assigned_account_id, t.acceptance_status,
                       p.connect_status
                FROM public.outreach_job_targets AS t
                JOIN public.outreach_prospects AS p ON p.id = t.prospect_id
                WHERE t.id = %s
                FOR UPDATE OF t
            """, (target_id,))
            target = cur.fetchone()
            if not target or target["status"] != "completed":
                raise SecondAttemptUnavailable("Original Connect target is not completed")

            cur.execute("""
                SELECT id FROM public.outreach_connect_attempts
                WHERE target_id = %s AND attempt_number = 2
            """, (target_id,))
            exists = cur.fetchone() is not None
            if not eligible_for_second_attempt(
                first_connect_status=target["connect_status"],
                first_acceptance_status=target["acceptance_status"],
                second_attempt_exists=exists,
            ):
                raise SecondAttemptUnavailable("Target is not eligible for a second invitation")

            account_id = next_account_id(
                target["assigned_account_id"], active_account_ids, configured_account_ids,
            )
            cur.execute("""
                INSERT INTO public.outreach_connect_attempts
                    (job_id, target_id, prospect_id, attempt_number, account_id,
                     connect_status, acceptance_status)
                VALUES (%s, %s, %s, 1, %s, 'invitation_sent', 'pending')
                ON CONFLICT (target_id, attempt_number) DO NOTHING
            """, (
                target["job_id"], target["id"], target["prospect_id"],
                target["assigned_account_id"],
            ))
            cur.execute("""
                INSERT INTO public.outreach_connect_attempts
                    (job_id, target_id, prospect_id, attempt_number, account_id)
                VALUES (%s, %s, %s, 2, %s)
                RETURNING id, job_id, target_id, prospect_id,
                          attempt_number, account_id, connect_status
            """, (
                target["job_id"], target["id"], target["prospect_id"], account_id,
            ))
            return cur.fetchone()


def queue_second_attempts_for_job(*, client, job_id: str, active_account_ids: tuple[str, ...], configured_account_ids: tuple[str, ...]) -> int:
    """Queue every eligible first-round Pending target in one transaction."""
    ensure_second_attempt_schema()
    queued = 0
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT t.id, t.job_id, t.prospect_id, t.assigned_account_id,
                       p.connect_status
                FROM public.outreach_job_targets AS t
                JOIN public.outreach_prospects AS p ON p.id = t.prospect_id
                WHERE t.job_id = %s AND t.status = 'completed'
                  AND t.acceptance_status = 'pending'
                  AND NOT EXISTS (
                    SELECT 1 FROM public.outreach_connect_attempts AS a
                    WHERE a.target_id = t.id AND a.attempt_number = 2
                  )
                FOR UPDATE OF t
            """, (job_id,))
            for target in cur.fetchall():
                if target['connect_status'] != 'invitation_sent':
                    continue
                account_id = next_account_id(
                    target['assigned_account_id'], active_account_ids,
                    configured_account_ids,
                )
                cur.execute("""
                    INSERT INTO public.outreach_connect_attempts
                        (job_id, target_id, prospect_id, attempt_number, account_id,
                         connect_status, acceptance_status)
                    VALUES (%s, %s, %s, 1, %s, 'invitation_sent', 'pending')
                    ON CONFLICT (target_id, attempt_number) DO NOTHING
                """, (target['job_id'], target['id'], target['prospect_id'],
                      target['assigned_account_id']))
                cur.execute("""
                    INSERT INTO public.outreach_connect_attempts
                        (job_id, target_id, prospect_id, attempt_number, account_id)
                    VALUES (%s, %s, %s, 2, %s)
                    ON CONFLICT (target_id, attempt_number) DO NOTHING
                """, (target['job_id'], target['id'], target['prospect_id'], account_id))
                queued += cur.rowcount
    return queued


def claim_second_attempt(*, client, available_account_ids: tuple[str, ...]) -> dict | None:
    """Claim one queued attempt without changing the original Connect target."""
    ensure_second_attempt_schema()
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT a.id, a.job_id, a.target_id, a.prospect_id,
                       a.account_id, p.linkedin_url
                FROM public.outreach_connect_attempts AS a
                JOIN public.outreach_prospects AS p ON p.id = a.prospect_id
                JOIN public.outreach_job_targets AS t ON t.id = a.target_id
                WHERE a.attempt_number = 2 AND a.connect_status = 'pending'
                  AND a.account_id = ANY(%s::text[])
                  AND t.acceptance_status = 'pending'
                ORDER BY a.created_at, a.id
                FOR UPDATE OF a SKIP LOCKED
                LIMIT 1
            """, (list(available_account_ids),))
            attempt = cur.fetchone()
            if not attempt:
                return None
            cur.execute("""
                UPDATE public.outreach_connect_attempts
                SET connect_status = 'running', updated_at = now()
                WHERE id = %s
            """, (attempt["id"],))
            return attempt


def finish_second_attempt(*, client, attempt_id, status: str, error: str | None = None) -> None:
    if status not in ("pending", "invitation_sent", "failed"):
        raise ValueError("Invalid second Connect result")
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE public.outreach_connect_attempts
                SET connect_status = %s, connect_error = %s, updated_at = now()
                WHERE id = %s AND attempt_number = 2 AND connect_status = 'running'
            """, (status, error, attempt_id))
            if cur.rowcount != 1:
                raise SecondAttemptUnavailable("Second attempt is no longer running")


def load_second_acceptance_targets(*, client, job_id: str) -> list[dict]:
    ensure_second_attempt_schema()
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT a.id, a.target_id, a.prospect_id, a.account_id,
                       p.linkedin_url, a.acceptance_status
                FROM public.outreach_connect_attempts AS a
                JOIN public.outreach_prospects AS p ON p.id = a.prospect_id
                WHERE a.job_id = %s AND a.attempt_number = 2
                  AND a.connect_status = 'invitation_sent'
                  AND a.acceptance_status <> 'accepted'
                ORDER BY a.created_at
            """, (job_id,))
            return cur.fetchall()


def save_second_acceptance_result(*, client, attempt_id, status: str) -> None:
    if status not in ('accepted', 'pending', 'declined_or_unknown', 'check_failed'):
        raise ValueError('Invalid acceptance result')
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE public.outreach_connect_attempts
                SET acceptance_status = %s, checked_at = now(), updated_at = now()
                WHERE id = %s AND attempt_number = 2
                  AND connect_status = 'invitation_sent'
            """, (status, attempt_id))
            if cur.rowcount != 1:
                raise SecondAttemptUnavailable('Second invitation was not sent')
            if status == 'accepted':
                cur.execute("""
                    UPDATE public.outreach_job_targets AS t
                    SET acceptance_status = 'accepted', accepted_at = COALESCE(accepted_at, now()),
                        assigned_account_id = a.account_id, updated_at = now()
                    FROM public.outreach_connect_attempts AS a
                    WHERE a.id = %s AND t.id = a.target_id
                """, (attempt_id,))


def delete_person_after_second_pending(*, client, attempt_id) -> bool:
    """Remove one person's outreach rows atomically after a confirmed second Pending.

    All of this person's Connect targets are removed across completed jobs.
    Active jobs are rejected to avoid racing a worker.
    """
    with client.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, job_id, target_id, prospect_id
                FROM public.outreach_connect_attempts
                WHERE id = %s AND attempt_number = 2
                  AND connect_status = 'invitation_sent'
                  AND acceptance_status = 'pending'
                FOR UPDATE
            """, (attempt_id,))
            attempt = cur.fetchone()
            if not attempt:
                return False
            cur.execute("""
                SELECT t.id, t.job_id, t.status, j.status AS job_status
                FROM public.outreach_job_targets t
                JOIN public.outreach_jobs j ON j.id = t.job_id
                WHERE t.prospect_id = %s FOR UPDATE OF t
            """, (attempt['prospect_id'],))
            targets = cur.fetchall()
            if any(target['job_status'] in ('pending', 'running', 'processing', 'starting') for target in targets):
                raise SecondAttemptUnavailable('Cannot delete a person from an active Connect job')

            target_ids = [target['id'] for target in targets]

            cur.execute("""
                DELETE FROM public.outreach_message_targets
                WHERE source_target_id = ANY(%s) OR prospect_id = %s
                RETURNING batch_id
            """, (target_ids, attempt['prospect_id']))
            batch_ids = {row['batch_id'] for row in cur.fetchall()}
            for batch_id in batch_ids:
                cur.execute("""
                    SELECT count(*) AS total,
                           count(*) FILTER (WHERE status = 'sent') AS sent,
                           count(*) FILTER (WHERE status = 'failed') AS failed
                    FROM public.outreach_message_targets WHERE batch_id = %s
                """, (batch_id,))
                counts = cur.fetchone()
                if not counts['total']:
                    cur.execute('DELETE FROM public.outreach_message_batches WHERE id = %s', (batch_id,))
                else:
                    cur.execute("""
                        UPDATE public.outreach_message_batches
                        SET target_count = %s, sent_count = %s,
                            failed_count = %s, processed_count = %s, updated_at = now()
                        WHERE id = %s
                    """, (counts['total'], counts['sent'], counts['failed'],
                          counts['sent'] + counts['failed'], batch_id))

            cur.execute('DELETE FROM public.outreach_job_targets WHERE id = ANY(%s)', (target_ids,))
            for target in targets:
                cur.execute("""
                    UPDATE public.outreach_jobs
                    SET target_count = greatest(target_count - 1, 0),
                        processed_count = greatest(processed_count - CASE WHEN %s IN ('completed', 'failed') THEN 1 ELSE 0 END, 0),
                        success_count = greatest(success_count - CASE WHEN %s = 'completed' THEN 1 ELSE 0 END, 0),
                        failed_count = greatest(failed_count - CASE WHEN %s = 'failed' THEN 1 ELSE 0 END, 0),
                        updated_at = now()
                    WHERE id = %s
                """, (target['status'], target['status'], target['status'], target['job_id']))
            cur.execute('DELETE FROM public.outreach_prospects WHERE id = %s', (attempt['prospect_id'],))
            return True
