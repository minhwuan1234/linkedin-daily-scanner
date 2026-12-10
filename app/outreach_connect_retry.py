"""Resume a failed Connect batch without repeating completed invitations."""

from __future__ import annotations

from uuid import UUID

from app.postgres_client import Client


class ConnectRetryUnavailable(ValueError):
    pass


def retry_failed_connect_job(job_id: str, *, client: Client | None = None) -> dict:
    try:
        identifier = UUID(str(job_id))
    except (TypeError, ValueError) as exc:
        raise ConnectRetryUnavailable("Invalid Connect job ID") from exc

    db = client or Client()
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, job_code, status, target_count, processed_count,
                       success_count, failed_count
                FROM public.outreach_jobs
                WHERE id = %s AND job_type = 'connect'
                FOR UPDATE
            """, (identifier,))
            job = cur.fetchone()
            if job is None:
                raise ConnectRetryUnavailable("Connect job not found")
            if job["status"] != "failed":
                raise ConnectRetryUnavailable("Only failed Connect jobs can be retried")

            cur.execute("""
                SELECT status, count(*) AS total
                FROM public.outreach_job_targets
                WHERE job_id = %s
                GROUP BY status
            """, (identifier,))
            counts = {row["status"]: row["total"] for row in cur.fetchall()}
            completed = counts.get("completed", 0)
            failed = counts.get("failed", 0)
            pending = counts.get("pending", 0)
            if (set(counts) - {"completed", "failed", "pending"}
                    or completed + failed + pending != job["target_count"]
                    or completed != job["success_count"]
                    or failed != job["failed_count"]
                    or completed + failed != job["processed_count"]
                    or not failed + pending):
                raise ConnectRetryUnavailable("Connect job counters do not match its targets")

            if failed:
                cur.execute("""
                    UPDATE public.outreach_prospects AS p
                    SET connect_status = 'pending', updated_at = now()
                    FROM public.outreach_job_targets AS t
                    WHERE t.job_id = %s AND t.status = 'failed'
                      AND p.id = t.prospect_id
                """, (identifier,))
                if cur.rowcount != failed:
                    raise ConnectRetryUnavailable("Could not reset every failed prospect")
                cur.execute("""
                    UPDATE public.outreach_job_targets
                    SET status = 'pending', assigned_account_id = NULL,
                        last_error = NULL, completed_at = NULL, updated_at = now()
                    WHERE job_id = %s AND status = 'failed'
                """, (identifier,))
                if cur.rowcount != failed:
                    raise ConnectRetryUnavailable("Could not reset every failed target")

            cur.execute("""
                UPDATE public.outreach_jobs
                SET status = 'pending', processed_count = %s,
                    failed_count = 0, completed_at = NULL,
                    last_error = NULL, updated_at = now()
                WHERE id = %s AND status = 'failed'
            """, (completed, identifier))
            return {
                "job_id": str(identifier), "job_code": job["job_code"],
                "status": "pending", "already_completed": completed,
                "reset_failed": failed, "not_yet_processed": pending,
                "remaining": failed + pending,
            }
