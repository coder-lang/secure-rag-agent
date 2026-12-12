from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.indexing_job import IndexingJob


class IndexingRepository:
    """Handles PostgreSQL persistence for indexing jobs."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, job: IndexingJob) -> IndexingJob:
        self.db.execute(
            text("""
                INSERT INTO indexing_jobs (
                    job_id,
                    document_id,
                    version_id,
                    payload
                )
                VALUES (
                    :job_id,
                    :document_id,
                    :version_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "job_id": job.job_id,
                "document_id": job.document_id,
                "version_id": job.version_id,
                "payload": job.model_dump_json(),
            },
        )

        self.db.commit()

        return job

    def get(self, job_id: UUID) -> IndexingJob | None:
        result = self.db.execute(
            text("""
                SELECT payload
                FROM indexing_jobs
                WHERE job_id = :job_id
            """),
            {
                "job_id": job_id
            },
        ).scalar_one_or_none()

        if result is None:
            return None

        return IndexingJob.model_validate(result)

    def update(self, job: IndexingJob) -> bool:
        result = self.db.execute(
            text("""
                UPDATE indexing_jobs
                SET payload = CAST(:payload AS JSONB)
                WHERE job_id = :job_id
            """),
            {
                "job_id": job.job_id,
                "payload": job.model_dump_json(),
            },
        )

        self.db.commit()

        return result.rowcount > 0