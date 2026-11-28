from catalog.clues import compile_clues
from catalog.folds import normalize_folds
from catalog.proofs import prove_publication
from catalog.version_store import VersionStore
from common import DomainError, identifier, object_value, write_transaction


def _compile(draft):
    draft = object_value(draft, '校样')
    folds = normalize_folds(draft.get('folds'))
    clues = compile_clues(folds, draft.get('clues'))
    proof = prove_publication(folds, clues, draft.get('correct_fold'))
    if proof.excluding_clues:
        names = '、'.join(proof.excluding_clues)
        raise DomainError('clue_excludes_answer', f'提示排除正确折法 {names}', 422)
    return folds, proof.correct_fold, clues


def publish_exercise(db, draft):
    compiled = _compile(draft)
    with write_transaction(db):
        return VersionStore(db).save(*compiled)


def load_exercise(db, version_id):
    return VersionStore(db).get(identifier(version_id, '版号'))


def publish_sample(db, import_key, draft):
    import_key = identifier(import_key, '样例导入键')
    with write_transaction(db):
        store = VersionStore(db)
        existing = store.sample_version(import_key)
        if existing is not None:
            return existing
        return store.save_sample_once(import_key, *_compile(draft))
