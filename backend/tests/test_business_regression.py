import asyncio
import json
from datetime import date
from decimal import Decimal
from inspect import isclass
from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from openpyxl import Workbook
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.common.constants import BusinessPermission as Permission, CloseStatus, DIRECTION_EXPENSE, DIRECTION_INCOME
from app.common.exceptions import BusinessException
from app.database import Base, get_db
from app.dependencies.auth import get_current_user
from app.main import app
from app.models import BankTransaction, Company, Invoice, MonthlyClose, OperationReceipt, User
from app.schemas.agent_definition import AgentRequest, AgentUpdate
from app.schemas.agent_memory import MemorySave, MemoryStateChange
from app.schemas.ai import ChatRequest, ContextSourceQuery, RunResponse
from app.schemas.chat_file import FileReadRequest
from app.schemas.monthly_close import CloseIssueReference
from app.services import (
    agent_definition_service, agent_memory_service, agent_service, agent_store_service, agent_tools,
    chat_file_image_service, chat_file_markdown_service, chat_file_service, context_service, invoice_service,
    kb_service, monthly_close_service,
)


class BusinessRegressionTest(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        self.sessions = sessionmaker(engine, expire_on_commit=False)
        Base.metadata.create_all(engine)
        self.user_id = "U001"

        with self.sessions.begin() as db:
            db.add_all([Company(id="C001", name="甲企业"), Company(id="C002", name="乙企业")])
            db.add_all([
                User(id="U001", name="经办人", permissions={
                    "C001": [Permission.INVOICE_READ, Permission.INVOICE_EDIT, Permission.INVOICE_FOLLOWUP, Permission.BANK_READ],
                    "C002": [Permission.INVOICE_READ],
                }),
                User(id="U002", name="另一位经办人", permissions={"C001": [Permission.INVOICE_READ, Permission.CLOSE_TASK_READ]}),
            ])
            db.add_all([
                self.invoice("C001", "F001", date(2026, 9, 5), "0.10"),
                self.invoice("C001", "F002", date(2026, 9, 6), "0.20"),
                self.invoice("C001", "F003", date(2026, 8, 5), "40.00"),
                self.invoice("C002", "F001", date(2026, 9, 5), "90.00"),
            ])
            db.add_all([
                self.payment("T001", DIRECTION_INCOME, "0.10"),
                self.payment("T002", DIRECTION_INCOME, "0.20"),
                self.payment("T003", DIRECTION_EXPENSE, "0.90"),
            ])
            task = MonthlyClose(user_id=self.user_id, company_id="C001", month="2026-09", issues=[
                monthly_close_service.invoice_followup_issue(number, field).model_dump(mode="json")
                for number, field in [("F001", "purpose"), ("F001", "remark"), ("F002", "purpose")]
            ])
            db.add(task)
            db.flush()
            self.task_id = task.id

        overrides = app.dependency_overrides.copy()
        self.addCleanup(lambda: self.restore_overrides(overrides))
        app.dependency_overrides.update({get_db: self.get_db, get_current_user: self.get_user})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    @staticmethod
    def invoice(company_id, number, invoice_date, amount):
        return Invoice(company_id=company_id, invoice_no=number, invoice_date=invoice_date,
                       total_amount=Decimal(amount), seller_name="样例销售方", item_name="办公用品")

    @staticmethod
    def payment(number, direction, amount):
        return BankTransaction(company_id="C001", transaction_no=number, transaction_date=date(2026, 9, 5),
                               direction=direction, amount=Decimal(amount), counterparty_name="样例对方")

    @staticmethod
    def restore_overrides(overrides):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)

    def get_db(self):
        with self.sessions() as db:
            yield db

    def get_user(self):
        with self.sessions() as db:
            return db.get(User, self.user_id)

    def test_amounts_are_independent_and_respect_date_and_read_permissions(self):
        params = {"company_id": "C001", "month": "2026-09"}
        result = self.client.get("/api/summary", params=params).json()
        self.assertEqual(result["code"], 200)
        self.assertEqual(result["data"], {
            **params, "invoice_total": "0.30", "bank_income_total": "0.30", "bank_expense_total": "0.90",
        })
        other = self.client.get("/api/summary", params={**params, "company_id": "C002"}).json()["data"]
        self.assertEqual(other["invoice_total"], "90.00")
        self.assertIsNone(other["bank_income_total"])
        self.assertIsNone(other["bank_expense_total"])
        empty = self.client.get("/api/summary", params={**params, "month": "2026-10"}).json()["data"]
        self.assertEqual([empty[key] for key in ("invoice_total", "bank_income_total", "bank_expense_total")], ["0.00"] * 3)

    def test_writes_require_current_enterprise_permission_and_allowed_fields(self):
        denied = self.client.patch("/api/invoice/C002/F001", json={"purpose": "不能写入"})
        self.assertEqual(denied.json()["code"], 403)
        invalid = self.client.patch("/api/invoice/C001/F001", json={"purpose": "采购", "total_amount": "1.00"})
        self.assertEqual(invalid.status_code, 422)
        with self.sessions() as db:
            self.assertIsNone(db.get(Invoice, ("C001", "F001")).purpose)
            self.assertIsNone(db.get(Invoice, ("C002", "F001")).purpose)
            self.assertEqual(db.get(Invoice, ("C001", "F001")).total_amount, Decimal("0.10"))

    def test_partial_correction_only_updates_requested_field_and_matching_issue(self):
        path = "/api/invoice/C001/F001"
        self.assertEqual(self.client.patch(path, json={"purpose": "办公采购"}).json()["code"], 200)
        result = self.client.patch(path, json={"remark": "依采购单核对"}).json()
        self.assertEqual(result["code"], 200)
        self.assertEqual(result["data"]["purpose"], "办公采购")
        self.assertEqual(result["data"]["remark"], "依采购单核对")
        cleared = self.client.patch(path, json={"remark": None}).json()
        self.assertEqual(cleared["code"], 200)
        self.assertIsNone(cleared["data"]["remark"])
        with self.sessions() as db:
            self.assertIsNone(db.get(Invoice, ("C002", "F001")).purpose)
            row = db.get(MonthlyClose, self.task_id)
            self.assertEqual({item["id"]: item["status"] for item in row.issues}, {
                "invoice:purpose:F001": CloseStatus.COMPLETED,
                "invoice:remark:F001": CloseStatus.OPEN,
                "invoice:purpose:F002": CloseStatus.OPEN,
            })

    def test_invoice_receipt_deduplicates_after_lost_response(self):
        operation_id = str(uuid4())
        headers = {"Idempotency-Key": operation_id}
        path = "/api/invoice/C001/F001"
        actual = invoice_service.update_invoice

        def lose_response(*args, **kwargs):
            actual(*args, **kwargs)
            raise BusinessException(message="响应丢失", code=500)

        with patch.object(monthly_close_service, "sync_invoice_issue", wraps=monthly_close_service.sync_invoice_issue) as sync:
            with patch.object(invoice_service, "update_invoice", side_effect=lose_response):
                self.assertEqual(self.client.patch(path, headers=headers, json={"purpose": "办公"}).json()["code"], 500)
            self.assertEqual(self.client.patch(path, headers=headers, json={"purpose": "办公"}).json()["code"], 200)
            self.assertEqual(self.client.patch(path, headers=headers, json={"purpose": "另一用途"}).json()["code"], 409)
            sync.assert_called_once()
        with self.sessions() as db:
            receipt = db.get(OperationReceipt, operation_id)
            self.assertEqual(receipt.result["purpose"], "办公")
            self.assertEqual(receipt.fields, ["purpose"])
        self.assertEqual(self.client.patch(path, json={"purpose": "新授权"}).json()["code"], 200)
        self.assertEqual(self.client.patch(path, headers=headers, json={"purpose": "办公"}).json()["code"], 409)
        self.assertEqual(self.client.get(path).json()["data"]["purpose"], "新授权")

    def test_task_update_failure_rolls_back_invoice_change(self):
        with patch.object(monthly_close_service, "sync_invoice_issue",
                          side_effect=BusinessException(message="模拟事项核验失败", code=500)):
            response = self.client.patch("/api/invoice/C001/F001", json={"purpose": "办公采购"})
            self.assertEqual(response.json()["code"], 500)
        with self.sessions() as db:
            self.assertIsNone(db.get(Invoice, ("C001", "F001")).purpose)
            self.assertTrue(all(item["status"] == CloseStatus.OPEN for item in db.get(MonthlyClose, self.task_id).issues))

    def test_unchanged_field_does_not_advance_another_issue_during_correction(self):
        with self.sessions.begin() as db:
            db.get(Invoice, ("C001", "F001")).purpose = "已存原用途"
        result = self.client.patch("/api/invoice/C001/F001", json={"purpose": "已存原用途", "remark": "只改备注"}).json()
        self.assertEqual(result["code"], 200)
        with self.sessions() as db:
            issues = {item["id"]: item["status"] for item in db.get(MonthlyClose, self.task_id).issues}
            self.assertEqual(issues["invoice:purpose:F001"], CloseStatus.OPEN)
            self.assertEqual(issues["invoice:remark:F001"], CloseStatus.COMPLETED)

    def test_cancel_only_changes_the_selected_issue(self):
        path = f"/api/pending-issues/{self.task_id}/cancel"
        issue_id = "invoice:remark:F001"
        request = {"issue_id": issue_id, "reason": "用户撤回备注补充"}
        with self.sessions() as db:
            before = {issue["id"]: issue for issue in db.get(MonthlyClose, self.task_id).issues}

        self.assertEqual(self.client.post(path, json={**request, "issue_id": "invoice:remark:F999"}).json()["code"], 404)
        self.assertEqual(self.client.post(path, json=request).json()["code"], 200)
        self.assertEqual(self.client.post(path, json={**request, "reason": "试图覆盖原因"}).json()["code"], 409)

        with self.sessions() as db:
            row = db.get(MonthlyClose, self.task_id)
            after = {issue["id"]: issue for issue in row.issues}
            self.assertEqual(row.status, CloseStatus.OPEN)
            self.assertEqual(after, {**before, issue_id: {**before[issue_id], "status": CloseStatus.CANCELLED, "reason": request["reason"]}})
            self.assertIsNone(db.get(Invoice, ("C001", "F001")).remark)

    def test_issue_reference_distinguishes_missing_and_forbidden(self):
        with self.sessions() as db:
            owner = db.get(User, "U001")
            other = db.get(User, "U002")
            reference = CloseIssueReference(task_id=self.task_id, issue_id="invoice:purpose:F001")
            issue, permissions = monthly_close_service.get_issue_reference(db, owner, reference)
            self.assertEqual(issue.issue.invoice_no, "F001")
            self.assertEqual(permissions, {Permission.INVOICE_READ, Permission.INVOICE_FOLLOWUP})

            for user, request, expected in (
                (other, reference, 403),
                (owner, reference.model_copy(update={"task_id": "missing-task"}), 404),
                (owner, reference.model_copy(update={"issue_id": "invoice:purpose:missing"}), 404),
            ):
                with self.subTest(code=expected, user=user.id):
                    with self.assertRaises(BusinessException) as denied:
                        monthly_close_service.get_issue_reference(db, user, request)
                    self.assertEqual(denied.exception.code, expected)

            for permissions in ([Permission.CLOSE_TASK_READ], [Permission.INVOICE_READ]):
                owner.permissions = {"C001": permissions}
                db.commit()
                with self.assertRaises(BusinessException) as denied:
                    monthly_close_service.get_issue_reference(db, owner, reference)
                self.assertEqual(denied.exception.code, 403)

    def test_chat_propagates_issue_reference_error_before_model_call(self):
        self.user_id = "U002"

        async def events(reference):
            actor = self.get_user()
            data = ChatRequest(message="查这条发票待办", task_reference=reference)
            return [event async for event in agent_service.stream_agent(None, actor, data, session_factory=self.sessions)]

        with patch.object(agent_service, "get_llm") as model:
            for task_id, expected in ((self.task_id, 403), ("missing-task", 404)):
                with self.subTest(code=expected):
                    result = asyncio.run(events({"task_id": task_id, "issue_id": "invoice:purpose:F001"}))
                    self.assertEqual([(event["type"], event.get("code")) for event in result], [("error", expected)])
            model.assert_not_called()

    def test_uploaded_files_are_listed_only_for_the_owner(self):
        with self.sessions.begin() as db:
            db.get(User, "U001").permissions = {}
            db.get(User, "U002").permissions = {}

        def make_workbook(number):
            workbook = Workbook()
            workbook.active.append([number])
            output = BytesIO()
            workbook.save(output)
            return output.getvalue()

        def upload(name, content):
            result = self.client.post("/api/ai/files", files={"file": (name, content)}).json()
            self.assertEqual(result["code"], 200)
            return result["data"]["id"]

        content = make_workbook(100)
        original = upload("明细.xlsx", content)
        self.assertEqual(upload("重复内容.xlsx", content), original)
        second = upload("另一份.xlsx", make_workbook(205))
        listed = self.client.get("/api/ai/files").json()["data"]
        self.assertEqual(listed["total"], 2)
        self.assertEqual({item["id"] for item in listed["list"]}, {original, second})
        self.assertEqual(set(listed["list"][0]), {"id", "original_name", "format", "create_time"})
        first_page = self.client.get("/api/ai/files?page_size=1").json()["data"]
        second_page = self.client.get("/api/ai/files?page=2&page_size=1").json()["data"]
        self.assertEqual(first_page["total"], 2)
        self.assertNotEqual(first_page["list"][0]["id"], second_page["list"][0]["id"])
        self.assertEqual(self.client.get("/api/ai/files?company_id=C001").json()["code"], 422)

        request = FileReadRequest(file_id=original, part="content", sheet="Sheet", cell_range="A1:A1")
        with self.sessions() as db:
            result = chat_file_service.read_file(db, self.get_user(), request, [original])
            self.assertEqual(result["rows"][0][0]["value"], "100")
            with self.assertRaises(BusinessException) as missing_reference:
                chat_file_service.read_file(db, self.get_user(), request, [])
            self.assertEqual(missing_reference.exception.code, 404)

        self.user_id = "U002"
        self.assertEqual(self.client.get("/api/ai/files").json()["data"], {"list": [], "total": 0})
        mine = upload("明细.xlsx", content)
        self.assertNotEqual(mine, original)
        self.assertEqual([item["id"] for item in self.client.get("/api/ai/files").json()["data"]["list"]], [mine])
        with self.sessions() as db, self.assertRaises(BusinessException) as denied:
            chat_file_service.read_file(db, self.get_user(), request, [original])
        self.assertEqual(denied.exception.code, 404)

    @staticmethod
    def document_bytes(extension, marker):
        output = BytesIO()
        if extension == "docx":
            document = Document()
            document.add_paragraph(marker)
            document.save(output)
        else:
            writer = PdfWriter()
            page = writer.add_blank_page(width=300, height=200)
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                     NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 20 150 Td ({marker}) Tj ET".encode("ascii"))
            page[NameObject("/Contents")] = stream
            writer.write(output)
        return output.getvalue()

    def test_word_and_pdf_uploads_keep_independent_source_content(self):
        for extension, content_key in (("docx", "blocks"), ("pdf", "pages")):
            with self.subTest(extension=extension):
                ids = []
                for marker in ("FIRST", "SECOND"):
                    content = self.document_bytes(extension, marker)
                    result = self.client.post("/api/ai/files", files={"file": (f"凭证.{extension}", content)}).json()
                    self.assertEqual(result["code"], 200)
                    file_id = result["data"]["id"]
                    ids.append(file_id)
                    with self.sessions() as db:
                        request = FileReadRequest(file_id=file_id, part="content")
                        data = chat_file_service.read_file(db, self.get_user(), request, [file_id])
                    self.assertIn(marker, data[content_key][0]["text"])
                self.assertNotEqual(*ids)
                with self.sessions() as db:
                    first = FileReadRequest(file_id=ids[0], part="content")
                    data = chat_file_service.read_file(db, self.get_user(), first, ids)
                self.assertIn("FIRST", data[content_key][0]["text"])

    def test_scanned_attachment_keeps_adjacent_fields_and_values_together(self):
        with BytesIO() as output, Image.new("RGB", (500, 300), "white") as page:
            page.save(output, format="PDF")
            pdf = output.getvalue()
        upload = self.client.post("/api/ai/files", files={"file": ("扫描凭证.pdf", pdf)}).json()
        self.assertEqual(upload["code"], 200)
        file_id = upload["data"]["id"]
        data = FileReadRequest(file_id=file_id, page=1)

        def box(left, top, right, bottom):
            return SimpleNamespace(tolist=lambda: [[left, top], [right, top], [right, bottom], [left, bottom]])

        # 大字号的值先被返回；远处的另一栏和下一行都应独立保留。
        ocr = SimpleNamespace(txts=("PD-239", "核验码", "另一栏", "日期 2026-09-22"), scores=(1.0,) * 4,
                              boxes=(box(150, 80, 245, 130), box(35, 93, 125, 123),
                                     box(420, 93, 490, 123), box(35, 142, 225, 169)))
        parser = ("", "", "", False)
        old_section = ("PDF 第 1 页", "PD-239\n核验码", [], {"image_failures": []})
        with self.sessions() as db, patch.object(chat_file_markdown_service, "_parser_settings", return_value=parser):
            with patch.object(chat_file_markdown_service, "PARSER_REVISION", "markdown-v1"), patch.object(
                chat_file_markdown_service, "_pdf_section", return_value=old_section
            ):
                old = chat_file_service.read_file(db, self.get_user(), data, [file_id])
            self.assertIn("PD-239\n核验码", old["markdown"])
            with patch.object(chat_file_image_service, "_ocr_engine", return_value=lambda _: ocr):
                current = chat_file_service.read_file(db, self.get_user(), data, [file_id])
                image_data = FileReadRequest(file_id=file_id, page=1, part="image", count=4)
                lines = chat_file_service.read_file(db, self.get_user(), image_data, [file_id])["lines"]
            self.assertFalse(current["cached"])
            self.assertIn("核验码 PD-239\n另一栏\n日期 2026-09-22", current["markdown"])
            self.assertEqual([(line["text"], line["row"]) for line in lines],
                             [("核验码", 1), ("PD-239", 1), ("另一栏", 2), ("日期 2026-09-22", 3)])
            self.assertEqual(lines[0]["box"], box(35, 93, 125, 123).tolist())
            self.assertTrue(chat_file_service.read_file(db, self.get_user(), data, [file_id])["cached"])

    def test_deleted_preference_cannot_return_as_history_or_cached_summary(self):
        quote = "以后回答都附记编号 Z-FORGET"
        session_id, run_id = uuid4(), uuid4()
        actor = self.get_user()
        with self.sessions() as db:
            agent_store_service.create_session(db, actor.id, session_id, quote, "A000")
            item = agent_memory_service.save_memory(db, actor, MemorySave.model_validate(
                {"item": {"value": {"kind": "preference", "content": quote}}}), {"kind": "settings"})
            agent_store_service.save_turn(db, actor.id, RunResponse(
                run_id=run_id, session_id=session_id, status="completed",
                request={"message": "保留当前任务。" + quote}, model_calls=[], company_ids=[], memories={"_access": {}},
                tools=[{"id": "remember", "name": "remember_profile", "args": {"source_quote": quote},
                        "result": {"ok": True, "data": {"id": str(item.id), "version": item.version}}}],
                answer="已确认：" + quote,
            ))
            rows = agent_store_service.load_session(db, actor.id, str(session_id), actor)["messages"]
            message_id = rows[0]["message_id"]
            answer = agent_store_service.read_context_source(
                db, actor, str(session_id), ContextSourceQuery(message_id=rows[1]["message_id"]), None)
            self.assertIn(quote, answer["content"])

            async def summarize(messages):
                return json.dumps({"items": [{"message_id": message_id, "summary": "附记编号 Z-FORGET"}]})

            previous = asyncio.run(context_service.compact_history(rows, {}, summarize))
            self.assertEqual(len(previous["items"]), 1)
            agent_memory_service.change_memory_state(
                db, actor, item.id, MemoryStateChange(status="deleted", expected_version=item.version), {"kind": "settings"},
            )
        with self.sessions() as db:
            rows = agent_store_service.load_session(db, actor.id, str(session_id), actor)["messages"]
            message_id = rows[0]["message_id"]
            self.assertIn(quote, rows[0]["content"])
            sanitized = agent_store_service.filter_outdated_rule_answers(rows, actor.id, str(session_id), None, db)
            self.assertNotIn(quote, str(sanitized))
            self.assertIn("保留当前任务", sanitized[0]["content"])
            raw = agent_store_service.read_context_source(db, actor, str(session_id), ContextSourceQuery(message_id=message_id), None)
            self.assertNotIn(quote, raw["content"])
            answer = agent_store_service.read_context_source(
                db, actor, str(session_id), ContextSourceQuery(message_id=rows[1]["message_id"]), None)
            self.assertNotIn(quote, answer["content"])
            with patch.object(context_service.settings, "AGENT_HISTORY_WINDOW_TOKENS", 1):
                inputs, summary, _ = asyncio.run(context_service.assemble_messages(
                    [], sanitized, [], [], previous, {}, str(run_id), None))
            self.assertEqual(summary["items"], [])
            self.assertNotIn("Z-FORGET", str(inputs))

    def test_history_uses_paraphrased_summary_and_readable_source_ids(self):
        rows = [
            {"message_id": "question", "sequence": 1, "role": "user", "content": "帮我比较九月和十月的收入"},
            {"message_id": "answer", "sequence": 2, "role": "assistant", "content": "九月的明细我已经核实了",
             "supplements": [{"id": "addition", "message": "补一句，支出也一起比一下"}]},
        ]
        items = [{"message_id": "addition", "summary": "比较范围扩大到支出"},
                 {"message_id": "answer", "summary": "九月收入明细已完成复核"}]

        async def summarize(messages):
            payload = json.loads(messages[-1].content)
            self.assertEqual([item["message_id"] for item in payload["historical_messages"]],
                             ["question", "addition", "answer"])
            self.assertEqual(payload["previous_summary"], [])
            return json.dumps({"items": items})

        legacy = {"through": 2, "excerpts": [{"message_id": "question", "quote": rows[0]["content"]}]}
        with patch.object(context_service.settings, "AGENT_HISTORY_WINDOW_TOKENS", 1):
            inputs, summary, selection = asyncio.run(context_service.assemble_messages(
                [], rows, [], [], legacy, {}, "run-id", summarize))
        self.assertEqual(summary["items"], items)
        self.assertEqual(selection["summary_sources"], ["addition", "answer"])
        self.assertIn(items[1]["summary"], inputs[0].content)

        async def invalid_summary(messages):
            return json.dumps({"items": [{"message_id": "another-session", "summary": "无关来源"}]})

        async def unavailable_summary(messages):
            raise TimeoutError

        more_rows = [*rows, {"message_id": "next", "sequence": 3, "role": "user", "content": "请继续"}]
        self.assertEqual(asyncio.run(context_service.compact_history(more_rows, summary, invalid_summary)), summary)
        self.assertEqual(asyncio.run(context_service.compact_history(more_rows, summary, unavailable_summary)), summary)

    def test_learning_preference_checks_source_and_ownership_without_intent_keywords(self):
        quote = "布局用「左右两栏」作为默认呈现方式"
        session_id, run_id = uuid4(), uuid4()
        with self.sessions() as db:
            agent_store_service.create_session(db, self.user_id, session_id, quote, "A000")
            agent_store_service.save_run(db, self.user_id, RunResponse(
                run_id=run_id, session_id=session_id, status="running", request={"message": quote},
                model_calls=[], company_ids=[], memories={}, tools=[],
            ))

        def learn(user_id, source_quote):
            tool = next(tool for tool in agent_tools.build_tools(
                user_id, {"run_id": str(run_id)}, self.sessions) if tool.name == "learn_preference")
            response = tool.invoke({"type": "tool_call", "id": "learn-1", "name": tool.name,
                                    "args": {"source_quote": source_quote}})
            return json.loads(response.content)

        self.assertEqual(learn("U002", quote)["code"], 409)
        self.assertEqual(learn(self.user_id, "用户并没说过的话")["code"], 422)
        self.assertTrue(learn(self.user_id, quote)["data"]["stored"])
        with self.sessions() as db:
            actor = self.get_user()
            self.assertEqual(agent_memory_service.personal_preference_texts(db, actor.id)[0],
                             [{"content": quote, "learned": True}])
            self.assertEqual(agent_memory_service.personal_preference_texts(db, "U002")[0], [])

    def test_agent_limits_apply_to_runtime_and_are_versioned(self):
        class RepeatingModel:
            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content="", tool_calls=[{"name": "list_companies", "args": {}, "id": str(uuid4())}])

        with self.sessions() as db:
            agent_definition_service.seed_catalog(db)
            db.commit()
            config = AgentRequest(name="参数验收助手", description="执行只读查询", capability_ids=["list_companies"],
                                  temperature=0.35, max_tool_calls=20, recursion_limit=12, read_max_retries=1)
            agent = agent_definition_service.save_agent(db, config)
            self.assertEqual(agent_definition_service.list_agent_revisions(db, agent.id)[0].config["recursion_limit"], 12)
            update = AgentUpdate(name=agent.name, description=agent.description, revision=agent.revision,
                                 capability_ids=["list_companies"])
            updated = agent_definition_service.save_agent(db, update, agent.id)
            self.assertEqual(updated.max_tool_calls, 20)
            self.assertEqual(updated.read_max_retries, 1)

        async def events():
            data = ChatRequest(message="检查企业", agent_id=agent.id)
            return [event async for event in agent_service.stream_agent(None, self.get_user(), data, session_factory=self.sessions)]

        with patch.object(agent_service, "get_llm", return_value=RepeatingModel()) as create_model:
            result = asyncio.run(events())
        create_model.assert_called_once_with("default", 0.35)
        self.assertEqual(result[-1]["code"], 429)
        self.assertIn("图执行步数上限", result[-1]["message"])
        with self.sessions() as db:
            run = agent_store_service.get_run(db, self.user_id, result[-1]["run_id"], self.get_user())
            self.assertLess(len(run.tools), 20)
            self.assertEqual(run.memories["_agent"]["recursion_limit"], 12)
            self.assertEqual(run.memories["_agent"]["read_max_retries"], 1)
            agent_definition_service.save_agent(db, AgentUpdate(
                name=agent.name, description=agent.description, revision=updated.revision,
                capability_ids=["list_companies"], max_tool_calls=0, recursion_limit=None,
            ), agent.id)
        with patch.object(agent_service, "get_llm", return_value=RepeatingModel()) as create_model:
            result = asyncio.run(events())
        self.assertEqual(result[-1]["status"], "completed")
        with self.sessions() as db:
            run = agent_store_service.get_run(db, self.user_id, result[-1]["run_id"], self.get_user())
            self.assertEqual(run.memories["_agent"]["max_tool_calls"], 0)
            self.assertEqual(run.tools, [])

    def test_agent_rule_search_strategy_applies_on_next_run(self):
        class Model:
            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                if messages[-1].type == "tool":
                    return AIMessage(content="查询结束")
                return AIMessage(content="", tool_calls=[{"name": "search_tax_docs", "id": str(uuid4()), "args": {
                    "query": "用途填什么", "company_id": "C001", "month": "2026-09",
                }}])

        with self.sessions() as db:
            agent_definition_service.seed_catalog(db)
            account = db.get(User, self.user_id)
            account.permissions = {"C001": [Permission.RULES_READ]}
            db.commit()
            config = AgentRequest(name="检索验收", description="查询适用规则",
                                  capability_ids=["search_tax_docs", agent_definition_service.DEFAULT_KNOWLEDGE])
            agent = agent_definition_service.save_agent(db, config)

        async def run(data):
            return [event async for event in agent_service.stream_agent(
                None, self.get_user(), data, model=Model(), session_factory=self.sessions,
            )]

        data = ChatRequest(message="查询甲企业适用规则", agent_id=agent.id)
        with patch.object(kb_service.settings, "KB_SEARCH_STRATEGY", "passage"), patch.object(kb_service, "search_applicable_rules", return_value=[]) as search:
            first = asyncio.run(run(data))[-1]
            with self.sessions() as db:
                agent_definition_service.save_agent(db, AgentUpdate(**config.model_dump(exclude={"kb_search_strategy"}),
                                                                    revision=agent.revision, kb_search_strategy="dense"), agent.id)
                self.assertEqual(agent_definition_service.list_agent_revisions(db, agent.id)[0].config["kb_search_strategy"], "dense")
            second = asyncio.run(run(ChatRequest(message=data.message, session_id=first["session_id"])))[-1]
            self.assertEqual([call.kwargs["strategy"] for call in search.call_args_list], ["passage", "dense"])
        with self.sessions() as db:
            for event, strategy in ((first, "passage"), (second, "dense")):
                self.assertEqual(event["status"], "completed")
                record = agent_store_service.get_run(db, self.user_id, event["run_id"], self.get_user())
                self.assertEqual(record.memories["_agent"]["kb_search_strategy"], strategy)

    def test_transient_model_and_read_tool_retry(self):
        class Model:
            attempts = 0

            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                self.attempts += 1
                if self.attempts == 1:
                    raise TimeoutError()
                if self.attempts == 2:
                    return AIMessage(content="", tool_calls=[{"name": "get_invoice_detail", "id": "read", "args": {
                        "company_id": "C001", "invoice_no": "F001", "gap_check": "skip",
                    }}])
                return AIMessage(content="已读取")

        actual = invoice_service.get_invoice
        async def run():
            return [event async for event in agent_service.stream_agent(
                None, self.get_user(), ChatRequest(message="查发票"), model=Model(), session_factory=self.sessions,
            )]

        calls = 0

        def get_invoice(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise TimeoutError()
            return actual(*args, **kwargs)

        with patch.object(invoice_service, "get_invoice", side_effect=get_invoice):
            events = asyncio.run(run())
        self.assertEqual(events[-1]["status"], "completed")
        with self.sessions() as db:
            record = agent_store_service.get_run(db, self.user_id, events[-1]["run_id"], self.get_user())
            self.assertEqual(record.model_calls[0]["attempt_errors"], ["TimeoutError"])
            self.assertEqual(record.model_calls[0]["attempt_count"], 2)
            self.assertEqual(record.tools[0]["attempt_count"], 2)
            self.assertEqual(record.tools[0]["attempt_errors"], [504])

    def test_continuous_model_errors_pause_and_allow_read_only_resume(self):
        class Model:
            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                raise TimeoutError()

        class Recovered(Model):
            async def ainvoke(self, messages):
                return AIMessage(content="已恢复查询。")

        async def run(model, data, resume_id=None):
            return [event async for event in agent_service.stream_agent(
                None, self.get_user(), data, model=model, session_factory=self.sessions, resume_run_id=resume_id,
            )]

        data = ChatRequest(message="读企业资料")
        events = asyncio.run(run(Model(), data))
        self.assertEqual(events[-1]["status"], "paused")
        with self.sessions() as db:
            record, checkpoint = agent_store_service.get_paused_checkpoint(db, self.get_user(), events[-1]["run_id"])
            self.assertTrue(checkpoint)
            self.assertEqual(record.model_calls[-1]["attempt_count"], 3)
        resumed = asyncio.run(run(Recovered(), data.model_copy(update={"session_id": record.session_id}), str(record.run_id)))
        self.assertEqual(resumed[-1]["status"], "completed")
        self.assertEqual(resumed[-1]["run_id"], events[-1]["run_id"])

    def test_continuous_read_tool_errors_pause_without_writes(self):
        class Model:
            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content="", tool_calls=[{"name": "get_invoice_detail", "id": str(uuid4()), "args": {
                    "company_id": "C001", "invoice_no": "F001", "gap_check": "skip",
                }}])

        async def run():
            return [event async for event in agent_service.stream_agent(
                None, self.get_user(), ChatRequest(message="查发票"), model=Model(), session_factory=self.sessions,
            )]

        with patch.object(invoice_service, "get_invoice", side_effect=TimeoutError()) as read:
            events = asyncio.run(run())
        self.assertEqual(events[-1]["status"], "paused")
        self.assertEqual(read.call_count, 9)
        with self.sessions() as db:
            record = agent_store_service.get_run(db, self.user_id, events[-1]["run_id"], self.get_user())
            self.assertEqual([item["attempt_count"] for item in record.tools], [3, 3, 3])
            self.assertIsNone(db.query(OperationReceipt).first())


class ModelExportsTest(TestCase):
    def test_exports_match_registered_orm_models(self):
        orm_names = {name for name, cls in vars(models).items() if isclass(cls) and issubclass(cls, Base)}
        self.assertCountEqual(models.__all__, orm_names)
