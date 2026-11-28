from dataclasses import asdict, dataclass
import json

from common import DomainError, identifier, json_text
from desk.card import get_card


@dataclass(frozen=True)
class CardStatus:
    card_id: str
    attempt_id: str
    version_id: str
    state: str
    face: str | None
    clue_id: str | None
    origin_action_id: str | None

    @classmethod
    def from_card(cls, card):
        clue_id = card.faces[card.face]['clue_id'] if card.face is not None else None
        return cls(card.card_id, card.attempt_id, card.version_id, card.state, card.face,
                   clue_id, card.origin_action_id)


@dataclass(frozen=True)
class ActionReceipt:
    action_id: str
    action: str
    requested_face: str | None
    outcome: CardStatus | None
    body: str | None = None

    def document(self):
        if self.outcome is None:
            raise DomainError('card_closed', '卡片已有终局，本动作未揭面', 409)
        return {**asdict(self.outcome), 'action_id': self.action_id, 'action': self.action,
                'requested_face': self.requested_face, 'body': self.body}


def initialize_actions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS desk_actions (
        card_id TEXT NOT NULL REFERENCES desk_cards(card_id),
        action_id TEXT NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('reveal', 'return')),
        requested_face TEXT,
        outcome TEXT,
        body TEXT,
        PRIMARY KEY (card_id, action_id)
    )''')


def lookup_action(db, card_id, action_id):
    row = db.execute('SELECT * FROM desk_actions WHERE card_id = ? AND action_id = ?',
                     (card_id, action_id)).fetchone()
    if row is None:
        return None
    outcome = CardStatus(**json.loads(row['outcome'])) if row['outcome'] else None
    return ActionReceipt(action_id, row['action'], row['requested_face'], outcome, row['body'])


def replay_action(db, card_id, action_id, action, face):
    existing = lookup_action(db, card_id, action_id)
    if existing is not None and (existing.action, existing.requested_face) != (action, face):
        raise DomainError('action_conflict', '同一动作号已绑定其他参数', 409)
    return existing


def save_action(db, card_id, receipt):
    result = json_text(asdict(receipt.outcome)) if receipt.outcome is not None else None
    db.execute('INSERT INTO desk_actions VALUES (?, ?, ?, ?, ?, ?)',
               (card_id, receipt.action_id, receipt.action, receipt.requested_face, result, receipt.body))
    return receipt


def read_card_status(db, card_id, action_id=None):
    card = get_card(db, card_id)
    if action_id is None:
        return asdict(CardStatus.from_card(card))
    action_id = identifier(action_id, '动作号')
    result = lookup_action(db, card_id, action_id)
    if result is None:
        raise DomainError('unknown_action', '未查到原动作', 404)
    return result.document()
