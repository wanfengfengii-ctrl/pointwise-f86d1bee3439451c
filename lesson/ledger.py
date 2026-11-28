from dataclasses import dataclass


@dataclass(frozen=True)
class ClueReceipt:
    request_id: str
    clue_id: str
    receipt_id: str
    body: str
    sequence: int


@dataclass(frozen=True)
class ClueRequest:
    request_id: str
    clue_id: str
    state: str
    reason: str | None
    receipt: ClueReceipt | None


def initialize_ledger(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS clue_requests (
            attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),
            request_id TEXT NOT NULL,
            clue_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('pending', 'granted', 'rejected')),
            reason TEXT,
            PRIMARY KEY (attempt_id, request_id)
        );
        CREATE TABLE IF NOT EXISTS clue_receipts (
            attempt_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            clue_id TEXT NOT NULL,
            receipt_id TEXT NOT NULL UNIQUE,
            body TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            UNIQUE (attempt_id, sequence),
            PRIMARY KEY (attempt_id, request_id),
            FOREIGN KEY (attempt_id, request_id) REFERENCES clue_requests(attempt_id, request_id)
        );
    ''')


def _receipt(row):
    return ClueReceipt(row['request_id'], row['clue_id'], row['receipt_id'], row['body'], row['sequence'])


def find_request(db, attempt_id, request_id):
    row = db.execute('''SELECT r.*, p.receipt_id, p.body, p.sequence
                        FROM clue_requests r LEFT JOIN clue_receipts p USING(attempt_id, request_id)
                        WHERE r.attempt_id = ? AND r.request_id = ?''', (attempt_id, request_id)).fetchone()
    if row is None:
        return None
    receipt = _receipt(row) if row['receipt_id'] is not None else None
    return ClueRequest(row['request_id'], row['clue_id'], row['state'], row['reason'], receipt)


def bind_request(db, attempt_id, request_id, clue_id):
    db.execute('''INSERT INTO clue_requests(attempt_id, request_id, clue_id, state)
                  VALUES (?, ?, ?, 'pending')''', (attempt_id, request_id, clue_id))


def _finish_request(db, attempt_id, request_id, state, reason):
    updated = db.execute('''UPDATE clue_requests SET state = ?, reason = ?
                            WHERE attempt_id = ? AND request_id = ? AND state = 'pending' ''',
                         (state, reason, attempt_id, request_id))
    if updated.rowcount != 1:
        raise RuntimeError('领用请求没有可提交的待查记录')


def record_receipt(db, attempt_id, request_id, clue):
    _finish_request(db, attempt_id, request_id, 'granted', None)
    sequence = db.execute('SELECT COALESCE(MAX(sequence), 0) + 1 FROM clue_receipts WHERE attempt_id = ?',
                          (attempt_id,)).fetchone()[0]
    result = ClueReceipt(request_id, clue.clue_id, f'use-{attempt_id}-{sequence}', clue.body, sequence)
    db.execute('INSERT INTO clue_receipts VALUES (?, ?, ?, ?, ?, ?)',
               (attempt_id, request_id, clue.clue_id, result.receipt_id, result.body, sequence))
    return result


def record_refusal(db, attempt_id, request_id, reason):
    _finish_request(db, attempt_id, request_id, 'rejected', reason)


def list_received_clues(db, attempt_id):
    rows = db.execute('SELECT * FROM clue_receipts WHERE attempt_id = ? ORDER BY sequence', (attempt_id,))
    return tuple(_receipt(row) for row in rows)


def remaining_candidates(version, receipts):
    remaining = frozenset(version.fold_ids)
    for receipt in receipts:
        remaining &= version.find_clue(receipt.clue_id).compatible
    return remaining
