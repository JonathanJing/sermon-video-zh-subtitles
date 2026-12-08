# 无训练强调搜索：这个 checkpoint 能不能出可听的重音

状态（2026-12-08）：已生成 40 条候选并打分；**人工听审 pending**。这是候选选择实验，不是可控合成，不产生可发布音频。

## 背景

WordVoice 四轮失败（见 experiments/layer3-wordvoice-focus-poc/）之后，Spark 也不可及。本实验问一个更便宜的问题：**在已有讲员 SFT checkpoint 上，用自然语言指令能不能直接产出可听的重音**。如果不能，训练也无从谈起。

## 方法

- checkpoint：artifacts/model-routing/macbook-tts/checkpoint-75d28（Eric Geiger，sha256 = 75d28ce6…68c9a，与 speaker-voice-registry 一致）
- 运行时：artifacts/model-routing/macbook-tts/runtime（torch 2.14，MPS，float32）
- 句子：从 artifacts/post-live-runs/2026-10-04/resi-69ba7a66/zh-publication-v1/audio-render/job.json 取 10 句（8–22 字，含一个焦点词，焦点不在句首句尾）
- 变体：V0 无指令｜V1「重读『X』这个词」｜V2「把『X』读得更重、更慢，其余部分放轻」｜V3 同 V2 但 temperature 1.1
- 共 40 条，逐条固定 seed + temperature；实测 RTF 3.0–3.7（4.5 秒音频约 13–16 秒合成），40 条约 8 分钟

## 打分（诊断，不是门线）

MMS-FA 字级对齐后，比较焦点词与邻字的时长比、能量差、F0 音域差，合成一个 composite。

V2（最强指令）对 V0 的结果：

- **提升：3/10**（u0110、u0287、u0289）
- **下降或持平：7/10**

结论：在这个 checkpoint 上，自然语言强调指令**不可靠**；它甚至会把焦点词读得更短、更轻。

## 盲听页

每句只放两条：V0 基线 + V2 最强指令，顺序打乱（不按分数挑，避免把打分的噪声当成"最优"）。

页面：artifacts/layer3-emphasis-search/2026-12-08/listen.html（局域网服务由 serve_review.py 提供，答案写 answers.jsonl）

## 必须说清的限制

1. 打分依赖 MMS-FA 对生成音频的对齐，而该项目多次记录过这种对齐不可靠（A0 实测 100 ms/字 vs 实际约 234 ms/字）。所以 3/10 只能当方向提示，不能当结论。
2. 同一 checkpoint、同一音色；本轮不涉及音色漂移问题。
3. 只有 10 句、每句 2 条进入盲听；单句结论不能外推到整篇。
4. 指令只改口播表达，不保证任何声学量真的变化——这正是要听的原因。

## 讲员权重备份（2026-12-08）

Spark 不可达后已把全部 8 位讲员的权重集中到 NAS 同步目录，并逐个按 sha256 与 config/speaker-voice-registry.json 比对：

| 讲员 | 目录 | sha256 |
|---|---|---|
| eric_geiger | eric_geiger-checkpoint-75d28（4.2 GB） | 75d28ce6… |
| esther_chung | esther_chung-checkpoint-epoch-1（7.8 GB） | 4ced07d0… |
| john_thomas | from-spark-offload-20261121/john_thomas-3f722b17 | 3f722b17… |
| christine_caine | from-spark-offload-20261121/christine_caine-480bc27e | 480bc27e… |
| doug_fields | from-spark-offload-20261121/doug_fields-010b54bc | 010b54bc… |
| jared_kirkwood | from-spark-offload-20261121/jared_kirkwood-a9938147 | a9938147… |
| kenton_beshore | from-spark-offload-20261121/kenton_beshore-d9949de3 | d9949de3… |
| steve_bang_lee | from-spark-offload-20261121/steve_bang_lee-b480bc6a | b480bc6a… |

位置：~/SynologyDrive/Backups/sermon-voice-checkpoints/2026-12-08（manifest.json v2）。

来源：六位来自 ~/Backups/spark-offload-20261121（2026-11-21 从 Spark rsync 拉回的 55 GB 离线备份，manifests/backup-B.log 记录逐文件传输）；Eric 与 Esther 来自本机训练/部署目录。Eric 在 offload 里的 sermon-voice-poc 与本机 macbook-tts 副本 hash 相同，互相印证。

整包复制（2026-12-08）：该 55 GB offload 已整包复制到 ~/SynologyDrive/Backups/spark-offload-20261121；源 49,085 个文件、目标 48,724 个，唯一差异是 361 个 ._ AppleDouble 残片（共 59 KB），按路径+大小逐条比对为 0 处真实差异，抽样 mtime 一致。因源与目标同在一个 APFS 卷，ditto 用 copy-on-write 克隆（9 秒完成），本机副本与源共享物理块；独立性以 Synology Drive 上传完成为准，源目录保留至 NAS 侧反向 hash 核对通过。

_superseded 目录里是 Eric 的旧 epoch（3b46fc0f，487.4 秒扩充训练），与 registry 绑定的 75d28ce6 不同，保留但不用于推理。

## 重跑

    python artifacts/model-routing/macbook-tts/runtime/bin/python gen_emphasis.py --limit 10 --variants 4
    artifacts/layer3-wordvoice-focus-poc/.venv-wv/bin/python score_emphasis.py

两个脚本里的绝对路径需要跟着仓库位置改。