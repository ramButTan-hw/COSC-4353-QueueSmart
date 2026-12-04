"""Reporting module over HTTP: administrator-only access, filters, JSON, CSV and PDF."""
import csv
import io
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app import database
from app.tables.activity import HistoryRecord
from tests.conftest import bearer


def ms(month, day, hour=0, minute=0):
    return int(datetime(2026, month, day, hour, minute, tzinfo=timezone.utc).timestamp() * 1000)


def create_service(client, staff_headers, name="Academic Advising", duration=15, priority="medium"):
    response = client.post("/services", headers=staff_headers, json={
        "name": name, "description": f"{name} help.", "duration": duration, "priority": priority})
    assert response.status_code == 201
    return response.json()["id"]


def add_visit(user_id, service_id, service_name, joined, outcome, wait_minutes=None):
    completed = None if outcome == "Waiting" else joined + int((wait_minutes or 0) * 60_000)
    with database.SessionLocal() as session:
        session.add(HistoryRecord(id=str(uuid4()), user_id=user_id, service_id=service_id,
                                  service_name=service_name, joined_at=joined, completed_at=completed,
                                  outcome=outcome, position=1, close_notified=False, next_notified=False,
                                  queue_open=True))
        session.commit()


def user_id(client, headers):
    return client.get("/auth/me", headers=headers).json()["id"]


@pytest.fixture
def second_student_headers(client, registered):
    body = {"name": "Blair Ortiz", "email": "blair@uh.edu", "password": "Passw0rdOK"}
    assert client.post("/auth/register", json=body).status_code == 201
    token = client.post("/auth/login", json={"email": body["email"], "password": body["password"]}).json()["access_token"]
    return bearer(token)


@pytest.fixture
def seeded(client, student_headers, second_student_headers, staff_headers):
    """Alex (first student) and Blair with a fixed history across two services."""
    advising = create_service(client, staff_headers, "Academic Advising", 15, "medium")
    printing = create_service(client, staff_headers, "Printing", 5, "low")
    alex, blair = user_id(client, student_headers), user_id(client, second_student_headers)
    add_visit(alex, advising, "Academic Advising", ms(3, 1, 9), "Served", 10)
    add_visit(blair, advising, "Academic Advising", ms(3, 2, 9), "Served", 20)
    add_visit(alex, advising, "Academic Advising", ms(3, 3, 9), "Left queue", 4)
    add_visit(blair, printing, "Printing", ms(3, 4, 9), "Removed", 2)
    add_visit(alex, printing, "Printing", ms(3, 5, 9), "Waiting")
    return {"advising": advising, "printing": printing, "alex": alex, "blair": blair}


def get(client, headers, kind, **params):
    return client.get(f"/api/reports/{kind}", headers=headers, params=params)


def by_service(report, name):
    return next(row for row in report["rows"] if row["service"] == name)


# ---------------------------------------------------------------- access

def test_reports_require_login(client):
    assert client.get("/api/reports").status_code == 401
    assert client.get("/api/reports/statistics").status_code == 401


def test_students_cannot_read_or_download_reports(client, student_headers):
    for path in ("/api/reports", "/api/reports/statistics", "/api/reports/participation?format=csv",
                 "/api/reports/users?format=pdf"):
        response = client.get(path, headers=student_headers)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"


def test_staff_can_list_the_available_reports(client, staff_headers):
    response = client.get("/api/reports", headers=staff_headers)
    assert response.status_code == 200
    assert [item["kind"] for item in response.json()] == ["statistics", "participation", "users", "services"]
    assert all(item["title"] and item["description"] for item in response.json())


def test_unknown_report_is_not_found(client, staff_headers):
    response = get(client, staff_headers, "payroll")
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------- statistics

def test_statistics_report_counts_users_served_and_average_wait(client, staff_headers, seeded):
    response = get(client, staff_headers, "statistics")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    report = response.json()
    assert report["kind"] == "statistics" and report["title"] == "Queue usage statistics"
    overall = by_service(report, "All services")
    assert (overall["visits"], overall["served"], overall["left"], overall["removed"], overall["waiting"]) == (5, 2, 1, 1, 1)
    assert overall["users_served"] == 2 and overall["avg_wait"] == 15.0 and overall["longest_wait"] == 20.0
    assert overall["service_rate"] == 50.0
    advising = by_service(report, "Academic Advising")
    assert (advising["visits"], advising["served"], advising["avg_wait"]) == (3, 2, 15.0)
    printing = by_service(report, "Printing")
    assert (printing["served"], printing["avg_wait"], printing["removed"], printing["waiting"]) == (0, None, 1, 1)


def test_statistics_with_no_history_is_all_zeros_not_an_error(client, staff_headers):
    report = get(client, staff_headers, "statistics").json()
    assert report["rows"][0]["service"] == "All services"
    assert report["rows"][0]["visits"] == 0 and report["rows"][0]["avg_wait"] is None


def test_statistics_reflects_a_real_join_and_serve(client, student_headers, staff_headers):
    service_id = create_service(client, staff_headers, "Wi-Fi Help")
    assert client.post(f"/queues/{service_id}/open", headers=staff_headers).status_code == 200
    assert client.post(f"/queues/{service_id}/join", headers=student_headers).status_code == 201
    assert client.post(f"/queues/{service_id}/serve-next", headers=staff_headers).status_code == 200
    row = by_service(get(client, staff_headers, "statistics").json(), "Wi-Fi Help")
    assert (row["visits"], row["served"], row["users_served"]) == (1, 1, 1)
    assert row["avg_wait"] is not None and row["avg_wait"] >= 0


# ---------------------------------------------------------------- filters

def test_date_range_filters_on_the_day_the_person_joined(client, staff_headers, seeded):
    report = get(client, staff_headers, "participation", **{"from": "2026-03-02", "to": "2026-03-03"}).json()
    assert len(report["rows"]) == 2
    assert report["filters"]["from"] == "2026-03-02" and report["filters"]["to"] == "2026-03-03"
    one_day = get(client, staff_headers, "participation", **{"from": "2026-03-05", "to": "2026-03-05"}).json()
    assert [row["outcome"] for row in one_day["rows"]] == ["Waiting"]
    open_ended = get(client, staff_headers, "participation", **{"to": "2026-03-01"}).json()
    assert len(open_ended["rows"]) == 1


def test_bad_or_reversed_dates_are_rejected(client, staff_headers):
    assert get(client, staff_headers, "statistics", **{"from": "03/01/2026"}).status_code == 422
    assert get(client, staff_headers, "statistics", **{"to": "2026-02-30"}).status_code == 422
    reversed_range = get(client, staff_headers, "statistics", **{"from": "2026-03-05", "to": "2026-03-01"})
    assert reversed_range.status_code == 422 and reversed_range.json()["error"]["code"] == "validation_error"


def test_service_filter_limits_every_report(client, staff_headers, seeded):
    stats = get(client, staff_headers, "statistics", service_id=seeded["printing"]).json()
    assert [row["service"] for row in stats["rows"]] == ["All services", "Printing"]
    assert stats["rows"][0]["visits"] == 2 and stats["filters"]["service"] == "Printing"
    services = get(client, staff_headers, "services", service_id=seeded["printing"]).json()
    assert [row["service"] for row in services["rows"]] == ["Printing"]
    history = get(client, staff_headers, "participation", service_id=seeded["advising"]).json()
    assert {row["service"] for row in history["rows"]} == {"Academic Advising"}


def test_unknown_service_filter_is_not_found_and_invalid_id_is_rejected(client, staff_headers, seeded):
    assert get(client, staff_headers, "statistics", service_id=9999).status_code == 404
    assert get(client, staff_headers, "statistics", service_id=0).status_code == 422


def test_a_deleted_service_can_still_be_reported_from_history(client, staff_headers, seeded):
    assert client.delete(f"/services/{seeded['printing']}", headers=staff_headers).status_code == 204
    stats = get(client, staff_headers, "statistics", service_id=seeded["printing"])
    assert stats.status_code == 200 and stats.json()["rows"][0]["visits"] >= 1
    rows = get(client, staff_headers, "services").json()["rows"]
    assert any(row["service"] == "Printing" and row["status"] == "Deleted" for row in rows)


def test_outcome_filter_applies_to_participation_only(client, staff_headers, seeded):
    served = get(client, staff_headers, "participation", outcome="Served").json()
    assert [row["outcome"] for row in served["rows"]] == ["Served", "Served"]
    left = get(client, staff_headers, "participation", outcome="Left queue").json()
    assert len(left["rows"]) == 1
    assert get(client, staff_headers, "participation", outcome="Eaten").status_code == 422
    stats = get(client, staff_headers, "statistics", outcome="Served").json()
    assert stats["rows"][0]["visits"] == 5 and stats["filters"]["outcome"] is None


# ---------------------------------------------------------------- the other reports

def test_participation_report_lists_users_and_their_visits_newest_first(client, staff_headers, seeded):
    rows = get(client, staff_headers, "participation").json()["rows"]
    assert [row["joined"][:10] for row in rows] == ["2026-03-05", "2026-03-04", "2026-03-03", "2026-03-02", "2026-03-01"]
    assert rows[-1]["user"] == "Alex Nguyen" and rows[-1]["email"] == "alex@uh.edu"
    assert rows[-1]["service"] == "Academic Advising" and rows[-1]["wait"] == 10.0
    assert rows[0]["completed"] is None and rows[0]["wait"] is None


def test_users_report_has_one_row_per_student_and_no_staff(client, staff_headers, seeded):
    rows = get(client, staff_headers, "users").json()["rows"]
    assert [row["user"] for row in rows] == ["Alex Nguyen", "Blair Ortiz"]
    alex = rows[0]
    assert (alex["visits"], alex["served"], alex["left"], alex["waiting"], alex["avg_wait"]) == (3, 1, 1, 1, 10.0)
    assert rows[1]["visits"] == 2 and rows[1]["avg_wait"] == 20.0


def test_users_report_lists_idle_students_only_when_unfiltered(client, staff_headers, student_headers, second_student_headers):
    unfiltered = get(client, staff_headers, "users").json()["rows"]
    assert {row["user"] for row in unfiltered} == {"Alex Nguyen", "Blair Ortiz"}
    assert all(row["visits"] == 0 for row in unfiltered)
    filtered = get(client, staff_headers, "users", **{"from": "2026-01-01"}).json()["rows"]
    assert filtered == []


def test_services_report_shows_settings_status_and_who_is_waiting_now(client, student_headers, staff_headers):
    service_id = create_service(client, staff_headers, "Wi-Fi Help", duration=12, priority="high")
    assert client.post(f"/queues/{service_id}/open", headers=staff_headers).status_code == 200
    assert client.post(f"/queues/{service_id}/join", headers=student_headers).status_code == 201
    row = get(client, staff_headers, "services").json()["rows"][0]
    assert (row["service"], row["duration"], row["priority"], row["status"]) == ("Wi-Fi Help", 12, "high", "Open")
    assert row["waiting_now"] == 1 and row["visits"] == 1
    client.post(f"/queues/{service_id}/close", headers=staff_headers)
    assert get(client, staff_headers, "services").json()["rows"][0]["status"] == "Closed"


# ---------------------------------------------------------------- exports

def parse_csv(response):
    assert response.content.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_csv_export_of_every_report(client, staff_headers, seeded):
    expected_rows = {"statistics": 3, "participation": 5, "users": 2, "services": 2}
    for kind, count in expected_rows.items():
        response = get(client, staff_headers, kind, format="csv")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")
        assert response.headers["cache-control"] == "no-store"
        disposition = response.headers["content-disposition"]
        assert disposition.startswith("attachment;") and f"queuesmart-{kind}-" in disposition and disposition.endswith('.csv"')
        table = parse_csv(response)
        assert len(table) == count + 1
        assert len({len(line) for line in table}) == 1  # every line has the same number of columns


def test_csv_export_honors_filters(client, staff_headers, seeded):
    table = parse_csv(get(client, staff_headers, "participation", format="csv", outcome="Served",
                          service_id=seeded["advising"], **{"from": "2026-03-01", "to": "2026-03-01"}))
    assert len(table) == 2
    assert table[1][0] == "Alex Nguyen" and table[1][5] == "Served" and table[1][6] == "10"


def test_pdf_export_of_every_report(client, staff_headers, seeded):
    for kind in ("statistics", "participation", "users", "services"):
        response = get(client, staff_headers, kind, format="pdf")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].endswith('.pdf"')
        assert response.content.startswith(b"%PDF-") and response.content.rstrip().endswith(b"%%EOF")
    stats = get(client, staff_headers, "statistics", format="pdf").content
    assert b"Queue usage statistics" in stats and b"Academic Advising" in stats


def test_empty_exports_still_work(client, staff_headers):
    assert len(parse_csv(get(client, staff_headers, "participation", format="csv"))) == 1
    assert get(client, staff_headers, "participation", format="pdf").content.startswith(b"%PDF-")


def test_unknown_export_format_is_rejected(client, staff_headers):
    response = get(client, staff_headers, "statistics", format="xml")
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


def test_students_cannot_download_even_with_a_valid_format(client, student_headers, seeded):
    assert client.get("/api/reports/participation?format=csv", headers=student_headers).status_code == 403


# ---------------------------------------------------------------- time zones

def test_times_and_date_filters_use_the_requested_time_zone(client, staff_headers, seeded):
    # 03:00 UTC on 2 March is 21:00 on 1 March in Houston (CST, UTC-6).
    add_visit(seeded["alex"], seeded["advising"], "Academic Advising", ms(3, 2, 3), "Served", 5)
    day = {"from": "2026-03-01", "to": "2026-03-01"}
    local = get(client, staff_headers, "participation", tz="America/Chicago", **day).json()
    assert local["timezone"] == "America/Chicago"
    assert [row["joined"] for row in local["rows"]] == ["2026-03-01 21:00:00", "2026-03-01 03:00:00"]
    assert [c["label"] for c in local["columns"]][3:5] == ["Joined (America/Chicago)", "Completed (America/Chicago)"]
    utc = get(client, staff_headers, "participation", tz="UTC", **day).json()
    assert [row["joined"] for row in utc["rows"]] == ["2026-03-01 09:00:00"]
    assert utc["columns"][3]["label"] == "Joined (UTC)"


def test_without_tz_the_configured_default_zone_is_used(client, staff_headers, seeded, monkeypatch):
    assert get(client, staff_headers, "users").json()["timezone"] == "America/Chicago"
    from app import config
    monkeypatch.setattr(config, "REPORT_TIMEZONE", "Asia/Tokyo")
    report = get(client, staff_headers, "participation", service_id=seeded["advising"]).json()
    assert report["timezone"] == "Asia/Tokyo" and report["rows"][-1]["joined"] == "2026-03-01 18:00:00"


def test_unknown_time_zone_is_rejected(client, staff_headers):
    for zone in ("Mars/Olympus_Mons", "../../etc/passwd", ""):
        response = get(client, staff_headers, "statistics", tz=zone)
        assert response.status_code == 422, zone
        assert "tz" in response.json()["error"]["fields"]


def test_a_daylight_saving_day_is_covered_from_midnight_to_midnight(client, staff_headers, seeded):
    from app.reports import timezones
    from zoneinfo import ZoneInfo
    start, end = timezones.day_range("2026-03-08", "2026-03-08", ZoneInfo("America/Chicago"))
    assert end - start == 23 * 3_600_000  # clocks spring forward that night
    add_visit(seeded["blair"], seeded["printing"], "Printing", ms(3, 9, 4, 59), "Served", 1)   # 23:59 CDT 3/8
    add_visit(seeded["blair"], seeded["printing"], "Printing", ms(3, 9, 5, 0), "Served", 1)    # 00:00 CDT 3/9
    rows = get(client, staff_headers, "participation", tz="America/Chicago",
               **{"from": "2026-03-08", "to": "2026-03-08"}).json()["rows"]
    assert [row["joined"] for row in rows] == ["2026-03-08 23:59:00"]


def test_exports_name_the_time_zone(client, staff_headers, seeded):
    table = parse_csv(get(client, staff_headers, "participation", format="csv", tz="America/Chicago"))
    assert table[0][3] == "Joined (America/Chicago)"
    pdf = get(client, staff_headers, "statistics", format="pdf", tz="America/Chicago").content
    assert b"America/Chicago" in pdf
