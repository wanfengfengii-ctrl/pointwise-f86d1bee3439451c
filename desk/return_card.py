from common import identifier, write_transaction
from desk.card import get_card, set_terminal
from desk.outcomes import ActionReceipt, CardStatus, replay_action, save_action


def return_unopened(db, card_id, action_id):
    action_id = identifier(action_id, '动作号')
    with write_transaction(db):
        card = get_card(db, card_id)
        existing = replay_action(db, card_id, action_id, 'return', None)
        if existing is not None:
            return existing
        if card.state == 'open':
            card = set_terminal(db, card, 'returned', None, action_id)
        body = card.faces[card.face]['body'] if card.state == 'revealed' else None
        return save_action(db, card_id, ActionReceipt(action_id, 'return', None,
                                                      CardStatus.from_card(card), body))
