import copy
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import urlencode

from common import database
from desk.http_service import serve_desk
from lesson.ledger import list_received_clues
from web.http_service import SAMPLE, serve_web


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    content_type: str

    @property
    def text(self):
        return self.body.decode('utf-8')

    @property
    def data(self):
        return json.loads(self.body)


def exchange(port, method, path, body=None, headers=None):
    connection = HTTPConnection('127.0.0.1', port, timeout=4)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return Response(response.status, response.read(), response.getheader('Content-Type', 'application/json'))
    finally:
        connection.close()


def post(port, path, data, *, form=False):
    encoded = urlencode(data).encode() if form else json.dumps(data, ensure_ascii=False).encode()
    mime = 'application/x-www-form-urlencoded' if form else 'application/json'
    return exchange(port, 'POST', path, encoded, {'Content-Type': mime})


def query(path, **params):
    return path + '?' + urlencode(params)


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.server.server_port

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        if self.thread.is_alive():
            raise RuntimeError('测试 HTTP 服务未停止')


class DeskLinkHandler(BaseHTTPRequestHandler):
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
        if self.command == 'POST':
            body = self.rfile.read(int(self.headers['Content-Length']))
            headers['Content-Type'] = self.headers['Content-Type']
        if self.command == 'GET' and link.block_status:
            result = Response(503, b'{"error":"desk_link_unavailable"}', 'application/json')
        else:
            result = exchange(link.desk_port, self.command, self.path, body, headers)
        if self.path == '/action' and result.status == 200 and link.drop_action:
            link.drop_action = False
            link.dropped_action = json.loads(body)['action_id']
            link.upstream_status = result.status
            self.connection.shutdown(socket.SHUT_WR)
            return
        self.send_response(result.status)
        self.send_header('Content-Type', result.content_type)
        self.send_header('Content-Length', str(len(result.body)))
        self.end_headers()
        self.wfile.write(result.body)


class ClueFormParser(HTMLParser):
    def __init__(self, form_id):
        super().__init__()
        self.form_id = form_id
        self.active = False
        self.action = None
        self.inputs = {}
        self.choices = []
        self.selected = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form' and attrs.get('id') == self.form_id:
            self.active = True
            self.action = attrs['action']
        if not self.active:
            return
        if tag == 'input':
            self.inputs[attrs['name']] = attrs.get('value', '')
        if tag == 'option':
            self.choices.append(attrs['value'])
            if 'selected' in attrs:
                self.selected = attrs['value']

    def handle_endtag(self, tag):
        if tag == 'form':
            self.active = False


@dataclass(frozen=True)
class HeldPost:
    path: str
    pairs: tuple
    target: str

    def deliver(self, classroom):
        if self.target == 'web':
            return classroom.web_post(self.path, dict(self.pairs), form=True)
        return post(classroom.link.port, self.path, dict(self.pairs))


class ClassroomTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='paper-classroom-')
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.web_db = root / 'web.db'
        self.desk_db = root / 'desk.db'
        self.desk = None
        self.web = None
        self.addCleanup(self.stop_desk)
        self.open_desk()
        link = ThreadingHTTPServer(('127.0.0.1', 0), DeskLinkHandler)
        link.desk_port = self.desk.port
        link.block_status = False
        link.drop_action = False
        link.dropped_action = None
        link.upstream_status = None
        self.link = RunningServer(link)
        self.addCleanup(self.link.close)
        self.addCleanup(self.stop_web)
        self.open_web()

    @property
    def sample(self):
        return self.web.server.sample_version

    def draft(self):
        return copy.deepcopy(json.loads(SAMPLE.read_text(encoding='utf-8'))['draft'])

    def open_web(self):
        self.web = RunningServer(serve_web(self.web_db, 0, f'http://127.0.0.1:{self.link.port}'))

    def stop_web(self):
        if self.web is not None:
            self.web.close()
            self.web = None

    def restart_web(self):
        self.stop_web()
        self.open_web()

    def open_desk(self):
        self.desk = RunningServer(serve_desk(self.desk_db, 0))
        if hasattr(self, 'link'):
            self.link.server.desk_port = self.desk.port

    def stop_desk(self):
        if self.desk is not None:
            self.desk.close()
            self.desk = None

    def restart_desk(self):
        self.stop_desk()
        self.open_desk()

    def web_post(self, path, data, *, form=False):
        return post(self.web.port, path, data, form=form)

    def web_get(self, path, *, as_json=False):
        return exchange(self.web.port, 'GET', path, headers={'Accept': 'application/json'} if as_json else {})

    def publish(self, draft):
        return self.web_post('/publish', draft)

    def start(self, version=None):
        response = self.web_post('/start', {'version_id': version or self.sample}, form=True)
        self.assertEqual(response.status, 201, response.text)
        return self.attribute(response, 'attempt'), response

    def clue(self, attempt_id, clue_id, request_id):
        return self.web_post('/clue', {'attempt_id': attempt_id, 'clue_id': clue_id,
                                      'request_id': request_id}, form=True)

    def issue(self, attempt_id, card_id, faces=None):
        return self.web_post('/issue', {'attempt_id': attempt_id, 'card_id': card_id,
                                       'faces': {'jia': 'left', 'yi': 'right'} if faces is None else faces})

    def arm_card(self, attempt_id, card_id):
        response = self.issue(attempt_id, card_id)
        self.assertEqual(response.status, 201, response.text)
        loaded = post(self.desk.port, '/load', response.data)
        self.assertEqual(loaded.status, 200, loaded.text)
        self.assertEqual(loaded.data['state'], 'open')
        return response.data

    def action(self, card_id, action_id, action='reveal', face=None, *, via_link=False):
        target = self.link.port if via_link else self.desk.port
        return post(target, '/action', self.action_fields(card_id, action_id, action, face))

    @staticmethod
    def action_fields(card_id, action_id, action, face):
        payload = {'card_id': card_id, 'action_id': action_id, 'action': action}
        if face is not None:
            payload['face'] = face
        return payload

    def held_action(self, card_id, action_id, face):
        return HeldPost('/action', tuple(self.action_fields(card_id, action_id, 'reveal', face).items()), 'desk')

    def held_form(self, page, clue_id, request_id, *, form_id='clue'):
        parser = ClueFormParser(form_id)
        parser.feed(page.text)
        self.assertEqual(parser.action, '/clue')
        self.assertIn(clue_id, parser.choices)
        values = {**parser.inputs, 'clue_id': clue_id, 'request_id': request_id}
        return HeldPost(parser.action, tuple(values.items()), 'web')

    def assert_retained(self, page, held):
        parser = ClueFormParser('clue')
        parser.feed(page.text)
        fields = dict(held.pairs)
        self.assertEqual(parser.action, held.path)
        self.assertEqual({**parser.inputs, 'clue_id': parser.selected}, fields)

    def drop_committed_reply(self, card_id, action_id, action, face=None):
        from http.client import RemoteDisconnected

        self.link.server.drop_action = True
        with self.assertRaises(RemoteDisconnected):
            self.action(card_id, action_id, action, face, via_link=True)
        self.assertEqual(self.link.server.dropped_action, action_id)
        self.assertEqual(self.link.server.upstream_status, 200)

    def desk_status(self, card_id, action_id=None):
        params = {'card_id': card_id}
        if action_id is not None:
            params['action_id'] = action_id
        return exchange(self.desk.port, 'GET', query('/status', **params))

    def lookup_card(self, attempt_id):
        return self.web_get(query('/card', attempt_id=attempt_id))

    def worksheet(self, attempt_id):
        return self.web_get(query('/worksheet', attempt_id=attempt_id))

    def answer(self, attempt_id, fold_id):
        return self.web_post('/answer', {'attempt_id': attempt_id, 'fold_id': fold_id}, form=True)

    def report(self, **params):
        return self.web_get(query('/report', **params), as_json=True)

    def receipts(self, attempt_id):
        with database(self.web_db) as db:
            return list_received_clues(db, attempt_id)

    def attribute(self, response, name):
        match = re.search(f'data-{name}="([^"]*)"', response.text)
        self.assertIsNotNone(match, response.text)
        return match.group(1)

    def assert_hidden_clue(self, response, body):
        self.assertNotIn(body, response.text)
        self.assertNotIn('data-receipt=', response.text)
        self.assertNotIn('clue-receipt', response.text)
