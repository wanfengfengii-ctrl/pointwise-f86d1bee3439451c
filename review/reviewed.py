"""核对交件模式的预览、确认、查询与撤回。"""
from dataclasses import dataclass

from catalog.publication import load_exercise
from common import DomainError, connection_path, database, identifier, write_transaction
from lesson.card_evidence import close_card_on_desk, read_card_evidence, reopen_card_on_desk
from lesson.card_issue import find_issued_card
from lesson.ledger import list_received_clues
from lesson.session import load_attempt, require_active_attempt, seal_attempt
from review.judging import judge_answer
from review.report import Report, seal_report
from review.reviewed_store import (CONFIRMED, PENDING, WITHDRAWN, finish_submission, insert_pending,
                                   load_preview, load_submission, next_preview_id, pending_submission,
                                   save_preview)
from review.timeline import TimelineEntry


class ReviewRequired(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class PreviewResult:
    preview_id: str | None
    fold_id: str
    entries: tuple[TimelineEntry, ...]
    card_state: str


@dataclass(frozen=True)
class SubmissionResult:
    attempt_id: str
    preview_id: str
    submission_id: str
    state: str
    answer_id: str | None = None
    report_id: str | None = None

    def document(self):
        data = {'attempt_id': self.attempt_id, 'preview_id': self.preview_id,
                'submission_id': self.submission_id, 'state': self.state}
        if self.answer_id is not None:
            data['answer_id'] = self.answer_id
            data['report_id'] = self.report_id
        return data


def _reviewed_attempt(db, attempt_id):
    attempt = load_attempt(db, attempt_id)
    if attempt.mode != 'reviewed':
        raise DomainError('not_reviewed', '本场不是核对交件练习', 409)
    return attempt


def _preview_entries(db, attempt_id, card, evidence):
    entries = [TimelineEntry('web', 'clue', receipt.receipt_id, receipt.clue_id, receipt.body,
                             receipt.sequence, receipt.request_id)
               for receipt in list_received_clues(db, attempt_id)]
    if evidence.state == 'revealed':
        clue = card.faces[evidence.face]
        entries.append(TimelineEntry('desk', 'revealed', evidence.origin_action_id, clue['clue_id'],
                                     clue['body'], card_id=card.card_id, face=evidence.face))
    return tuple(entries)


def _card_signature(evidence):
    return evidence.state, evidence.face, evidence.origin_action_id


def _card_matches(preview, evidence):
    return _card_signature(evidence) == (preview['card_state'], preview['card_face'],
                                         preview['card_origin'])


def create_preview(db, attempt_id, fold_id, desk_url):
    fold_id = identifier(fold_id, '折法号')
    with write_transaction(db):
        attempt = require_active_attempt(_reviewed_attempt(db, attempt_id))
        version = load_exercise(db, attempt.version_id)
        judge_answer(version, fold_id)  # 仅校验折法合法
        card = find_issued_card(db, attempt_id)
        evidence = read_card_evidence(db, card, desk_url)
        if evidence.state == 'unknown':
            return PreviewResult(None, fold_id, (), 'unknown')
        entries = _preview_entries(db, attempt_id, card, evidence)
        web_sequence = max((entry.sequence for entry in entries if entry.source == 'web'), default=0)
        preview_id = next_preview_id(db, attempt_id)
        save_preview(db, preview_id, attempt_id, fold_id, web_sequence, evidence.state, evidence.face,
                     evidence.origin_action_id, entries)
        return PreviewResult(preview_id, fold_id, entries, evidence.state)


def _seal_reviewed_answer(db, attempt, preview, desk_url):
    version = load_exercise(db, attempt.version_id)
    judgment = judge_answer(version, preview['fold_id'])
    card = find_issued_card(db, attempt.attempt_id)
    card_state = preview['card_state']
    if card_state == 'open':
        closed = close_card_on_desk(card, desk_url)
        if closed.state == 'unknown':
            return None
        if closed.state != 'closed':
            raise ReviewRequired('实揭抢先发生，请重新预览后再确认')
        card_state = 'closed'
    answer_id = f'answer-{attempt.attempt_id}'
    report_id = f'report-{attempt.attempt_id}'
    report = Report(report_id, answer_id, attempt.attempt_id, version.version_id, judgment,
                    card_state, preview['entries'])
    db.execute('INSERT INTO answers VALUES (?, ?, ?, ?, ?)',
               (answer_id, attempt.attempt_id, version.version_id, judgment.fold_id,
                int(judgment.correct)))
    seal_report(db, report)
    seal_attempt(db, attempt.attempt_id)
    return answer_id, report_id


def confirm_submission(db, attempt_id, preview_id, submission_id, desk_url):
    submission_id = identifier(submission_id, '交件号')
    preview_id = identifier(preview_id, '预览号')
    attempt = _reviewed_attempt(db, attempt_id)
    existing = load_submission(db, submission_id)
    if existing is not None:
        if existing['attempt_id'] != attempt_id or existing['preview_id'] != preview_id:
            raise DomainError('submission_conflict', '交件号已绑定另一预览', 409)
        if existing['state'] != PENDING:
            return SubmissionResult(attempt_id, preview_id, submission_id, existing['state'],
                                    existing['answer_id'], existing['report_id'])
    preview = load_preview(db, preview_id)
    if preview['attempt_id'] != attempt_id:
        raise DomainError('preview_conflict', '预览不属于本场练习', 409)
    # 第一阶段：独立短事务占位并立即落盘，同一时刻只允许一笔待定交件
    if existing is None:
        with write_transaction(db):
            require_active_attempt(_reviewed_attempt(db, attempt_id))
            if pending_submission(db, attempt_id) is not None:
                raise DomainError('submission_pending', '本场已有一笔待定交件', 409)
            insert_pending(db, submission_id, attempt_id, preview_id)
    # 第二阶段：受理核对与签卷；重审时回滚本阶段不影响已落盘的占位，再把它定为撤回
    try:
        with write_transaction(db):
            attempt = _reviewed_attempt(db, attempt_id)
            current = load_submission(db, submission_id)
            if current['state'] != PENDING:
                return SubmissionResult(attempt_id, preview_id, submission_id, current['state'],
                                        current['answer_id'], current['report_id'])
            if attempt.sealed:
                raise DomainError('sealed', '本场练习已封存', 409)
            # 受理前核对一：网页正式领用是否变化
            latest_sequence = max(
                (receipt.sequence for receipt in list_received_clues(db, attempt_id)), default=0)
            if latest_sequence != preview['web_sequence']:
                raise ReviewRequired('网页领用已有变化，请重新预览')
            # 受理前核对二：实揭卡面是否抢先变化；确认必须实时核卡，失答则保留待定
            card = find_issued_card(db, attempt_id)
            evidence = read_card_evidence(db, card, desk_url, use_cache=False)
            if evidence.state == 'unknown':
                return SubmissionResult(attempt_id, preview_id, submission_id, PENDING)
            # 失答封卡后重试：预览为可揭而桌端已封卷，正是本交件上次的封卡效果，按续办核回
            if preview['card_state'] == 'open' and evidence.state == 'closed' and existing is not None:
                evidence = type(evidence)('open')
            if not _card_matches(preview, evidence):
                raise ReviewRequired('实揭抢先发生，请重新预览后再确认')
            sealed = _seal_reviewed_answer(db, attempt, preview, desk_url)
            if sealed is None:  # 封卡失答：交件维持待定，答卷未签
                return SubmissionResult(attempt_id, preview_id, submission_id, PENDING)
            answer_id, report_id = sealed
            finish_submission(db, submission_id, CONFIRMED, answer_id, report_id)
            return SubmissionResult(attempt_id, preview_id, submission_id, CONFIRMED, answer_id,
                                    report_id)
    except ReviewRequired as required:
        # 第二阶段已回滚；用新连接把已落盘的待定交件定为撤回终局，每个交件只有一个终局
        with database(connection_path(db)) as side:
            with write_transaction(side):
                row = load_submission(side, submission_id)
                if row is not None and row['state'] == PENDING:
                    finish_submission(side, submission_id, WITHDRAWN)
        raise DomainError('review_required', required.message, 409) from required


def status_submission(db, attempt_id, submission_id):
    submission_id = identifier(submission_id, '交件号')
    with write_transaction(db):
        _reviewed_attempt(db, attempt_id)
        submission = load_submission(db, submission_id)
        if submission is None or submission['attempt_id'] != attempt_id:
            raise DomainError('unknown_submission', '查无该交件号', 404)
        return SubmissionResult(attempt_id, submission['preview_id'], submission_id,
                                submission['state'], submission['answer_id'], submission['report_id'])


def withdraw_submission(db, attempt_id, submission_id, desk_url):
    submission_id = identifier(submission_id, '交件号')
    with write_transaction(db):
        attempt = _reviewed_attempt(db, attempt_id)
        submission = load_submission(db, submission_id)
        if submission is None or submission['attempt_id'] != attempt_id:
            raise DomainError('unknown_submission', '查无该交件号', 404)
        if submission['state'] == CONFIRMED:
            raise DomainError('answer_confirmed', '交件已确认签卷，不能撤回', 409)
        if submission['state'] == WITHDRAWN:
            return SubmissionResult(attempt_id, submission['preview_id'], submission_id, WITHDRAWN)
        finish_submission(db, submission_id, WITHDRAWN)
        # 撤回胜出恢复本场：若预览时卡可揭却因失答封卡被闭卡，恢复可揭；已揭卡保持原事实
        preview = load_preview(db, submission['preview_id'])
        if preview['card_state'] == 'open':
            card = find_issued_card(db, attempt_id)
            reopen_card_on_desk(card, desk_url)
        return SubmissionResult(attempt_id, submission['preview_id'], submission_id, WITHDRAWN)
