"""Smart Assistant API for authenticated QueueSmart users."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.deps import get_current_user
from app.models import User
from app.routers.queues import queue_summaries
from app.smart_assistant import ServiceSnapshot, answer_question
from app.store import db


router = APIRouter(
    prefix="/api/assistant",
    tags=["smart-assistant"],
)


class AssistantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=500,
        ),
    ]


@router.post("")
def ask_assistant(
    body: AssistantRequest,
    user: User = Depends(get_current_user),
):
    with db.activity.lock:
        summaries = queue_summaries(user)
        services = []

        for summary in summaries:
            service = db.get_service(summary["service_id"])

            active_entry = next(
                (
                    entry
                    for entry in summary["entries"]
                    if entry.user_id == user.id
                ),
                None,
            )

            services.append(
                ServiceSnapshot(
                    id=service.id,
                    name=service.name,
                    description=service.description,
                    open=summary["open"],
                    count=summary["count"],
                    estimated_wait_minutes=summary[
                        "estimated_wait_minutes"
                    ],
                    joined_position=(
                        active_entry.position
                        if active_entry else None
                    ),
                    joined_wait_minutes=(
                        active_entry.estimated_wait_minutes
                        if active_entry else None
                    ),
                )
            )

        return answer_question(body.question, services)