# 字符级韵律标记：在现有讲员 checkpoint 上做最小方案

状态（2026-12-08）：Stage 0 已跑通（抽标记 + 11 项测试 + 真实句子样本）。**没有训练、没有 GPU、没有听审**。
本方案是 WordVoice 路线失败后的替代：同一模型体系、不引入第二参考音、不做时间拉伸。

## 0. 为什么是这条路

- WordVoice 四轮实验（见 experiments/layer3-wordvoice-focus-poc/RESULTS-2026-12-08.zh.md）的结论是：能改声学量，但听不出重音；能听出变化的强度又破坏讲员音色。
- 汉语焦点需要音域扩展 + 音节延长 + 焦点后降重；WordVoice 每字只有一个水平值，没有音域维度。
- 现成的 Qwen3-TTS 讲员 checkpoint 已有单讲员 SFT 管线（experiments/sermon-dubbing-poc/TRAINING.zh.md），把韵律做成「文本侧标记」是同一体系内改动最小的一步。

## 1. 数据怎么抽

### 1.1 语料

| 来源 | 现状 | 用途 |
|---|---|---|
| artifacts/sermon-dubbing/2026-09-05-corpus-expansion/ | 63 段 / 487.40 秒（8.1 分钟），chinese-audio/ 下 80 个 wav | Stage 1 冒烟 |
| 其它已授权讲员中文录音 | 待盘点 | Stage 2：目标 20–40 分钟（TRAINING.zh.md 的可行性目标） |

**8 分钟不足以学五维控制。** Stage 1 只用 dur + pause 两维，作为「这个机制能否被学到」的冒烟；不得用冒烟结果宣称控制成立。

### 1.2 每句的处理顺序（全部可离线跑）

1. 句子必须有**人工确认的中文朗读稿**；英文原文或机器初翻都不算。
2. 用 MMS-FA 做字级对齐（本机 CPU 可用）。对齐词数 ≠ 字数、或某字无语音帧 → 该字丢掉对应维度，不猜。
3. 逐字抽五维：
   - durMs = end - start
   - f0St = 字内有声帧中位 F0，转半音相对讲员中位
   - engDb = 字内 RMS（dB），后面再减句内中位
   - shapeStPerSec = 字内 F0 线性斜率
   - pauseAfterSec = 与下一字起点之间的静音
4. 量化成小字母表（阈值在 extract_markers.py 顶部，冻结进 plan.json）：

| 维度 | 档位 | 阈值 |
|---|---|---|
| dur | d0..d4 | 相对讲员字长中位：<0.6 / <0.9 / <1.2 / <1.6 / 更长 |
| f0 | p0..p4 | 半音：<-3 / <-1 / <+1 / <+3 / 更高 |
| eng | e0..e2 | 相对句内中位 dB：<-3 / <+3 / 更高 |
| shape | s0..s2 | 斜率 st/s：< -0.5 / < +0.5 / 更高 |
| pause | b0..b4 | 秒：<0.05 / <0.18 / <0.40 / <1.00 / 更长 |

5. **稀疏化**：只在偏离「讲员默认档」时写标记。默认 = dur 中档、f0 中档、eng 中档、shape 平、pause b0。
   于是「无标记」= 自然说话，模型必须同时学会这两件事。

### 1.3 切分

按**整篇证道**切 train / dev / test，不能随机切句（相邻句会泄漏）。现有 untouched_test 继续冻结。

## 2. 标记怎么注入

### 2.1 字母表

21 个 Unicode 私用区字符（U+E000 起），顺序固定，写死在 extract_markers.py 与 plan.json：

    dur   d0..d4 -> U+E000..U+E004
    f0    p0..p4 -> U+E005..U+E009
    eng   e0..e2 -> U+E00A..U+E00C
    pause b0..b4 -> U+E00D..U+E011
    shape s0..s2 -> U+E012..U+E014

Stage 1（冒烟）只用 dur + pause 共 10 个字符。

### 2.2 位置

标记放在它所修饰的**字之前**，pause 标记放在**前一个字之后**：

    而 \ue001 他 \ue001 \ue00a 的 ...

实测样本（unit-0005，13 字，33 个标记）见 artifacts/layer3-prosody-markers/sample-unit0005-full.json。

### 2.3 训练侧

- 目标音频不变，只改文本侧：训练样本从 (audio, text) 变成 (audio, text+markers)。
- 走官方 Qwen3-TTS 微调入口：prepare_data.py 编码音频 token → Base 1.7B 单讲员 SFT；batch 1、lr 2e-6、1 epoch（TRAINING.zh.md 的既有起点），SDPA。
- 先做**tokenizer 稳定性检查**：同一个标记必须稳定映射到同一 token 序列；若被 byte-fallback 拆成多 token 或与相邻字合并，改用加 special token + resize embedding 的方案，不能带着不稳定映射训练。

### 2.4 推理侧（Layer 3）

- 批准译文一个字都不能改。标记写在独立的口播形式里，沿用现有 spokenText 机制（v2 已支持 zh/ko），单独绑定 hash。
- 标记由确定性 planner 生成，不含 LLM：Layer 1 给出英文焦点证据（词级 F0/能量/时长相对峰值）+ 声学停顿；planner 按目标语对齐把证据映射成 dur/pause 档位。
- planner 输出两个字段：prosodyPlan（字索引 → 档位）与 markedSpokenText；两者都进收据。
- 不允许 planner 改动文本、增删字、改数字读法。

## 3. 门线

三条分开报，任一「同一人」跌破 2/3 直接判失败（WordVoice 的死因，不能重犯）。

| 门线 | 判据 | 失败标签 |
|---|---|---|
| G1 重建 | 训练集外句子：带标记重合成的字符时长 MAE ≤ 25 ms、停顿位置 F1 ≥ 0.8；Stage 2 另加 F0 相关 ≥ 0.6 | reconstruction_failed |
| G2 可感知 | 盲听「重音落在哪个词」≥ 2/3（至少 6 条 held-out 句），且「同一人」≥ 2/3，自然度不低于无标记版 − 0.5 | focus_not_perceivable |
| G3 不退化 | 无标记文本的输出与现 checkpoint 盲听无差异；读错不增加（ASR 只作诊断，机器音频听审已于 2026-10-28 退役） | regression |

自动指标一律不进 G2/G3 的判定；它们只用来筛掉明显坏掉的候选，省人工听审时间。

## 4. 阶段与代价

| 阶段 | 内容 | 算力 | 产出 |
|---|---|---|---|
| S0 | 抽标记、分布检查、tokenizer 稳定性检查 | 本机 CPU，8 分钟语料约 10–20 分钟 | 训练清单 + 覆盖率报告 |
| S1 | 8 分钟语料，只开 dur+pause，1 epoch | GPU（Spark 目前不可达） | 冒烟：loss、重建、有没有破坏发音 |
| S2 | 20–40 分钟语料，五维 | GPU，数小时 | 可听审的候选 checkpoint |

本机（64 GiB，无 CUDA）只承担 S0 与评估脚本；训练必须上 GPU。

## 5. 风险与判停

| 风险 | 处理 |
|---|---|
| 8 分钟学不出控制 | 只做冒烟，不据此改正式 checkpoint |
| 标记导致读错（WordVoice 的老问题） | G3 兜底；读错增加即停 |
| 微调伤音色（灾难性遗忘） | 无标记 A/B 必须无差异；「同一人」跌破 2/3 即失败 |
| PUA tokenizer 不稳定 | S0 先测；不稳定就换 special token |
| 语料分布单一（同一讲员、同一系列） | 按讲篇切分，test 必须来自未见过的证道 |

## 6. 文件

| 文件 | 作用 |
|---|---|
| extract_markers.py | 对齐 + 五维特征 + 量化 + 稀疏标记；本机可跑 |
| test_extract_markers.py | 11 项离线测试（量化边界、稀疏、往返、非法输入） |
| plan.json | 冻结：字母表、阈值、默认档、切分规则、门线 |
