from dataclasses import dataclass

from lesson.card_evidence import read_card_evidence
from lesson.card_issue import find_issued_card
from lesson.ledger import list_received_clues


@dataclass(frozen=True)
class TimelineEntry:
    source: str
    event: str
    reference: str
    clue_id: str | None = None
    body: str | None = None
    sequence: int | None = None
    request_id: str | None = None
    card_id: str | None = None
    face: str | None = None


def collect_confirmed_timeline(db, attempt_id, desk_url):
    entries = [TimelineEntry('web', 'clue', receipt.receipt_id, receipt.clue_id, receipt.body,
                             receipt.sequence, receipt.request_id)
               for receipt in list_received_clues(db, attempt_id)]
    card = find_issued_card(db, attempt_id)
    evidence = read_card_evidence(db, card, desk_url)
    if evidence.state == 'revealed':
        clue = card.faces[evidence.face]
        entries.append(TimelineEntry('desk', 'revealed', evidence.origin_action_id, clue['clue_id'],
                                     clue['body'], card_id=card.card_id, face=evidence.face))
    elif evidence.state == 'returned':
        entries.append(TimelineEntry('desk', 'returned', evidence.origin_action_id, card_id=card.card_id))
    return evidence.state, tuple(entries)
