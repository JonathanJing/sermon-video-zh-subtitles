# Esther Chung 新讲员音色（训练工程 smoke）

本文件是本期运行报告的一部分，记录第 8 位讲员 Esther Chung 的音色训练与准入。

## 训练素材

- 来源：本期播客（`8SY29AoerlQ`，2026-12-06）原声，媒体 SHA-256 `689f002e…`。
- 37 段、363.6 秒（6.06 分钟）她本人连续说话，全部满足：讲员归属一致度 ≥ 0.95、段长 4–15 秒、段内无换人。
- 逐段绑定：起止时间、英文逐字稿、音频哈希，见 `corpus-report.json` 的 `clipsDetail`。
- 英文逐字稿用的是本期经用户批准的句表（机器转写 + 代理 5 处校正），不是另写的改写稿。

## 训练

| 项 | 取值 |
|---|---|
| 基座 | Qwen/Qwen3-TTS-12Hz-1.7B-Base，revision `fd4b254389122332181a7c3db7f27e918eec64e3` |
| 训练器 | QwenLM/Qwen3-TTS `finetuning`，commit `022e286b98fbec7e1e916cb940cdf532cd9f488e` |
| tokenizer | Qwen/Qwen3-TTS-Tokenizer-12Hz，revision `7dd38ad4…` |
| 硬件 | MacBook Pro 16（Apple M1 Max 64 GB），MPS，float32 |
| 补丁（3 处） | `flash_attention_2`→`sdpa`；`bfloat16`→`float32`；`mixed_precision bf16`→`no` |
| 超参数 | batch 1、梯度累积 4、lr 2e-6、2 epoch（原定 3） |
| checkpoint | `checkpoint-epoch-1`，`model.safetensors` SHA-256 `4ced07d01bab93d14618f8508b7a9f0fd6873802e686ed455b51eb2dcc483266` |
| 训练时长 | 约 13 分钟（含两次 7.7 GB 落盘） |

第 3 个 epoch 中止：单轮墙钟从 3 分钟涨到 11 分钟以上（checkpoint 每次写进 Synology Drive 同步目录 + MPS 吞吐下降）。2 epoch 的 checkpoint 用于本期全部配音。

## 能力试听与准入

- 统一试听文稿 `experiments/sermon-dubbing-poc/multilingual-voice-demo-script-v1.json`（三语同一段意思，不是本期译文）。
- 三个 targetLocale 各一条 WAV，参数 temperature 0.7、repetition_penalty 1.05、max_new_tokens 1024；本渲染器**没有设 seed**（如实在收据里记 `seed: null`）。
- 用户 2026-12-08 听过三条试听后明确：「Esther 的声音，都可以用于配音」。
- 结论记录：`experiments/sermon-dubbing-poc/reviews/speaker-voice-acceptance-2026-12-08-esther-chung.json`，绑定 checkpoint 哈希与三条试听 WAV 哈希。
- Registry：`esther_chung` 的 zh-Hans／ko／es 三项 `status=human_reviewed`、`demoStatus=human_reviewed`；授权用途 `multilingual_dubbing`。
- 三个 `config/layer3-adapters/` 已改绑新 Registry 规范 JSON 哈希 `71f64238…`。

## 边界

- **只有一期素材**：按训练数据规范，这只能算训练工程 smoke，不能证明泛化；没有 held-out 节目，也没有验证集选 checkpoint。
- 机器 ASR 筛查没有跑（`machineScreen: not run`），收据里如实写。
- 本收据只确认「这个 checkpoint 在三种语言可以用于配音」，不审核任何一篇证道的整轨译文或发音；本期整轨听审是另一份收据（`human-review-verdict.json`）。
- 越南语未登记，不能为 Esther 配越南语。
