from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

import httpx
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.main import app


DRAFT_ID = UUID("2e3b9a3e-e037-4214-9585-29fd7aacfdd3")


class ChatTests(TestCase):
    def setUp(self):
        self.http = self.enterContext(TestClient(app))
        self.model = Mock()
        self.enterContext(patch("app.agent.get_model", return_value=self.model))

    def model_call(self, name, args):
        self.model.bind_tools.return_value.invoke.return_value = AIMessage(
            content="", tool_calls=[{"name": name, "args": args, "id": "call_1"}]
        )

    def test_single_ticket_and_missing_ticket(self):
        self.model_call("query_ticket", {"ticket_id": 1})
        for status in (200, 404):
            with self.subTest(status=status):
                data = {"id": 1, "title": "Projector", "status": "PROCESSING", "priority": "HIGH"}
                with patch("app.tools.ticket.httpx.get", return_value=httpx.Response(
                    status, json={"code": status, "data": data},
                    request=httpx.Request("GET", "http://example.test/api/tickets/1"),
                )):
                    result = self.http.post("/chat", json={"message": "查询 1 号工单"}).json()
                self.assertEqual(result["ticket_ids"], [1] if status == 200 else [])
                self.assertIn("PROCESSING" if status == 200 else "未找到", result["answer"])

    def test_guessed_ticket_id_never_reaches_backend(self):
        self.model_call("query_ticket", {"ticket_id": 1})
        with patch("app.tools.ticket.httpx.get") as backend:
            result = self.http.post("/chat", json={"message": "查询工单状态"}).json()
        backend.assert_not_called()
        self.assertEqual(result["ticket_ids"], [])
        self.assertIn("请提供工单编号", result["answer"])

    def test_filtered_result_uses_backend_total(self):
        self.model_call("query_ticket_list", {"status": "PROCESSING", "priority": "HIGH", "size": 1})
        data = {"total": 7, "page": 1, "size": 1, "items": [{"id": 4, "title": "Printer"}]}
        with patch("app.tools.ticket.httpx.get", return_value=httpx.Response(
            200, json={"code": 200, "data": data},
            request=httpx.Request("GET", "http://example.test/api/tickets/search"),
        )) as backend:
            result = self.http.post("/chat", json={"message": "处理中高优先级工单，列出前 1 条"}).json()
        self.assertEqual(backend.call_args.kwargs["params"], {
            "status": "PROCESSING", "priority": "HIGH", "page": 1, "size": 1
        })
        self.assertEqual(result["total"], 7)
        self.assertEqual(result["ticket_ids"], [4])

    def test_draft_and_explicit_confirmation_use_distinct_requests(self):
        self.model_call("draft_ticket", {"title": "Projector", "description": "Will not turn on"})
        draft = {"id": str(DRAFT_ID), "title": "Projector", "description": "Will not turn on",
                 "state": "PENDING", "ticketId": None}

        def respond(url, **kwargs):
            request = httpx.Request("POST", url)
            if request.url.path == "/api/ticket-drafts":
                return httpx.Response(200, request=request, json={"code": 200, "data": draft})
            confirmed = {**draft, "state": "CONFIRMED", "ticketId": 5}
            return httpx.Response(200, request=request, json={"code": 200, "data": confirmed})

        with patch("app.tools.ticket.httpx.post", side_effect=respond) as backend:
            result = self.http.post("/chat", json={"message": "帮我给投影仪报修"}).json()
            self.assertEqual(result["draft"]["state"], "PENDING")
            self.assertEqual(backend.call_count, 1)
            self.assertTrue(backend.call_args.args[0].endswith("/api/ticket-drafts"))
            confirmed = self.http.post(f"/drafts/{DRAFT_ID}/confirm")
            self.assertEqual(confirmed.status_code, 200)
            self.assertEqual(confirmed.json()["ticketId"], 5)
            self.assertTrue(backend.call_args.args[0].endswith(f"/api/ticket-drafts/{DRAFT_ID}/confirm"))

    def test_expired_draft_is_distinct_from_backend_failure(self):
        request = httpx.Request("POST", f"http://example.test/api/ticket-drafts/{DRAFT_ID}/confirm")
        with patch("app.tools.ticket.httpx.post", return_value=httpx.Response(410, request=request)):
            result = self.http.post(f"/drafts/{DRAFT_ID}/confirm")
        self.assertEqual(result.status_code, 410)
        self.assertIn("草稿已过期", result.json()["detail"])
