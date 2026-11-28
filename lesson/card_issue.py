from dataclasses import asdict, dataclass
import json

from catalog.publication import load_exercise
from common import DomainError, identifier, json_text, object_value, write_transaction
from lesson.ledger import list_received_clues, remaining_candidates
from lesson.session import load_attempt, require_active_attempt


@dataclass(frozen=True)
class IssuedCard:
    card_id: str
    attempt_id: str
    version_id: str
    faces: dict[str, dict[str, str]]

    def descriptor(self):
        return asdict(self)


def initialize_issues(db):
    db.execute('''CREATE TABLE IF NOT EXISTS issued_cards (
        card_id TEXT PRIMARY KEY,
        attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(attempt_id),
        version_id TEXT NOT NULL,
        faces TEXT NOT NULL
    )''')


def find_issued_card(db, attempt_id):
    row = db.execute('SELECT * FROM issued_cards WHERE attempt_id = ?', (attempt_id,)).fetchone()
    if row is None:
        return None
    return IssuedCard(row['card_id'], row['attempt_id'], row['version_id'], json.loads(row['faces']))


def issue_card(db, attempt_id, card_id, faces):
    card_id = identifier(card_id, '卡号')
    faces = object_value(faces, '卡面')
    if len(faces) != 2:
        raise DomainError('invalid_faces', '每张卡须有两个具名卡面')
    with write_transaction(db):
        attempt = require_active_attempt(load_attempt(db, attempt_id))
        if find_issued_card(db, attempt_id) is not None:
            raise DomainError('already_issued', '本场练习已有一张卡', 409)
        if db.execute('SELECT 1 FROM issued_cards WHERE card_id = ?', (card_id,)).fetchone():
            raise DomainError('card_id_conflict', '卡号已绑定另一场练习', 409)
        version = load_exercise(db, attempt.version_id)
        remaining = remaining_candidates(version, list_received_clues(db, attempt_id))
        descriptions = {}
        for face, clue_id in faces.items():
            face = identifier(face, '面号')
            clue = version.find_clue(identifier(clue_id, '提示号'))
            if len(remaining & clue.compatible) < 2:
                raise DomainError('unsafe_face', f'卡面 {face} 无法在当前练习中交付', 422)
            descriptions[face] = {'clue_id': clue.clue_id, 'body': clue.body}
        card = IssuedCard(card_id, attempt_id, version.version_id, descriptions)
        db.execute('INSERT INTO issued_cards VALUES (?, ?, ?, ?)',
                   (card.card_id, card.attempt_id, card.version_id, json_text(card.faces)))
        return card
