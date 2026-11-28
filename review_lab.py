import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
import unittest
from urllib.parse import urlsplit

from desk.http_service import serve_desk
from tests.support import ClassroomTest, Response, RunningServer, exchange, post
from web.http_service import serve_web


@dataclass
class Transit:
    method: str
    path: str
    fields: dict | None
    hold: bool
    drop_reply: bool
    fail_status: int | None = None
    arrived: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    forwarded: Event = field(default_factory=Event)
    result: Response | None = None

    def matches(self, method, path, body):
        if (self.method, self.path) != (method, urlsplit(path).path):
            return False
        if self.fields is None:
            return True
        try:
            payload = json.loads(body) if body is not None else None
        except (UnicodeDecodeError, ValueError):
            return False
        return isinstance(payload, dict) and all(
            key in payload and payload[key] == value for key, value in self.fields.items())


class DeskGate(BaseHTTPRequestHandler):
    @staticmethod
    def install(server):
        server.gate_lock = Lock()
        server.gate_rule = None
        server.RequestHandlerClass = DeskGate

    @staticmethod
    def arm(server, method, path, *, fields=None, hold=False, drop_reply=False, fail_status=None):
        rule = Transit(method, path, fields, hold, drop_reply, fail_status)
        with server.gate_lock:
            if server.gate_rule is not None:
                raise RuntimeError("已有尚未命中的链路规则")
            server.gate_rule = rule
        return rule

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward()

    def forward(self):
        link = self.server
        body = None
        headers = {}
        if self.command == "POST":
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            headers["Content-Type"] = self.headers.get("Content-Type", "application/json")
        with link.gate_lock:
            rule = link.gate_rule
            if rule is not None and rule.matches(self.command, self.path, body):
                link.gate_rule = None
            else:
                rule = None
        if rule is not None:
            rule.arrived.set()
            if rule.fail_status is not None:
                self.send_response(rule.fail_status)
                self.send_header("Content-Type", "application/json")
                payload = b'{"error":"desk_unreachable"}'
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            if rule.hold and not rule.release.wait(8):
                self.send_error(504, "Test relay was not released")
                return
        try:
            result = exchange(link.desk_port, self.command, self.path, body, headers)
        except (OSError, HTTPException):
            result = Response(502, b"{\"error\":\"desk_unreachable\"}", "application/json")
        if rule is not None:
            rule.result = result
            rule.forwarded.set()
            if rule.drop_reply:
                self.close_connection = True
                return
        self.send_response(result.status)
        self.send_header("Content-Type", result.content_type)
        self.send_header("Content-Length", str(len(result.body)))
        self.end_headers()
        try:
            self.wfile.write(result.body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class FrozenClassroomProbe(ClassroomTest):
    def setUp(self):
        super().setUp()
        DeskGate.install(self.link.server)

    def test_answer_before_late_reveal(self):
        attempt, _ = self.start()
        self.arm_card(attempt, "paper")
        late = self.held_action("paper", "desk-yi", "yi")
        status = DeskGate.arm(self.link.server, "GET", "/status", drop_reply=True)
        answer = self.answer(attempt, "A")
        self.assertTrue(status.forwarded.is_set())
        self.assertEqual(status.result.data["state"], "open")
        self.assertEqual(answer.status, 201, answer.text)
        before = self.report(attempt_id=attempt).data
        revealed = late.deliver(self)
        self.assertEqual(revealed.status, 200, revealed.text)
        self.assertEqual(revealed.data["origin_action_id"], "desk-yi")
        self.assertEqual(self.report(attempt_id=attempt).data, before)
        self.assertEqual((before["card_state"], before["entries"]), ("unknown", []))
        print("普通交件：答卷已封，迟到实揭原号=" + revealed.data["origin_action_id"]
              + "，封存复盘的提示条数=" + str(len(before["entries"])))

    def test_late_ordinary_return(self):
        attempt, _ = self.start()
        self.arm_card(attempt, "paper")
        payload = self.action_fields("paper", "ordinary-return", "return", None)
        ticket = DeskGate.arm(self.link.server, "POST", "/action", fields=payload, hold=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            delivery = pool.submit(post, self.link.port, "/action", payload)
            try:
                self.assertTrue(ticket.arrived.wait(2))
                self.assertEqual(self.desk_status("paper").data["state"], "open")
                self.assertEqual(self.report(attempt_id=attempt).status, 404)
            finally:
                ticket.release.set()
            returned = delivery.result(timeout=5)
        self.assertTrue(ticket.forwarded.is_set())
        self.assertEqual(returned.status, 200, returned.text)
        self.assertEqual(returned.data["state"], "returned")
        reveal = self.action("paper", "desk-yi", face="yi")
        self.assertEqual(reveal.status, 409, reveal.text)
        self.assertEqual(self.report(attempt_id=attempt).status, 404)
        print("普通交回：卡况=" + returned.data["state"] + "，随后首揭=" + str(reveal.status))


class ReviewedFlowProbe(ClassroomTest):
    """真实 HTTP 请求演示：重审、失答核回、撤回胜出三条核对交件链路。"""

    def setUp(self):
        super().setUp()
        DeskGate.install(self.link.server)

    def _start_reviewed(self):
        response = self.web_post("/start", {"version_id": self.sample, "mode": "reviewed"}, form=True)
        self.assertEqual(response.status, 201, response.text)
        return self.attribute(response, "attempt")

    def _preview(self, attempt):
        return self.web_post("/answer/preview", {"attempt_id": attempt, "fold_id": "A"})

    def _confirm(self, attempt, preview_id, submission_id):
        return self.web_post("/answer", {"attempt_id": attempt, "preview_id": preview_id,
                                         "submission_id": submission_id})

    def test_demo_review_lost_answer_and_withdraw(self):
        # 链路一：实揭抢先 -> 重审 -> 重新确认签卷
        attempt = self._start_reviewed()
        self.arm_card(attempt, "paper")
        self.clue(attempt, "diagonal", "w1")
        preview = self._preview(attempt)
        self.action("paper", "desk-yi", face="yi")
        stale = self._confirm(attempt, preview.data["preview_id"], "sub-1")
        self.assertEqual((stale.status, stale.data["error"]), (409, "review_required"))
        print("重审：旧预览确认=" + str(stale.status) + " " + stale.data["error"]
              + "，原揭面仍=" + self.desk_status("paper").data["origin_action_id"])
        fresh = self._preview(attempt)
        confirmed = self._confirm(attempt, fresh.data["preview_id"], "sub-2")
        self.assertEqual(confirmed.data["state"], "confirmed")
        report = self.report(attempt_id=attempt).data
        print("重审后确认：state=" + confirmed.data["state"]
              + "，复盘条目=" + str([(e["source"], e["reference"]) for e in report["entries"]]))

        # 链路二：封卡失答 -> 待定 -> 重开后同号同参核回终局
        second = self._start_reviewed()
        self.arm_card(second, "paper-2")
        preview_two = self._preview(second)
        DeskGate.arm(self.link.server, "POST", "/close", drop_reply=True)
        lost = self._confirm(second, preview_two.data["preview_id"], "sub-lost")
        self.assertEqual((lost.status, lost.data["state"]), (202, "pending"))
        print("失答：确认回包丢失，交件显示=" + lost.data["state"]
              + "，桌端实际=" + self.desk_status("paper-2").data["state"])
        self.restart_web()
        recovered = self._confirm(second, preview_two.data["preview_id"], "sub-lost")
        self.assertEqual(recovered.data["state"], "confirmed")
        print("失答核回：同号同参续办 state=" + recovered.data["state"]
              + "，答卷=" + recovered.data["answer_id"])

        # 链路三：撤回胜出 -> 恢复领用与首揭，迟到确认只领回撤回
        third = self._start_reviewed()
        self.arm_card(third, "paper-3")
        preview_three = self._preview(third)
        DeskGate.arm(self.link.server, "POST", "/close", drop_reply=True)
        pending = self._confirm(third, preview_three.data["preview_id"], "sub-w")
        self.assertEqual(pending.data["state"], "pending")
        withdrawn = self.web_post("/answer/withdraw", {"attempt_id": third,
                                                       "submission_id": "sub-w"})
        self.assertEqual(withdrawn.data["state"], "withdrawn")
        self.assertEqual(self.desk_status("paper-3").data["state"], "open")
        first = self.action("paper-3", "first-reveal", face="jia")
        self.assertEqual(first.status, 200)
        late = self._confirm(third, preview_three.data["preview_id"], "sub-w")
        self.assertEqual(late.data["state"], "withdrawn")
        print("撤回胜出：卡恢复=" + self.desk_status("paper-3").data["state"]
              + "，原卡首揭=" + str(first.status)
              + "，迟到确认只能领回=" + late.data["state"])


def serve(host, port, directory):
    if host != "127.0.0.1":
        raise ValueError("课堂服务只监听 127.0.0.1")
    with ExitStack() as resources:
        if directory is None:
            directory = Path(resources.enter_context(TemporaryDirectory(prefix="paper-runtime-")))
        else:
            directory.mkdir(parents=True, exist_ok=True)
        desk = RunningServer(serve_desk(directory / "desk.db", 0))
        resources.callback(desk.close)
        web = resources.enter_context(serve_web(directory / "web.db", port, f"http://127.0.0.1:{desk.port}"))
        print(f"课堂 http://{host}:{web.server_port}，桌端 http://{host}:{desk.port}", flush=True)
        try:
            web.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description="纸艺课堂运行和链路对照")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("frozen")
    commands.add_parser("reviewed")
    launch = commands.add_parser("serve")
    launch.add_argument("--host", default="127.0.0.1")
    launch.add_argument("--port", type=int, default=8765)
    launch.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.host, args.port, args.data_dir)
        return 0
    if args.command == "reviewed":
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReviewedFlowProbe)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FrozenClassroomProbe)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
