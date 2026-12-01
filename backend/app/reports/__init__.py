"""Reporting module (administrators only).

    data.py       reads rows from the database and returns plain dicts
    builders.py   turns those dicts into report tables and statistics (no database, no web framework)
    exporters.py  renders a report as CSV or PDF (standard library only)

The HTTP endpoints live in app/routers/reports.py.
"""
