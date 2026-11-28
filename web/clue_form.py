from dataclasses import dataclass

from common import DomainError, esc, hidden, options
from lesson.admission import ClueDecision, request_clue


@dataclass(frozen=True)
class ClueForm:
    attempt_id: str
    clue_id: str | None = None
    request_id: str = ''
    result: ClueDecision | None = None
    status: int = 200
    message: str = ''


def submit_clue_form(db, payload, desk_url):
    attempt_id = payload.get('attempt_id')
    clue_id = payload.get('clue_id')
    request_id = payload.get('request_id', '')
    try:
        result = request_clue(db, attempt_id, clue_id, request_id, desk_url)
    except DomainError as error:
        return ClueForm(attempt_id, clue_id, request_id, ClueDecision('rejected', error.code),
                        error.status, str(error))
    if result.state == 'pending':
        return ClueForm(attempt_id, clue_id, request_id, result, 202, '待查，可按原选择续办')
    if result.state == 'rejected':
        if result.reason == 'sealed':
            return ClueForm(attempt_id, clue_id, request_id, result, 409, '本场练习已封存')
        return ClueForm(attempt_id, clue_id, request_id, result, 422, '拒绝，本次无法保留两种折法')
    return ClueForm(attempt_id, clue_id, request_id, result, 200, '已正式领成')


def render_clue_form(form, choices, *, form_id='clue'):
    choices = tuple(choices)
    if form.clue_id and all(form.clue_id != value for value, _ in choices):
        choices += ((form.clue_id, '原选择 ' + str(form.clue_id)),)
    selected = options(choices, form.clue_id)
    result = ''
    if form.result is not None:
        result = (f'<p id="clue-state" data-state="{esc(form.result.state)}" '
                  f'data-reason="{esc(form.result.reason or "")}">{esc(form.message)}</p>')
        receipt = form.result.receipt
        if form.result.state == 'granted' and receipt is not None:
            result += (f'<article id="clue-receipt" data-receipt="{esc(receipt.receipt_id)}">'
                       f'<p class="clue-body">{esc(receipt.body)}</p><p>领用号 {esc(receipt.receipt_id)}</p></article>')
    return (f'{result}<form id="{esc(form_id)}" method="post" action="/clue">'
            f'{hidden("attempt_id", form.attempt_id)}'
            f'<label>提示 <select name="clue_id" required>{selected}</select></label>'
            f'<label>请求号 <input name="request_id" required value="{esc(form.request_id)}"></label>'
            '<button>提交提示请求</button></form>')
