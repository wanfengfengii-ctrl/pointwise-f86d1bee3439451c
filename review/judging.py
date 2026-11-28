from dataclasses import dataclass

from catalog.version_store import ExerciseVersion
from common import DomainError, identifier


@dataclass(frozen=True)
class Judgment:
    fold_id: str
    correct: bool


def judge_answer(version: ExerciseVersion, fold_id):
    fold_id = identifier(fold_id, '提交折法')
    if fold_id not in version.fold_ids:
        raise DomainError('unknown_fold', '所交折法不在本场候选中', 422)
    return Judgment(fold_id, fold_id == version.correct_fold)
