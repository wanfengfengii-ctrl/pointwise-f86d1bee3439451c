"""核对交件的存储：预览快照与交件终局。"""
import json

from common import DomainError, json_text
from review.timeline import TimelineEntry


PENDING = 'pending'
CONFIRMED = 'confirmed'
WITHDRAWN = 'withdrawn'
STATES = (PENDING, CONFIRMED, WITHDRAWN)


def initialize_reviewed(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS reviewed_previews (
            preview_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),
            fold_id TEXT NOT NULL,
            web_sequence INTEGER NOT NULL,
            card_state TEXT NOT NULL,
            card_face TEXT,
            card_origin TEXT,
            entries TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reviewed_submissions (
            submission_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),
            preview_id TEXT NOT NULL REFERENCES reviewed_previews(preview_id),
            state TEXT NOT NULL CHECK(state IN ('pending', 'confirmed', 'withdrawn')),
            answer_id TEXT,
            report_id TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS reviewed_pending_only
            ON reviewed_submissions(attempt_id) WHERE state = 'pending';
    ''')


def pending_submission(db, attempt_id):
    row = db.execute('''SELECT * FROM reviewed_submissions
                        WHERE attempt_id = ? AND state = 'pending' ''', (attempt_id,)).fetchone()
    return row


def next_preview_id(db, attempt_id):
    number = db.execute('SELECT COALESCE(MAX(rowid), 0) + 1 FROM reviewed_previews').fetchone()[0]
    return f'preview-{attempt_id}-{number}'


def save_preview(db, preview_id, attempt_id, fold_id, web_sequence, card_state, card_face,
                 card_origin, entries):
    db.execute('INSERT INTO reviewed_previews VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (preview_id, attempt_id, fold_id, web_sequence, card_state, card_face, card_origin,
                json_text([entry.__dict__ for entry in entries])))


def load_preview(db, preview_id):
    row = db.execute('SELECT * FROM reviewed_previews WHERE preview_id = ?', (preview_id,)).fetchone()
    if row is None:
        raise DomainError('unknown_preview', '预览号查无记录，请重新预览', 404)
    entries = tuple(TimelineEntry(**item) for item in json.loads(row['entries']))
    return {
        'preview_id': row['preview_id'], 'attempt_id': row['attempt_id'], 'fold_id': row['fold_id'],
        'web_sequence': row['web_sequence'], 'card_state': row['card_state'],
        'card_face': row['card_face'], 'card_origin': row['card_origin'], 'entries': entries,
    }


def load_submission(db, submission_id):
    row = db.execute('SELECT * FROM reviewed_submissions WHERE submission_id = ?',
                     (submission_id,)).fetchone()
    if row is None:
        return None
    return dict(row)


def insert_pending(db, submission_id, attempt_id, preview_id):
    db.execute('''INSERT INTO reviewed_submissions(submission_id, attempt_id, preview_id, state)
                  VALUES (?, ?, ?, 'pending')''', (submission_id, attempt_id, preview_id))


def finish_submission(db, submission_id, state, answer_id=None, report_id=None):
    cursor = db.execute('''UPDATE reviewed_submissions SET state = ?, answer_id = ?, report_id = ?
                           WHERE submission_id = ? AND state = 'pending' ''',
                        (state, answer_id, report_id, submission_id))
    if cursor.rowcount != 1:
        raise RuntimeError('交件没有可裁决的待定记录')
