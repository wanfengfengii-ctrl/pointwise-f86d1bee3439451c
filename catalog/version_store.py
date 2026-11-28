from dataclasses import asdict, dataclass
import json

from catalog.clues import Clue
from catalog.folds import Fold, FoldCondition
from common import DomainError, json_text


@dataclass(frozen=True)
class ExerciseVersion:
    version_id: str
    folds: tuple[Fold, ...]
    correct_fold: str
    clues: tuple[Clue, ...]

    @property
    def fold_ids(self):
        return tuple(fold.fold_id for fold in self.folds)

    def find_clue(self, clue_id):
        for clue in self.clues:
            if clue.clue_id == clue_id:
                return clue
        raise DomainError('unknown_clue', f'本版没有提示 {clue_id}')

    def document(self):
        return {
            'version_id': self.version_id,
            'correct_fold': self.correct_fold,
            'folds': [asdict(fold) for fold in self.folds],
            'clues': [
                {'clue_id': clue.clue_id, 'label': clue.label, 'body': clue.body,
                 'conditions': [asdict(condition) for condition in clue.conditions],
                 'compatible': [fold_id for fold_id in self.fold_ids if fold_id in clue.compatible]}
                for clue in self.clues
            ],
        }


def initialize_versions(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS exercise_versions (
            number INTEGER PRIMARY KEY,
            document TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sample_imports (
            import_key TEXT PRIMARY KEY,
            version_number INTEGER NOT NULL REFERENCES exercise_versions(number)
        );
    ''')


class VersionStore:
    def __init__(self, db):
        self.db = db

    def save(self, folds, correct_fold, clues):
        content = ExerciseVersion('', folds, correct_fold, clues).document()
        content.pop('version_id')
        cursor = self.db.execute('INSERT INTO exercise_versions(document) VALUES (?)',
                                 (json_text(content),))
        return ExerciseVersion(f'v{cursor.lastrowid}', folds, correct_fold, clues)

    def get(self, version_id):
        if version_id.startswith('v') and version_id[1:].isascii() and version_id[1:].isdigit():
            if len(version_id) <= 20 and version_id[1] != '0':
                number = int(version_id[1:])
                if number <= 2**63 - 1:
                    row = self.db.execute('SELECT document FROM exercise_versions WHERE number = ?',
                                          (number,)).fetchone()
                    if row is not None:
                        return self._restore(version_id, json.loads(row['document']))
        raise DomainError('unknown_version', f'版本 {version_id} 尚未发布', 404)

    @staticmethod
    def _restore(version_id, document):
        folds = tuple(Fold(**entry) for entry in document['folds'])
        clues = tuple(Clue(entry['clue_id'], entry['label'], entry['body'],
                           tuple(FoldCondition(**condition) for condition in entry['conditions']),
                           frozenset(entry['compatible'])) for entry in document['clues'])
        return ExerciseVersion(version_id, folds, document['correct_fold'], clues)

    def sample_version(self, import_key):
        row = self.db.execute('SELECT version_number FROM sample_imports WHERE import_key = ?',
                              (import_key,)).fetchone()
        return self.get(f"v{row['version_number']}") if row else None

    def save_sample_once(self, import_key, folds, correct_fold, clues):
        existing = self.sample_version(import_key)
        if existing is not None:
            return existing
        version = self.save(folds, correct_fold, clues)
        self.db.execute('INSERT INTO sample_imports VALUES (?, ?)', (import_key, int(version.version_id[1:])))
        return version
