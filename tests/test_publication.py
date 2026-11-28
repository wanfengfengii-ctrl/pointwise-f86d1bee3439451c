from common import database
from tests.support import ClassroomTest


class PublicationTests(ClassroomTest):
    def test_published(self):
        result = self.publish(self.draft())
        self.assertEqual(result.status, 201)
        self.assertEqual([entry['fold_id'] for entry in result.data['folds']], list('ABCD'))
        self.assertEqual({entry['clue_id']: entry['compatible'] for entry in result.data['clues']},
                         {'left': ['A', 'B'], 'right': ['A', 'C'], 'diagonal': ['A', 'B', 'C'],
                          'center': ['A', 'D']})
        attempt, sheet = self.start(result.data['version_id'])
        self.assertEqual(self.attribute(sheet, 'version'), result.data['version_id'])
        self.assertEqual(self.worksheet(attempt).text, sheet.text)
        for fold_id in 'ABCD':
            self.assertIn(f'data-fold="{fold_id}"', sheet.text)
        for text in ('左角向内折', '右角向内折', '先沿对角线折', '让中线完全对齐', 'correct_fold', 'compatible'):
            self.assertNotIn(text, sheet.text)
        self.assertIn('对角线顺序', sheet.text)

    def test_bad_publish(self):
        draft = self.draft()
        draft['clues'][0]['conditions'][0]['value'] = 'out'
        bad = self.publish(draft)
        self.assertEqual((bad.status, bad.data['error']), (422, 'clue_excludes_answer'))
        self.assertEqual(self.web_post('/start', {'version_id': 'v2'}).status, 404)
        with database(self.web_db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM attempts').fetchone()[0], 0)
        self.assertEqual(self.publish(self.draft()).data['version_id'], 'v2')

    def test_multiple_conditions(self):
        for extra in ({'line': 'right', 'value': 'out'}, {'line': 'left', 'value': 'out'}):
            with self.subTest(extra=extra):
                draft = self.draft()
                draft['clues'][0]['conditions'].append(extra)
                error = self.publish(draft)
                self.assertEqual((error.status, error.data['error']), (422, 'clue_excludes_answer'))
                self.assertIn('left', error.data['message'])
        draft = self.draft()
        draft['clues'][0]['conditions'].append({'line': 'diagonal', 'value': 'first'})
        result = self.publish(draft)
        self.assertEqual(result.data['clues'][0]['compatible'], ['A', 'B'])

    def test_invalid_drafts(self):
        for field, value, error in [('correct_fold', 'Z', 'unknown_correct_fold'),
                                    ('folds', [], 'missing_folds'), ('clues', None, 'invalid_clues')]:
            with self.subTest(field=field):
                draft = self.draft()
                draft[field] = value
                self.assertEqual(self.publish(draft).data['error'], error)
        draft = self.draft()
        draft['folds'][1]['fold_id'] = 'A'
        self.assertEqual(self.publish(draft).data['error'], 'duplicate_fold')
        draft = self.draft()
        draft['clues'][1]['clue_id'] = 'left'
        self.assertEqual(self.publish(draft).data['error'], 'duplicate_clue')
        draft = self.draft()
        draft['clues'][0]['conditions'][0]['line'] = 'crease'
        self.assertEqual(self.publish(draft).data['error'], 'invalid_line_value')

    def test_requested_version(self):
        older = self.sample
        newer = self.draft()
        newer['folds'][-1]['fold_id'] = 'E'
        new_id = self.publish(newer).data['version_id']
        original, sheet = self.start(older)
        self.assertEqual(self.attribute(sheet, 'version'), older)
        self.assertIn('data-fold="D"', sheet.text)
        self.assertNotIn('data-fold="E"', sheet.text)
        _, fresh = self.start(new_id)
        self.assertIn('data-fold="E"', fresh.text)
        self.restart_web()
        self.assertEqual(self.worksheet(original).text, sheet.text)

    def test_reseed_preserves_edits(self):
        draft = self.draft()
        draft['clues'][2]['body'] = '新课堂：纸背朝上后先折对角线'
        custom = self.publish(draft).data['version_id']
        baseline = self.sample
        attempt, _ = self.start(custom)
        grant = self.clue(attempt, 'diagonal', 'original')
        answer = self.answer(attempt, 'A')
        self.assertEqual((grant.status, answer.status), (200, 201))
        before = self.report(attempt_id=attempt).data
        for _ in range(2):
            self.restart_web()
            self.assertEqual(self.sample, baseline)
            repeat = self.clue(attempt, 'diagonal', 'original')
            self.assertEqual(self.attribute(repeat, 'receipt'), self.attribute(grant, 'receipt'))
            self.assertIn(draft['clues'][2]['body'], repeat.text)
            self.assertEqual(self.report(attempt_id=attempt).data, before)
        original, _ = self.start(baseline)
        self.assertIn('先沿对角线折', self.clue(original, 'diagonal', 'old').text)
        with database(self.web_db) as db:
            counts = [db.execute(statement).fetchone()[0] for statement in (
                'SELECT count(*) FROM exercise_versions', 'SELECT count(*) FROM sample_imports',
                'SELECT count(*) FROM attempts', 'SELECT count(*) FROM clue_receipts',
                'SELECT count(*) FROM reports')]
        self.assertEqual(counts, [2, 1, 2, 2, 1])
