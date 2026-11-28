from tests.support import ClassroomTest, post


class DeskCardTests(ClassroomTest):
    def test_offline_card(self):
        attempt, _ = self.start()
        self.arm_card(attempt, 'paper')
        self.stop_web()
        reveal = self.action('paper', 'r1', face='jia')
        self.assertEqual(reveal.status, 200)
        self.assertEqual((reveal.data['face'], reveal.data['body'], reveal.data['origin_action_id']),
                         ('jia', '左角向内折', 'r1'))
        self.restart_desk()
        self.assertEqual(self.action('paper', 'r1', face='jia').data, reveal.data)
        opposing = self.action('paper', 'r2', face='yi')
        self.assertEqual((opposing.status, opposing.data['error']), (409, 'card_closed'))
        self.assertEqual(self.desk_status('paper', 'r1').data, reveal.data)
        self.assertEqual(self.desk_status('paper', 'absent').data['error'], 'unknown_action')

    def test_load_replay(self):
        attempt, _ = self.start()
        descriptor = self.arm_card(attempt, 'paper')
        self.assertEqual(self.action('paper', 'r1', face='yi').status, 200)
        self.restart_desk()
        repeat = post(self.desk.port, '/load', descriptor)
        self.assertEqual((repeat.status, repeat.data['state'], repeat.data['face']), (200, 'revealed', 'yi'))
        descriptor['faces']['yi']['body'] = '不同描述'
        conflict = post(self.desk.port, '/load', descriptor)
        self.assertEqual((conflict.status, conflict.data['error']), (409, 'load_conflict'))
        self.assertEqual(self.desk_status('paper', 'r1').data['body'], '右角向内折')

    def test_action_conflict(self):
        attempt, _ = self.start()
        self.arm_card(attempt, 'paper')
        original = self.action('paper', 'r1', face='jia')
        for reply in (self.action('paper', 'r1', face='yi'), self.action('paper', 'r1', 'return')):
            self.assertEqual((reply.status, reply.data['error']), (409, 'action_conflict'))
            self.assertNotIn('body', reply.data)
        self.assertEqual(self.desk_status('paper', 'r1').data, original.data)

    def test_issue_scope(self):
        attempt, _ = self.start()
        other, _ = self.start()
        bad = self.issue(attempt, 'paper', {'jia': 'left', 'yi': 'missing'})
        self.assertEqual(bad.data['error'], 'unknown_clue')
        self.arm_card(attempt, 'paper')
        self.assertEqual(self.issue(attempt, 'other-paper').data['error'], 'already_issued')
        self.assertEqual(self.issue(other, 'paper').data['error'], 'card_id_conflict')
        self.assertEqual(self.attribute(self.lookup_card(other), 'state'), 'unissued')
        self.assertEqual(self.desk_status('other-paper').status, 404)
        self.assertEqual(self.answer(other, 'A').status, 201)
        self.assertEqual(self.issue(other, 'sealed-paper').data['error'], 'sealed')
