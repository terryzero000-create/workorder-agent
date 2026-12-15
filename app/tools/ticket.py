import os
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, Field


class TicketSummary(BaseModel):
    id: int
    title: str
    status: str | None = None
    priority: str | None = None


class TicketPage(BaseModel):
    total: int
    page: int
    size: int
    items: list[TicketSummary]


class TicketDraft(BaseModel):
    id: UUID
    title: str
    description: str | None = None
    state: Literal["PENDING", "CONFIRMED", "CANCELLED"]
    ticket_id: int | None = Field(default=None, validation_alias="ticketId", serialization_alias="ticketId")


def _api_url(resource: str) -> str:
    base_url = os.getenv("WORKORDER_API_BASE_URL", "http://127.0.0.1:8080")
    return f"{base_url.rstrip('/')}/api/{resource}"


def _result_data(response: httpx.Response):
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get("code") != 200 or "data" not in result:
        raise ValueError("工单接口未返回成功结果")
    return result["data"]


def get_tickets():
    response = httpx.get(_api_url("tickets"), timeout=10.0)
    return _result_data(response)


def get_ticket(ticket_id: int) -> TicketSummary | None:
    response = httpx.get(_api_url(f"tickets/{ticket_id}"), timeout=5.0)
    if response.status_code == 404:
        return None
    ticket = TicketSummary.model_validate(_result_data(response))
    if ticket.id != ticket_id:
        raise ValueError("工单接口返回的编号与请求不一致")
    return ticket


def search_tickets(status: str | None, priority: str | None, page: int, size: int) -> TicketPage:
    params = {"page": page, "size": size}
    if status is not None:
        params["status"] = status
    if priority is not None:
        params["priority"] = priority
    response = httpx.get(_api_url("tickets/search"), params=params, timeout=5.0)
    return TicketPage.model_validate(_result_data(response))


def prepare_ticket_draft(title: str, description: str) -> TicketDraft:
    response = httpx.post(
        _api_url("ticket-drafts"), json={"title": title, "description": description}, timeout=5.0
    )
    return TicketDraft.model_validate(_result_data(response))


def update_ticket_draft(draft_id: UUID, action: Literal["confirm", "cancel"]) -> TicketDraft:
    response = httpx.post(_api_url(f"ticket-drafts/{draft_id}/{action}"), timeout=5.0)
    draft = TicketDraft.model_validate(_result_data(response))
    expected_state = "CONFIRMED" if action == "confirm" else "CANCELLED"
    if draft.id != draft_id or draft.state != expected_state:
        raise ValueError("工单接口返回的草稿状态或编号不一致")
    if action == "confirm" and draft.ticket_id is None:
        raise ValueError("工单接口未返回已创建的工单编号")
    return draft
