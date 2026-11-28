from dataclasses import dataclass

from common import DomainError, identifier


@dataclass(frozen=True)
class PublicationProof:
    correct_fold: str
    excluding_clues: tuple[str, ...]


def prove_publication(folds, clues, correct_fold):
    correct_fold = identifier(correct_fold, '正确折法')
    if correct_fold not in {fold.fold_id for fold in folds}:
        raise DomainError('unknown_correct_fold', '正确折法必须在本版候选中')
    return PublicationProof(correct_fold, tuple(clue.clue_id for clue in clues
                                               if correct_fold not in clue.compatible))
