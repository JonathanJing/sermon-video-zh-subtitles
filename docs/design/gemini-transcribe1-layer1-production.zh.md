# Gemini Transcribe 1 单模型生产 Layer 1

2026-12-11 · **周更可选路线已实现，两期实录已测，待新样本验证与人工听审**。基于 [PR #1715](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1715) 的[完整报告](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/206fcc7f5afb6eac7937e8cbe093357ff8d93708/docs/reports/runs/20261211-gemini-transcribe1-test-suite/INDEX.md)和[摘要](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/206fcc7f5afb6eac7937e8cbe093357ff8d93708/docs/reports/runs/20261211-gemini-transcribe1-test-suite/summary.json)，对照 `dev@591703f11` 的[周更驱动](../../tools/ops/weekly_auto.py)。

**先支持单讲员英文证道，每期一次整段转写，沿用一次英文表审核。** 同一响应提供逐字文本、标点和词时间。本地只做确定性的字符映射、断句、声学测量、经文匹配和校验。Layer 1 不调用第二个 ASR、对齐模型、模型裁判或清稿模型，失败也不自动换模型。Layer 2 以后的模型与人审规则不变。

首版作为新一期可选路线。先用现有响应修好词表和时间轴，再验证人审和三语交接。保留现行默认值和所有旧运行。**是否切换取决于从接收音频到英文批准的总时间、漏错和切音情况**。只算生成草稿的速度会漏掉最费时的人工工作。

## 当前实现与启用条件

已接入 [周更驱动](../../tools/ops/weekly_auto.py) 的单讲员整段路线。[周更配置](../../config/weekly-sermon-auto.json)已为 Gemini 指定 `languageCodes=["en-US"]`。既有默认路线、已冻结运行和生产机部署未改。下文 §1 保留旧演练基线，§2–5 记录设计及尚待验证的目标。本节说明实际行为。

- [上传和转写](../../packages/production/src/tongxing_production/source/gemini_transport.py)一次发送来源 WAV，使用同一份响应取原稿和词时间。周更选择此路线会跳过旧文本遍、提示词、MP3、第二路识别和强制对齐，既有路线的参数仍留给旧运行。凭据只由 Google 客户端从指定文件读取。模型元数据、上传状态和项目账本均在派发之前检查。本次在隔离实验目录中授权派发了两期，每期一次。
- [词表和边界](../../packages/production/src/tongxing_production/source/gemini_layer1.py)在每段内核对原文字符、标点和词时间。保留原偏移，在末词内找到持续静音时一般留 80 ms 余量，擦音和明确停声的例外见下文。声音跨过末词时只能向未归属间隙延长，通常最多 300 ms，距下一个有效词至少 40 ms。短于或等于 240 ms 的词若有持续声和额外 150 ms 安静区间，允许延长至多 600 ms。跨句连读和明显起音错误按下文第二版规则处理。预判延长后超过 12 秒的句子，寻找从句或停顿再切，找不到则保留并标记。大幅裁剪、延长、起音等会显示在英文审核页。没有静音检测能替代听审。
- 人审支持可唯一映射的一对一订正、整行排除和在词界重分组。改变分组、句末状态或边界提示会触发复审。插词、词内拆分、需要猜时间的订正不能批准，人工时间编辑器尚未实现。审核回放文件不能替代周更收据。只有真实的开工和英文批准都生效、媒体及证据仍匹配，才可用批准包初始化三语运行。
- 已用模拟 Google 响应、合成音频和测试决定跑通真实 SFA 三语初始化与预检。英文对照读取端核验原生词表以及请求、响应哈希，拒绝回放包。正式四层通用 schema 的迁移、真实计费、线上发布与设备听审均未验证。

### 周更配置

在隔离的周更配置副本中，把以下字段并入 `transcription`，保留其他配置。驱动用全局参数 `--config` 指向该副本。为同一运行的启动、继续、审核应用和对账使用同一配置、代码及工作根。以下示例主动关闭上传和付费，零预算也会被拒绝。

```json
{
  "route": "gemini-transcribe-1",
  "gemini": {
    "projectAlias": "replace-project",
    "credentialVersion": "replace-version",
    "authorizationId": "replace-authorization",
    "uploadAuthorized": false,
    "paidTranscriptionAuthorized": false,
    "perRequestCapUsd": 0,
    "weeklyCapUsd": 0,
    "languageCodes": ["en-US"],
    "customVocabulary": []
  }
}
```

1. 部署机在 `~/Library/Application Support/org.sermonvideo.weekly-auto/local.json` 单独配置 `geminiEnvFile`。该文件中只认一条 `GOOGLE_API_KEY`。先核实实际结算项目、数据条款、配额及整段来源的上传与付费授权。别名不证明项目归属。周更打开开工页后即可派发，`--rehearsal` 也可能付费，不能用它做离线测试。
2. 只有授权覆盖的项目和来源才能填写真实非密别名、两个授权开关和美元上限。按模型上限预留每次 **3.2768 美元**，须同时满足单次及当周剩余额度。这是预留上限，实际用量另记估算。每个项目固定一个别名及账本根，不能通过改名或切目录绕开未决请求。每周 50 美元的 OpenAI 授权不适用于 Google。
3. 新运行冻结路线和设置哈希。新周更的 Gemini 配置采用 `en-US` 和空词表。旧自动语言实验保留供对照。未完成录音核对前不要更改默认值。旧运行不切路线。仅在批准前可用 `rebuild-english` 从已有响应重建，已核准的来源包不原地替换。
4. 出现通信超时或费用未知时，先查同一工作根的 `artifacts/weekly-auto/budget/google/<projectAlias>/ledger.json`及该期 `layer1/gemini.request.json`。有已落盘响应时优先恢复。否则确认实际扣费后再用驱动的 `reconcile --production <本期> --entry-id <requestSha256> --outcome charged` 或 `not_charged`。已扣费且响应遗失不会自动重买。清理为 `expiry_pending` 时另行核实文件到期。

### 两期整篇实测和第四版规则

[测试报告 PR #1719](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1719) · [脱敏摘要](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/cf3d05b57904e0d020fe1424f10e9ab678444615/docs/reports/runs/20261211-gemini-weekly-series/report/summary.json)

每期仅用一次 `gemini-transcribe-1` 的完整 en-US 响应生成候选。先用 11 月 29 日校准并冻结 v3，再测 12 月 6 日。后者的首次独立验证仍为 87.20%，一处改善，一处退化。随后只读两份缓存迭代出 v4。**两期现在都是开发样本，v4 尚未在第三期新录音上盲测。** 默认生产路线保持不变。

| 指标 | 11 月 29 日 | 12 月 6 日 |
|---|---:|---:|
| 原生句尾在 ±200 ms 内 | 79/170 | 148/289 |
| 第二版固定句尾 | 151/170（88.82%） | 252/289（87.20%） |
| 冻结第三版 | 162/170 | 252/289 |
| 第四版固定句尾 | **162/170（95.29%）** | **275/289（95.16%）** |
| 第四版句尾绝对偏差 P95 | 166.75 ms | 199.20 ms |
| 第四版固定句首 | 165/171 | 275/286 |
| 同一录音仅末词通过筛选的补充组 | 53/59 | 30/33 |
| 去掉分块边缘保护的可比句尾 | 273/293（93.17%） | 344/369（93.22%） |
| 断句命中 / 已审句尾，命中 / 候选句尾 | 301/340，301/386 | 373/413，373/484 |
| 生产归一化 WER | 2.20% | 1.67% |
| 词数，最长句 | 5,164，11.80 秒 | 5,828，11.84 秒 |

参照为同一录音的已审英文和既有 WhisperX 词时间。人审包括默认接受及编辑，模型时间只用于离线评估。时间主组沿用两端可映射且均通过 750 ms 分块保护的口径，要求同一完整末词也是句尾。冻结 v2 的词 ID，丢失算失败，新断句不能抵扣。v4 的主组、补充组均未丢失或新增超差。将历史对齐后改名的首尾词全部排除，12 月 6 日为 274/287，原分母仍单列。断句比较使用批准英文，未映射也计入分母。11 月 8 日另用 MFA 回归，最初 193 个仍有 187 个达标，补充组 85/87。

[第四版边界规则](../../packages/production/src/tongxing_production/source/gemini_word_edges.py)保留原始词、标点和偏移。超过 12 秒且普通标点和停顿均不足时，才尝试被下一起音遮蔽的至少 400 ms 停顿。弱尾和孤立音要检查持续静音、跨界连续性及频谱。强擦音需要词尾拼写和高频证据同时支持，才把衰减后余量缩至 10 ms。完全停声后紧接强起音的情况留 40 ms。两类都带复听提示。延长遇到持续非语音背景时复核局部频谱，不跨过下一词。

固定主组仍有 8、14 个超差。两期各有 1、3 处至少 2 秒的有声空档，可能涉及时间挤压、现场声或缺词。不要用长延音填满。审核页先看长有声空档，再听超差及短余量的擦音。11 月 29 日中间版达到过 164/170，合成信号发现孤立尾音可能被切掉，保留保护后采用 162/170。新候选未经人工批准。下一期应先记录冻结 v4 的结果，再在原缓存上调整。

#### 逐期离线回放

[回放工具](../../experiments/gemini-transcribe1-ab/audit_weekly.py)依赖本地周更的已审来源包、原片、WAV、历史对齐和已授权请求的三份 `gemini.*.json` 收据及响应。使用下方同一虚拟环境和 rapidfuzz 依赖。输入和新的输出目录均位于本机 `artifacts/`。以下示例使用本次留存的 v2、v3 清单。新一期把 `--before` 换成修改前在同一响应上建立的清单，可省略 `--first-pass`。脚本不联网。

```sh
exp=experiments/gemini-transcribe1-ab
sources=artifacts/worktrees/weekly-auto/artifacts/sentence-first-agent
trial=artifacts/gemini-weekly-series-20261211
replay_sermon() {
  run="$trial/$1"
  .venv/bin/python "$exp/audit_weekly.py" \
    --source-run "$sources/$2-sermon-source" --capture "$run/capture" \
    --before "$run/before/anchor-manifest.json" \
    --first-pass "$run/v3/anchor-manifest.json" --out "$run/recheck"
}
replay_sermon 2026-11-29 20261128
# 核对本期 summary.json、candidate/试听.html 和规则哈希后再测下一期。
replay_sermon 2026-12-06 20261205
```

录音日期使用周日，来源文件夹使用前一天的开工日期。新输出只供复核。历史生产目录保持只读，正式周更仍按原有批准和恢复流程执行。

### 复现 11 月 8 日离线检查

依赖仓库虚拟环境、[实验的 rapidfuzz](../../experiments/gemini-transcribe1-ab/README.zh.md)、同一录音、旧演练、人工批准表及既有 MFA 参照。选择新的输出目录。在仓库根目录运行以下命令。去掉 `-pinned` 可测自动语言，须同时更换输出目录。

```sh
src=artifacts/sentence-first-agent/20261108-sermon-source
exp=experiments/gemini-transcribe1-ab
out=artifacts/gemini-layer1-check-en-US
.venv/bin/python "$exp/replay_layer1.py" \
  --result artifacts/gemini-transcribe1-ab/episode-11-08-pinned/result.json \
  --audio "$src/media/sermon-16k.wav" --reference "$src/layer1/english-source.json" \
  --out "$out/candidate"
.venv/bin/python "$exp/audit_layer1.py" --candidate "$out/candidate" --out "$out/audit"
.venv/bin/python "$exp/listen_layer1.py" --candidate "$out/candidate" --audit "$out/audit"
```

`candidate/试听.html` 可筛选重点句、英文差异、时间异常和无提示抽样，精确切片和前后各一秒的原声均在本机。页面不提交决定。英文全文、听审材料和诊断文件只保存在忽略目录中。

| 11 月 8 日回放 | 自动语言 | en-US |
|---|---:|---:|
| Gemini 词条 / 导出句数 | 6,205 / 480 | 6,207 / 478 |
| 归一化 WER，参照为已编辑的批准稿 | 2.7093% | 2.5470% |
| 句尾与批准表相同 / 批准表全部句尾 | 411 / 460 | 412 / 460 |
| 可比句首在 ±200 ms 内 | 180 / 185 | 179 / 185 |
| 可比句尾在 ±200 ms 内，原始 → 修正 | 96 → 163 / 192 | 100 → 168 / 193 |
| 修正后句尾绝对偏差 P50 / P95 | 40 / 320 ms | 40 / 308 ms |
| 早 / 晚超过 200 ms | 6 / 23 | 5 / 20 |

第一版的两组各保留 36 个问号，最长 11.70 秒。958 个切片与母带的指定采样区间逐个相同，只能证明切片按指定时间生成。en-US 有 354 行带至少一项提示，优先复听 u0176 的重复数字、u0281 的否定和 u0425 的章号及问句边界。指标来自同一篇调参材料，MFA 只作评估参照，193 个可比句尾不代表全部 478 句。**仍未达到 95% 的试行目标**。双人样本的自动和固定语言响应各有 7 和 14 个零时长词，两个都被拒绝。

### en-US 句尾复核与第二版规则

2026-12-11 已选择 `en-US`。本节基于 [第一版报告 #1717](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1717) 的同一条录音、同一份冻结返回，替代第一版的时间轴试验结论。生产派生过程只读 Gemini 原始词表和同源 WAV。旧 MFA 和英文批准表仅供离线评估，不进入生成器。规则版本为 `gemini-verbatim-clauses-v2`。

| 验收项 | 第一版 | 第二版 |
|---|---:|---:|
| 原有 193 个句尾在 ±200 ms 内 | 168（87.05%） | **187（96.89%）** |
| 固定句尾绝对偏差 P50 / P95 | 40 / 308 ms | 30 / 160 ms |
| 固定句尾过早 / 过晚 | 5 / 20 | 0 / 6 |
| 固定 185 个句首在 ±200 ms 内 | 179（96.76%） | 182（98.38%） |
| 同录音额外 87 个可比末词 | 76（87.36%） | 82（94.25%） |
| 两组合计，按 280 个不重复末词 | 244（87.14%） | 270（96.43%） |
| 断句命中批准稿 / 全部批准句尾 | 412 / 460 | 417 / 460 |
| 断句命中批准稿 / 全部候选句尾 | 412 / 478 | 417 / 484 |
| 带提示的审核行 | 354 / 478 | 384 / 484 |

原来达标的句首和句尾均未掉出容差。按新断句独立重算，可比句尾变为 195 个，189 个达标。上表按原末词 ID 固定比较，不把新增的两个算进提升。主组要求批准单元两端均能映射且通过 MFA 分块边缘保护，补充组只要求末词满足条件，排除主组。两组来自同一篇，不能外推到新讲员。补充组曾达到 83/87，加入短促尾音保护后保留一处约 30 ms 的孤立声音，降至 82/87。优先复听该处，再判断是否可裁。

**25 个超差句尾的处理**。只用 10 ms 级音量、低频能量与相邻采样差分，不使用词名单、样本编号、参照时间或额外模型。见 [词边界规则](../../packages/production/src/tongxing_production/source/gemini_word_edges.py)。

| 观察与处置 | 进入容差 | 第一版句号 |
|---|---:|---|
| 末词后有疑似换气的宽带噪声。要求能量回落、低频不足、无新元音，保护强擦音，保留 90 ms | 10 | 0052、0056、0082、0114、0211、0230、0270、0286、0416、0466 |
| 弱声衰减后有持续静音，局部阈值确认并保留 80 ms | 4 | 0122、0253、0260、0385 |
| 很短的原词后仍有音节、辅音或释放声。有足够空隙和明确的结束才允许补齐 | 4 | 0091、0174、0217、0285 |
| 原偏移把尾音划入下一词。持续声、至少 200 ms 停顿和新起音同时成立才联动改两侧 | 1 | 0254 |
| 证据冲突或可能损失尾音。维持当前切点，听审待定 | 0 | 0010、0019、0025、0119、0366、0453 |

**剩余 6 个均偏晚**。原 0010 和 0025（新 0010、0026）是按字母读的缩写，分别晚 560、1,270 ms，后者的参照末端甚至早于 Gemini 末词起点。原 0019（新 0020）晚 460 ms，人名后短暂停顿又出现持续强声。原 0119 和 0366（新 0121、0370）分别晚 220、230 ms，弱尾或短促释放音不宜直接裁掉。原 0453（新 0459）晚 270 ms，下一句起音可能进入上一词。上述归因来自波形和词表，需听原声确认。

**断句**。新增 6 处有标点和可测停顿的从句切分，5 处与批准稿一致。并列句要求主语线索和至少 200 ms 停顿，其他重启至少 600 ms，保护章节数字和短句。断句召回从 89.57% 到 90.65%，精确率从 86.19% 到 86.16%，没有达到 95%。本次 95% 目标只对应时间偏差。6,207 个原词与 36 个问号均保留，归一化 WER 仍为 2.547%。全篇 484 句，最长 11.70 秒。新表中的原语义复听位置为 u0179、u0285、u0430。

**复现对照**。先按上节生成新候选和试听页。第一版目录须保留原始 `anchor-manifest.json` 和 `slices/`。比较工具核对同源录音与同一份返回、逐词 ID、原字符串和原时间。任一旧端点失配会阻止生成成功报告。私有对照页可依次听旧切片、新切片和新句前后文。

```sh
.venv/bin/python "$exp/compare_layer1_edges.py" \
  --before artifacts/gemini-l1-20261211/final/en-US --after "$out/candidate" \
  --out "$out/compare"
```

## 1. 演练离生产还有多远

[演练](../reports/runs/20261211-gemini-l1-rehearsal/INDEX.md)用 2,147.051 秒的 11 月 8 日录音，上传及转写 16.09 秒，构表 0.70 秒。复核既有响应、句表和对齐参照后，有三个问题必须先处理。

| 观察 | 影响 | 处理 |
|---|---|---|
| 原始响应有 6,205 个带时间戳的词，句表引用 6,208 次 | [演练切句器](../../experiments/gemini-transcribe1-ab/gemini_layer1.py)在缩写内部切句，375/376、413/414、415/416 三对句子分别重叠 400、570、500 ms | 词 ID 只能归属一个单元，只能在两个词条之间切句 |
| 474 句均未保留句末标点，原稿中的 36 个问号全部丢失。8 句超过 12 秒，最长 20.74 秒 | 影响问句翻译、语气和配音节奏 | 从原文按字符范围取句，保存引号、问号等标点，复用周更长句规则 |
| 261 句的末词晚于句尾，另 1 句的句尾晚于末词 | 只改行尾，按节重切、改字或重新取词时会恢复旧时间。50 句从末词起点到切点只有 80 ms | 让修正后的首末词决定句界，同步重算停顿，再切片 |

**裁掉停顿有用，但可能切掉尾音。** 以 MFA 作为模型参照，对同一批 191 个句尾统计有符号偏差。负值表示比参照早结束。

| 11 月 8 日同一末词 | 绝对误差 P50 / P95 | 在 ±200 ms 内 | 提前超过 200 ms | 延后超过 200 ms |
|---|---:|---:|---:|---:|
| Gemini 原始词尾 | 200 / 1,005 ms | 96 / 191 | 16 | 79 |
| 演练的 10 ms 能量裁剪后 | 80 / 415 ms | 147 / 191 | 30 | 14 |

复核方法沿用[四方对照](../../experiments/gemini-transcribe1-ab/three_way_gemini.py)的词映射和 MFA 分块边缘 0.75 秒保护。206 个双端可比批准单元中，只取末词规范化 token 完全相同、能唯一定位到演练句末的 191 个。用毫秒计算 `候选结束 − MFA 结束`。PR 中 0.993 秒是 206 个单元的原始 P95。此处的 415 ms 只代表上述子集，是否真有截音须听原声。

### 语言、断句和费用

下表复用[两期 A/B](../gemini-transcribe1-layer1-ab.zh.md)的四份响应。按[原断句算法](../../experiments/gemini-transcribe1-ab/sentence_breaks.py)将标点句尾映射到人工单元末词，**未映射也计入分母**。这衡量能直接对上多少边界。PR 的精确率和召回率只在可映射位置上计算。

| 音频 | 语言提示 | 归一化 WER | 命中 / 全部预测句尾 | 命中 / 全部批准句尾 | 原始零时长词 |
|---|---|---:|---:|---:|---:|
| 单讲员 11-08 | 自动 | 2.709% | 408 / 474 | 408 / 460 | 0 |
| 单讲员 11-08 | en-US | **2.547%** | 410 / 471 | 410 / 460 | 0 |
| 双人 12-02 | 自动 | **7.621%** | 453 / 590 | 453 / 582 | 7 |
| 双人 12-02 | en-US | 8.135% | 449 / 605 | 449 / 582 | 14 |

建议已知美式英语单讲员先用 `en-US`。语言自动识别和固定 en-US 的同源对照只有一期单口。双人播客另行验证，不能套用。人工稿经过编辑且来自既有转写，WER 同时包含口语取舍和识别差异，评审时需分开记专名、否定、经文数字、漏句和口头语。

**费用要按实际音频分钟和用量算。** 12 月 5 日的[历史报告](../reports/runs/20261205-sermon/RETROSPECTIVE.md)和 PR 引用了 $1.96。原用量中两遍各覆盖 1,951.061 秒，9 次文本调用是分块。按当时每遍 $0.006/分钟推算，合计约 **$0.3902**，与当周本机账本估算一致。按[当前配置](../../config/weekly-sermon-auto.json)单次文本遍 $0.0045/分钟，同一条 2,147.051 秒音频约 **$0.1610**，Gemini 自动语言按用量约 **$0.1256**，差约 **$0.035/期**。这些是估算，未核对发票，未计本地算力。PR 的 396 秒包含外推，不能把 23.6 倍当成两条生产路线的实测加速比。

## 2. 请求和生产设置

### 从实验转到周更前的检查

| 检查项 | 现状 | 建议配置或动作 |
|---|---|---|
| 访问模型 | 主检出的实验凭据读取模型元数据返回 HTTP 200，支持 `generateContent` 和 `countTokens` | 生产进程在自己的启动环境重复只读预检，核对预期项目、版本和调用方法 |
| 周更进程 | [周更安装](../weekly-auto-production.zh.md)使用独立 worktree，现有 `envFile` 供 OpenAI 启动器使用 | 建议在生产机 `local.json` 单列 `geminiEnvFile` 和项目别名。只加载指定变量，不读取整个开发环境 |
| 付费及上传 | 现有长期授权限定 OpenAI，实验调用不能自动扩展成周更授权 | 明确允许的录音来源、Google 项目、单次和周预算。先检查身份和预算，再上传 |
| 模型与音频 | 现行默认是 `gpt-transcribe` 与 Cohere | 新路线必须整体选用 Gemini，拒绝与旧的文本遍、强制对齐或机器裁判混配。每期最多一个在途转写，未知结果禁止重发 |
| 质量 | 演练页尚无正式批准 | 优先修词映射、尾音和人工修订。自定义词表等后续优化不能替代结构检查 |

### 单讲员请求

采用[官方 generateContent 接口](https://ai.google.dev/gemini-api/docs/transcribe?generate-content=true)及 [v1beta 字段定义](https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta)。首次上线前先验证以下请求。它是提议的 HTTP 请求体，不能直接粘到周更配置中。

`POST /v1beta/models/gemini-transcribe-1:generateContent`

```json
{
  "contents": [{
    "role": "user",
    "parts": [{"fileData": {"mimeType": "audio/wav", "fileUri": "<ACTIVE 文件的 URI>"}}]
  }],
  "generationConfig": {
    "temperature": 0,
    "audioTranscriptionConfig": {
      "mode": "VERBATIM",
      "languageCodes": ["en-US"],
      "wordTimestamp": true,
      "diarization": false
    }
  }
}
```

- **媒体**。核验来源 ID、URL、日期、原媒体 SHA-256、时长及本次允许上传的范围。只上传相应的 16 kHz 单声道 PCM WAV，另外记录 WAV 哈希、采样数及相对原片的偏移。词时间以窗口起点为零，切原片时只加一次偏移。原始整片与片段不能共用缓存。周更现用整段媒体，英文表仍需确认范围。
- **参数**。沿用实验的温度和纯音频输入。逐字模式支持词时间，`SMART` 与词时间互斥，`sourceText` 只用于 SMART 编辑，不能拿来对齐人工稿。省略文本提示和 JSON mode。不要套用 Interactions API 的字段。按[模型限制](https://ai.google.dev/gemini-api/docs/models/gemini-transcribe-1)，词时间最长 8 小时，说话人区分最长 15 分钟、最多 8 人，不能给 38 分钟双人录音直接打开。
- **词表**。优先复用已有的无词表基准。下一项值得付费验证的是 `audioTranscriptionConfig.customVocabulary`，从当周已核实的讲员、堂点、讲题、书卷、人地名和[系列表](../series-terminology.zh.md)提取少量易错英文词组。去重、固定排序并绑定清单哈希和来源版本，官方上限 1,000 项。避免整段经文、常见词和未经核实的拼法。统计纠正数和误引入数，不能让词表直接改写逐字稿。
- **凭据与数据**。生产驱动显式指定该项目的凭据来源，仅让请求子进程读取指定的 `GOOGLE_API_KEY`，只用请求头传入。检查 [API 限制](https://ai.google.dev/gemini-api/docs/api-key)、[计费关联和数据条款](https://ai.google.dev/gemini-api/terms#paid-services)、[项目配额](https://ai.google.dev/gemini-api/docs/rate-limits#gemini-transcribe-1)及录音向 Google 传输的授权。模型可见和 `serviceTier=standard` 都不能证明结算项目。仅记录非密项目别名和凭据版本，禁止输出密钥、文件 URI 或原始响应正文。
- **预算**。现有每周 $50 授权限定 OpenAI。新增 Google 的项目、授权范围、单次与每周上限，未配置则只允许读已有证据。按可接受的输入和输出 token 上界预留，不能用平均每分钟费用作硬上限。若不能确认请求级输出上限有效，按模型上限 262,144 预留输出部分。按[费率](https://ai.google.dev/gemini-api/docs/models/gemini-transcribe-1#pricing)和返回的音频输入、文本输出用量分列估算，保留其他模态计数和未定费用，缺用量待对账。按实际派发日的太平洋时间 ISO 周记账。
- **文件生命周期**。检查 [Files API](https://ai.google.dev/gemini-api/docs/files) 单文件 2 GB、项目 20 GB 限制。等到 `ACTIVE` 再转写。收到结果并安全持久化后删除本次远端文件并记录结果。失败清理单列跟进，服务默认保留 48 小时，不能因清理失败重发转写。

## 3. 一份响应如何变成可批准的英文表

保留[文本、断句、时间轴三项独立检查](../layer1-three-layer-decoupling.zh.md)。只有模型提供的词时间是原始证据。修正、人工编辑和切片各有自己的记录。

### 3.1 文本与词 ID

1. 一个候选、模型身份符合、`finishReason=STOP`、有完整音频转写和词表，才能构表。逐段读取 `candidates[0].content.parts[].audioTranscription.{text,words}`。核对同段外层 `text`（如有），保留原始 UTF-8 文本和返回版本。缺偏移不能像[实验解析器](../../experiments/gemini-transcribe1-ab/gemini_asr.py)那样默认填 0。解析完整精度，用样本序号比较时间，导出毫秒后再验一次。
2. 为每个带时间戳的词分配不可变的 `(responseSha256, partIndex, wordIndex)`，保存原词和起止。四份缓存共 41 个 part，逐段比较 NFC 规范化且仅去空白后的原文与拼接词串，**41/41 相等，含标点**。直接按字符位置双向映射并保留原文空白。按词切、按原文取字，能同时防止缩写被拆和问号丢失。遇到不等或歧义时保留原片段，标明缺口交人工处理，不得因匹配失败而丢词。
3. 保留口头语、重复、自我修正和否定。生成专名、数字、经文、重复、异常语速、长段有声无词、首尾遗漏等检查项。自动语言标签仅作提示。不得据此删句，也不能把同一响应的两种表示当作两次独立识别。

### 3.2 断句与时间修正

- **先量停顿**。在上传的同一 WAV 上按 10 ms 帧测能量，结合局部噪声、持续静音与前后词定位可用停顿。不要把相邻词的时间戳几乎无缝相接视为一直在说话。噪声、掌声、音乐或软尾音无法分清时保留原边界并标记。检测有声却没有词的区间时要包含窗口头尾，`STOP` 不能证明完整性。
- **选切点**。以原始词条中的标点为候选，跨 part 连续处理。复用 [l1_anchor.py](../../experiments/sentence-first-agent/l1_anchor.py) 的称谓、首字母、经卷缩写和长句规则，补小数、章节号、引号及真实独词问答。超过 12 秒时优先选从句标点和实测停顿，长句拆分两边至少两词。没有可靠切点就标给人看。保留每个切点的理由。
- **修正末词**。首版可对比原始、演练和保守三种规则。保守方案只在末词内找到可信的语音到静音过渡、静音持续至少 150 ms 时提出前移，保留约 80 ms 尾音余量。碰到极短末词、无声帧、跨前词、位移超过 300 ms 或触及相邻语音时给出原始与建议边界，交审核者听前后文确认。以上是待校准试值，不能把末词强裁到固定长度。首词也检查晚起、吞音。不要用静音中点覆盖原词证据。
- **统一导出**。原始词不变，另存有效词表和每次修正前后值、规则版本、原因。有效词全部在窗口内、时长为正、顺序单调、相邻不重叠，单元首尾等于首末有效词，停顿等于下一句起点减本句终点。先查重叠再写停顿。每个原词恰好覆盖一次，人工删改必须另有可追溯处置。结构错误阻止批准。英文审核听精确片段，可另听上下文。下游[切片](../../experiments/sentence-first-agent/slice_sentences.py)可按现行 0.25 秒余量夹到相邻句与窗口以内，余量不写回锚点。

### 3.3 人工改字、经文重切与批准

Gemini 的一次响应没有对任意修订稿重新做强制对齐的接口。**改后如何定位到原声**是生产接入的关键。

| 审核动作 | 处理方式 |
|---|---|
| 大小写、标点、可确认的一对一拼写订正 | 保存原词到修订词的映射和审核决定。沿用原声区间，但标明时间来自原词。标点影响断句时重算受影响单元 |
| 拆句、并句、按经节重切 | 仅在已有词界操作，重建受影响单元和相邻停顿、读经标记、风险项和切片，保留前后 ID 对照。按[读经流程](l1-scripture-alignment.zh.md)展示新版 |
| 漏词补录、非一对一替换、删词、同词重复导致定位不唯一 | 记录被排除的原词和原因。补入或重分的词需人工听原声标出有效区间并绑定证据，工具未支持时阻止该版批准。禁止均摊时间、沿用旧词表或自动调用其他模型 |
| 拖动边界、风险证据改变或重新分组 | 校验新边界与词序，重新生成受影响行和邻句。沿用周更 0.3 秒位移复审阈值，新增未解决的内容或定位问题不能靠阈值放过。只继承内容、时间和风险证据仍有效的审核意见 |

保留 `l0.decisions` 和 `l1.english-review`。页面如实显示「Gemini Transcribe 1 逐字稿及原生词时间，已做本地边界检查，无第二路识别核对」，区分提示和阻断。保留未逐句浏览也能批准的既有决定，单独记已听、改过、默认通过和未听风险项。不能把整表批准记成全部听过。

候选始终 `humanApproval=false`、`translationEligible=false`。绑定窗口及四项检查（来源身份、英文完整性、词时间、句界与停顿）、审核者、决定版本、展示清单和应用修改后的清单哈希。仅真实审核通过且无未解决阻断项可写 `ready_for_translation`。旧演练不能改标为批准。两门都已应用后才能向三语交接。

## 4. 周更接线与恢复

建议新增互斥配置 `transcription.route=gemini-transcribe-1`，在创建新一期任务时冻结。旧运行继续按原配置和证据恢复。Google 新逻辑放在 [production/source](../../packages/production/src/tongxing_production/source/) 内，由周更驱动调用。以下为拟改位置。

| 位置 | 必须改的行为 |
|---|---|
| [weekly_auto.py](../../tools/ops/weekly_auto.py) 的 `stage_source_derive`、`stage_l1_prompt`、`stage_l1_transcribe` | 分流在准备上传文件前。跳过 OpenAI 的 24 MB MP3 限制、提示词、240 秒分块、OpenAI 启动器和双遍输出探测。冻结词表后核对授权和预算。驱动会先打开开工页、稍后才等决定，不能把“页面已打开”当成传输许可 |
| `timeline_backend`、`text_base`、`stage_l1_whisperx`、`build_candidate` | 仅换模型名会被枚举或强制对齐校验拒绝。按 route 调用原生词表构建器。无需 Cohere、WhisperX 或 MFA 环境，旧路径的 `forced_alignment` 校验照旧 |
| `crosscheck_args`、`timeline_notes`、`stage_l1_rows`、`english_bindings` | 不生成虚构的交叉核对文件。将原始响应、词映射、边界策略与风险清单的哈希纳入候选和审核绑定。复用[英文行](../../experiments/sentence-first-agent/l1_review_rows.py)和[按节匹配](../../experiments/sentence-first-agent/l1_scripture.py)，按词 ID 处理按空格分词与按时间戳分词数量不同的情况 |
| `realigns`、`revise_english`、`realign_round`、`scripture_recut`、`apply_english` | 采用 §3.3 的修订路径，不能靠移除 `input.textBase` 绕过重对齐。修改、重切及重启后重新校验。[来源包构建](../../experiments/sentence-first-agent/l1_english_source.py)绑定实际 WAV、原始文本、有效词表和媒体，不再硬编码上传 MP3 |
| `stage_l2_start`、`l2_setup_complete` | 向 [sfa.py](../../experiments/sentence-first-agent/sfa.py) 显式传 `--timeline-package` 和批准包，使用真实窗口起点，不加 `--allow-parent-timeline`。复核媒体、窗口、锚点、批准证据和 `setup.inputs.timelinePackageSha256`。同路径、同句数换包也要拒用旧三语产物。按[预检](../../experiments/sentence-first-agent/preflight.py)核对三语共享的单元、文本和时间 |

**证据分两级缓存。** 转写请求身份绑定来源、窗口、WAV 字节、接口与模型、项目及凭据版本、有效参数、词表、请求实现和授权。排除临时上传 URI。验证原始返回、请求收据和哈希后才能复用。派生结果的缓存键另含原始响应、解析及边界规则、经文、人工修订和最终批准。仅改变分句规则或改字时从原始返回重建，不再支付转写费。Layer 1 身份改变使所有语言下游失效，保留旧运行及其证据。

**避免重复付费。** 将 `Budget` 的账本、锁、跨周扫描和对账从硬编码 `openai` 扩展到供应商与项目，旧账本保持原义。请求前持锁登记预留和操作 ID，收到返回先原子持久化原始响应，再结算和解析。重启时先核对已保存的响应与账本。超时、连接中断、进程退出或无法判明是否执行的 5xx 均标记结果未知，停止该线路的新付费请求，跨周也先对账。已返回但截断、字段缺失或质量不合格，保留用量与失败证据，不自动重发。

**正式四层接口需另做版本迁移。** 逐句周更包和演练包即使标了 v1，也不能据此宣称符合[正式四层合同](../multilingual-production-interfaces.zh.md)。[锚点 v2](../../schemas/sermon-sentence-anchor-manifest-v2.schema.json)要求 MFA 输入及 `mfa_forced_alignment_estimate`，[英文包 v1](../../schemas/sermon-english-source-package-v1.schema.json)又固定引用锚点 v2。建议先让读取端双读旧版和新版本，再引入锚点 v3、英文包 v2，明确 `gemini_native_word_offsets`、原始与修订时间证据和 `downstreamInvalidationKey`，同步更新[构建器](../../packages/production/src/tongxing_production/source/english_source_package.py)、[结构检查](../../packages/production/src/tongxing_production/source/english_source_judge.py)及 L2 消费端。不能填假 MFA 字段或伪造机器裁判收据。历史包只读，不原地升级。

## 5. 建议的验证顺序

1. **零新增转写费**。用两期四份响应做回放，先查 11-08 自动语言版 6,205 个词的逐一归属、36 个问号、缩写、跨段、经节和词内标点，再查上表的零时长词能否被拦住。补空结果、缺 offset、非 STOP、非零窗口起点、同名换媒体和音频尾部缺词用例。结构错误、静默丢词、重复覆盖和越界都必须为零才能批准。
2. **边界与人工修订**。对同一批词比较修正前后，报告纳入数、排除原因、P50/P95、过早和过晚各自比例。抽听早切、长停顿、弱辅音、背景音乐及随机未标记句。回放一对一订正、插删、按节重切、多人旧决定、改后重启、篡改同路径包和候选误入 L2。模拟派发前后崩溃、重复驱动、跨周未决和缓存损坏，确认没有第二次扣费请求。
3. **小规模实录对照**。确认 Google 授权和项目后，先用独立于上述两期的单讲员材料，在易错专名片段上比较有无词表，随后冻结一套配置。建议至少两期不同讲员的整场盲听对照，覆盖读经、快速连读和现场噪声。基准优先复用已冻结的现行产物，独立标注漏词、专名、否定和数字。分别记录机器耗时、人工有效分钟、等待时间、改字及拆并数、实际用量和批准后漏错。
4. **决定是否替换默认值**。建议试行目标为人工标注的可比句首、句尾各至少 95% 在 ±200 ms 内，另报全体端点覆盖，遗漏不得剔除。无未解决的关键语义错误或可听截音。相对同源基准，人工改字和复听负担不增加，总用时下降。以上是待验证目标。先证明英文包能被三语预检消费，再讨论默认切换。回退只影响新开运行，未决付费请求仍先对账。

### 设计阶段复核的本地依据

最初设计只重读既有产物，后续离线回放见本文开头。可在 `artifacts/gemini-transcribe1-ab/episode-{11-08,12-02}[-pinned]/` 对照 `result.raw.json`、`result.json` 和自动语言目录的 `sentence-breaks.json`。11-08 自动、固定和 12-02 自动、固定的 `result.json` SHA-256 前缀分别为 `58689e3179ab`、`bcd98fb0f97b`、`254805c6b939`、`397ee41bee70`。11-08 演练 `sentences.jsonl` 为 `1fea5dc403b5`，批准锚点为 `c4ba7dd76593`，MFA 参照为 `b901801cf636`。音频、原文、凭据及项目账单不入库。
