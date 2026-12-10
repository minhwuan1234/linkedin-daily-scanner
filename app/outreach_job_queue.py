from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.postgres_client import Client, create_client

from app.settings import (
    Settings,
    load_settings,
)


JOB_TABLE = "outreach_jobs"


class OutreachJobQueueError(
    RuntimeError
):
    pass


@dataclass(frozen=True)
class OutreachConnectJob:
    id: str
    job_code: str
    status: str

    input_count: int
    target_count: int
    duplicate_count: int
    invalid_count: int

    processed_count: int
    success_count: int
    failed_count: int


# =========================================================
# HELPERS
# =========================================================


def _utc_now() -> str:
    return (
        datetime
        .now(timezone.utc)
        .isoformat()
    )


def _to_int(
    value,
) -> int:
    try:
        return int(
            value or 0
        )

    except (
        TypeError,
        ValueError,
    ):
        return 0


def _row_to_job(
    row: dict,
) -> OutreachConnectJob:
    return OutreachConnectJob(
        id=str(
            row.get(
                "id",
                "",
            )
        ),

        job_code=str(
            row.get(
                "job_code",
                "",
            )
            or ""
        ),

        status=str(
            row.get(
                "status",
                "",
            )
            or ""
        ),

        input_count=_to_int(
            row.get(
                "input_count"
            )
        ),

        target_count=_to_int(
            row.get(
                "target_count"
            )
        ),

        duplicate_count=_to_int(
            row.get(
                "duplicate_count"
            )
        ),

        invalid_count=_to_int(
            row.get(
                "invalid_count"
            )
        ),

        processed_count=_to_int(
            row.get(
                "processed_count"
            )
        ),

        success_count=_to_int(
            row.get(
                "success_count"
            )
        ),

        failed_count=_to_int(
            row.get(
                "failed_count"
            )
        ),
    )


# =========================================================
# QUEUE
# =========================================================


class OutreachJobQueue:
    """
    Queue cho LinkedIn Outreach Connect jobs.

    Worker gọi:

        claim_next_job()

    Nếu có job pending:
        pending -> running

    Nếu không có:
        return None
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: Client | None = None,
    ) -> None:
        self.settings = (
            settings
            if settings is not None
            else load_settings()
        )

        if client is not None:
            self.client = client
            return



        self.client = create_client()

    # =====================================================
    # CLAIM
    # =====================================================

    def _claim_stale_running_job(self) -> OutreachConnectJob | None:
        """Resume an abandoned job without resetting already processed targets.

        A healthy Connect worker updates the job after each profile. Six hours
        without progress is longer than a normal profile check or account turn.
        The row lock prevents two workers from reclaiming the same job at once.
        """
        with self.client.connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, job_code, status, input_count, target_count,
                           duplicate_count, invalid_count, processed_count,
                           success_count, failed_count
                    FROM public.outreach_jobs
                    WHERE job_type = 'connect' AND status = 'running'
                      AND updated_at < now() - interval '6 hours'
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                """)
                row = cur.fetchone()
                if row is None:
                    return None
                cur.execute("""
                    UPDATE public.outreach_jobs
                    SET updated_at = now()
                    WHERE id = %s AND status = 'running'
                """, (row['id'],))
                return _row_to_job(row)

    def claim_next_job(
        self,
    ) -> OutreachConnectJob | None:
        """
        Ưu tiên tiếp tục job running đã đứng yên quá 6 giờ;
        nếu không có thì lấy Connect job pending cũ nhất.

        Sau khi tìm thấy:
            status -> running
            started_at -> now
        """

        stale_job = self._claim_stale_running_job()
        if stale_job is not None:
            return stale_job

        response = (
            self.client
            .table(
                JOB_TABLE
            )
            .select(
                (
                    "id,"
                    "job_code,"
                    "status,"
                    "input_count,"
                    "target_count,"
                    "duplicate_count,"
                    "invalid_count,"
                    "processed_count,"
                    "success_count,"
                    "failed_count,"
                    "created_at"
                )
            )
            .eq(
                "job_type",
                "connect",
            )
            .eq(
                "status",
                "pending",
            )
            .order(
                "created_at",
                desc=False,
            )
            .limit(
                1
            )
            .execute()
        )

        rows = list(
            response.data
            or []
        )

        if not rows:
            return None

        row = rows[0]

        job_id = str(
            row["id"]
        )

        now = _utc_now()

        update_response = (
            self.client
            .table(
                JOB_TABLE
            )
            .update(
                {
                    "status": "running",
                    "started_at": now,
                    "updated_at": now,
                }
            )
            .eq(
                "id",
                job_id,
            )
            .eq(
                "status",
                "pending",
            )
            .execute()
        )

        updated_rows = list(
            update_response.data
            or []
        )

        if not updated_rows:
            return None

        return _row_to_job(
            updated_rows[0]
        )

    # =====================================================
    # GET JOB
    # =====================================================

    def get_job(
        self,
        *,
        job_id: str,
    ) -> OutreachConnectJob:
        response = (
            self.client
            .table(
                JOB_TABLE
            )
            .select(
                (
                    "id,"
                    "job_code,"
                    "status,"
                    "input_count,"
                    "target_count,"
                    "duplicate_count,"
                    "invalid_count,"
                    "processed_count,"
                    "success_count,"
                    "failed_count"
                )
            )
            .eq(
                "id",
                job_id,
            )
            .limit(
                1
            )
            .execute()
        )

        rows = list(
            response.data
            or []
        )

        if not rows:
            raise OutreachJobQueueError(
                "Outreach job not found: "
                f"{job_id}"
            )

        return _row_to_job(
            rows[0]
        )

    # =====================================================
    # COMPLETE
    # =====================================================

    def complete_job(
        self,
        *,
        job_id: str,
    ) -> None:
        now = _utc_now()

        (
            self.client
            .table(
                JOB_TABLE
            )
            .update(
                {
                    "status": "completed",
                    "completed_at": now,
                    "updated_at": now,
                    "last_error": None,
                }
            )
            .eq(
                "id",
                job_id,
            )
            .execute()
        )

    # =====================================================
    # FAIL
    # =====================================================

    def record_job_issue(
        self,
        *,
        job_id: str,
        error_message: str,
        release: bool = False,
    ) -> None:
        """Show a worker issue while keeping unfinished targets resumable."""
        now = _utc_now()
        update_data = {
            "last_error": str(error_message or "Unknown worker error"),
            "updated_at": now,
        }
        if release:
            update_data["status"] = "pending"
        (
            self.client.table(JOB_TABLE)
            .update(update_data)
            .eq("id", job_id)
            .eq("status", "running")
            .execute()
        )

    def fail_job(
        self,
        *,
        job_id: str,
        error_message: str,
    ) -> None:
        now = _utc_now()

        (
            self.client
            .table(
                JOB_TABLE
            )
            .update(
                {
                    "status": "failed",
                    "last_error": str(
                        error_message
                        or ""
                    ),
                    "completed_at": now,
                    "updated_at": now,
                }
            )
            .eq(
                "id",
                job_id,
            )
            .execute()
        )
