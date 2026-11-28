from tests.support import ClassroomTest, post


class HandoffTests(ClassroomTest):
    def test_lost_reveal(self):
        attempt, page = self.start()
        narrow = self.held_form(page, 'left', 'w2')
        self.arm_card(attempt, 'paper')
        self.drop_committed_reply('paper', 'd1', 'reveal', 'yi')
        self.link.server.block_status = True
        safe = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(safe.status, 200, safe.text)
        self.assertIn('先沿对角线折', safe.text)
        pending = narrow.deliver(self)
        self.assertEqual((pending.status, self.attribute(pending, 'state')), (202, 'pending'))
        self.assert_retained(pending, narrow)
        self.assert_hidden_clue(pending, '左角向内折')
        self.assertEqual(self.clue(attempt, 'right', 'w2').status, 409)
        self.assertEqual([entry.clue_id for entry in self.receipts(attempt)], ['diagonal'])
        self.restart_web()
        self.restart_desk()
        self.link.server.block_status = False
        original = self.desk_status('paper', 'd1')
        self.assertEqual((original.data['state'], original.data['face']), ('revealed', 'yi'))
        self.assertEqual(self.action('paper', 'd1', face='yi').data, original.data)
        view = self.lookup_card(attempt)
        self.assertEqual(self.attribute(view, 'state'), 'revealed')
        self.assertIn('d1', view.text)
        refusal = narrow.deliver(self)
        self.assertEqual((refusal.status, self.attribute(refusal, 'state')), (422, 'rejected'))
        self.assert_hidden_clue(refusal, '左角向内折')
        self.assert_retained(refusal, narrow)
        self.assertEqual([entry.clue_id for entry in self.receipts(attempt)], ['diagonal'])

    def test_confirmed_again_offline(self):
        attempt, _ = self.start()
        self.arm_card(attempt, 'paper')
        self.assertEqual(self.action('paper', 'd1', face='yi').status, 200)
        self.assertEqual(self.attribute(self.lookup_card(attempt), 'state'), 'revealed')
        self.link.server.block_status = True
        self.restart_web()
        self.assertEqual(self.attribute(self.lookup_card(attempt), 'state'), 'revealed')
        self.assertEqual(self.clue(attempt, 'right', 'web-right').status, 200)
        self.assertEqual(self.clue(attempt, 'left', 'web-left').status, 422)

    def test_late_reveal_and_return_resume(self):
        attempt, page = self.start()
        narrow = self.held_form(page, 'left', 'w2')
        self.arm_card(attempt, 'paper')
        delayed = self.held_action('paper', 'late', 'yi')
        self.drop_committed_reply('paper', 'give-back', 'return')
        self.link.server.block_status = True
        self.assertEqual(self.clue(attempt, 'diagonal', 'w1').status, 200)
        pending = narrow.deliver(self)
        self.assertEqual(pending.status, 202)
        self.assert_hidden_clue(pending, '左角向内折')
        self.assert_retained(pending, narrow)
        self.restart_desk()
        self.restart_web()
        self.link.server.block_status = False
        original = self.desk_status('paper', 'give-back')
        self.assertEqual((original.status, original.data['state'], original.data['origin_action_id']),
                         (200, 'returned', 'give-back'))
        self.assertEqual(self.action('paper', 'give-back', 'return').data, original.data)
        granted = narrow.deliver(self)
        self.assertEqual(granted.status, 200)
        self.assertIn('左角向内折', granted.text)
        self.assert_retained(granted, narrow)
        refused = delayed.deliver(self)
        self.assertEqual((refused.status, refused.data['error']), (409, 'card_closed'))
        self.assertEqual(delayed.deliver(self).data, refused.data)
        self.assertEqual(self.desk_status('paper').data['state'], 'returned')
        self.assertEqual(self.desk_status('paper', 'give-back').data, original.data)
        self.assertEqual(self.attribute(narrow.deliver(self), 'receipt'), self.attribute(granted, 'receipt'))
        self.assertEqual([entry.clue_id for entry in self.receipts(attempt)], ['diagonal', 'left'])
        self.assertEqual(self.answer(attempt, 'A').status, 201)
        entries = self.report(attempt_id=attempt).data['entries']
        self.assertEqual([(entry['event'], entry['clue_id']) for entry in entries],
                         [('clue', 'diagonal'), ('clue', 'left'), ('returned', None)])
        self.assertEqual(entries[-1]['reference'], 'give-back')

    def test_return_after_reveal(self):
        attempt, _ = self.start()
        self.arm_card(attempt, 'paper')
        first = self.action('paper', 'first', face='yi')
        self.assertEqual(first.status, 200)
        self.drop_committed_reply('paper', 'return', 'return')
        self.restart_desk()
        returned = self.desk_status('paper', 'return')
        self.assertEqual(returned.status, 200)
        self.assertEqual((returned.data['state'], returned.data['face'], returned.data['origin_action_id']),
                         ('revealed', 'yi', 'first'))
        self.assertEqual(returned.data['body'], first.data['body'])
        self.assertEqual(self.desk_status('paper', 'first').data, first.data)
        self.assertEqual(self.clue(attempt, 'left', 'after').status, 422)

    def test_registered_before_loading_and_wrong_binding(self):
        attempt, _ = self.start()
        issued = self.issue(attempt, 'paper')
        self.assertEqual(issued.status, 201)
        view = self.lookup_card(attempt)
        self.assertEqual(self.attribute(view, 'detail'), 'missing')
        self.assertEqual(self.clue(attempt, 'left', 'pending').status, 202)
        # A different workshop's descriptor on a desk is distinct evidence even if its card label matches.
        unrelated = {**issued.data, 'attempt_id': 'other-attempt'}
        self.assertEqual(post(self.desk.port, '/load', unrelated).status, 200)
        self.assertEqual(self.action('paper', 'elsewhere', 'return').status, 200)
        view = self.lookup_card(attempt)
        self.assertEqual(self.attribute(view, 'detail'), 'binding_mismatch')
        self.assertEqual(self.clue(attempt, 'left', 'pending').status, 202)
        self.assertEqual(self.receipts(attempt), ())
