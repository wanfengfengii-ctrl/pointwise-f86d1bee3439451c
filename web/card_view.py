from urllib.parse import urlencode

from common import esc, write_transaction
from lesson.card_evidence import read_card_evidence
from lesson.card_issue import find_issued_card
from lesson.session import load_attempt


CARD_LABELS = {
    'unissued': '未发卡', 'unknown': '已发卡，终局待查', 'open': '桌端卡可揭',
    'revealed': '桌端已实揭', 'returned': '桌端已未揭交回', 'closed': '桌端卡已封卷',
}


def read_card_view(db, attempt_id, desk_url):
    with write_transaction(db):
        load_attempt(db, attempt_id)
        card = find_issued_card(db, attempt_id)
        return card, read_card_evidence(db, card, desk_url)


def render_card_view(attempt_id, card=None, evidence=None):
    href = '/card?' + urlencode({'attempt_id': attempt_id})
    link = f'<a href="{esc(href)}">查询桌端卡片</a>'
    if evidence is None:
        return link
    detail = CARD_LABELS[evidence.state]
    if card is not None:
        detail += f' · {card.card_id}'
    if evidence.face is not None:
        detail += f' · {evidence.face}'
    if evidence.origin_action_id is not None:
        detail += f' · 动作 {evidence.origin_action_id}'
    return (f'<p id="desk-state" data-state="{esc(evidence.state)}" '
            f'data-detail="{esc(evidence.detail or "")}">{esc(detail)}</p>{link}')
