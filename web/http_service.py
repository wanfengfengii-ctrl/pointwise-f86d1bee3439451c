import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

from catalog.publication import publish_exercise, publish_sample
from catalog.version_store import initialize_versions
from common import DomainError, RequestHandler, database, esc
from lesson.card_evidence import initialize_evidence
from lesson.card_issue import initialize_issues, issue_card
from lesson.ledger import initialize_ledger
from lesson.session import initialize_attempts, load_attempt
from review.report import initialize_reports, read_report
from review.reviewed_store import initialize_reviewed
from web.answer_form import submit_answer_form
from web.card_view import read_card_view
from web.clue_form import submit_clue_form
from web.reviewed_form import confirm_form, preview_form, status_form, withdraw_form
from web.work_sheet import read_work_sheet, render_work_sheet, start_work_sheet


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'corner.json'

REVIEWED_POSTS = ('/answer/preview', '/answer/status', '/answer/withdraw')


def _home(sample_version):
    return f'''<main><h1>半日折角课</h1>
<section><h2>学员开练</h2><form method="post" action="/start">
<label>冻结版号 <input name="version_id" required value="{esc(sample_version or '')}"></label>
<label>练习模式
<select name="mode"><option value="normal">普通练习</option>
<option value="reviewed">核对交件</option></select></label>
<button>打开工作页</button></form></section>
<section><h2>导师发布校样</h2><form method="post" action="/publish">
<label>校样 JSON <textarea name="draft" rows="8" required></textarea></label>
<button>校定并发布</button></form></section>
<section><h2>助教发卡</h2><form method="post" action="/issue">
<label>练习号 <input name="attempt_id" required></label>
<label>卡号 <input name="card_id" required></label>
<label>甲面提示号 <input name="jia" required></label>
<label>乙面提示号 <input name="yi" required></label>
<button>登记并取得装载描述</button></form></section>
<section><h2>导师读取复盘</h2><form action="/report"><label>练习号 <input name="attempt_id" required></label>
<button>读取</button></form></section></main>'''


def _report_html(report):
    entries = []
    for entry in report.entries:
        source = '网页' if entry.source == 'web' else '桌端'
        event = {'clue': '正式领用', 'revealed': '实揭', 'returned': '未揭交回'}[entry.event]
        origin = entry.request_id or entry.card_id or ''
        entries.append(f'<tr><td>{source}</td><td>{event}</td><td>{esc(entry.reference)}</td>'
                       f'<td>{esc(origin)}</td><td>{esc(entry.face or "")}</td><td>{esc(entry.body or "")}</td></tr>')
    judgment = '正确' if report.judgment.correct else '错误'
    return (f'<main><h1>复盘 {esc(report.report_id)}</h1><p>答卷 {esc(report.answer_id)} · '
            f'练习 {esc(report.attempt_id)} · 版本 {esc(report.version_id)}</p>'
            f'<p>所交折法 {esc(report.judgment.fold_id)} · 判定{judgment}</p>'
            f'<p>交件时卡片状态 {esc(report.card_state)}</p><table><thead><tr>'
            '<th>来源</th><th>事件</th><th>原执</th><th>原请求或卡号</th><th>面</th><th>内容</th>'
            f'</tr></thead><tbody>{"".join(entries)}</tbody></table></main>')


class WebRequestHandler(RequestHandler):
    def wants_json(self):
        return (self.command == 'POST' and self.headers.get_content_type() == 'application/json'
                or self.headers.get('Accept') == 'application/json')

    def send_problem(self, error):
        if self.wants_json():
            return super().send_problem(error)
        self.send_html(error.status, '课堂请求未办成',
                       f'<main data-error="{esc(error.code)}"><h1>请求未办成</h1><p>{esc(error)}</p></main>')

    def route(self, db, path, query):
        desk_url = self.server.desk_url
        if self.command == 'GET':
            if path == '/':
                return self.send_html(200, '半日折角课', _home(self.server.sample_version))
            if path == '/worksheet':
                sheet = read_work_sheet(db, query.get('attempt_id'))
                return self.send_html(200, '折法练习', render_work_sheet(sheet))
            if path == '/card':
                attempt_id = query.get('attempt_id')
                card, evidence = read_card_view(db, attempt_id, desk_url)
                sheet = read_work_sheet(db, attempt_id)
                return self.send_html(200, '桌端提示卡', render_work_sheet(sheet, card=card, evidence=evidence))
            if path == '/answer/status':
                payload = {'attempt_id': query.get('attempt_id'),
                           'submission_id': query.get('submission_id')}
                panel = status_form(db, payload)
                if panel.error is not None:
                    raise DomainError(panel.error, panel.message, panel.status)
                return self._reviewed_reply(db, panel, desk_url)
            if path == '/report':
                report = read_report(db, attempt_id=query.get('attempt_id'), report_id=query.get('report_id'))
                if self.headers.get('Accept') == 'application/json':
                    return self.send_json(200, report.document())
                return self.send_html(200, '教学复盘', _report_html(report))
        if self.command == 'POST':
            if path in ('/publish', '/start', '/issue', '/clue', '/answer') or path in REVIEWED_POSTS:
                return self._post(db, path, self.read_fields(), desk_url)
        raise DomainError('unknown_route', '课堂没有该接口', 404)

    def _reviewed_reply(self, db, panel, desk_url):
        if self.wants_json():
            if panel.error is not None:
                raise DomainError(panel.error, panel.message, panel.status)
            if panel.result is not None:
                if 'result' in panel.result and hasattr(panel.result['result'], 'document'):
                    return self.send_json(panel.status, panel.result['result'].document())
                if 'preview' in panel.result:
                    preview = panel.result['preview']
                    if preview.preview_id is None:
                        return self.send_json(panel.status, {'state': 'pending',
                                                              'fold_id': preview.fold_id,
                                                              'message': panel.message})
                    return self.send_json(panel.status, {
                        'preview_id': preview.preview_id, 'fold_id': preview.fold_id,
                        'card_state': preview.card_state,
                        'entries': [entry.__dict__ for entry in preview.entries]})
            return self.send_json(panel.status, {'state': panel.state, 'message': panel.message})
        sheet = read_work_sheet(db, panel.attempt_id)
        return self.send_html(panel.status, '核对交件', render_work_sheet(sheet, reviewed=panel))

    def _post(self, db, path, payload, desk_url):
        form_input = self.headers.get_content_type() == 'application/x-www-form-urlencoded'
        if path == '/publish':
            if form_input:
                try:
                    payload = json.loads(payload.get('draft', ''))
                except json.JSONDecodeError as error:
                    raise DomainError('invalid_draft', '校样 JSON 无法读取') from error
            result = publish_exercise(db, payload)
            return self.send_json(201, result.document())
        if path == '/start':
            mode = payload.get('mode') or 'normal'
            sheet = start_work_sheet(db, payload.get('version_id'), mode)
            return self.send_html(201, '折法练习', render_work_sheet(sheet))
        attempt_id = payload.get('attempt_id')
        if path == '/issue':
            faces = {'jia': payload.get('jia'), 'yi': payload.get('yi')} if form_input else payload.get('faces')
            card = issue_card(db, attempt_id, payload.get('card_id'), faces)
            return self.send_json(201, card.descriptor())
        if path == '/clue':
            form = submit_clue_form(db, payload, desk_url)
            sheet = read_work_sheet(db, attempt_id)
            return self.send_html(form.status, '网页提示', render_work_sheet(sheet, form=form))
        if path in REVIEWED_POSTS:
            if path == '/answer/preview':
                panel = preview_form(db, payload, desk_url)
            elif path == '/answer/status':
                panel = status_form(db, payload)
            else:
                panel = withdraw_form(db, payload, desk_url)
            return self._reviewed_reply(db, panel, desk_url)
        if path == '/answer':
            if self._is_reviewed(db, payload) and 'preview_id' not in payload:
                raise DomainError('review_mode_required', '核对交件请走预览确认流程', 409)
            if 'preview_id' in payload:
                panel = confirm_form(db, payload, desk_url)
                return self._reviewed_reply(db, panel, desk_url)
            answer = submit_answer_form(db, payload, desk_url)
            sheet = read_work_sheet(db, attempt_id)
            return self.send_html(201, '练习交件', render_work_sheet(sheet, answer=answer))

    @staticmethod
    def _is_reviewed(db, payload):
        try:
            return load_attempt(db, payload.get('attempt_id')).mode == 'reviewed'
        except DomainError:
            return False


def serve_web(db_path, port=8765, desk_url='http://127.0.0.1:8766', sample_path=SAMPLE):
    parsed = urlsplit(desk_url)
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.port is None
            or parsed.username is not None or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ValueError('桌端地址必须是带端口的本机 HTTP 地址')
    with database(db_path) as db:
        initialize_versions(db)
        initialize_attempts(db)
        initialize_issues(db)
        initialize_evidence(db)
        initialize_ledger(db)
        initialize_reports(db)
        initialize_reviewed(db)
        sample_version = None
        if sample_path is not None:
            sample = json.loads(Path(sample_path).read_text(encoding='utf-8'))
            sample_version = publish_sample(db, sample['import_key'], sample['draft']).version_id
    server = ThreadingHTTPServer(('127.0.0.1', port), WebRequestHandler)
    server.db_path = db_path
    server.desk_url = desk_url.rstrip('/')
    server.sample_version = sample_version
    return server


def main():
    parser = argparse.ArgumentParser(description='青桥纸艺课堂网页工作台')
    parser.add_argument('--db', default='classroom.sqlite3')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--desk', default='http://127.0.0.1:8766')
    parser.add_argument('--sample', type=Path, default=SAMPLE)
    arguments = parser.parse_args()
    with serve_web(arguments.db, arguments.port, arguments.desk, arguments.sample) as server:
        print(f'工作台 http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
