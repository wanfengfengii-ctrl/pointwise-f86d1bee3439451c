from common import DomainError, identifier, write_transaction
from desk.card import get_card, set_terminal
from desk.outcomes import ActionReceipt, CardStatus, replay_action, save_action


def reveal_face(db, card_id, action_id, face):
    action_id = identifier(action_id, '动作号')
    face = identifier(face, '面号')
    with write_transaction(db):
        card = get_card(db, card_id)
        receipt = replay_action(db, card_id, action_id, 'reveal', face)
        if receipt is None:
            if face not in card.faces:
                raise DomainError('unknown_face', '没有所选卡面')
            if card.state == 'open':
                card = set_terminal(db, card, 'revealed', face, action_id)
                receipt = ActionReceipt(action_id, 'reveal', face, CardStatus.from_card(card),
                                        card.faces[face]['body'])
            else:
                receipt = ActionReceipt(action_id, 'reveal', face, None)
            save_action(db, card_id, receipt)
    if receipt.outcome is None:
        raise DomainError('card_closed', '卡片已有终局，本动作未揭面', 409)
    return receipt
