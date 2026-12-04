"""Report builders: plain dicts in, plain dicts out. Nothing here touches the database or the web framework,
so every rule can be unit tested directly.

Inputs (all timestamps are UTC Unix milliseconds, the same unit the history table uses). Each builder takes a
time zone (a ZoneInfo, default UTC) and prints every time in it; the zone's name is in the report and in the
labels of time columns, so a CSV still says which zone its times are in:
  visit    {"id", "user_id", "service_id", "service_name", "joined_at", "completed_at", "outcome"}
  user     {"id", "name", "email", "role"}
  service  {"id", "name", "description", "duration", "priority", "open"}

Every builder returns the same shape, which the JSON API, the CSV export and the PDF export all share:
  {"kind", "title", "generated_at", "timezone", "filters", "summary": [{"label", "value"}],
   "columns": [{"key", "label"}], "rows": [{key: value}]}

Wait time is how long a visit waited before being served, in minutes (completed_at - joined_at). Only
"Served" visits have one: someone who left or was removed never reached the front.
"""
from datetime import datetime, timezone

OUTCOME_WAITING = "Waiting"
OUTCOME_SERVED = "Served"
OUTCOME_LEFT = "Left queue"
OUTCOME_REMOVED = "Removed"
OUTCOMES = (OUTCOME_WAITING, OUTCOME_SERVED, OUTCOME_LEFT, OUTCOME_REMOVED)

KINDS = {
    "statistics": {
        "title": "Queue usage statistics",
        "description": "Users served, average and longest wait, and service rate, overall and per service.",
    },
    "participation": {
        "title": "User participation history",
        "description": "Every queue visit: who joined which service, when, how it ended and how long they waited.",
    },
    "users": {
        "title": "Users and queue activity",
        "description": "One row per student with their visit counts and average wait.",
    },
    "services": {
        "title": "Service details and queue activity",
        "description": "Each service's settings, queue status, who is waiting now, and its visit outcomes.",
    },
}


def zone_name(zone):
    """'America/Chicago' for a ZoneInfo, 'UTC' for datetime.timezone.utc."""
    return getattr(zone, "key", None) or "UTC"


def format_time(milliseconds, zone=timezone.utc):
    if milliseconds is None:
        return None
    return datetime.fromtimestamp(milliseconds / 1000, zone).strftime("%Y-%m-%d %H:%M:%S")


def wait_minutes(visit):
    """Minutes between joining and being served, or None if the visit was not served."""
    if visit["outcome"] != OUTCOME_SERVED or visit["completed_at"] is None:
        return None
    return (visit["completed_at"] - visit["joined_at"]) / 60000


def _average(values):
    return round(sum(values) / len(values), 1) if values else None


def summarize(visits):
    """Counts and wait statistics for a list of visits."""
    waits = [w for w in (wait_minutes(v) for v in visits) if w is not None]
    count = lambda outcome: sum(1 for v in visits if v["outcome"] == outcome)
    served, left, removed = count(OUTCOME_SERVED), count(OUTCOME_LEFT), count(OUTCOME_REMOVED)
    finished = served + left + removed
    return {
        "visits": len(visits),
        "served": served,
        "left": left,
        "removed": removed,
        "waiting": count(OUTCOME_WAITING),
        "users_served": len({v["user_id"] for v in visits if v["outcome"] == OUTCOME_SERVED}),
        "avg_wait": _average(waits),
        "longest_wait": round(max(waits), 1) if waits else None,
        # Share of finished visits that ended with the person being served.
        "service_rate": round(100 * served / finished, 1) if finished else None,
    }


def _column(key, label):
    return {"key": key, "label": label}


def _summary(*pairs):
    return [{"label": label, "value": value} for label, value in pairs]


def _report(kind, generated_at, zone, filters, summary, columns, rows):
    return {"kind": kind, "title": KINDS[kind]["title"], "generated_at": format_time(generated_at, zone),
            "timezone": zone_name(zone), "filters": filters, "summary": summary, "columns": columns, "rows": rows}


def _by(visits, key):
    groups = {}
    for visit in visits:
        groups.setdefault(visit[key], []).append(visit)
    return groups


def statistics_report(services, visits, filters, generated_at, zone=timezone.utc):
    """Overall usage plus one row per service (services with no visits show zeros)."""
    totals = summarize(visits)
    grouped = _by(visits, "service_id")
    names = {s["id"]: s["name"] for s in services}
    for visit in visits:  # services deleted since the visit still appear, under the name they had
        names.setdefault(visit["service_id"], visit["service_name"])

    def row(label, stats):
        return {"service": label, "visits": stats["visits"], "served": stats["served"],
                "users_served": stats["users_served"], "left": stats["left"], "removed": stats["removed"],
                "waiting": stats["waiting"], "avg_wait": stats["avg_wait"],
                "longest_wait": stats["longest_wait"], "service_rate": stats["service_rate"]}

    rows = [row("All services", totals)]
    for service_id in sorted(names, key=lambda i: (names[i].lower(), i)):
        rows.append(row(names[service_id], summarize(grouped.get(service_id, []))))
    columns = [_column("service", "Service"), _column("visits", "Visits"), _column("served", "Served"),
               _column("users_served", "Users served"), _column("left", "Left queue"),
               _column("removed", "Removed"), _column("waiting", "Waiting"),
               _column("avg_wait", "Avg wait (min)"), _column("longest_wait", "Longest wait (min)"),
               _column("service_rate", "Served of finished (%)")]
    summary = _summary(("Total visits", totals["visits"]), ("Users served", totals["users_served"]),
                       ("Visits served", totals["served"]), ("Average wait (min)", totals["avg_wait"]),
                       ("Longest wait (min)", totals["longest_wait"]),
                       ("Served of finished (%)", totals["service_rate"]))
    return _report("statistics", generated_at, zone, filters, summary, columns, rows)


def participation_report(users, visits, filters, generated_at, zone=timezone.utc):
    """One row per visit, in the order given (the data layer sends newest first)."""
    people = {u["id"]: u for u in users}
    rows = []
    for visit in visits:
        person = people.get(visit["user_id"], {})
        wait = wait_minutes(visit)
        rows.append({"user": person.get("name", "Unknown user"), "email": person.get("email"),
                     "service": visit["service_name"], "joined": format_time(visit["joined_at"], zone),
                     "completed": format_time(visit["completed_at"], zone), "outcome": visit["outcome"],
                     "wait": None if wait is None else round(wait, 1)})
    columns = [_column("user", "User"), _column("email", "Email"), _column("service", "Service"),
               _column("joined", f"Joined ({zone_name(zone)})"),
               _column("completed", f"Completed ({zone_name(zone)})"),
               _column("outcome", "Outcome"), _column("wait", "Wait (min)")]
    totals = summarize(visits)
    summary = _summary(("Visits listed", totals["visits"]), ("Served", totals["served"]),
                       ("Left queue", totals["left"]), ("Removed", totals["removed"]),
                       ("Still waiting", totals["waiting"]), ("Average wait (min)", totals["avg_wait"]))
    return _report("participation", generated_at, zone, filters, summary, columns, rows)


def users_report(users, visits, include_idle, filters, generated_at, zone=timezone.utc):
    """One row per student. include_idle adds students with no visits (used when no filter is applied)."""
    grouped = _by(visits, "user_id")
    rows = []
    for person in sorted(users, key=lambda u: (u["name"].lower(), u["email"])):
        mine = grouped.get(person["id"], [])
        if not mine and not (include_idle and person["role"] == "student"):
            continue
        stats = summarize(mine)
        rows.append({"user": person["name"], "email": person["email"], "role": person["role"],
                     "visits": stats["visits"], "served": stats["served"], "left": stats["left"],
                     "removed": stats["removed"], "waiting": stats["waiting"], "avg_wait": stats["avg_wait"],
                     "last_visit": format_time(max((v["joined_at"] for v in mine), default=None), zone)})
    columns = [_column("user", "User"), _column("email", "Email"), _column("role", "Role"),
               _column("visits", "Visits"), _column("served", "Served"), _column("left", "Left queue"),
               _column("removed", "Removed"), _column("waiting", "Waiting"),
               _column("avg_wait", "Avg wait (min)"), _column("last_visit", f"Last joined ({zone_name(zone)})")]
    summary = _summary(("Users listed", len(rows)), ("Users with visits", sum(1 for r in rows if r["visits"])),
                       ("Total visits", sum(r["visits"] for r in rows)))
    return _report("users", generated_at, zone, filters, summary, columns, rows)


def services_report(services, visits, waiting_now, filters, generated_at, zone=timezone.utc):
    """Each service's settings and queue status, plus its visit outcomes. waiting_now maps service id to the
    number of people in the live queue."""
    grouped = _by(visits, "service_id")

    def row(service_id, name, description, duration, priority, status, waiting):
        stats = summarize(grouped.get(service_id, []))
        return {"id": service_id, "service": name, "description": description, "duration": duration,
                "priority": priority, "status": status, "waiting_now": waiting, "visits": stats["visits"],
                "served": stats["served"], "left": stats["left"], "removed": stats["removed"],
                "avg_wait": stats["avg_wait"]}

    rows = [row(s["id"], s["name"], s["description"], s["duration"], s["priority"],
                "Open" if s["open"] else "Closed", waiting_now.get(s["id"], 0))
            for s in sorted(services, key=lambda s: s["id"])]
    known = {s["id"] for s in services}
    removed = {}
    for visit in visits:  # deleted services keep their history
        if visit["service_id"] not in known:
            removed.setdefault(visit["service_id"], visit["service_name"])
    for service_id in sorted(removed):
        rows.append(row(service_id, removed[service_id], "(service deleted)", None, None, "Deleted", 0))
    columns = [_column("id", "ID"), _column("service", "Service"), _column("description", "Description"),
               _column("duration", "Duration (min)"), _column("priority", "Priority"),
               _column("status", "Queue"), _column("waiting_now", "Waiting now"), _column("visits", "Visits"),
               _column("served", "Served"), _column("left", "Left queue"), _column("removed", "Removed"),
               _column("avg_wait", "Avg wait (min)")]
    summary = _summary(("Services listed", len(rows)),
                       ("Open queues", sum(1 for r in rows if r["status"] == "Open")),
                       ("Waiting now", sum(r["waiting_now"] for r in rows)),
                       ("Visits in range", sum(r["visits"] for r in rows)))
    return _report("services", generated_at, zone, filters, summary, columns, rows)
