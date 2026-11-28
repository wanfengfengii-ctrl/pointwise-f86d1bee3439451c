from contextlib import contextmanager
from html import escape
from http.server import BaseHTTPRequestHandler
import json
import sqlite3
from urllib.parse import parse_qsl, urlsplit


_CONNECTION_PATHS = {}


def connection_path(connection):
    return _CONNECTION_PATHS.get(id(connection))


class DomainError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def identifier(value, field):
    if not isinstance(value, str) or not value or value != value.strip():
        raise DomainError('invalid_id', f'{field} 必须是非空标识')
    if len(value) > 80 or not value.isprintable():
        raise DomainError('invalid_id', f'{field} 包含无效标识')
    return value


def object_value(value, field):
    if not isinstance(value, dict):
        raise DomainError('invalid_object', f'{field} 必须是对象')
    return value


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


@contextmanager
def database(path):
    connection = sqlite3.connect(path, isolation_level=None, timeout=5)
    connection.row_factory = sqlite3.Row
    _CONNECTION_PATHS[id(connection)] = path
    try:
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection
    finally:
        connection.close()
        _CONNECTION_PATHS.pop(id(connection), None)


@contextmanager
def write_transaction(connection):
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def fields(encoded):
    result = {}
    try:
        items = parse_qsl(encoded, keep_blank_values=True, errors='strict', max_num_fields=64)
    except ValueError as error:
        raise DomainError('invalid_fields', '表单字段无法读取') from error
    for key, value in items:
        if key in result:
            raise DomainError('duplicate_field', f'重复字段 {key}')
        result[key] = value
    return result


def esc(value):
    return escape(str(value), quote=True)


def hidden(name, value):
    return f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'


def options(items, selected=None):
    rendered = []
    for value, label in items:
        marker = ' selected' if value == selected else ''
        rendered.append(f'<option value="{esc(value)}"{marker}>{esc(label)}</option>')
    return ''.join(rendered)


def page(title, content):
    return f'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{esc(title)}</title>
<style>body{{max-width:48rem;margin:2rem auto;padding:0 1rem;font:1rem/1.6 system-ui;color:#24382f}}
section,article{{margin:1rem 0;padding:1rem;border:1px solid #cad6c8}}
label{{display:block;margin:.45rem 0}} input,select,button,textarea{{font:inherit}}
textarea{{width:100%;box-sizing:border-box}} table{{border-collapse:collapse}} td,th{{padding:.3rem .65rem;text-align:left}}</style>
<body><nav><a href="/">青桥纸艺课堂</a></nav>{content}</body></html>'''


class RequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        try:
            target = urlsplit(self.path)
            with database(self.server.db_path) as connection:
                self.route(connection, target.path, fields(target.query))
        except DomainError as error:
            self.send_problem(error)

    def read_fields(self, *, only_json=False):
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError as error:
            raise DomainError('invalid_length', '请求长度无效') from error
        if length < 1 or length > 1_048_576:
            raise DomainError('invalid_length', '请求内容为空或过大')
        content_type = self.headers.get_content_type()
        if content_type not in ('application/json', 'application/x-www-form-urlencoded'):
            raise DomainError('unsupported_media', '请使用 JSON 或普通 HTML 表单', 415)
        if only_json and content_type != 'application/json':
            raise DomainError('unsupported_media', '此接口需要 JSON', 415)
        try:
            body = self.rfile.read(length).decode('utf-8')
            if content_type == 'application/json':
                return object_value(json.loads(body), '请求')
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DomainError('invalid_body', '请求内容无法读取') from error
        return fields(body)

    def respond(self, status, content, content_type):
        encoded = content.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, status, value):
        self.respond(status, json_text(value), 'application/json')

    def send_html(self, status, title, content):
        self.respond(status, page(title, content), 'text/html')

    def send_problem(self, error):
        self.send_json(error.status, {'error': error.code, 'message': str(error)})
