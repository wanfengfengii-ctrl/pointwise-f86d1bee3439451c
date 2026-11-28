from dataclasses import dataclass

from catalog.publication import load_exercise
from common import DomainError, identifier, write_transaction
from lesson.card_evidence import read_card_evidence
from lesson.card_issue import find_issued_card
from lesson.ledger import (ClueReceipt, bind_request, find_request, list_received_clues,
                           record_receipt, record_refusal, remaining_candidates)
from lesson.session import load_attempt
from review.reviewed_store import pending_submission


@dataclass(frozen=True)
class ClueDecision:
    state: str
    reason: str | None = None
    receipt: ClueReceipt | None = None


def decide_clue(candidates, scenarios):
    passes = tuple(len(candidates & allowed) >= 2 for allowed in scenarios)
    if not passes:
        raise ValueError('核定须有至少一种现场情形')
    if all(passes):
        return ClueDecision('granted')
    if not any(passes):
        return ClueDecision('rejected', 'insufficient_candidates')
    return ClueDecision('pending', 'card_unconfirmed')


def _card_scenarios(version, card, evidence):
    base = frozenset(version.fold_ids)
    if evidence.state in ('unissued', 'returned'):
        return (base,)
    if evidence.state == 'revealed':
        face = card.faces[evidence.face]
        return (version.find_clue(face['clue_id']).compatible,)
    unopened_faces = tuple(version.find_clue(face['clue_id']).compatible for face in card.faces.values())
    return (base, *unopened_faces)


def request_clue(db, attempt_id, clue_id, request_id, desk_url):
    request_id = identifier(request_id, '请求号')
    clue_id = identifier(clue_id, '提示号')
    with write_transaction(db):
        attempt = load_attempt(db, attempt_id)
        prior = find_request(db, attempt_id, request_id)
        if prior is not None:
            if prior.clue_id != clue_id:
                raise DomainError('request_conflict', '同一请求号已绑定另一条提示', 409)
            if prior.state != 'pending':
                return ClueDecision(prior.state, prior.reason, prior.receipt)
        if attempt.sealed:
            if prior is not None:
                record_refusal(db, attempt_id, request_id, 'sealed')
            return ClueDecision('rejected', 'sealed')
        if attempt.mode == 'reviewed' and prior is None and pending_submission(db, attempt_id) is not None:
            raise DomainError('submission_pending', '交件待定期间暂不发放新的网页提示', 409)
        version = load_exercise(db, attempt.version_id)
        clue = version.find_clue(clue_id)
        if prior is None:
            bind_request(db, attempt_id, request_id, clue_id)
        remaining = remaining_candidates(version, list_received_clues(db, attempt_id))
        card = find_issued_card(db, attempt_id)
        evidence = read_card_evidence(db, card, desk_url)
        decision = decide_clue(remaining & clue.compatible, _card_scenarios(version, card, evidence))
        if decision.state == 'granted':
            return ClueDecision('granted', receipt=record_receipt(db, attempt_id, request_id, clue))
        if decision.state == 'rejected':
            record_refusal(db, attempt_id, request_id, decision.reason)
        return decision
