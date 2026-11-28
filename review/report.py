from dataclasses import asdict, dataclass
import json

from common import DomainError, identifier, json_text
from review.judging import Judgment
from review.timeline import TimelineEntry


@dataclass(frozen=True)
class Report:
    report_id: str
    answer_id: str
    attempt_id: str
    version_id: str
    judgment: Judgment
    card_state: str
    entries: tuple[TimelineEntry, ...]

    def document(self):
        data = asdict(self)
        data['entries'] = list(data['entries'])
        return data


def initialize_reports(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS answers (
            answer_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(attempt_id),
            version_id TEXT NOT NULL,
            fold_id TEXT NOT NULL,
            correct INTEGER NOT NULL CHECK(correct IN (0, 1))
        );
        CREATE TABLE IF NOT EXISTS reports (
            report_id TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(attempt_id),
            answer_id TEXT NOT NULL UNIQUE REFERENCES answers(answer_id),
            document TEXT NOT NULL
        );
    ''')


def seal_report(db, report):
    db.execute('INSERT INTO reports VALUES (?, ?, ?, ?)',
               (report.report_id, report.attempt_id, report.answer_id, json_text(report.document())))


def read_report(db, *, attempt_id=None, report_id=None):
    if (attempt_id is None) == (report_id is None):
        raise DomainError('invalid_report_lookup', '请只提交练习号或复盘号之一')
    if attempt_id is not None:
        row = db.execute('SELECT document FROM reports WHERE attempt_id = ?',
                         (identifier(attempt_id, '练习号'),)).fetchone()
    else:
        row = db.execute('SELECT document FROM reports WHERE report_id = ?',
                         (identifier(report_id, '复盘号'),)).fetchone()
    if row is None:
        raise DomainError('unknown_report', '尚无该份封存复盘', 404)
    data = json.loads(row['document'])
    data['judgment'] = Judgment(**data['judgment'])
    data['entries'] = tuple(TimelineEntry(**entry) for entry in data['entries'])
    return Report(**data)
