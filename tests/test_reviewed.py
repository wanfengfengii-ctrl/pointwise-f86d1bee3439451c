import json
from concurrent.futures import ThreadPoolExecutor

from tests.support import ClassroomTest, post, query, exchange
from review_lab import DeskGate


class ReviewedModeTests(ClassroomTest):
    def setUp(self):
        super().setUp()
        DeskGate.install(self.link.server)

    def start_reviewed(self):
        response = self.web_post('/start', {'version_id': self.sample, 'mode': 'reviewed'}, form=True)
        self.assertEqual(response.status, 201, response.text)
        self.assertIn('data-mode="reviewed"', response.text)
        return self.attribute(response, 'attempt')

    def preview(self, attempt, fold_id='A'):
        return self.web_post('/answer/preview', {'attempt_id': attempt, 'fold_id': fold_id})

    def confirm(self, attempt, preview_id, submission_id):
        return self.web_post('/answer', {'attempt_id': attempt, 'preview_id': preview_id,
                                         'submission_id': submission_id})

    def withdraw(self, attempt, submission_id):
        return self.web_post('/answer/withdraw', {'attempt_id': attempt,
                                                  'submission_id': submission_id})

    def status(self, attempt, submission_id):
        return self.web_post('/answer/status', {'attempt_id': attempt,
                                                'submission_id': submission_id})

    def test_sample_workflow_review_then_confirm(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        grant = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(grant.status, 200)
        preview = self.preview(attempt)
        self.assertEqual(preview.status, 200, preview.text)
        self.assertEqual(preview.data['card_state'], 'open')
        self.assertEqual([entry['reference'] for entry in preview.data['entries']],
                         [self.attribute(grant, 'receipt')])
        # 提交前先揭乙：旧预览确认须重审
        reveal = self.action('paper', 'desk-yi', face='yi')
        self.assertEqual(reveal.status, 200)
        stale = self.confirm(attempt, preview.data['preview_id'], 'sub-1')
        self.assertEqual((stale.status, stale.data['error']), (409, 'review_required'))
        # 原揭面有效且无答卷
        self.assertEqual(self.desk_status('paper').data['origin_action_id'], 'desk-yi')
        self.assertEqual(self.report(attempt_id=attempt).status, 404)
        # 被退回的交件已产生撤回终局
        self.assertEqual(self.status(attempt, 'sub-1').data['state'], 'withdrawn')
        # 重新审阅：预览列出网页领用号与桌端原动作号
        fresh = self.preview(attempt)
        self.assertEqual(fresh.status, 200)
        refs = [(entry['source'], entry['reference'], entry['body']) for entry in fresh.data['entries']]
        self.assertEqual(refs, [
            ('web', self.attribute(grant, 'receipt'), '先沿对角线折'),
            ('desk', 'desk-yi', '右角向内折'),
        ])
        confirmed = self.confirm(attempt, fresh.data['preview_id'], 'sub-2')
        self.assertEqual(confirmed.status, 200)
        self.assertEqual(confirmed.data['state'], 'confirmed')
        report = self.report(attempt_id=attempt).data
        self.assertEqual(report['judgment'], {'fold_id': 'A', 'correct': True})
        self.assertEqual([(entry['source'], entry['reference']) for entry in report['entries']],
                         [('web', self.attribute(grant, 'receipt')), ('desk', 'desk-yi')])
        # 确认胜出后迟到首揭 409，已办揭面可按原动作号复领
        late = self.action('paper', 'late-reveal', face='jia')
        self.assertEqual((late.status, late.data['error']), (409, 'card_closed'))
        self.assertEqual(self.desk_status('paper', 'desk-yi').data['origin_action_id'], 'desk-yi')
        # 撤回返回 409，仍可领已签结果
        self.assertEqual(self.withdraw(attempt, 'sub-2').data['error'], 'answer_confirmed')
        again = self.confirm(attempt, fresh.data['preview_id'], 'sub-2')
        self.assertEqual(again.data['state'], 'confirmed')
        self.assertEqual(again.data['answer_id'], confirmed.data['answer_id'])
        # 同号换预览 409
        rebound = self.confirm(attempt, preview.data['preview_id'], 'sub-2')
        self.assertEqual((rebound.status, rebound.data['error']), (409, 'submission_conflict'))

    def test_pending_blocks_new_clues_but_replays_receipts(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        grant = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(grant.status, 200)
        preview = self.preview(attempt)
        # 扣住封卡请求并丢弃回包，制造失答待定
        gate = DeskGate.arm(self.link.server, 'POST', '/close', drop_reply=True)
        lost = self.confirm(attempt, preview.data['preview_id'], 'sub-pending')
        self.assertTrue(gate.forwarded.wait(2))
        self.assertEqual((lost.status, lost.data['state']), (202, 'pending'))
        # 待定期间新网页提示不发出，已办原执仍可复领
        blocked = self.web_post('/clue', {'attempt_id': attempt, 'clue_id': 'right',
                                          'request_id': 'new-request'})
        self.assertEqual(blocked.status, 409)
        self.assertIn('submission_pending', blocked.text)
        replay = self.clue(attempt, 'diagonal', 'w1')
        self.assertEqual(self.attribute(replay, 'receipt'), self.attribute(grant, 'receipt'))
        # 失答显示待定，可按交件号查询
        self.assertEqual(self.status(attempt, 'sub-pending').data['state'], 'pending')
        # 桌端其实已封卡；重开网页后同号同参领回 confirmed 终局
        self.restart_web()
        self.assertEqual(self.desk_status('paper').data['state'], 'closed')
        recovered = self.confirm(attempt, preview.data['preview_id'], 'sub-pending')
        self.assertEqual(recovered.data['state'], 'confirmed')
        self.assertEqual(self.status(attempt, 'sub-pending').data['state'], 'confirmed')

    def test_withdraw_wins_restores_practice(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        preview = self.preview(attempt)
        # 用封卡失答先制造一笔待定（桌端实际已闭卡但回包丢失）
        DeskGate.arm(self.link.server, 'POST', '/close', drop_reply=True)
        pending = self.confirm(attempt, preview.data['preview_id'], 'sub-w')
        self.assertEqual(pending.data['state'], 'pending')
        self.assertEqual(self.desk_status('paper').data['state'], 'closed')
        # 撤回胜出：恢复网页领用，未揭原卡仍可第一次揭面（网页请桌端 reopen）
        withdrawn = self.withdraw(attempt, 'sub-w')
        self.assertEqual((withdrawn.status, withdrawn.data['state']), (200, 'withdrawn'))
        self.assertEqual(self.desk_status('paper').data['state'], 'open')
        self.assertEqual(self.withdraw(attempt, 'sub-w').data['state'], 'withdrawn')
        grant = self.clue(attempt, 'diagonal', 'after-withdraw')
        self.assertEqual(grant.status, 200)
        first = self.action('paper', 'first-reveal', face='jia')
        self.assertEqual(first.status, 200)
        self.assertEqual(first.data['face'], 'jia')
        # 迟到确认只能领回已撤回结论，不得封卷或闭卡
        late = self.confirm(attempt, preview.data['preview_id'], 'sub-w')
        self.assertEqual((late.status, late.data['state']), (200, 'withdrawn'))
        self.assertEqual(self.desk_status('paper').data['state'], 'revealed')
        self.assertEqual(self.report(attempt_id=attempt).status, 404)
        # 撤回后用新交件号对重新审阅的页面办理
        fresh = self.preview(attempt)
        self.assertEqual(fresh.data['card_state'], 'revealed')
        confirmed = self.confirm(attempt, fresh.data['preview_id'], 'sub-new')
        self.assertEqual(confirmed.data['state'], 'confirmed')

    def test_concurrent_confirm_and_withdraw_single_outcome(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        preview = self.preview(attempt)
        self.confirm(attempt, preview.data['preview_id'], 'sub-c')  # 占位待定前先不封卡：直接确认成功
        # 该交件已 confirmed；并发撤回必败
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda fn: fn(), [
                lambda: self.withdraw(attempt, 'sub-c'),
                lambda: self.confirm(attempt, preview.data['preview_id'], 'sub-c'),
            ]))
        codes = sorted((item.status, item.data.get('error') or item.data.get('state')) for item in results)
        self.assertIn((200, 'confirmed'), codes)
        self.assertIn((409, 'answer_confirmed'), codes)
        self.assertEqual(self.status(attempt, 'sub-c').data['state'], 'confirmed')

    def test_only_one_pending_submission(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        first_preview = self.preview(attempt)
        DeskGate.arm(self.link.server, 'POST', '/close', drop_reply=True)
        first = self.confirm(attempt, first_preview.data['preview_id'], 'sub-a')
        self.assertEqual(first.data['state'], 'pending')
        second_preview = self.preview(attempt)
        second = self.confirm(attempt, second_preview.data['preview_id'], 'sub-b')
        self.assertEqual((second.status, second.data['error']), (409, 'submission_pending'))
        # 未知交件号查询与撤回均 404
        self.assertEqual(self.status(attempt, 'missing').status, 404)
        self.assertEqual(self.withdraw(attempt, 'missing').status, 404)

    def test_reviewed_preview_pending_when_card_unverifiable(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        DeskGate.arm(self.link.server, 'GET', '/status', fail_status=503)  # 桌端不可达，网页失答
        response = self.preview(attempt)
        self.assertEqual(response.status, 202, response.text)
        self.assertEqual(response.data['state'], 'pending')
        self.assertNotIn('preview_id', response.data)

    def test_withdraw_keeps_revealed_fact_and_persists_restart(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        # 先实揭再预览：撤回后已揭卡保持原事实，不重新开放
        reveal = self.action('paper', 'real-reveal', face='yi')
        self.assertEqual(reveal.status, 200)
        preview = self.preview(attempt)
        self.assertEqual(preview.data['card_state'], 'revealed')
        # 确认时卡况核失答：交件待定，已揭事实不受影响
        DeskGate.arm(self.link.server, 'GET', '/status', fail_status=503)
        pending = self.confirm(attempt, preview.data['preview_id'], 'sub-r')
        self.assertEqual(pending.data['state'], 'pending')
        withdrawn = self.withdraw(attempt, 'sub-r')
        self.assertEqual(withdrawn.data['state'], 'withdrawn')
        # 已揭卡不 reopen，仍是原实揭
        self.assertEqual(self.desk_status('paper').data['state'], 'revealed')
        self.assertEqual(self.desk_status('paper').data['origin_action_id'], 'real-reveal')
        # 重开两个服务，同号查询仍领回撤回终局
        self.restart_desk()
        self.restart_web()
        recovered = self.status(attempt, 'sub-r')
        self.assertEqual(recovered.data['state'], 'withdrawn')
        # 同号同参确认也只能领回撤回
        again = self.confirm(attempt, preview.data['preview_id'], 'sub-r')
        self.assertEqual(again.data['state'], 'withdrawn')
        # 已揭卡重开后仍保持
        self.assertEqual(self.desk_status('paper').data['origin_action_id'], 'real-reveal')

    def test_confirmed_outcome_persists_across_restart(self):
        attempt = self.start_reviewed()
        self.arm_card(attempt, 'paper')
        preview = self.preview(attempt)
        confirmed = self.confirm(attempt, preview.data['preview_id'], 'sub-k')
        self.assertEqual(confirmed.data['state'], 'confirmed')
        report_id = confirmed.data['report_id']
        self.restart_desk()
        self.restart_web()
        self.assertEqual(self.status(attempt, 'sub-k').data['state'], 'confirmed')
        self.assertEqual(self.report(report_id=report_id).data['report_id'], report_id)
        # 桌端闭卡跨重启保留，迟到首揭仍 409
        self.assertEqual(self.desk_status('paper').data['state'], 'closed')
        late = self.action('paper', 'late', face='jia')
        self.assertEqual(late.data['error'], 'card_closed')

    def test_normal_practice_and_legacy_review_unchanged(self):
        # 普通练习仍是旧接口与旧复盘
        response = self.web_post('/start', {'version_id': self.sample}, form=True)
        self.assertIn('data-mode="normal"', response.text)
        attempt = self.attribute(response, 'attempt')
        answer = self.answer(attempt, 'A')
        self.assertEqual(answer.status, 201)
        report = self.report(attempt_id=attempt).data
        self.assertEqual(report['card_state'], 'unissued')
        # 普通模式没有核对交件
        missing = self.web_post('/answer/status', {'attempt_id': attempt, 'submission_id': 'x'})
        self.assertEqual(missing.status, 409)
        # 桌端 closed 迁移后普通动作链路仍工作
        other = self.start_reviewed()
        self.arm_card(other, 'paper-other')
        reveal = self.action('paper-other', 'r1', face='yi')
        self.assertEqual(reveal.status, 200)
