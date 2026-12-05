from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.reporting import QueueReport, build_report, report_csv
from app.schemas import ID_MAX
from app.security import require_admin

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(require_admin)])


def queue_report(
    db: Annotated[Session, Depends(get_db)],
    service_id: Annotated[str | None, Query(alias="serviceId", min_length=1, max_length=ID_MAX)] = None,
    start_date: Annotated[date | None, Query(alias="startDate")] = None,
    end_date: Annotated[date | None, Query(alias="endDate")] = None,
) -> QueueReport:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "Start date must be on or before end date.")
    return build_report(db, service_id=service_id, start_date=start_date, end_date=end_date)


@router.get("/queue-activity", response_model=QueueReport)
def preview_report(report: Annotated[QueueReport, Depends(queue_report)], response: Response):
    response.headers["Cache-Control"] = "no-store"
    return report


@router.get("/queue-activity.csv", response_class=Response, responses={
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}}
})
def export_report(report: Annotated[QueueReport, Depends(queue_report)]):
    return Response(
        report_csv(report).encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="queuesmart-queue-report.csv"',
            "Cache-Control": "no-store",
        },
    )
