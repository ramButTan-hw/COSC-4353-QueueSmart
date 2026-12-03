"""Rule-based Smart Assistant for QueueSmart."""

import re
from dataclasses import dataclass


@dataclass
class ServiceSnapshot:
    id: int
    name: str
    description: str
    open: bool
    count: int
    estimated_wait_minutes: int
    joined_position: int | None = None
    joined_wait_minutes: int | None = None


KEYWORD_GROUPS = [
    {"password", "login", "account", "reset", "signin"},
    {"wifi", "internet", "network", "connection", "connectivity", "connect"},
    {"print", "printing", "printer", "paper"},
]

STOP_WORDS = {
    "i", "me", "my", "the", "a", "an", "to", "for",
    "is", "are", "can", "could", "you", "help", "with",
    "need", "want", "how", "what", "which", "where",
    "do", "does", "service", "queue", "wait", "time",
    "open", "closed", "please", "and", "of", "in",
    "it", "not", "have", "get", "long",
}


def tokenize(text: str) -> set[str]:
    """Normalize text and extract meaningful words."""
    text = text.lower()
    text = re.sub(r"\bwi[\s-]*fi\b", "wifi", text)
    text = re.sub(r"\bsign[\s-]*in\b", "signin", text)

    return set(re.findall(r"[a-z0-9]+", text)) - STOP_WORDS


def match_service(question: str, services: list[ServiceSnapshot]):
    """Rank services using their names, descriptions and related keywords."""
    words = tokenize(question)
    matches = []

    for service in services:
        name_words = tokenize(service.name)
        description_words = tokenize(service.description)

        score = (
            3 * len(words & name_words)
            + len(words & description_words)
        )

        for group in KEYWORD_GROUPS:
            if words & group and (name_words | description_words) & group:
                score += 3

        if score > 0:
            matches.append((score, service))

    if not matches:
        return None

    matches.sort(key=lambda item: item[0], reverse=True)

    # Avoid guessing when two services are equally relevant.
    if len(matches) > 1 and matches[0][0] == matches[1][0]:
        return None

    return matches[0][1]


def service_details(service: ServiceSnapshot) -> dict:
    """Return public queue information for the assistant interface."""
    return {
        "service_id": service.id,
        "name": service.name,
        "open": service.open,
        "count": service.count,
        "estimated_wait_minutes": (
            service.estimated_wait_minutes if service.open else None
        ),
        "join_url": (
            f"join-queue.html?service={service.id}"
            if service.open else None
        ),
    }


def answer_question(question: str, services: list[ServiceSnapshot]) -> dict:
    """Interpret a student's question and generate a useful response."""
    question = question.strip().lower()

    personal_phrases = (
        "my queue", "my position", "my turn", "my wait",
        "ahead of me", "am i next", "am i in a queue",
    )

    if any(phrase in question for phrase in personal_phrases):
        active = next(
            (s for s in services if s.joined_position is not None),
            None,
        )

        if active is None:
            return {
                "intent": "queue_status",
                "message": "You are not currently in a queue.",
                "services": [],
            }

        if not active.open:
            message = (
                f"You are at position {active.joined_position} "
                f"in {active.name}, but the queue is currently paused."
            )
        else:
            message = (
                f"You are at position {active.joined_position} "
                f"in {active.name}. "
                f"There are {active.joined_position - 1} people ahead of you. "
                f"Your estimated wait is {active.joined_wait_minutes} minutes."
            )

        return {
            "intent": "queue_status",
            "message": message,
            "services": [],
        }

    list_phrases = (
        "available services", "what services", "which services",
        "list services", "open queues", "shortest wait",
        "fastest queue",
    )

    if any(phrase in question for phrase in list_phrases):
        available = sorted(
            (s for s in services if s.open),
            key=lambda s: s.estimated_wait_minutes,
        )

        return {
            "intent": "available_services",
            "message": (
                "Here are the open services, sorted by estimated wait time. "
                "Choose the service that matches your needs."
                if available else
                "There are currently no open services."
            ),
            "services": [service_details(s) for s in available],
        }

    service = match_service(question, services)

    if service is not None:
        if service.open:
            message = (
                f"{service.name} appears to match your request. "
                f"The queue is open with {service.count} people waiting. "
                f"The estimated wait is "
                f"{service.estimated_wait_minutes} minutes."
            )
        else:
            message = (
                f"{service.name} appears to match your request, "
                "but its queue is currently closed."
            )

        return {
            "intent": "service_recommendation",
            "message": message,
            "services": [service_details(service)],
        }

    return {
        "intent": "unknown",
        "message": (
            "I could not confidently match your request. "
            "Try describing your issue, asking about your queue position, "
            "or asking which services are available."
        ),
        "services": [],
    }