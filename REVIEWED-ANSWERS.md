# 核对交件办理约定

普通练习和原有接口见 README.md。课堂首页可选核对交件，`POST /start` 附 `mode=reviewed` 开启，省略时仍开普通练习。工作页沿用原候选、领用和装卡流程。核对交件从同一练习的一张已装载原卡办理，同一时刻只可有一笔待定交件。

## 工作页上的操作

学员在工作页选折法后预览。预览显示所选折法、已正式领成的网页提示和已核实的实揭卡面，列正文及原领用号或实揭动作号。未揭卡无实揭条目。查不实卡况时显示待查，学员可重新预览。预览本身不交卷。

确认时带上所审预览号和本次交件号。受理前若网页正式领用已有变化，退回重审。交件待定期间，尚未正式发出的网页提示暂不发出，已办领用原执仍能复领。若桌端先揭面，而该事实不在预览中，退回重审，原揭面有效且无答卷。若确认胜出，迟到的首次揭面返回 409，已办揭面仍能按原动作号复领。成功答卷按原冻结版本判定，复盘固定所审折法及提示条目，沿原 `/report` 按练习号或复盘号领取。交件动作本身不构成实揭或普通交回记录。

待定页可按交件号查询、原参续办或申请撤回。两项裁决只定一个终局。撤回胜出时恢复本场网页领用，未揭原卡仍可第一次揭面，已揭卡保持原事实。迟到确认仍只能领到已撤回的结论。确认胜出时撤回返回 409，并可领取已签结果。失答而无法核实结果时仍显示待定。服务重开后同号同参可领回同一终局，同号换预览返回 409。可用新交件号对重新审阅的页面办理。

## 请求和状态

网页提供普通 HTML 表单和状态页。以下核对接口也接受 JSON 参数，请求头 `Accept: application/json` 可领取 JSON 结果。`/start` 的原有 HTML 响应照旧。标识均为字符串。

| 网页请求 | 参数 | 结果 |
| --- | --- | --- |
| `POST /answer/preview` | `attempt_id`、`fold_id` | `200` 提供 `preview_id`、`fold_id`、`entries`，提示条目沿 `/report` 的字段。卡况未能核实返回 `202`，JSON 为 `state=pending`，无可提交的预览号。 |
| `POST /answer` | 核对模式传 `attempt_id`、`preview_id`、`submission_id` | 确认或原参续办。核对模式只提交旧版的 `attempt_id`、`fold_id`，按 `409` 退回核对流程。 |
| `GET /answer/status` | `attempt_id`、`submission_id` | 查询原交件，可核回已作出的裁决。未知交件号返回 `404`。 |
| `POST /answer/withdraw` | `attempt_id`、`submission_id` | 对已受理的原交件申请撤回或复领撤回结果。未知交件号返回 `404`。 |

已受理交件的 JSON 结果含 `attempt_id`、`preview_id`、`submission_id`、`state`。待定为 `202 pending`。重审为 `409 review_required`，浏览器提供重新预览的入口。受理前的网页领用冲突同样返回 `409 review_required`。已撤回为 `200 withdrawn`，原参重投确认和查询也可查回该结果。已确认为 `200 confirmed`，附 `answer_id` 和 `report_id`。对已确认件申请撤回返回 `409`，仍能辨认已签结果。已绑定的交件号不得改用另一预览。普通模式响应和原复盘格式照 README.md。

## 用原样例办理

用 `samples/corner.json` 开练，按 README.md 登记并装卡，甲面绑定 `left`，乙面绑定 `right`。网页可先领 `diagonal`，正文为「先沿对角线折」。学员选 A，审阅尚无实揭的预览。在提交前用原 `/action` 揭乙，旧预览确认应要求重审。重新审阅和确认后，复盘同时列出网页原领用号和「右角向内折」的桌端原动作号。另开同样的练习，比较确认先胜出和撤回先胜出时迟到请求、原卡及答卷的结果。失答后用原件号查回办理结论。

从根目录运行 `python3 -B review_lab.py frozen` 可观察普通交件和普通交回的既有结果。链路夹具可复用 `tests.support.ClassroomTest` 的两个服务及数据库。在夹具的 `self.link.server` 上调用 `DeskGate.install` 后，`DeskGate.arm(server, method, path, fields=..., hold=True)` 可扣住首个匹配请求。可等待返回对象的 `arrived`，用 `release.set()` 放行，再经 `forwarded` 和 `result` 观察桌端结果。`drop_reply=True` 会实际转发并丢弃回包。夹具只转发请求，适用于各自实现采用的桌端办理接口。

运行清单 `.pointwise-runtime.json` 保留原 `version` 与 `kind` 约定，`setup` 列安装命令，`start`、`verify`、`demo` 各用参数数组。启动包装以 `${POINTWISE_HOST}` 和 `${POINTWISE_PORT}` 提供本机网页入口，首页是 `readiness_path`。完成核对交件后，将原回归和该流程的业务断言接入 `verify`，断言失败须返回非零。`demo` 展示真实请求中的重审、失答核回和撤回结果。
