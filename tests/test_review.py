from tests.support import ClassroomTest


class ReviewTests(ClassroomTest):
    def test_report_read(self):
        saved = []
        for fold_id, expected in [('A', True), ('B', False)]:
            attempt, _ = self.start()
            clue = self.clue(attempt, 'diagonal', 'w1')
            answer = self.answer(attempt, fold_id)
            self.assertEqual(answer.status, 201)
            self.assertEqual(self.attribute(answer, 'correct'), str(expected).lower())
            number = self.attribute(answer, 'report')
            document = self.report(report_id=number).data
            self.assertEqual(document['judgment'], {'fold_id': fold_id, 'correct': expected})
            self.assertEqual(document['version_id'], self.sample)
            self.assertEqual(document['answer_id'], self.attribute(answer, 'answer'))
            self.assertEqual(document['card_state'], 'unissued')
            self.assertEqual(document['entries'][0]['reference'], self.attribute(clue, 'receipt'))
            self.assertEqual(document['entries'][0]['body'], '先沿对角线折')
            saved.append((attempt, number, document))
        draft = self.draft()
        draft['correct_fold'] = 'C'
        draft['clues'] = [draft['clues'][2]]
        self.assertEqual(self.publish(draft).status, 201)
        self.restart_web()
        for attempt, number, original in saved:
            self.assertEqual(self.report(attempt_id=attempt).data, original)
            self.assertEqual(self.report(report_id=number).data, original)

    def test_before_submission_and_invalid_or_sealed(self):
        attempt, _ = self.start()
        self.assertEqual(self.report(attempt_id=attempt).status, 404)
        self.assertEqual(self.answer(attempt, 'Z').status, 422)
        self.assertEqual(self.report(attempt_id=attempt).status, 404)
        grant = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(self.answer(attempt, 'B').status, 201)
        before = self.report(attempt_id=attempt).data
        self.assertEqual(self.answer(attempt, 'A').status, 409)
        self.assertEqual(self.clue(attempt, 'left', 'new').status, 409)
        repeat = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(self.attribute(repeat, 'receipt'), self.attribute(grant, 'receipt'))
        self.assertEqual(self.report(attempt_id=attempt).data, before)

    def test_snapshot_after_reconnect(self):
        attempt, _ = self.start()
        self.arm_card(attempt, 'paper')
        self.drop_committed_reply('paper', 'r1', 'reveal', 'yi')
        self.link.server.block_status = True
        self.assertEqual(self.clue(attempt, 'diagonal', 'w1').status, 200)
        self.assertEqual(self.clue(attempt, 'left', 'wait').status, 202)
        answer = self.answer(attempt, 'B')
        self.assertEqual(answer.status, 201)
        original = self.report(attempt_id=attempt).data
        self.assertEqual(original['card_state'], 'unknown')
        self.assertEqual([(row['source'], row['request_id']) for row in original['entries']], [('web', 'w1')])
        self.link.server.block_status = False
        self.assertEqual(self.attribute(self.lookup_card(attempt), 'state'), 'revealed')
        self.assertEqual(self.clue(attempt, 'left', 'wait').status, 409)
        self.restart_desk()
        self.restart_web()
        self.assertEqual(self.report(attempt_id=attempt).data, original)
        self.assertEqual(self.report(report_id=self.attribute(answer, 'report')).data, original)
