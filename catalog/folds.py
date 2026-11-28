from dataclasses import dataclass

from common import DomainError, identifier, object_value


LINE_VALUES = {
    'left': ('in', 'out'),
    'right': ('in', 'out'),
    'diagonal': ('first', 'later'),
    'center': ('aligned', 'offset'),
}


@dataclass(frozen=True)
class FoldCondition:
    line: str
    value: str

    @classmethod
    def parse(cls, raw):
        row = object_value(raw, '折线条件')
        line = identifier(row.get('line'), '折线')
        value = row.get('value')
        if value not in LINE_VALUES.get(line, ()):
            raise DomainError('invalid_line_value', f'无法解释折线 {line} 的取值')
        return cls(line, value)


@dataclass(frozen=True)
class Fold:
    fold_id: str
    lines: dict[str, str]


def normalize_folds(raw_folds):
    if not isinstance(raw_folds, list) or not raw_folds:
        raise DomainError('missing_folds', '至少录入一个具名折法')
    folds = []
    known = set()
    for raw in raw_folds:
        row = object_value(raw, '折法')
        fold_id = identifier(row.get('fold_id'), '折法号')
        if fold_id in known:
            raise DomainError('duplicate_fold', f'折法号重复 {fold_id}')
        lines = object_value(row.get('lines'), '折线')
        if lines.keys() != LINE_VALUES.keys():
            raise DomainError('invalid_lines', f'折法 {fold_id} 需要四个具名折线值')
        for line in LINE_VALUES:
            FoldCondition.parse({'line': line, 'value': lines[line]})
        folds.append(Fold(fold_id, {line: lines[line] for line in LINE_VALUES}))
        known.add(fold_id)
    return tuple(folds)


def matching_fold_ids(folds, conditions):
    return frozenset(fold.fold_id for fold in folds
                     if all(fold.lines[condition.line] == condition.value for condition in conditions))
