"""Small database-backed worker for PDF generation and FSRS optimization."""

import json
import os
import time
from datetime import datetime, timezone

from sqlalchemy import select

from .content import process_pdf_job
from .database import SessionLocal
from .models import ImportJob, OptimizationJob, Review


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def process_optimization(db, job: OptimizationJob) -> None:
    job.status = "working"
    db.commit()
    try:
        from fsrs import Optimizer, Rating, ReviewLog

        reviews = db.scalars(select(Review).where(Review.owner_id == job.owner_id).order_by(Review.reviewed_at)).all()
        logs = [
            ReviewLog(
                card_id=abs(hash(review.card_id)) % 2_000_000_000,
                rating=Rating(review.rating),
                review_datetime=(review.reviewed_at.replace(tzinfo=timezone.utc) if review.reviewed_at.tzinfo is None else review.reviewed_at.astimezone(timezone.utc)),
                review_duration=None,
            )
            for review in reviews
        ]
        parameters = Optimizer(logs).compute_optimal_parameters(verbose=False)
        job.parameters_json = json.dumps([float(item) for item in parameters])
        job.status = "ready"
        job.completed_at = utcnow()
    except Exception as error:
        job.status = "failed"
        job.error = str(error)[:1000]
        job.completed_at = utcnow()
    db.commit()


def run_once() -> bool:
    with SessionLocal() as db:
        pdf = db.scalar(select(ImportJob).where(ImportJob.kind == "pdf", ImportJob.status == "queued").order_by(ImportJob.created_at))
        if pdf:
            pdf.status = "working"
            db.commit()
            try:
                process_pdf_job(db, pdf)
            except Exception as error:
                pdf.status = "failed"
                pdf.error = str(error)[:1000]
                db.commit()
            return True
        optimization = db.scalar(select(OptimizationJob).where(OptimizationJob.status == "queued").order_by(OptimizationJob.created_at))
        if optimization:
            process_optimization(db, optimization)
            return True
    return False


def main() -> None:
    interval = max(1, int(os.getenv("WORKER_POLL_SECONDS", "3")))
    while True:
        if not run_once():
            time.sleep(interval)


if __name__ == "__main__":
    main()
