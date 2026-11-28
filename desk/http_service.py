import argparse
from http.server import ThreadingHTTPServer

from common import DomainError, RequestHandler, database
from desk.card import close_card, initialize_cards, load_card, reopen_card
from desk.outcomes import initialize_actions, read_card_status
from desk.return_card import return_unopened
from desk.reveal import reveal_face


class DeskRequestHandler(RequestHandler):
    def route(self, db, path, query):
        if self.command == 'GET' and path == '/status':
            self.send_json(200, read_card_status(db, query.get('card_id'), query.get('action_id')))
            return
        if self.command == 'POST' and path == '/load':
            card = load_card(db, self.read_fields(only_json=True))
            self.send_json(200, read_card_status(db, card.card_id))
            return
        if self.command == 'POST' and path == '/close':
            payload = self.read_fields(only_json=True)
            card = close_card(db, payload.get('card_id'))
            self.send_json(200, read_card_status(db, card.card_id))
            return
        if self.command == 'POST' and path == '/reopen':
            payload = self.read_fields(only_json=True)
            card = reopen_card(db, payload.get('card_id'))
            self.send_json(200, read_card_status(db, card.card_id))
            return
        if self.command == 'POST' and path == '/action':
            payload = self.read_fields(only_json=True)
            card_id = payload.get('card_id')
            action_id = payload.get('action_id')
            if payload.get('action') == 'reveal':
                receipt = reveal_face(db, card_id, action_id, payload.get('face'))
            elif payload.get('action') == 'return' and payload.get('face') is None:
                receipt = return_unopened(db, card_id, action_id)
            else:
                raise DomainError('invalid_action', '请选择揭面或未揭交回')
            self.send_json(200, receipt.document())
            return
        raise DomainError('unknown_route', '桌端没有该接口', 404)


def serve_desk(db_path, port=8766):
    with database(db_path) as db:
        initialize_cards(db)
        initialize_actions(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), DeskRequestHandler)
    server.db_path = db_path
    return server


def main():
    parser = argparse.ArgumentParser(description='纸艺课堂独立提示卡桌端')
    parser.add_argument('--db', default='desk.sqlite3')
    parser.add_argument('--port', type=int, default=8766)
    arguments = parser.parse_args()
    with serve_desk(arguments.db, arguments.port) as server:
        print(f'桌端 http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
