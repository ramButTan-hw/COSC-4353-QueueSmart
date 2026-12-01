"""Report rules, CSV and PDF export. These use plain dicts, so no database or web server is involved."""
import csv
import io
import re

from app.reports import builders, exporters

MINUTE = 60_000
DAY = 24 * 60 * MINUTE
T0 = 1_772_000_000_000  # an arbitrary UTC instant (2026-02-25)
NOW = T0 + 30 * DAY
FILTERS = {"from": None, "to": None, "service": None, "outcome": None}


NAMES = {1: "Printing", 2: "Advising"}


def visit(vid, user, service, outcome, joined=T0, wait_min=None, name=None):
    completed = None if outcome == "Waiting" else joined + int((wait_min or 0) * MINUTE)
    return {"id": vid, "user_id": user, "service_id": service, "service_name": name or NAMES[service],
            "joined_at": joined, "completed_at": completed, "outcome": outcome}


USERS = [
    {"id": "u1", "name": "Alice", "email": "alice@uh.edu", "role": "student"},
    {"id": "u2", "name": "bob", "email": "bob@uh.edu", "role": "student"},
    {"id": "u3", "name": "Cara", "email": "cara@uh.edu", "role": "student"},
    {"id": "s1", "name": "Sam Staff", "email": "sam@uh.edu", "role": "staff"},
]
SERVICES = [
    {"id": 1, "name": "Printing", "description": "Print help", "duration": 5, "priority": "low", "open": True},
    {"id": 2, "name": "Advising", "description": "Advisors", "duration": 15, "priority": "high", "open": False},
]
VISITS = [
    visit("a", "u1", 1, "Served", T0, 10),
    visit("b", "u2", 1, "Served", T0 + DAY, 20),
    visit("c", "u1", 1, "Left queue", T0 + 2 * DAY, 3),
    visit("d", "u2", 2, "Removed", T0 + 3 * DAY, 4),
    visit("e", "u3", 2, "Waiting", T0 + 4 * DAY),
]


def row_for(report, service):
    return next(row for row in report["rows"] if row["service"] == service)


def test_wait_minutes_only_for_served_visits():
    assert builders.wait_minutes(visit("x", "u1", 1, "Served", wait_min=12.5)) == 12.5
    for outcome in ("Left queue", "Removed", "Waiting"):
        assert builders.wait_minutes(visit("x", "u1", 1, outcome, wait_min=5)) is None


def test_summarize_counts_and_wait_statistics():
    stats = builders.summarize(VISITS)
    assert (stats["visits"], stats["served"], stats["left"], stats["removed"], stats["waiting"]) == (5, 2, 1, 1, 1)
    assert stats["users_served"] == 2
    assert stats["avg_wait"] == 15.0
    assert stats["longest_wait"] == 20.0
    assert stats["service_rate"] == 50.0  # 2 served of 4 finished; the waiting visit is not finished


def test_summarize_counts_each_served_user_once():
    stats = builders.summarize([visit("a", "u1", 1, "Served", wait_min=1), visit("b", "u1", 1, "Served", wait_min=3)])
    assert stats["served"] == 2 and stats["users_served"] == 1 and stats["avg_wait"] == 2.0


def test_summarize_with_nothing_has_no_averages():
    stats = builders.summarize([])
    assert stats["visits"] == 0 and stats["avg_wait"] is None and stats["longest_wait"] is None
    assert stats["service_rate"] is None


def test_average_wait_is_rounded_to_one_decimal():
    stats = builders.summarize([visit("a", "u1", 1, "Served", wait_min=1), visit("b", "u2", 1, "Served", wait_min=2),
                                visit("c", "u3", 1, "Served", wait_min=2)])
    assert stats["avg_wait"] == 1.7


def test_statistics_report_has_overall_row_then_each_service_by_name():
    report = builders.statistics_report(SERVICES, VISITS, FILTERS, NOW)
    assert [row["service"] for row in report["rows"]] == ["All services", "Advising", "Printing"]
    assert row_for(report, "All services")["served"] == 2
    printing = row_for(report, "Printing")
    assert (printing["visits"], printing["served"], printing["avg_wait"], printing["longest_wait"]) == (3, 2, 15.0, 20.0)
    advising = row_for(report, "Advising")
    assert (advising["removed"], advising["waiting"], advising["avg_wait"], advising["service_rate"]) == (1, 1, None, 0.0)
    assert {item["label"]: item["value"] for item in report["summary"]}["Users served"] == 2


def test_statistics_report_lists_services_without_visits_and_deleted_services():
    extra = SERVICES + [{"id": 3, "name": "Idle", "description": "-", "duration": 1, "priority": "low", "open": False}]
    gone = VISITS + [visit("z", "u1", 9, "Served", wait_min=2, name="Old Service")]
    report = builders.statistics_report(extra, gone, FILTERS, NOW)
    assert row_for(report, "Idle")["visits"] == 0
    assert row_for(report, "Old Service")["served"] == 1


def test_participation_report_has_one_row_per_visit_with_user_details():
    report = builders.participation_report(USERS, VISITS, FILTERS, NOW)
    assert len(report["rows"]) == 5
    first = report["rows"][0]
    assert (first["user"], first["email"], first["service"], first["outcome"], first["wait"]) == \
           ("Alice", "alice@uh.edu", "Printing", "Served", 10.0)
    assert first["joined"] == builders.format_time(T0) and first["completed"] == builders.format_time(T0 + 10 * MINUTE)
    waiting = report["rows"][-1]
    assert waiting["completed"] is None and waiting["wait"] is None


def test_participation_report_survives_a_missing_user():
    report = builders.participation_report([], VISITS[:1], FILTERS, NOW)
    assert report["rows"][0]["user"] == "Unknown user"


def test_users_report_counts_per_user_and_skips_idle_users_when_filtered():
    report = builders.users_report(USERS, VISITS, False, FILTERS, NOW)
    assert [row["user"] for row in report["rows"]] == ["Alice", "bob", "Cara"]  # case-insensitive order
    alice = report["rows"][0]
    assert (alice["visits"], alice["served"], alice["left"], alice["avg_wait"]) == (2, 1, 1, 10.0)
    assert alice["last_visit"] == builders.format_time(T0 + 2 * DAY)
    only_alice = builders.users_report(USERS, VISITS[:1], False, FILTERS, NOW)
    assert [row["user"] for row in only_alice["rows"]] == ["Alice"]


def test_users_report_includes_students_with_no_visits_when_unfiltered_but_never_staff():
    report = builders.users_report(USERS, VISITS[:1], True, FILTERS, NOW)
    names = [row["user"] for row in report["rows"]]
    assert names == ["Alice", "bob", "Cara"] and "Sam Staff" not in names
    assert report["rows"][1]["visits"] == 0 and report["rows"][1]["last_visit"] is None


def test_services_report_shows_settings_status_waiting_now_and_outcomes():
    report = builders.services_report(SERVICES, VISITS, {1: 2}, FILTERS, NOW)
    printing, advising = report["rows"]
    assert (printing["service"], printing["duration"], printing["priority"], printing["status"]) == ("Printing", 5, "low", "Open")
    assert (printing["waiting_now"], printing["visits"], printing["served"], printing["left"]) == (2, 3, 2, 1)
    assert (advising["status"], advising["waiting_now"], advising["removed"]) == ("Closed", 0, 1)
    assert {item["label"]: item["value"] for item in report["summary"]}["Open queues"] == 1


def test_services_report_keeps_deleted_services_from_history():
    gone = [visit("z", "u1", 9, "Served", wait_min=2, name="Old Service")]
    report = builders.services_report([], gone, {}, FILTERS, NOW)
    row = report["rows"][0]
    assert (row["service"], row["status"], row["description"], row["served"]) == ("Old Service", "Deleted", "(service deleted)", 1)


def test_every_report_has_the_shared_shape():
    for report in (builders.statistics_report(SERVICES, VISITS, FILTERS, NOW),
                   builders.participation_report(USERS, VISITS, FILTERS, NOW),
                   builders.users_report(USERS, VISITS, True, FILTERS, NOW),
                   builders.services_report(SERVICES, VISITS, {}, FILTERS, NOW)):
        assert report["title"] == builders.KINDS[report["kind"]]["title"]
        assert report["generated_at"] == builders.format_time(NOW)
        keys = [column["key"] for column in report["columns"]]
        assert all(set(row) == set(keys) for row in report["rows"])


# ---------------------------------------------------------------- CSV

def parse_csv(data):
    assert data.startswith(b"\xef\xbb\xbf")  # UTF-8 byte-order mark for Excel
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))


def test_csv_has_header_row_and_one_line_per_row():
    report = builders.participation_report(USERS, VISITS, FILTERS, NOW)
    table = parse_csv(exporters.to_csv(report))
    assert table[0] == ["User", "Email", "Service", "Joined (UTC)", "Completed (UTC)", "Outcome", "Wait (min)"]
    assert len(table) == 6
    assert table[1][:3] == ["Alice", "alice@uh.edu", "Printing"] and table[1][6] == "10"
    assert table[5][4] == "" and table[5][6] == ""  # still waiting: no completion, no wait


def test_csv_quotes_commas_quotes_and_newlines():
    users = [{"id": "u1", "name": 'Lee, "LJ"\nSmith', "email": "lee@uh.edu", "role": "student"}]
    table = parse_csv(exporters.to_csv(builders.participation_report(users, VISITS[:1], FILTERS, NOW)))
    assert table[1][0] == 'Lee, "LJ"\nSmith'


def test_csv_neutralizes_spreadsheet_formulas_in_text_but_not_numbers():
    users = [{"id": "u1", "name": "=HYPERLINK(\"http://evil\")", "email": "+x@uh.edu", "role": "student"}]
    table = parse_csv(exporters.to_csv(builders.participation_report(users, VISITS[:1], FILTERS, NOW)))
    assert table[1][0].startswith("'=") and table[1][1].startswith("'+")
    assert table[1][6] == "10"
    assert exporters.to_csv({"columns": [{"key": "n", "label": "N"}], "rows": [{"n": -3}, {"n": "-3"}]}).decode("utf-8-sig") \
           == "N\r\n-3\r\n'-3\r\n"


def test_csv_keeps_non_ascii_names():
    users = [{"id": "u1", "name": "José Núñez", "email": "j@uh.edu", "role": "student"}]
    table = parse_csv(exporters.to_csv(builders.participation_report(users, VISITS[:1], FILTERS, NOW)))
    assert table[1][0] == "José Núñez"


def test_csv_of_empty_report_is_just_the_header():
    table = parse_csv(exporters.to_csv(builders.participation_report(USERS, [], FILTERS, NOW)))
    assert len(table) == 1


def test_cell_text_formats_numbers_and_blanks():
    assert exporters.cell_text(None) == "" and exporters.cell_text(None, "-") == "-"
    assert exporters.cell_text(3.0) == "3" and exporters.cell_text(12.5) == "12.5" and exporters.cell_text(0) == "0"


def test_describe_filters():
    assert exporters.describe_filters(FILTERS) == "No filters (all records)"
    full = {"from": "2026-01-01", "to": "2026-01-31", "service": "Printing", "outcome": "Served"}
    assert exporters.describe_filters(full) == "Joined 2026-01-01 to 2026-01-31 | Service: Printing | Outcome: Served"
    assert exporters.describe_filters({**FILTERS, "from": "2026-01-01"}) == "Joined from 2026-01-01"
    assert exporters.describe_filters({**FILTERS, "to": "2026-01-31"}) == "Joined up to 2026-01-31"


# ---------------------------------------------------------------- PDF

def pdf_pages(data):
    return int(re.search(rb"/Count (\d+)", data).group(1))


def test_pdf_is_a_well_formed_document_with_correct_offsets():
    data = exporters.to_pdf(builders.statistics_report(SERVICES, VISITS, FILTERS, NOW))
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    start = int(re.search(rb"startxref\n(\d+)\n", data).group(1))
    assert data[start:start + 4] == b"xref"
    entries = re.findall(rb"(\d{10}) 00000 n \n", data)
    assert len(entries) == 8  # 6 fixed objects + 1 page + 1 content stream
    for number, offset in enumerate(entries, 1):
        assert data[int(offset):].startswith(f"{number} 0 obj".encode())
    lengths = re.findall(rb"/Length (\d+) >>\nstream\n", data)
    for length in lengths:
        assert data[data.index(b"stream\n") + 7:][:int(length)].count(b"\nendstream") == 0


def test_pdf_contains_title_summary_and_table_text():
    data = exporters.to_pdf(builders.statistics_report(SERVICES, VISITS, FILTERS, NOW))
    for text in (b"Queue usage statistics", b"Users served: 2", b"Average wait \\(min\\): 15", b"Printing", b"All services",
                 b"No filters", b"Page 1 of 1"):
        assert text in data


def test_pdf_escapes_parentheses_and_backslashes_and_replaces_unsupported_characters():
    users = [{"id": "u1", "name": "A (B) \\ \u4e2d", "email": "a@uh.edu", "role": "student"}]
    data = exporters.to_pdf(builders.participation_report(users, VISITS[:1], FILTERS, NOW))
    assert b"A \\(B\\) \\\\ ?" in data


def test_pdf_paginates_long_reports_and_repeats_the_header():
    many = [visit(str(i), "u1", 1, "Served", T0 + i, 1) for i in range(300)]
    data = exporters.to_pdf(builders.participation_report(USERS, many, FILTERS, NOW))
    pages = pdf_pages(data)
    assert pages > 1
    assert data.count(b"(Outcome) Tj") == pages
    assert f"Page {pages} of {pages}".encode() in data


def test_pdf_wraps_long_cells_instead_of_cutting_them_off():
    long_description = "word " * 60
    services = [{**SERVICES[0], "description": long_description.strip()}]
    data = exporters.to_pdf(builders.services_report(services, [], {}, FILTERS, NOW))
    assert data.count(b"(word word") >= 2


def test_pdf_of_empty_report_says_so():
    data = exporters.to_pdf(builders.participation_report(USERS, [], FILTERS, NOW))
    assert b"No records match the selected filters." in data and pdf_pages(data) == 1


def test_column_widths_always_fit_the_page():
    headers = [f"Column {i}" for i in range(10)]
    rows = [["x" * 80] * 10]
    widths = exporters._column_widths(headers, rows)
    assert sum(widths) + exporters.GAP * 9 <= exporters.MAX_CHARS
    assert min(widths) >= exporters.MIN_COLUMN
