from dataclasses import dataclass

from catalog.publication import load_exercise
from common import write_transaction
from lesson.session import load_attempt, require_active_attempt, seal_attempt
from review.judging import Judgment, judge_answer
from review.report import Report, seal_report
from review.timeline import collect_confirmed_timeline


@dataclass(frozen=True)
class AnswerReceipt:
    answer_id: str
    report_id: str
    attempt_id: str
    version_id: str
    judgment: Judgment


def submit_answer(db, attempt_id, fold_id, desk_url):
    with write_transaction(db):
        attempt = require_active_attempt(load_attempt(db, attempt_id))
        version = load_exercise(db, attempt.version_id)
        judgment = judge_answer(version, fold_id)
        card_state, entries = collect_confirmed_timeline(db, attempt_id, desk_url)
        answer_id = f'answer-{attempt_id}'
        report_id = f'report-{attempt_id}'
        result = AnswerReceipt(answer_id, report_id, attempt_id, version.version_id, judgment)
        db.execute('INSERT INTO answers VALUES (?, ?, ?, ?, ?)',
                   (answer_id, attempt_id, version.version_id, judgment.fold_id, int(judgment.correct)))
        seal_report(db, Report(report_id, answer_id, attempt_id, version.version_id,
                               judgment, card_state, entries))
        seal_attempt(db, attempt_id)
        return result
