from urllib.parse import urlencode

from common import esc, hidden, options
from review.answers import submit_answer


def render_answer_form(attempt_id, candidates):
    choices = options((fold_id, fold_id) for fold_id in candidates)
    return (f'<form method="post" action="/answer">{hidden("attempt_id", attempt_id)}'
            f'<label>实际折法 <select name="fold_id" required>{choices}</select></label>'
            '<button>提交折法并封存</button></form>')


def submit_answer_form(db, payload, desk_url):
    receipt = submit_answer(db, payload.get('attempt_id'), payload.get('fold_id'), desk_url)
    judgment = receipt.judgment
    correct = 'true' if judgment.correct else 'false'
    label = '正确' if judgment.correct else '错误'
    href = '/report?' + urlencode({'report_id': receipt.report_id})
    return (f'<article id="answer-result" data-answer="{esc(receipt.answer_id)}" '
            f'data-report="{esc(receipt.report_id)}" data-correct="{correct}">'
            f'<p>折法 {esc(judgment.fold_id)} · 判定{label}</p>'
            f'<p>答卷号 {esc(receipt.answer_id)}</p>'
            f'<a href="{esc(href)}">读取封存复盘</a></article>')
