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
    def arm(server, method, path, *, fields=None, hold=False, drop_reply=False):
        rule = Transit(method, path, fields, hold, drop_reply)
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
    launch = commands.add_parser("serve")
    launch.add_argument("--host", default="127.0.0.1")
    launch.add_argument("--port", type=int, default=8765)
    launch.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.host, args.port, args.data_dir)
        return 0
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FrozenClassroomProbe)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
