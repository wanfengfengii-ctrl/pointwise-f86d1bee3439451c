from dataclasses import dataclass
import json

from common import DomainError, identifier, json_text, object_value, write_transaction


@dataclass(frozen=True)
class DeskCard:
    card_id: str
    attempt_id: str
    version_id: str
    faces: dict[str, dict[str, str]]
    state: str = 'open'
    face: str | None = None
    origin_action_id: str | None = None


def initialize_cards(db):
    db.execute('''CREATE TABLE IF NOT EXISTS desk_cards (
        card_id TEXT PRIMARY KEY,
        attempt_id TEXT NOT NULL UNIQUE,
        version_id TEXT NOT NULL,
        faces TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'open',
        face TEXT,
        origin_action_id TEXT,
        CHECK((state = 'open' AND face IS NULL AND origin_action_id IS NULL)
           OR (state = 'revealed' AND face IS NOT NULL AND origin_action_id IS NOT NULL)
           OR (state = 'returned' AND face IS NULL AND origin_action_id IS NOT NULL)
           OR (state = 'closed' AND face IS NULL AND origin_action_id IS NULL))
    )''')
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='desk_cards'").fetchone()
    if row is not None and "state = 'closed'" not in row['sql']:
        db.execute('ALTER TABLE desk_cards RENAME TO desk_cards_legacy')
        db.execute('''CREATE TABLE desk_cards (
            card_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL UNIQUE,
            version_id TEXT NOT NULL,
            faces TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'open',
            face TEXT,
            origin_action_id TEXT,
            CHECK((state = 'open' AND face IS NULL AND origin_action_id IS NULL)
               OR (state = 'revealed' AND face IS NOT NULL AND origin_action_id IS NOT NULL)
               OR (state = 'returned' AND face IS NULL AND origin_action_id IS NOT NULL)
               OR (state = 'closed' AND face IS NULL AND origin_action_id IS NULL))
        )''')
        db.execute('''INSERT INTO desk_cards(card_id, attempt_id, version_id, faces, state, face,
                                             origin_action_id)
                      SELECT card_id, attempt_id, version_id, faces, state, face, origin_action_id
                      FROM desk_cards_legacy''')
        db.execute('DROP TABLE desk_cards_legacy')


def _from_row(row):
    return DeskCard(row['card_id'], row['attempt_id'], row['version_id'], json.loads(row['faces']),
                    row['state'], row['face'], row['origin_action_id'])


def get_card(db, card_id):
    card_id = identifier(card_id, '卡号')
    row = db.execute('SELECT * FROM desk_cards WHERE card_id = ?', (card_id,)).fetchone()
    if row is None:
        raise DomainError('unknown_card', f'桌端未装载卡片 {card_id}', 404)
    return _from_row(row)


def _parse_descriptor(raw):
    raw = object_value(raw, '卡片描述')
    card_id = identifier(raw.get('card_id'), '卡号')
    attempt_id = identifier(raw.get('attempt_id'), '练习号')
    version_id = identifier(raw.get('version_id'), '版号')
    faces = object_value(raw.get('faces'), '卡面')
    if len(faces) != 2:
        raise DomainError('invalid_faces', '装载需要两个具名卡面')
    parsed = {}
    for face, raw_clue in faces.items():
        face = identifier(face, '面号')
        clue = object_value(raw_clue, '卡面提示')
        body = clue.get('body')
        if not isinstance(body, str) or not body.strip():
            raise DomainError('missing_clue_body', '装载的卡面缺少正文')
        parsed[face] = {'clue_id': identifier(clue.get('clue_id'), '提示号'), 'body': body}
    return DeskCard(card_id, attempt_id, version_id, parsed)


def load_card(db, descriptor):
    incoming = _parse_descriptor(descriptor)
    with write_transaction(db):
        row = db.execute('SELECT * FROM desk_cards WHERE card_id = ?', (incoming.card_id,)).fetchone()
        if row is not None:
            current = _from_row(row)
            if (current.attempt_id, current.version_id, current.faces) != (
                    incoming.attempt_id, incoming.version_id, incoming.faces):
                raise DomainError('load_conflict', '卡片装载描述与原装载不一致', 409)
            return current
        if db.execute('SELECT 1 FROM desk_cards WHERE attempt_id = ?', (incoming.attempt_id,)).fetchone():
            raise DomainError('load_conflict', '桌端已有本场练习的另一张卡', 409)
        db.execute('''INSERT INTO desk_cards(card_id, attempt_id, version_id, faces) VALUES (?, ?, ?, ?)''',
                   (incoming.card_id, incoming.attempt_id, incoming.version_id, json_text(incoming.faces)))
        return incoming


def set_terminal(db, card, state, face, action_id):
    if state not in ('returned', 'revealed') or (state == 'revealed' and face not in card.faces):
        raise ValueError('卡片终局无效')
    updated = db.execute('''UPDATE desk_cards SET state = ?, face = ?, origin_action_id = ?
                            WHERE card_id = ? AND state = 'open' ''',
                         (state, face, action_id, card.card_id))
    if updated.rowcount != 1:
        raise DomainError('card_closed', '卡片已有终局', 409)
    return get_card(db, card.card_id)


def close_card(db, card_id):
    """核对交件确认胜出时封卡：不产生揭面或交回动作，可幂等重办。"""
    with write_transaction(db):
        card = get_card(db, card_id)
        if card.state == 'closed':
            return card
        if card.state != 'open':
            raise DomainError('card_closed', '卡片已有终局，不能封卡', 409)
        updated = db.execute('''UPDATE desk_cards SET state = 'closed'
                                WHERE card_id = ? AND state = 'open' ''', (card_id,))
        if updated.rowcount != 1:
            raise DomainError('card_closed', '卡片已有终局，不能封卡', 409)
        return get_card(db, card_id)


def reopen_card(db, card_id):
    """撤回胜出后恢复未揭卡：仅封卷态可回到可揭；已实揭或已交回保持原事实。"""
    with write_transaction(db):
        card = get_card(db, card_id)
        if card.state == 'closed':
            db.execute("UPDATE desk_cards SET state = 'open' WHERE card_id = ? AND state = 'closed'",
                       (card_id,))
        return get_card(db, card_id)
