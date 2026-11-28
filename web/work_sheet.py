from dataclasses import dataclass

from catalog.publication import load_exercise
from common import esc
from lesson.session import Attempt, load_attempt, start_attempt
from web.answer_form import render_answer_form
from web.card_view import render_card_view
from web.clue_form import ClueForm, render_clue_form
from web.reviewed_form import render_reviewed_panel


@dataclass(frozen=True)
class WorkSheet:
    attempt: Attempt
    candidates: tuple[str, ...]
    choices: tuple[tuple[str, str], ...]


def start_work_sheet(db, version_id, mode='normal'):
    attempt = start_attempt(db, version_id, mode)
    return read_work_sheet(db, attempt.attempt_id)


def read_work_sheet(db, attempt_id):
    attempt = load_attempt(db, attempt_id)
    version = load_exercise(db, attempt.version_id)
    return WorkSheet(attempt, version.fold_ids, tuple((clue.clue_id, clue.label) for clue in version.clues))


def render_work_sheet(sheet, *, form=None, card=None, evidence=None, answer='', reviewed=None):
    attempt = sheet.attempt
    attempt_id = attempt.attempt_id
    candidates = ''.join(f'<li data-fold="{esc(fold_id)}">{esc(fold_id)}</li>' for fold_id in sheet.candidates)
    status = '已封存' if attempt.sealed else '练习中'
    clue_section = ''
    if form is not None or sheet.choices:
        prompt = render_clue_form(form or ClueForm(attempt_id), sheet.choices)
        if form is not None and not attempt.sealed and sheet.choices:
            prompt += '<h3>另领一条提示</h3>'
            prompt += render_clue_form(ClueForm(attempt_id), sheet.choices, form_id='clue-new')
        clue_section = f'<section><h2>网页提示</h2>{prompt}</section>'
    if attempt.mode == 'reviewed':
        answer_section = render_reviewed_panel(attempt_id, sheet.candidates, reviewed)
    else:
        answer_section = answer
        if not attempt.sealed:
            answer_section = '<section><h2>交件</h2>' + render_answer_form(attempt_id, sheet.candidates) + '</section>'
    card_section = render_card_view(attempt_id, card, evidence)
    return (f'<main data-attempt="{esc(attempt_id)}" data-version="{esc(attempt.version_id)}" '
            f'data-mode="{esc(attempt.mode)}">'
            f'<h1>练习 {esc(attempt_id)}</h1><p>版本 {esc(attempt.version_id)} · {status} · '
            f'{"核对交件" if attempt.mode == "reviewed" else "普通练习"}</p>'
            f'<h2>候选折法</h2><ul>{candidates}</ul>{clue_section}'
            f'<section><h2>桌端提示卡</h2>{card_section}</section>{answer_section}</main>')
