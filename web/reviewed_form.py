"""核对交件模式的网页表单与状态页片段。"""
from dataclasses import dataclass

from common import DomainError, esc, hidden
from review.reviewed import confirm_submission, create_preview, status_submission, withdraw_submission


STATE_LABELS = {
    'pending': '待定，失答恢复后可按原参续办',
    'confirmed': '已确认签卷',
    'withdrawn': '已撤回，可重新预览后续练',
    'unknown': '卡况待查',
}


@dataclass(frozen=True)
class ReviewedPanel:
    attempt_id: str
    status: int
    state: str
    message: str
    result: dict | None = None
    error: str | None = None


def _entry_rows(entries):
    rows = []
    for entry in entries:
        source = '网页' if entry.source == 'web' else '桌端'
        origin = entry.request_id if entry.source == 'web' else (entry.card_id or '')
        rows.append(
            f'<tr><td>{source}</td><td>{esc(entry.event)}</td><td>{esc(entry.reference)}</td>'
            f'<td>{esc(origin)}</td><td>{esc(entry.face or "")}</td><td>{esc(entry.body or "")}</td></tr>')
    return ''.join(rows)


def preview_form(db, payload, desk_url):
    attempt_id = payload.get('attempt_id')
    fold_id = payload.get('fold_id')
    try:
        result = create_preview(db, attempt_id, fold_id, desk_url)
    except DomainError as error:
        return ReviewedPanel(attempt_id, error.status, 'error', str(error), error=error.code)
    if result.preview_id is None:
        return ReviewedPanel(attempt_id, 202, 'pending', '卡况未能核实，暂无可提交的预览号')
    table = ('<table><thead><tr><th>来源</th><th>事件</th><th>原执</th><th>原请求或卡号</th>'
             '<th>面</th><th>正文</th></tr></thead><tbody>'
             + _entry_rows(result.entries) + '</tbody></table>')
    form = (
        f'<form method="post" action="/answer" data-preview-form="{esc(result.preview_id)}">'
        f'{hidden("attempt_id", attempt_id)}{hidden("preview_id", result.preview_id)}'
        '<label>本次交件号 <input name="submission_id" required></label>'
        '<button>按所审预览确认交件</button></form>')
    message = f'预览 {result.preview_id} · 折法 {result.fold_id} · 卡况 {result.card_state}'
    return ReviewedPanel(attempt_id, 200, 'preview', message,
                         {'html': table + form, 'preview': result})


def confirm_form(db, payload, desk_url):
    attempt_id = payload.get('attempt_id')
    try:
        result = confirm_submission(db, attempt_id, payload.get('preview_id'),
                                    payload.get('submission_id'), desk_url)
    except DomainError as error:
        return ReviewedPanel(attempt_id, error.status, 'error', str(error), error=error.code)
    return ReviewedPanel(attempt_id, 200 if result.state != 'pending' else 202,
                         result.state, STATE_LABELS[result.state], {'result': result})


def status_form(db, payload):
    attempt_id = payload.get('attempt_id')
    try:
        result = status_submission(db, attempt_id, payload.get('submission_id'))
    except DomainError as error:
        return ReviewedPanel(attempt_id, error.status, 'error', str(error), error=error.code)
    return ReviewedPanel(attempt_id, 200, result.state, STATE_LABELS[result.state], {'result': result})


def withdraw_form(db, payload, desk_url):
    attempt_id = payload.get('attempt_id')
    try:
        result = withdraw_submission(db, attempt_id, payload.get('submission_id'), desk_url)
    except DomainError as error:
        return ReviewedPanel(attempt_id, error.status, 'error', str(error), error=error.code)
    return ReviewedPanel(attempt_id, 200, result.state, STATE_LABELS[result.state], {'result': result})


def render_reviewed_panel(attempt_id, candidates, panel=None):
    choices = ''.join(f'<option value="{esc(fold_id)}">{esc(fold_id)}</option>' for fold_id in candidates)
    preview = (
        f'<section><h2>核对预览</h2><form method="post" action="/answer/preview">'
        f'{hidden("attempt_id", attempt_id)}'
        f'<label>所审折法 <select name="fold_id" required>{choices}</select></label>'
        '<button>预览网页领用与实揭卡面</button></form></section>')
    manage = (
        '<section><h2>待定交件</h2>'
        f'<form method="post" action="/answer/withdraw">{hidden("attempt_id", attempt_id)}'
        '<label>交件号 <input name="submission_id" required></label><button>申请撤回</button></form>'
        f'<form method="get" action="/answer/status">{hidden("attempt_id", attempt_id)}'
        '<label>交件号 <input name="submission_id" required></label><button>按交件号查询</button></form>'
        '</section>')
    result = ''
    if panel is not None:
        state = panel.state if panel.error is None else panel.error
        result = (f'<article id="reviewed-state" data-state="{esc(state)}" '
                  f'data-status="{panel.status}"><p>{esc(panel.message)}</p>')
        if panel.result is not None:
            if 'html' in panel.result:
                result += panel.result['html']
            else:
                submission = panel.result['result']
                result += (f'<p data-submission="{esc(submission.submission_id)}" '
                           f'data-preview="{esc(submission.preview_id)}">{esc(submission.state)}</p>')
        result += '</article>'
    return preview + result + manage
