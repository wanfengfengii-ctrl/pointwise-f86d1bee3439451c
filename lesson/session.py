from dataclasses import dataclass

from catalog.publication import load_exercise
from common import DomainError, identifier, write_transaction


@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    version_id: str
    sealed: bool


def initialize_attempts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS attempts (
        attempt_id TEXT PRIMARY KEY,
        version_id TEXT NOT NULL,
        sealed INTEGER NOT NULL DEFAULT 0 CHECK(sealed IN (0, 1))
    )''')


def start_attempt(db, version_id):
    with write_transaction(db):
        version = load_exercise(db, version_id)
        number = db.execute('SELECT COALESCE(MAX(rowid), 0) + 1 FROM attempts').fetchone()[0]
        attempt = Attempt(f'a{number}', version.version_id, False)
        db.execute('INSERT INTO attempts(attempt_id, version_id) VALUES (?, ?)',
                   (attempt.attempt_id, attempt.version_id))
        return attempt


def load_attempt(db, attempt_id):
    attempt_id = identifier(attempt_id, '练习号')
    row = db.execute('SELECT * FROM attempts WHERE attempt_id = ?', (attempt_id,)).fetchone()
    if row is None:
        raise DomainError('unknown_attempt', f'找不到练习 {attempt_id}', 404)
    return Attempt(row['attempt_id'], row['version_id'], bool(row['sealed']))


def require_active_attempt(attempt):
    if attempt.sealed:
        raise DomainError('sealed', '本场练习已封存', 409)
    return attempt


def seal_attempt(db, attempt_id):
    cursor = db.execute('UPDATE attempts SET sealed = 1 WHERE attempt_id = ? AND sealed = 0', (attempt_id,))
    if cursor.rowcount != 1:
        raise DomainError('sealed', '本场练习无法再次封存', 409)
