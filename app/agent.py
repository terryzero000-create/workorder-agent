import re
from typing import Annotated, Literal

import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field, StringConstraints

from app.llm import get_model
from app.tools.ticket import TicketDraft, TicketSummary, get_ticket, prepare_ticket_draft, search_tickets

HELP_TEXT = "请提供工单编号、查询条件，或描述想要报修的问题。"
SYSTEM_PROMPT = SystemMessage(
    content=(
        "你是工单助手。每次最多调用一个工具。"
        "用户明确查询一张指定编号的工单时，使用 query_ticket，不猜测编号。"
        "用户要列表、数量或按条件查询时，使用 query_ticket_list。"
        "待处理或未处理对应 OPEN，处理中对应 PROCESSING，已解决对应 RESOLVED，"
        "已关闭对应 CLOSED。高、中、低优先级分别对应 HIGH、MEDIUM、LOW。"
        "只填写用户表达的筛选条件。前 N 条表示每页 N 条，最多 50 条。"
        "用户要求新建工单或明确报障，且提供了故障内容时，使用 draft_ticket，"
        "根据用户提供的信息整理标题和描述，不补造事实。"
        "缺少必要信息、要求确认、修改或删除工单时，不调用任何工具。"
    )
)


class ChatResult(BaseModel):
    answer: str
    ticket_ids: list[int] = Field(default_factory=list)
    total: int | None = None
    draft: TicketDraft | None = None


def format_ticket(ticket: TicketSummary) -> str:
    status = ticket.status or "未记录"
    priority = ticket.priority or "未记录"
    return f"{ticket.id} 号工单「{ticket.title}」的状态是 {status}，优先级是 {priority}。"


@tool(response_format="content_and_artifact")
def query_ticket(
    ticket_id: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)],
) -> tuple[str, dict | None]:
    """按明确的工单编号查询一张工单的标题、状态和优先级。"""
    try:
        ticket = get_ticket(ticket_id)
    except httpx.TimeoutException:
        return "工单系统响应超时，请稍后重试。", None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return "暂时无法查询工单，请稍后重试。", None

    if ticket is None:
        return f"未找到编号为 {ticket_id} 的工单。", None

    return format_ticket(ticket), {"ticket_ids": [ticket.id]}


@tool(response_format="content_and_artifact")
def query_ticket_list(
    status: Literal["OPEN", "PROCESSING", "RESOLVED", "CLOSED"] | None = None,
    priority: Literal["LOW", "MEDIUM", "HIGH"] | None = None,
    page: Annotated[int, Field(ge=1, le=2147483647)] = 1,
    size: Annotated[int, Field(ge=1, le=50)] = 5,
) -> tuple[str, dict | None]:
    """按状态和优先级筛选工单，获取总数及当前页列表。"""
    try:
        result = search_tickets(status, priority, page, size)
    except httpx.TimeoutException:
        return "工单系统响应超时，请稍后重试。", None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return "暂时无法查询工单，请稍后重试。", None

    answer = f"共找到 {result.total} 条工单。"
    if result.items:
        details = "\n".join(format_ticket(ticket) for ticket in result.items)
        answer += f"第 {result.page} 页显示 {len(result.items)} 条。\n{details}"
    elif result.total:
        answer += f"第 {result.page} 页没有结果。"
    return answer, {"ticket_ids": [ticket.id for ticket in result.items], "total": result.total}


@tool(response_format="content_and_artifact")
def draft_ticket(
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)],
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)],
) -> tuple[str, dict | None]:
    """整理用户提供的故障信息，保存待确认的工单草稿。"""
    try:
        draft = prepare_ticket_draft(title, description)
    except httpx.TimeoutException:
        return "保存草稿超时，请稍后重试。", None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return "暂时无法生成工单草稿，请稍后重试。", None

    return "工单草稿已生成，请检查内容后确认。", {"draft": draft.model_dump(mode="json", by_alias=True)}


TOOLS = [query_ticket, query_ticket_list, draft_ticket]


def call_model(state: MessagesState):
    response = get_model().bind_tools(TOOLS).invoke(
        [SYSTEM_PROMPT, *state["messages"]]
    )
    return {"messages": [response]}


def route_after_model(state: MessagesState) -> Literal["tools", "__end__"]:
    question, response = state["messages"]
    if not isinstance(response, AIMessage) or len(response.tool_calls) != 1:
        return END

    call = response.tool_calls[0]
    if call["name"] in (query_ticket_list.name, draft_ticket.name):
        return "tools"
    if call["name"] != query_ticket.name:
        return END

    # 只执行用户消息里实际出现的编号。
    ticket_id = call["args"].get("ticket_id")
    if type(ticket_id) is int and any(
        int(number) == ticket_id for number in re.findall(r"\d+", question.content)
    ):
        return "tools"
    return END


builder = StateGraph(MessagesState)
builder.add_node("agent", call_model)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", route_after_model)
builder.add_edge("tools", END)
graph = builder.compile()


def run_chat(message: str) -> ChatResult:
    result = graph.invoke({"messages": [HumanMessage(content=message)]})
    reply = result["messages"][-1]
    if isinstance(reply, ToolMessage) and reply.status == "success":
        return ChatResult(answer=reply.content, **(reply.artifact or {}))
    return ChatResult(answer=HELP_TEXT)


if __name__ == "__main__":
    print(run_chat("12 号工单现在是什么状态？").answer)
