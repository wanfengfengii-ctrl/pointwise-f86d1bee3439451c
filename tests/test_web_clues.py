from tests.support import ClassroomTest


class WebClueTests(ClassroomTest):
    def test_clue_receipt(self):
        attempt, page = self.start()
        original = self.held_form(page, 'diagonal', 'w1')
        result = original.deliver(self)
        self.assertEqual(result.status, 200)
        self.assertIn('先沿对角线折', result.text)
        receipt_id = self.attribute(result, 'receipt')
        self.restart_web()
        reply = original.deliver(self)
        self.assertEqual(self.attribute(reply, 'receipt'), receipt_id)
        self.assertIn('先沿对角线折', reply.text)
        conflict = self.clue(attempt, 'left', 'w1')
        self.assertEqual(conflict.status, 409)
        self.assertEqual(self.attribute(conflict, 'reason'), 'request_conflict')
        self.assert_hidden_clue(conflict, '先沿对角线折')
        self.assert_hidden_clue(conflict, '左角向内折')
        self.assertEqual([(row.receipt_id, row.body, row.sequence) for row in self.receipts(attempt)],
                         [(receipt_id, '先沿对角线折', 1)])

    def test_cumulative_clues(self):
        attempt, page = self.start()
        first = self.held_form(page, 'diagonal', 'w1').deliver(self)
        request = self.held_form(first, 'center', 'w2', form_id='clue-new')
        refusal = request.deliver(self)
        self.assertEqual((refusal.status, self.attribute(refusal, 'state')), (422, 'rejected'))
        self.assert_retained(refusal, request)
        self.assert_hidden_clue(refusal, '让中线完全对齐')
        self.restart_web()
        self.assertEqual(request.deliver(self).text, refusal.text)
        self.assertEqual(self.clue(attempt, 'right', 'w2').status, 409)
        self.assertEqual(self.attribute(self.clue(attempt, 'diagonal', 'w1'), 'receipt'),
                         self.attribute(first, 'receipt'))
        self.assertEqual([row.clue_id for row in self.receipts(attempt)], ['diagonal'])

    def test_issue_after_clue(self):
        attempt, _ = self.start()
        self.assertEqual(self.clue(attempt, 'center', 'center-first').status, 200)
        error = self.issue(attempt, 'c')
        self.assertEqual((error.status, error.data['error']), (422, 'unsafe_face'))
        self.assertEqual(self.attribute(self.lookup_card(attempt), 'state'), 'unissued')
        allowed = self.issue(attempt, 'c', {'jia': 'center', 'yi': 'center'})
        self.assertEqual(allowed.status, 201)
        self.assertEqual(allowed.data['attempt_id'], attempt)
