"""Tests for the QueueSmart Smart Assistant"""

import pytest

from app.smart_assistant import (
    ServiceSnapshot,
    answer_question,
    tokenize,
)
from app.store import db


@pytest.fixture
def services():
    return [
        ServiceSnapshot(
            1, "Password Reset",
            "Account access and recovery",
            True, 2, 30,
        ),
        ServiceSnapshot(
            2, "Wi-Fi / Network",
            "Campus internet and connectivity",
            True, 0, 15,
        ),
        ServiceSnapshot(
            3, "Printing",
            "Printer setup and troubleshooting",
            False, 0, 5,
        ),
    ]


# --- Smart Assistant engine tests ---


@pytest.mark.parametrize(
    "question, expected_service",
    [
        ("I forgot my password", "Password Reset"),
        ("I cannot sign in", "Password Reset"),
        ("My internet is not working", "Wi-Fi / Network"),
        ("I cannot connect to Wi-Fi", "Wi-Fi / Network"),
        ("I need help with my printer", "Printing"),
    ],
)
def test_service_recommendations(
    services, question, expected_service
):
    result = answer_question(question, services)

    assert result["intent"] == "service_recommendation"
    assert result["services"][0]["name"] == expected_service


def test_keyword_normalization():
    assert "wifi" in tokenize("Wi-Fi")
    assert "wifi" in tokenize("Wi Fi")
    assert "signin" in tokenize("Sign in")


def test_open_service_details(services):
    result = answer_question("Password reset", services)
    service = result["services"][0]

    assert service["open"] is True
    assert service["count"] == 2
    assert service["estimated_wait_minutes"] == 30
    assert service["join_url"] == "join-queue.html?service=1"


def test_closed_service(services):
    result = answer_question("Printing", services)
    service = result["services"][0]

    assert service["open"] is False
    assert service["estimated_wait_minutes"] is None
    assert service["join_url"] is None
    assert "closed" in result["message"]


def test_available_services_sorted_by_wait(services):
    result = answer_question(
        "What services are available?", services
    )

    assert result["intent"] == "available_services"
    assert len(result["services"]) == 2
    assert result["services"][0]["name"] == "Wi-Fi / Network"
    assert result["services"][1]["name"] == "Password Reset"


def test_no_available_services(services):
    for service in services:
        service.open = False

    result = answer_question("What services are available?", services)

    assert result["services"] == []
    assert "no open services" in result["message"]


def test_unknown_question(services):
    result = answer_question("Tell me a joke", services)

    assert result["intent"] == "unknown"
    assert result["services"] == []


def test_ambiguous_question():
    services = [
        ServiceSnapshot(1, "Help Desk A", "Support", True, 0, 5),
        ServiceSnapshot(2, "Help Desk B", "Support", True, 0, 10),
    ]

    result = answer_question("Support", services)

    assert result["intent"] == "unknown"


def test_no_active_queue(services):
    result = answer_question("What is my position?", services)

    assert result["intent"] == "queue_status"
    assert "not currently in a queue" in result["message"]


def test_active_queue_position(services):
    services[0].joined_position = 3
    services[0].joined_wait_minutes = 30

    result = answer_question("How many people are ahead of me?", services)

    assert result["intent"] == "queue_status"
    assert "position 3" in result["message"]
    assert "2 people ahead" in result["message"]
    assert "30 minutes" in result["message"]


def test_paused_active_queue(services):
    services[0].joined_position = 2
    services[0].open = False

    result = answer_question("What is my queue status?", services)

    assert result["intent"] == "queue_status"
    assert "paused" in result["message"]


# --- Backend API integration tests ---


def test_assistant_requires_authentication(client):
    response = client.post(
        "/api/assistant",
        json={"question": "What services are available?"},
    )

    assert response.status_code == 401


@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
def test_assistant_rejects_invalid_questions(
    client, student_headers, question
):
    response = client.post(
        "/api/assistant",
        json={"question": question},
        headers=student_headers,
    )

    assert response.status_code == 422


def test_assistant_uses_live_services(client, student_headers):
    service = db.add_service(
        "Password Reset",
        "Account recovery",
        10,
        "high",
        open=True,
    )

    response = client.post(
        "/api/assistant",
        json={"question": "I forgot my password"},
        headers=student_headers,
    )

    assert response.status_code == 200

    result = response.json()
    recommendation = result["services"][0]

    assert result["intent"] == "service_recommendation"
    assert recommendation["service_id"] == service.id
    assert recommendation["estimated_wait_minutes"] == 10
    assert recommendation["count"] == 0


def test_assistant_uses_live_queue_position(
    client, student_headers
):
    service = db.add_service(
        "Password Reset",
        "Account recovery",
        10,
        "high",
        open=True,
    )

    joined = client.post(
        f"/queues/{service.id}/join",
        headers=student_headers,
    )

    assert joined.status_code == 201

    response = client.post(
        "/api/assistant",
        json={"question": "What is my position?"},
        headers=student_headers,
    )

    assert response.status_code == 200

    result = response.json()

    assert result["intent"] == "queue_status"
    assert "position 1" in result["message"]
    assert "10 minutes" in result["message"]

    left = client.delete(
        f"/queues/{service.id}/leave",
        headers=student_headers,
    )

    assert left.status_code == 204

    response = client.post(
        "/api/assistant",
        json={"question": "What is my position?"},
        headers=student_headers,
    )

    assert "not currently in a queue" in response.json()["message"]


def test_assistant_reflects_queue_closure(
    client, student_headers, staff_headers
):
    service = db.add_service(
        "Printing",
        "Printer troubleshooting",
        5,
        "low",
        open=True,
    )

    closed = client.post(
        f"/queues/{service.id}/close",
        headers=staff_headers,
    )

    assert closed.status_code == 200

    response = client.post(
        "/api/assistant",
        json={"question": "I need help printing"},
        headers=student_headers,
    )

    assert response.status_code == 200
    assert response.json()["services"][0]["open"] is False
    assert response.json()["services"][0]["join_url"] is None