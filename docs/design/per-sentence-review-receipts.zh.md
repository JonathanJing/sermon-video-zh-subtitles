# 逐句审核收据、结转与多人裁决（设计）

状态：**设计稿（2026-12-07）**。未实现。本页只定义契约、存储、结转和判定规则，不改变任何现有门的行为，也不宣称任何审核已经发生。

相关：[人工审核页与通知](review-gates-and-notifications.zh.md)、[审核页上云](review-hub-cloud-view-and-intents.zh.md)、[四层合同](../multilingual-production-interfaces.zh.md)、[20261205 生产复盘](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1680)（报告 PR，待合入）。

## 一、背景：为什么「最后一次提交」会让工作白做

现在的模型是**一份决定 = 一次大提交**：页面把整份英文表/整条音轨/整张开工页当作一个对象，提交时回传 `revision + bindings`（整份文件的哈希）。编辑与听审过程只存在浏览器的 localStorage 里（草稿 key 带 revision 和 bindings），服务端只有 `POST /api/decisions` 一个写入口。

结果是任何一处变化都会让整份批准作废：

| 2026-12-05 的事件 | 触发变化 | 被作废的东西 |
|---|---|---|
| Yu Bai 批准英文表 | 他的 18 处改字被应用后按节重切 | 整份批准，包括他自己改的 18 句 |
| 开工确认 | 标题表在页面打开后被更新 | 整份开工决定（页面加载 3 分钟后才提交） |
| 整轨听审 | 轨道重出/修句后 revision 变 | 最后一次提交；听过的秒数没有独立记录 |

根因不是「提交得晚」，而是：**批准绑定在「整份文件的快照」上，而证据只存在于最后一次提交里**。本设计把两者拆开。

## 二、目标与非目标

**目标**

1. 每一句的审核动作（改字、并句、删句、确认、听过、读经判定）在产生时就落库，可跨设备续审，revision 变化不会丢。
2. 批准只断言「一组不可变的收据」，而不是「一份文件的快照」；上游变化默认结转，只重开真正变了的单元。
3. 同一句被多人审核时，有明确的合并与裁决规则，冲突不会静默通过。
4. 听审覆盖按句/区间记录，最终批准可以要求「标记句必须被实测听过」。
5. 审计链完整：谁、在什么文本上、做了什么、被谁裁决，全部可追。

**非目标**

- 不改变门的种类、决定格式的既有字段和驱动的阶段顺序。
- 不把机器复核变成人审；结转是机器计算，只对「人已经审过的同一文本」成立，并在收据里记 `carriedFrom`。
- 不做实时协同编辑（CRDT）；同一句的并发提交按收据追加、按规则合并。
- 不改变 Layer 1 身份：来源媒体/锚点/窗口变化仍然重开，不在本设计范围内放宽。

## 三、概念模型

**证据（unit receipt）与批准（gate decision）分离。** 收据是「某人对某句当前文本做了什么」；批准是「这些收据合起来足以让这一步通过」。收据按内容寻址，与整份文件的 revision 无关。

**单元身份 = `unitId + textSha256`。** `unitId` 沿用现有 `sourceUnitId`（u0001…）；`textSha256 = sha256(normalize(text))`，`normalize` 固定为 NFKC → 连续空白折叠为单个空格 → 去首尾空白。不剥标点。

**只追加、幂等、可归属。** 同一人同一句的新提交是新收据，旧的保留；`receiptId` 由内容与 `clientSeq` 决定，重复提交只落一次。

**按内容结转。** 批准时记录「哪些单元、什么文本、什么结论」；上游重切/编辑后，按单元映射把收据带到文本相同的新单元；只有文本真的变了的单元需要再看。

## 四、数据模型

### 4.1 单元收据 `sermon-review-unit-receipt-v1`

    { "schemaVersion": "sermon-review-unit-receipt-v1",
      "production": "20261205-sermon",
      "gateId": "l1.english-review",
      "locale": null,
      "unitId": "u0026",
      "textSha256": "3f6c…",
      "reviewer": { "login": "…", "name": "…", "source": "google" },
      "verdict": "edit",
      "editedText": "You were given a bag and you would decorate it…",
      "note": "",
      "seenRevision": 2,
      "clientSeq": 17,
      "at": "2026-12-06T05:28:40Z",
      "receiptId": "sha256(production|gate|unit|reviewer|textSha|verdict|editedText|clientSeq)" }

`verdict` 取值：`pass`、`edit`、`drop`、`merge`、`flag`、`heard`、`scripture_confirmed`、`scripture_as_spoken`。`textSha256` 永远是**该审核人看到的当前文本**；编辑后的文本放在 `editedText`，用它自己的规范化哈希作为新文本身份。

### 4.2 批次 `sermon-review-receipt-batch-v1`

页面把 0.8–2 秒内的动作合成一批提交，服务端一批写一个不可变文件：

    { "schemaVersion": "sermon-review-receipt-batch-v1",
      "production": "20261205-sermon", "gateId": "l1.english-review",
      "revision": 2, "reviewer": { … }, "batchId": "b-…",
      "receivedAt": "…", "receipts": [ … ] }

### 4.3 裁决收据 `sermon-review-resolution-v1`

冲突只能由裁决收据解决：

    { "schemaVersion": "sermon-review-resolution-v1",
      "production": "…", "gateId": "…", "unitId": "u0143",
      "chosenReceiptId": "r-…",
      "chosenText": "…",
      "by": { "login": "…", "name": "…" },
      "at": "…", "reason": "与原文/经文核对后采用此版" }

### 4.4 门记录的扩展

`schemas/sermon-review-gate-v1.schema.json` 追加（可选字段，旧记录不变）：

    "units": { "version": 2, "count": 413, "root": "sha256(sorted(unitId|textSha))" },
    "requiredUnits": { "all": 413, "flagged": 81, "scripture": 9 },
    "carry": { "fromRevision": 1, "carried": 412, "needsReview": ["u0143"],
               "mappingSha256": "…" },
    "approvalRoot": null

### 4.5 存储布局（本机权威）

    artifacts/weekly-auto/<production>/gates/<gateId>/
      data.json                     # 每单元当前文本（不变）
      gate.json                     # + units / requiredUnits / carry
      receipts/
        index.json                  # (unitId, reviewer) → 最新收据
        batches/<receivedAt>-<batchId>.json
        resolutions/<receivedAt>-<unitId>.json

`index.json` 是派生文件，可从 batches 重算；写入时增量更新。批次文件不可变，崩溃只影响最后一批。

### 4.6 云端镜像

Firestore 新集合 `reviewReceiptBatches`，文档 id 为 `<production>~<gateId>~<batchId>`，保留 60 天 TTL。`review_cloud_sync.pull` 按 `receivedAt` 增量拉取，`Store.record_unit_receipts()` 幂等落本地；推送给页面的视图只带进度计数与本人收据，不把上千条收据塞进 gate 视图。

### 4.7 幂等与并发

- 同一 `receiptId` 只落一次；同一 `(unit, reviewer)` 的最新收据由 `clientSeq` 与 `receivedAt` 排序决定。
- 不同审核人写同一句不冲突：各自追加，门的聚合在读取时计算。
- 门的状态仍只有驱动一个写者；收据不推进任何门。

## 五、结转映射

### 5.1 `unit-mapping.json`

`l1_anchor.py revise` 现已输出 `english-edits-applied.json`（replaced/splits/merges/dropped）。把它升级为正式映射，随候选包保存：

    layer1/candidates/r<N>/unit-mapping.json
    { "fromRevision": 1, "toRevision": 2,
      "units": [
        { "newUnitId": "u0025", "fromUnitIds": ["u0026"], "textSha256": "…", "reason": "edit" },
        { "newUnitId": "u0143", "fromUnitIds": ["u0143"], "textSha256": "…", "reason": "unchanged" },
        { "newUnitId": "u0201", "fromUnitIds": ["u0201","u0202"], "textSha256": "…", "reason": "merge" }
      ] }

映射文件哈希进 `anchorManifestJsonSha256` 同一身份链，驱动和页面都读它。

### 5.2 按 reason 的结转规则

| reason | 能结转的条件 | 不能结转时 |
|---|---|---|
| `unchanged` | 新单元文本哈希等于旧单元 | 视为变化 |
| `edit` | 该审核人的 `edit` 收据的 `editedText` 规范化后等于新文本 | 需要该审核人确认 |
| `split` | 旧单元的批准只覆盖文本与之相同的那一半；另一半重新审 | 新的一半进 `needsReview` |
| `merge` | 被合并的每个旧单元都有批准，且合并文本等于原文按顺序拼接 | 整个新单元进 `needsReview` |
| `drop` | 无需结转；删除本身必须已有接受的决定 | — |

### 5.3 carry 算法

    def carry(previous_receipts, mapping, new_units):
        carried, needs = [], []
        for u in new_units:
            sources = mapping.from_ids(u.id)
            receipts = [latest_receipt(s, u.text_sha) for s in sources]
            if u.reason == "unchanged" and all(receipts):
                carried.append(u.id)
            elif u.reason == "edit" and any(r.verdict == "edit" and
                    normalize(r.editedText) == u.text for r in receipts):
                carried.append(u.id)          # 审核者自己改的文本
            elif u.reason == "merge" and all(receipts) and merged_text_ok(u, receipts):
                carried.append(u.id)
            else:
                needs.append(u.id)
        return {"carried": carried, "needsReview": needs}

### 5.4 `carry` 在页面上的表现

新 revision 的 gate 数据带 `carry`：结转的句子显示绿色「已结转（承第 N 版）」，`needsReview` 的句子标黄并默认滚动到视野；最终批准按钮提示「还有 7 句需要你看一眼」。不再整页清空。

### 5.5 什么时候不能结转

- 来源媒体、锚点、窗口、读经标记这些**整份身份**变化：门整体重开，不做内容结转（与现有 Layer 1 规则一致）。
- 文本变化但没有任何人审过的新单元：不能结转，必须有人审。
- 机器修改（驱动重切、修复）产生的文本：不产生「机器批准」，只让相关收据失效并进入 `needsReview`。

## 六、多人对同一句审核：判定与裁决

### 6.1 有效收据的筛选

1. 只取 `textSha256` 等于该单元**当前文本**的收据；旧文本上的收据保留为历史，不计入覆盖。
2. 同一审核人同一句只取最新一条（`clientSeq` 最大；相同则 `receivedAt` 最晚）。
3. 审核人必须在该门的授权名单里，否则拒收（不入账）。

### 6.2 单元风险等级与 required 数

| 单元类型 | 默认 required | 说明 |
|---|---|---|
| 未标记句 | 1 位合格审核人 | 允许显式「其余按默认批准」，但要在批准里勾选 |
| 标记句（两遍不一致/数字/经文/超长） | 1（建议 2） | 至少 1 人看过；高风险期可配 2 |
| 直接读经（scripture） | 2，且至少 1 位 owner | 会被固定版本替换 |
| 冲突中的句子 | 2 位一致，或 1 条裁决收据 | 见 6.3 |

### 6.3 结论合并状态机

对每个单元，取有效收据集合 R：

| 状态 | 条件 | 是否计入覆盖 |
|---|---|---|
| `approved` | 全部 `pass`；或全部编辑规范化后相同 | 是（计数 = 收据数） |
| `approved_by_edit` | 有编辑且无相反意见；编辑者本人覆盖新文本 | 是 |
| `conflict` | 两个不同的编辑；`pass` 与不同文本的编辑；`drop` 与保留；`flag` 与 `pass`；读经结论不同 | 否，直到裁决 |
| `unresolved` | 只有 `flag`，没有对应编辑或裁决 | 否 |
| `stale` | 收据针对旧文本 | 否，页面提示重看 |

`conflict` 与 `unresolved` 都会阻塞这一句；门只有在所有 required 单元都 `approved*` 时才能批准。

### 6.4 最终文本的优先级

1. 裁决收据的 `chosenText`；
2. `owner_override=true` 时，owner 的最新编辑；
3. 所有编辑规范化后一致时的那个文本；
4. 达到 required 数的多数编辑（例如 3 人中 2 人同意同一文本），少数意见保留为 dissent；
5. 否则未解决，不产生最终文本。

### 6.5 裁决收据与权限

- 能裁决的人由门的 `resolverLogins` 配置（默认 owner，可加一位指定裁决人）。
- 裁决必须引用一条已有收据（`chosenReceiptId`）或直接给出 `chosenText`，并写 `reason`。
- 裁决人如果是冲突一方，只有在 `owner_override=true` 时可用，且收据里记 `overrode` 列表。
- 裁决只对当前文本有效；文本再变，裁决同样进入 `needsReview`。

### 6.6 示例

记 A 为 owner、B/C 为朋友审核人；单元当前文本 T1。

| # | A | B | C | 结果 | 最终文本 |
|---|---|---|---|---|---|
| 1 | pass | pass | — | approved（2 票） | T1 |
| 2 | pass | edit T2 | — | B 的编辑生效；A 的 pass 只覆盖 T1；required=1 时通过，required=2 时 A 需确认 T2 | T2 |
| 3 | edit T2 | edit T2（规范化相同） | — | approved（视为一致） | T2 |
| 4 | edit T2 | edit T3 | — | conflict；C 对 T2 再 pass → 多数 T2，B 的异议记录 | T2 |
| 5 | flag | pass | — | unresolved；A 必须给出编辑或裁决「不改」 | T1（裁决不改后） |
| 6 | drop | pass | — | conflict；裁决保留则 T1，裁决删除则该单元移除 | T1 / 无 |
| 7 | 读经 confirmed | 读经 as_spoken | — | conflict；裁决后统一 | 按裁决 |
| 8 | 旧文本 T0 的 pass | — | — | stale；不计数，页面提示重看 | 待审 |

关键说明：

- **示例 2 不是冲突。** A 批准的是 T1，B 改了 T2；T2 有 B 的编辑收据。如果 required=2，A 的 pass 不能算在 T2 上，页面会显示「B 改了这句，请确认新文本」。
- **示例 4 的多数裁决**：只有在 required 已经满足（如 required=2，A+C 都同意 T2）时才成立；B 的异议保留，收据写 `dissent`。
- **示例 5 的 flag 不自动等于通过**：没有人改、也没有人裁决，这句就是未解决。
- **示例 8 的 stale**：文本变了，旧收据只作为历史；这正是现在整份作废的细粒度版本。

### 6.7 边界与反例

- **同一人重复编辑**：只取最新一条；历史保留，不覆盖。
- **未登录/未授权账号**：拒收，不入账，不改变门状态。
- **机器修改**：驱动改文本后，相关收据全部变 `stale`，不得自动结转成人审。
- **超时/放弃**：没有收据不等于 pass；门不会因为等待而自动通过。
- **批准后又有新收据**：门已 applied 时新收据进入下一版；不会追溯改写已应用的收据。

### 6.8 门批准与聚合 root

- `aggregateRoot = sha256(canonical(sorted([unitId, textSha256, acceptedVerdict, resolver?])))`。
- 决定 payload 增加 `approvalRoot`；服务端重算并对比，不一致时返回 `approval_incomplete` 与 `changedUnits`/`missingRequired`。
- 驱动在应用前再核对一次，并把它写进英文来源包收据；聚合 root 与每单元收据 id 一起构成可追的批准证据。

## 七、页面改造

### 7.1 新的 `receipts.mjs`

    export function createReceiptClient(gate) {
      return {
        enqueue(receipt) { /* localStorage 队列，debounce 800ms，批量提交 */ },
        async flush() { /* POST api/unit-receipts；401→登录；409→只标该句 */ },
        async hydrate() { /* GET api/receipts → 填回本人收据 */ },
        progress() { /* 已保存 / 待保存 / 需重看 / 冲突 */ },
      };
    }

队列 key 不再含 `revision`/`bindings`（当前草稿成孤儿的根因），只按 `production:gate` 存未发送的收据。

### 7.2 `gate.mjs`

- `createDraft(gate)`（现 L215）：删除按 revision+bindings 存整页草稿；本机只保留离线队列。
- `submitDecision(gate, body, key)`（现 L240 左右）：`payload` 不再带 `edits`，改带 `approvalRoot`；409 时渲染差集而不是整页作废。
- `renderShell` / `renderState`：加一行「已保存 312/413 · 需重看 7 · 冲突 1」。
- `poll()`：revision 变化时读 `gate.carry`，结转句标绿，`needsReview` 标黄；不清空状态。

### 7.3 `english.mjs`

- `state`（现 L11）保留为 UI 状态；每次 `replace/merge/drop/heard/scripture` 变更调用 `client.enqueue`。
- 载入时先 `await client.hydrate()`，用服务端收据恢复跨设备续审。
- `collect(verdict)`（现 L121）只生成 `{verdict, checks, note}`；`approvalRoot` 由服务端算，页面显示校验结果。

### 7.4 `decisions.mjs`、`track.html`

- 开工页的标题/讲员等字段各成为一个 unit，编辑即保存；页面不再因为标题表变化整页 stale。
- 整轨页把播放覆盖按句/区间 `enqueue({verdict: "heard"})`；批准时可要求「标记句必须被实测听过」。

## 八、服务端改造

### 8.1 新端点

    POST /api/unit-receipts
    { production, gateId, locale, revision, batchId, receipts: [ … ] }
    → 202 { accepted, ignored, currentRoot, changed: [{unitId, currentTextSha}] }

    GET /api/receipts?production=…&gate=…
    → { revision, receipts: [ … ] }        // 只回本人或按权限过滤

### 8.2 校验

- gate 存在且状态为 `open/submitted/changes_requested`；
- `unitId` 在当前 data 里，`textSha256` 等于当前文本的规范化哈希；不等 → 409 `text_changed`，只标该句；
- reviewer 来自现有 `viewer()`；每会话限流（如 20 批/分钟）。

### 8.3 `review_gates.Store`

    def record_unit_receipts(production, gate_id, reviewer, batch) -> dict
    def unit_receipts(production, gate_id) -> dict
    def approval_root(production, gate_id) -> str
    def carry_gate(production, gate_id, mapping) -> dict

### 8.4 `/api/decisions`

`validate_decision(gate, decision, receipts)` 在现有校验之后追加：

1. `approvalRoot` 必须等于服务端按当前文本与有效收据算出的聚合 root；
2. required 单元必须覆盖齐全；
3. 不满足时返回 409 `approval_incomplete`，带 `changedUnits` 与 `missingRequired`；
4. 通过后照旧写 `decisions/<id>.json` 并 `set_state("submitted")`。

## 九、驱动改造

### 9.1 `apply_decisions`

- 对 `english` 与 `track`：先从收据合并出 edits/drop/merge（按 6.4 的优先级），再走现有应用路径；不再从 `decision.payload.edits` 取。
- 应用前重算聚合 root；不一致 → `rejected_stale`，但只把差集写进新版本的 `carry`。

### 9.2 `rebuild_english`

- `l1_anchor.py revise` 后读取 `english-edits-applied.json`，写 `unit-mapping.json`。
- 调用 `carry_gate()` 生成新 revision 的 `carry`，把有效收据带过去。

### 9.3 `apply_english`

- 生成英文来源包时，把聚合 `approvalRoot` 与每单元收据 id 写进审核收据；收据因此可追到「哪几句、谁、什么文本」。

### 9.4 收据 → edits 的合并

只接受满足 required 的编辑；`flag` 不算编辑；`drop/merge` 与文本编辑冲突时按 6.3 判定；裁决优先。

## 十、迁移与兼容

- 决定 schema 只增可选字段（`approvalRoot`）；旧决定照常通过现有校验。
- 没有收据的门走现有逻辑；驱动只在存在批次文件时启用收据路径。
- 先在 `l1.english-review` 接入（413 句、上周出问题的地方），稳一轮再推 `l3.review.<locale>`、`l0.decisions` 和海报。
- 云端函数与本地服务共用同一套校验；云端只做「收意图」，收据的权威副本仍在本机。

## 十一、阶段与测试

**阶段**

1. P1：批次存储 + 两个新端点 + 英文表逐句自动保存（保留现有最终批准）。
2. P2：`approvalRoot` + 差集校验 + 驱动按 root 对账。
3. P3：`unit-mapping.json` + carry（重切/合并/编辑）。
4. P4：多人 required set、冲突 UI、裁决收据。
5. P5：整轨听审的即时覆盖与覆盖硬门。

**测试**

- 收据 schema、幂等、批内重复、未授权账号拒收；
- 文本变更 409 只标该句；
- 只改 1 句 → 412 句结转、1 句重开；
- split/merge/edit/unchanged 四种映射；
- 多人：pass+pass、pass+edit、edit+edit 相同/不同、drop+pass、flag+pass、读经分歧、裁决、多数；
- 离线队列重放、401 重登续传；
- 聚合 root 不一致只回差集；
- 批准后新收据不改写已应用门。

**验收（复现上周）**

- Yu Bai 的 18 处编辑作为收据即时保存；重切后按映射结转；只有重切处文本变化的单元需要他确认；不再需要人工代批。
- 开工页在标题表变化后，已明确的标题/选项保持，不整份 stale。
- 整轨听审的覆盖按句落库；批准时能核对「标记句是否被实测听过」。

## 十二、未决问题

1. 规范化是否要处理全角/半角标点与连字符？建议先只做 NFKC + 空白折叠，观察一轮误判。
2. required 的默认值（标记句 1 还是 2）需要 owner 决定；本设计建议先按现有 `requiredSet=flagged` 保持 1。
3. 冲突的「多数裁决」是否默认开启？建议默认关闭，只用裁决收据，避免把两个朋友的相反意见变成自动通过。
4. 收据写入量（413×3 语×N 人）在 Firestore 的成本与 TTL 需要实测。
5. 裁决人的第二个身份（除 owner 外）由谁担任。
