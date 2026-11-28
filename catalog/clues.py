from dataclasses import dataclass

from catalog.folds import FoldCondition, matching_fold_ids
from common import DomainError, identifier, object_value


@dataclass(frozen=True)
class Clue:
    clue_id: str
    label: str
    body: str
    conditions: tuple[FoldCondition, ...]
    compatible: frozenset[str]


def compile_clues(folds, raw_clues):
    if not isinstance(raw_clues, list):
        raise DomainError('invalid_clues', '提示需要用列表录入')
    seen = set()
    clues = []
    for raw in raw_clues:
        row = object_value(raw, '提示')
        clue_id = identifier(row.get('clue_id'), '提示号')
        if clue_id in seen:
            raise DomainError('duplicate_clue', f'提示号重复 {clue_id}')
        label = identifier(row.get('label'), '提示名')
        body = row.get('body')
        if not isinstance(body, str) or not body.strip():
            raise DomainError('missing_clue_body', f'提示 {clue_id} 缺少正文')
        raw_conditions = row.get('conditions')
        if not isinstance(raw_conditions, list) or not raw_conditions:
            raise DomainError('missing_conditions', f'提示 {clue_id} 需要折线条件')
        conditions = tuple(FoldCondition.parse(value) for value in raw_conditions)
        clues.append(Clue(clue_id, label, body, conditions, matching_fold_ids(folds, conditions)))
        seen.add(clue_id)
    return tuple(clues)
