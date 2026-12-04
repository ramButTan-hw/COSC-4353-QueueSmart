"""Reporting module: administrator-only reports on users, services and queue usage.

    GET /api/reports                     the available reports
    GET /api/reports/{kind}              kind = statistics | participation | users | services

Query parameters (all optional):
    from, to      YYYY-MM-DD, inclusive, local days in tz; filters on the day the person joined the queue
    service_id    only this service
    outcome       participation report only: Waiting | Served | Left queue | Removed
    tz            IANA time zone for dates and printed times, e.g. America/Chicago (default REPORT_TIMEZONE)
    format        json (default, shown on screen) | csv | pdf (downloads)
"""
import time
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import database
from app.deps import require_staff
from app.errors import ApiError
from app.models import User
from app.reports import builders, data, exporters, timezones

router = APIRouter(prefix="/api/reports", tags=["reports"])

DOWNLOADS = {
    "csv": ("text/csv; charset=utf-8", exporters.to_csv),
    "pdf": ("application/pdf", exporters.to_pdf),
}


@router.get("")
def list_reports(user: User = Depends(require_staff)):
    return [{"kind": kind, **details} for kind, details in builders.KINDS.items()]


@router.get("/{kind}")
def generate_report(kind: str,
                    from_date: str | None = Query(default=None, alias="from"),
                    to_date: str | None = Query(default=None, alias="to"),
                    service_id: int | None = Query(default=None, ge=1),
                    outcome: str | None = Query(default=None),
                    tz: str | None = Query(default=None, max_length=64),
                    output: Literal["json", "csv", "pdf"] = Query(default="json", alias="format"),
                    user: User = Depends(require_staff),
                    session: Session = Depends(database.get_session)):
    if kind not in builders.KINDS:
        raise ApiError(404, "not_found", "Unknown report.")
    if outcome is not None and outcome not in builders.OUTCOMES:
        raise ApiError(422, "validation_error", "Request is invalid.",
                       fields={"outcome": "Must be one of: " + ", ".join(builders.OUTCOMES) + "."})
    zone = timezones.resolve(tz)  # 422 for an unknown zone
    start, end = timezones.day_range(from_date, to_date, zone)  # 422 for a bad or reversed date range
    service_label = None
    if service_id is not None:
        service_label = data.service_name(session, service_id)
        if service_label is None:
            raise ApiError(404, "not_found", "Service not found.")
    if kind != "participation":
        outcome = None  # counts per outcome would be meaningless if the outcome were filtered out

    filters = {"from": from_date, "to": to_date, "service": service_label, "outcome": outcome}
    now = int(time.time() * 1000)
    visits = data.load_visits(session, start, end, service_id, outcome)

    if kind == "statistics":
        report = builders.statistics_report(data.load_services(session, service_id), visits, filters, now, zone)
    elif kind == "participation":
        report = builders.participation_report(data.load_users(session), visits, filters, now, zone)
    elif kind == "users":
        unfiltered = from_date is None and to_date is None and service_id is None
        report = builders.users_report(data.load_users(session), visits, unfiltered, filters, now, zone)
    else:
        report = builders.services_report(data.load_services(session, service_id), visits,
                                          data.load_waiting_now(session), filters, now, zone)

    headers = {"Cache-Control": "no-store"}
    if output == "json":
        return JSONResponse(report, headers=headers)
    media_type, render = DOWNLOADS[output]
    filename = f"queuesmart-{kind}-{datetime.fromtimestamp(now / 1000, zone).strftime('%Y%m%d')}.{output}"
    headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(content=render(report), media_type=media_type, headers=headers)

