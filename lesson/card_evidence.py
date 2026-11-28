from dataclasses import dataclass
from http.client import HTTPException, RemoteDisconnected
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from common import DomainError, identifier, json_text


@dataclass(frozen=True)
class CardEvidence:
    state: str
    face: str | None = None
    origin_action_id: str | None = None
    detail: str | None = None

def initialize_evidence(db):
    db.execute('''CREATE TABLE IF NOT EXISTS confirmed_cards (
        card_id TEXT PRIMARY KEY REFERENCES issued_cards(card_id),
        state TEXT NOT NULL CHECK(state IN ('revealed', 'returned')),
        face TEXT,
        origin_action_id TEXT NOT NULL,
        CHECK((state = 'revealed' AND face IS NOT NULL) OR (state = 'returned' AND face IS NULL))
    )''')


def _known_terminal(db, card):
    row = db.execute('SELECT state, face, origin_action_id FROM confirmed_cards WHERE card_id = ?',
                     (card.card_id,)).fetchone()
    return CardEvidence(**dict(row)) if row else None


def _verify_status(card, status):
    if not isinstance(status, dict) or any(status.get(field) != getattr(card, field)
                                           for field in ('card_id', 'attempt_id', 'version_id')):
        return CardEvidence('unknown', detail='binding_mismatch')
    state = status.get('state')
    face = status.get('face')
    clue = status.get('clue_id')
    origin = status.get('origin_action_id')
    if not {'face', 'clue_id', 'origin_action_id'}.issubset(status):
        return CardEvidence('unknown', detail='invalid_status')
    if state == 'open' and face is None and clue is None and origin is None:
        return CardEvidence('open')
    if state == 'closed' and face is None and clue is None and origin is None:
        return CardEvidence('closed')
    try:
        origin = identifier(origin, '原动作号')
    except DomainError:
        return CardEvidence('unknown', detail='invalid_status')
    if state == 'returned' and face is None and clue is None:
        return CardEvidence('returned', origin_action_id=origin)
    if state == 'revealed' and isinstance(face, str) and face in card.faces:
        if clue == card.faces[face]['clue_id']:
            return CardEvidence('revealed', face, origin)
    return CardEvidence('unknown', detail='invalid_status')


def remember_terminal(db, card, evidence):
    if evidence.state not in ('revealed', 'returned'):
        raise ValueError('只可登记已确认终局')
    db.execute('''INSERT INTO confirmed_cards VALUES (?, ?, ?, ?)
                  ON CONFLICT(card_id) DO NOTHING''',
               (card.card_id, evidence.state, evidence.face, evidence.origin_action_id))
    return _known_terminal(db, card)


def read_card_evidence(db, card, desk_url, use_cache=True):
    if card is None:
        return CardEvidence('unissued')
    if use_cache:
        known = _known_terminal(db, card)
        if known is not None:
            return known
    address = f"{desk_url}/status?{urlencode({'card_id': card.card_id})}"
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(address, timeout=0.5) as response:
            status = json.loads(response.read(65537))
    except HTTPError as error:
        detail = 'missing' if error.code == 404 else 'unreachable'
        error.close()
        return CardEvidence('unknown', detail=detail)
    except (URLError, OSError, HTTPException, RemoteDisconnected):
        return CardEvidence('unknown', detail='unreachable')
    except (UnicodeDecodeError, ValueError):
        return CardEvidence('unknown', detail='invalid_status')
    evidence = _verify_status(card, status)
    if evidence.state in ('revealed', 'returned'):
        return remember_terminal(db, card, evidence)
    return evidence


def close_card_on_desk(card, desk_url):
    """请桌端封卡并核回终局；失败由调用方按失答或重审处理。"""
    return _post_card_action(card, desk_url, '/close')


def reopen_card_on_desk(card, desk_url):
    """撤回胜出后请桌端恢复未揭卡；失败不影响撤回终局。"""
    return _post_card_action(card, desk_url, '/reopen')


def _post_card_action(card, desk_url, path):
    address = f'{desk_url}{path}'
    try:
        opener = build_opener(ProxyHandler({}))
        request = Request(
            address, data=json_text({'card_id': card.card_id}).encode('utf-8'),
            headers={'Content-Type': 'application/json'}, method='POST')
        with opener.open(request, timeout=0.5) as response:
            status = json.loads(response.read(65537))
    except HTTPError as error:
        detail = 'missing' if error.code == 404 else 'unreachable'
        error.close()
        return CardEvidence('unknown', detail=detail)
    except (URLError, OSError, HTTPException, RemoteDisconnected):
        return CardEvidence('unknown', detail='unreachable')
    except (UnicodeDecodeError, ValueError):
        return CardEvidence('unknown', detail='invalid_status')
    return _verify_status(card, status)
