from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from openai import APIError, APITimeoutError
from pydantic import BaseModel, Field

from app.agent import ChatResult, run_chat
from app.llm import ModelConfigurationError
from app.tools.ticket import TicketDraft, get_tickets, update_ticket_draft

app = FastAPI(title="Workorder Agent")


class ChatRequest(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=1000)]


@app.get("/", include_in_schema=False)
def chat_page():
    return FileResponse(Path(__file__).with_name("index.html"), media_type="text/html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "workorder-agent"
    }


@app.post("/chat", response_model=ChatResult, response_model_exclude_none=True)
def chat(request: ChatRequest) -> ChatResult:
    """查询工单或生成待确认的建单草稿。"""
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="请输入问题")

    try:
        return run_chat(message)
    except ModelConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except APITimeoutError as exc:
        raise HTTPException(status_code=504, detail="模型响应超时，请稍后重试") from exc
    except APIError as exc:
        raise HTTPException(status_code=502, detail="模型服务暂时不可用") from exc

@app.post("/drafts/{draft_id}/{action}", response_model=TicketDraft)
def change_draft(draft_id: UUID, action: Literal["confirm", "cancel"]) -> TicketDraft:
    """显式确认或取消工单草稿。"""
    try:
        return update_ticket_draft(draft_id, action)
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="工单系统响应超时，可以重试同一操作") from exc
    except httpx.HTTPStatusError as exc:
        messages = {404: "草稿不存在", 409: "草稿已被处理", 410: "草稿已过期，请重新生成"}
        status = exc.response.status_code
        raise HTTPException(status_code=status if status in messages else 502,
                            detail=messages.get(status, "工单系统暂时不可用")) from exc
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise HTTPException(status_code=502, detail="工单系统暂时不可用") from exc


@app.get("/debug/tickets")
def debug_tickets():
    return get_tickets()
