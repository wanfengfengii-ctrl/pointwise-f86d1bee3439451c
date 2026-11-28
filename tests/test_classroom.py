import json
import unittest

from tests.support import ClassroomTest


class ClassroomFlowTests(ClassroomTest):
    def test_classroom(self):
        draft = self.draft()
        result = self.publish(draft)
        self.assertEqual(result.status, 201)
        expected_compatibility = {'left': ['A', 'B'], 'right': ['A', 'C'], 'diagonal': ['A', 'B', 'C'],
                                  'center': ['A', 'D']}
        actual_compatibility = {row['clue_id']: row['compatible'] for row in result.data['clues']}
        self.assertEqual(actual_compatibility, expected_compatibility)
        attempt, page = self.start(result.data['version_id'])
        narrow = self.held_form(page, 'left', 'w2')
        self.arm_card(attempt, 'paper')
        self.stop_web()
        self.drop_committed_reply('paper', 'd1', 'reveal', 'yi')
        self.link.server.block_status = True
        self.open_web()
        grant = self.clue(attempt, 'diagonal', 'w1')
        pending = narrow.deliver(self)
        self.assertEqual(grant.status, 200)
        self.assertIn('先沿对角线折', grant.text)
        self.assertEqual(pending.status, 202)
        self.assert_retained(pending, narrow)
        self.assert_hidden_clue(pending, '左角向内折')
        self.link.server.block_status = False
        recovered = self.lookup_card(attempt)
        self.assertEqual(self.attribute(recovered, 'state'), 'revealed')
        rejected = narrow.deliver(self)
        self.assertEqual(rejected.status, 422)
        self.assert_hidden_clue(rejected, '左角向内折')
        answer = self.answer(attempt, 'A')
        self.assertEqual(answer.status, 201)
        review = self.report(report_id=self.attribute(answer, 'report')).data
        states = [self.attribute(response, 'state') for response in (grant, pending, rejected)]
        self.assertEqual(states, ['granted', 'pending', 'rejected'])
        actual_review = {
            'judgment': review['judgment'], 'card': review['card_state'],
            'entries': [[item['source'], item['event'], item['clue_id'], item['request_id'],
                         item['sequence'], item['card_id'], item['face'], item['reference']]
                        for item in review['entries']],
        }
        expected_review = {
            'judgment': {'fold_id': 'A', 'correct': True}, 'card': 'revealed',
            'entries': [['web', 'clue', 'diagonal', 'w1', 1, None, None, self.attribute(grant, 'receipt')],
                        ['desk', 'revealed', 'right', None, None, 'paper', 'yi', 'd1']],
        }
        self.assertEqual(actual_review, expected_review)
        self.assertEqual(review['version_id'], result.data['version_id'])
        self.assertEqual([item['body'] for item in review['entries']], ['先沿对角线折', '右角向内折'])
        self.restart_web()
        self.assertEqual(self.report(attempt_id=attempt).data, review)
        scenario = {
            'case_id': 'lost_reveal',
            'input': {'draft': draft, 'faces': {'jia': 'left', 'yi': 'right'}, 'desk': 'yi',
                      'web': ['diagonal', 'left'], 'answer': 'A'},
            'expected': {'compatibility': expected_compatibility, 'states': ['granted', 'pending', 'rejected']},
            'actual': {'compatibility': actual_compatibility, 'states': states},
            'downstream_expected': expected_review,
            'downstream_actual': actual_review,
            'code_paths': ['catalog/folds.py', 'desk/reveal.py', 'lesson/admission.py',
                           'web/clue_form.py', 'review/answers.py', 'review/timeline.py', 'review/report.py'],
            'oracle': '逐行读四个纸样得 AB、AC、ABC、AD。对未揭、揭甲、揭乙分别计数，'
                      '宽提示留下 3、2、2，领用后窄提示留下 2、2、1。乙面核实后只取最后一数。'
                      '手工列出应进入复盘的两条来源，网页编号与实际正式领用原执对照。',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    unittest.main()
