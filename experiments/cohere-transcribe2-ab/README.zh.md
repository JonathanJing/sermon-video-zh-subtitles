# Cohere Transcribe 2 在 Layer 1 的实测：WER 与词级时间戳

状态：`experiment_only_no_production_change`。机器对比完成，未改任何生产默认值，未产生付费 API 调用（模型在本地权重上运行）。

## 结论

在 2026-12-02 这期播客证道（`if-i-had-more-time-jesus-will-begin-a-better-beginning`，2,318.164 秒、7,544 词、582 个单元）上，对同一份已人工批准的英文表：

1. **时间戳：Cohere Transcribe 2 的强制对齐是本次四个臂里最准的。** 以 WhisperX 强制对齐为模型参照，词中点误差 P50/P95：生产时间轴（`whisper-1`）0.040/0.306 秒，Cohere 强制对齐 **0.031/0.144 秒**，Cohere 自出转写的时间戳 0.034/0.189 秒。Cohere 强制对齐 92.3% 的词落在参照的 0.1 秒内，生产时间轴为 75.3%。句首 P50 从 0.149 秒降到 0.061 秒。

   2026-11-08 那期的三方定标（MFA 为参照）进一步确认了排序，而且差距比预期大：Cohere 强制对齐离 MFA 的词中点误差 P50/P95 = **0.010/0.055 秒**，WhisperX 0.033/0.103 秒，生产时间轴 0.055/0.235 秒；Cohere 在 5,080 个可比较词中更接近 MFA 的有 3,802 个（75%）。详见下文“三方定标”。
2. **文本：不能取代现有 `gpt-transcribe` + 人工校正链路。** 对人工批准英文的 WER：`gpt-transcribe` 原始文本 0.895%、`whisper-1` 原始文本 4.765%、Cohere 逐字（verbatim）7.437%、Cohere 清理（clean）6.187%；按生产归一化（展开 gonna/wanna 等缩写、剔除语气词）后分别是 0.895%、4.752%、5.818%、6.147%。但见下面的口径警告：0.895% 这个数被“参考文本来自 `gpt-transcribe` 输出”严重压低，`whisper-1` 的 4.7% 才是可比的独立系统基线，Cohere 比它差约 1 个百分点。
3. **clean 模式不一定更贴近人工稿。** 人工稿里没有任何 `um`/`uh`，但保留了 “I mean” 这类话语标记；clean 模式会把它们删掉，反而制造删除错误，所以生产归一化下 verbatim 更好。
4. **成本与部署：全本地、Apache 2.0、单机可用。** M1 Max（MPS、float32）上整片转写 2,318 秒音频用 77.0 秒（30.1× 实时），强制对齐 137.8 秒（16.8× 实时）；权重 4.29 GB，无需 API 费用。

**建议**：文本链路不动；时间轴**直接把 Cohere 强制对齐作为候选生产者**（它与 MFA 的一致性已超过 WhisperX：P95 0.055 对 0.103 秒），仍按既有门禁走人工批准后再切默认，不用先做两期 shadow。若要更快更小，先测 450M 的 Nano。

## 输入

| 项 | 值 |
|---|---|
| 来源 | 2026-12-02 播客证道 `artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning` |
| 媒体 | `source/episode.mp4`，批准窗口 4.32–2,319.6 秒；ASR 源为 `layer1/source-64k.mp3` |
| 本次音频 | 16 kHz 单声道 WAV，2,318.164 秒，SHA-256 `1a617905…` |
| Layer 1 清单 | `layer1/anchor-manifest.json`：582 个 `sourceUnits`、7,544 词、7,597 个字典 token |
| 英文批准 | 人工审核稿（`english-review.csv`）；参考文本 = `sourceUnits[].english` |
| 说话人 | John Thomas 388 单元 / Christine Caine 194 单元 |

## 四臂

| 臂 | 文本来源 | 时间戳来源 |
|---|---|---|
| `parent_whisper1` | 人工批准英文 | 生产 `anchor-manifest.json` 里的 `whisper-1` 词时间 |
| `whisperx_reference` | 同一份批准英文 | WhisperX 3.8.6 对批准文本的强制对齐（本仓库既有时间轴参照，曾以 MFA 校验 P50/P95 = 0.033/0.092 秒） |
| `cohere_fa` | 同一份批准英文 | Cohere Transcribe 2 的强制对齐（encoder + `get_alignment_logits` + `align_word_timestamps`） |
| `cohere_asr` | Cohere 自己的转写 | Cohere 自己的词级时间戳（`return_alignment_logits=True`） |

没有人工词级 Gold：时间戳误差只能相对 WhisperX 报告，属于模型参照而非真值。

## 环境与模型身份

| 组件 | 身份 |
|---|---|
| 模型 | `CohereLabs/cohere-transcribe-2.0`，HF revision `48365bd792a8542f8a833ee468c261106a9dc80d`，Apache 2.0 |
| 权重 | `model.safetensors` 4,294,823,566 字节（bf16 储存），本地 `~/.cache/huggingface` |
| transformers | `5.28.0.dev0`（`git+https://github.com/huggingface/transformers@4d3c8dcf9064055d92f5ff36b6b5e25706cb79c0`） |
| torch / torchaudio | `2.15.0` / `2.11.1` |
| Python | `3.11.16`（uv 隔离 runtime，`artifacts/cohere-transcribe2-ab/runtime`） |
| 平台 | Apple M1 Max 64 GB，MPS，float32 推理（原生 bf16 亦可用，见速度） |
| WhisperX 参照 | `3.8.6` + `WAV2VEC2_ASR_BASE_960H`，CPU，复用 `artifacts/whisperx-timeline-ab/runtime` |

## 结果

### 文本：对人工批准英文的 WER（7,597 token）

| 臂 | 严格归一化 | 生产归一化 |
|---|---:|---:|
| OpenAI `gpt-transcribe` 原始 | 0.895% | 0.895% |
| OpenAI `whisper-1` 原始 | 4.765% | 4.752% |
| Cohere Transcribe 2 verbatim | 7.437% | 5.818% |
| Cohere Transcribe 2 clean | 6.187% | 6.147% |

严格归一化 = 仓库 `experiments/whisperx-timeline-ab/score_ab.py` 的 `wer_block`（小写、去标点、保留缩写原形）。生产归一化 = 再把 `gonna/wanna/gotta/kinda…` 展开成多词、从两侧剔除 `um/uh/er/mm…`（`variants.py`）。

错误画像（308 个非等长块）：主要是话语标记与缩写写法（`going to` ↔ `gonna`、clean 删掉 “I mean”）、少数实词混淆（`honored`→`on it`、`hanky`→`hand`），以及个别整句插入。

### 时间戳：相对 WhisperX 的词中点误差（7,597 词）

| 臂 | 匹配词 | P50 | P90 | P95 | 最大 | ≤0.1 秒 | ≤0.2 秒 | 零/负时长 | 相邻重叠 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `parent_whisper1` | 7,597 | 0.040 | 0.203 | 0.306 | 3.263 | 75.3% | 89.8% | 0 | 420 |
| `cohere_fa` | 7,597 | 0.031 | 0.080 | 0.144 | 1.978 | 92.3% | 96.6% | 0 | 163 |
| `cohere_asr`（verbatim） | 7,456 | 0.034 | 0.084 | 0.189 | 3.266 | 91.7% | 95.2% | 0 | 2 |

`cohere_asr` 有 141 个词在自身转写里与参考对不上（替换/删除/插入），这些词没有时间可比。

### 句级边界：相对 WhisperX

| 臂 | 句首 P50 / P95 / ≤0.2 秒 | 句尾 P50 / P95 / ≤0.2 秒 |
|---|---|---|
| `parent_whisper1` | 0.149 / 0.392 / 61.7% | 0.051 / 0.360 / 85.9% |
| `cohere_fa` | 0.061 / 0.410 / 80.2% | 0.037 / 0.426 / 87.6% |

### 速度（M1 Max，MPS，float32）

| 阶段 | 音频 | 计算 | 实时倍率 |
|---|---:|---:|---:|
| 整片转写 verbatim | 2,318.164 秒 | 77.0 秒 | 30.1× |
| 整片转写 clean | 2,318.164 秒 | 54.2 秒 | 42.8× |
| 强制对齐（582 单元 / 7,544 词） | 2,318.164 秒 | 137.8 秒 | 16.8× |
| WhisperX 强制对齐（同一音频，对照） | 2,318.164 秒 | 82.4 秒 | 28.1× |
| 冷加载 | — | 约 45 秒 | — |
| bf16 单次 60 秒调用 | 60 秒 | 5.13 秒 | 11.7×（同片 float32 为 10.4×） |

## 三方定标（2026-11-08，有 MFA 参照）

2026-12-02 那期的“谁更准”只能相对 WhisperX 说，因为该期没有第三方参照。2026-11-08 那期有 MFA 3.4.2 的独立对齐（460 单元 / 6,136 词），且本仓库此前已用它给 WhisperX 定过标，所以在这一期上重跑同口径的三方对比。

- 参照：MFA 3.4.2，5,760 词；按既有口径剔除距 MFA 分块边缘 0.75 秒内的词，可比较 5,080 词。
- 三个臂都对齐同一份人工批准英文、同一段 16 kHz 音频（2,147.05 秒）。
- 本轮的 B 臂（WhisperX）和 C 臂（Cohere）都用本次 harness 重跑，保证词索引一致；A 臂是生产清单里的时间。

| 臂 | 词数 | 词中点 P50 | P90 | P95 | ≤0.1 秒 | ≤0.2 秒 | 零/负时长 | 相邻重叠 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A 生产 `whisper-1` | 5,080 | 0.055 | 0.190 | 0.235 | 72.3% | 91.4% | 2 | 243 |
| B WhisperX | 5,080 | 0.033 | 0.073 | 0.103 | 94.6% | 98.1% | 0 | 39 |
| **C Cohere 强制对齐** | 5,080 | **0.010** | **0.030** | **0.055** | **97.9%** | **99.3%** | 0 | 31 |

| 更接近 MFA 的词数 | A 生产 | B WhisperX | C Cohere |
|---|---:|---:|---:|
| 词中点 | 566 | 712 | **3,802** |
| 词起点 | 594 | 433 | **4,053** |
| 词终点 | 532 | 1,088 | **3,460** |

| 句级边界（216 个双端被 MFA 覆盖的单元） | 句首 P50 / P95 / ≤0.2 秒 | 句尾 P50 / P95 / ≤0.2 秒 |
|---|---|---|
| A 生产 `whisper-1` | 0.100 / 0.463 / 72.2% | 0.065 / 0.265 / 90.7% |
| B WhisperX | 0.051 / 0.421 / 84.7% | 0.044 / 0.501 / 84.7% |
| **C Cohere 强制对齐** | **0.020 / 0.233 / 94.0%** | **0.010 / 0.160 / 95.8%** |

补充证据：

- **生产合成时间的 100 个词**（清单里 `synthetic_span`）：A 0.077/1.465 秒、B 0.043/0.338 秒、C 0.020/0.315 秒。生产时间轴的历史弱点在这批词上被放大到 1.5 秒。
- **参照无关校验**：把每个词的跨度与音频能量对照，整词落在静音里——A 105 词（1.71%）、B 91 词（1.48%）、C **23 词（0.37%）**。这一项不依赖 MFA，独立支持同一排序。
- **耗时**：B 臂 74.1 秒、C 臂 92.3 秒（同一台机器，C 在 MPS 上、B 在 CPU 上）。
- **口径警告不变**：MFA 是第三方模型估计，不是人工 Gold；一致性不等于正确性。但两个独立对齐器在 5,080 个词上中位数只差 10 毫秒，比“Cohere 恰好和 MFA 犯同一个错”更可能解释为两者都贴近真实发声时刻。

## 口径与局限

- **WER 参照有偏。** 人工批准英文是在 `gpt-transcribe` 输出上改的（人工只改了 0.9% 的 token），所以 0.895% 不是跨系统公平分数；`whisper-1` 与 Cohere 都被这个“锚定”文献压分。判断 Cohere 文本能否用，需要人工听读抽查，不能只看 WER。
- **时间戳参照是模型，不是真值。** WhisperX 自身对 MFA 的 P95 是 0.092 秒，所以 Cohere 的真实误差可能比 0.144 秒更大；但排序（Cohere ≈ WhisperX 级、明显好于 `whisper-1` 时间轴）在 7,597 个词上稳定。
- **强制对齐窗口带 0.35 秒 padding。** 83/582 个单元的首词贴在窗口起点；剔除这些单元后 P95 从 0.144 秒变为 0.140 秒，说明窗口边缘不是误差主因。
- **转写按 240 秒分段。** 模型内部再按 35 秒静音点切分，接缝处可能把一个词切成两个 token；共约 66 个接缝，量级 <1% token。
- **两期音频、两种形态。** 12-02 是双人播客，11-08 是整堂证道（含音乐与多人），但都来自同一系列、同一批麦克风；未覆盖其他堂点远场、诗会/合唱音乐、会场 PA 回声。未测 Nano（450M）。
- **清单存在一处文本不一致（与本次打分无关，但值得修）。** 11-08 的 `u0021`：`english` 字段写 "Ophaug"，`words[].text` 与 `case.json` 写 "Opaag"；时间相同、词数相同，本次按位置映射，不影响结果。
- **对齐窗口**：C 臂每个单元用 ±0.35 秒 padding 的窗口；11-08 的 460 个单元里没有出现首词贴窗沿的情况（12-02 那期是 83/582，剔除后 P95 不变）。

## 复现

```bash
# 1) 隔离 runtime（Python 3.11 + transformers main 分支）
cd artifacts/cohere-transcribe2-ab
uv venv --python=3.11 runtime
uv pip install --python runtime/bin/python 'transformers[torch,audio] @ git+https://github.com/huggingface/transformers'

# 2) 16 kHz 单声道基准音频
ffmpeg -i artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/source-64k.mp3 \
  -ac 1 -ar 16000 -c:a pcm_s16le artifacts/cohere-transcribe2-ab/audio/episode-16k.wav

# 3) 参照：WhisperX 对批准文本的强制对齐（复用既有 runtime）
python3 experiments/cohere-transcribe2-ab/build_whisperx_request.py \
  --manifest artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json \
  --audio artifacts/cohere-transcribe2-ab/audio/episode-16k.wav \
  --out artifacts/cohere-transcribe2-ab/whisperx/full-request.json
artifacts/whisperx-timeline-ab/runtime/bin/python tools/ops/whisperx_align_runtime.py \
  --request artifacts/cohere-transcribe2-ab/whisperx/full-request.json \
  --out artifacts/cohere-transcribe2-ab/whisperx/full-result.json

# 4) Cohere：转写（verbatim / clean）与强制对齐
cd artifacts/cohere-transcribe2-ab
./runtime/bin/python cohere_asr.py --audio audio/episode-16k.wav --mode asr --segments 240 \
  --device mps --transcript-mode verbatim --out asr/full-verbatim-mps.json
./runtime/bin/python cohere_asr.py --audio audio/episode-16k.wav --mode asr --segments 240 \
  --device mps --transcript-mode clean --out asr/full-clean-mps.json
./runtime/bin/python cohere_fa.py --audio audio/episode-16k.wav \
  --manifest ../../artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json \
  --out fa/full.json

# 5) 评分（WER + 时间戳）
cd ../../..
python3 experiments/cohere-transcribe2-ab/score.py \
  --manifest artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1/anchor-manifest.json \
  --layer1 artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1 \
  --whisperx artifacts/cohere-transcribe2-ab/whisperx/full-result.json \
  --fa artifacts/cohere-transcribe2-ab/fa/full.json \
  --asr artifacts/cohere-transcribe2-ab/asr/full-verbatim-mps.json \
  --asr-clean artifacts/cohere-transcribe2-ab/asr/full-clean-mps.json \
  --out artifacts/cohere-transcribe2-ab/score.json --markdown artifacts/cohere-transcribe2-ab/score.md
python3 experiments/cohere-transcribe2-ab/variants.py   # 两档归一化的 WER
```

三方定标（2026-11-08，复用既有 MFA 对齐）：

```bash
# WhisperX 与 Cohere 都在这一期上重跑，保证词索引一致
python3 experiments/cohere-transcribe2-ab/build_whisperx_request.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --audio artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --out artifacts/cohere-transcribe2-ab/calib-1108/whisperx-request.json
artifacts/whisperx-timeline-ab/runtime/bin/python tools/ops/whisperx_align_runtime.py \
  --request artifacts/cohere-transcribe2-ab/calib-1108/whisperx-request.json \
  --out artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json
cd artifacts/cohere-transcribe2-ab
./runtime/bin/python cohere_fa.py --audio ../../artifacts/sentence-first-agent/20261108-sermon-source/media/sermon-16k.wav \
  --manifest ../../artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --out calib-1108/cohere-fa.json
cd ../../..
python3 experiments/cohere-transcribe2-ab/three_way.py \
  --manifest artifacts/sentence-first-agent/20261108-sermon-source/layer1/anchor-manifest.json \
  --whisperx artifacts/cohere-transcribe2-ab/calib-1108/whisperx-result.json \
  --cohere artifacts/cohere-transcribe2-ab/calib-1108/cohere-fa.json \
  --mfa artifacts/whisperx-timeline-ab/mfa-all-v3/mfa-aligned.json \
  --out artifacts/cohere-transcribe2-ab/calib-1108/three-way.json \
  --markdown artifacts/cohere-transcribe2-ab/calib-1108/three-way.md
# 参照无关的静音校验
artifacts/cohere-transcribe2-ab/runtime/bin/python artifacts/cohere-transcribe2-ab/calib-1108/silence_check.py
```

## 产物（`artifacts/`，不入库）

| 文件 | SHA-256 |
|---|---|
| `audio/episode-16k.wav` | `1a617905…` |
| `whisperx/full-result.json` | `cdf4eb16…` |
| `asr/full-verbatim-mps.json` | `343d5d80…` |
| `asr/full-clean-mps.json` | `c0413dfc…` |
| `fa/full.json` | `f069b278…` |
| `score.json` / `score.md` | `a68f378d…` / 见文件 |
| `calib-1108/whisperx-result.json` | 见文件 |
| `calib-1108/cohere-fa.json` | 见文件 |
| `calib-1108/three-way.json` / `.md` | 见文件 |

## 下一步（未做）

1. **把 Cohere 强制对齐做成可插拔的候选生产者**：在 `source.whisperx_timeline` 上加 aligner 后端，候选包仍 `translationEligible=false`，走既有听审批准（时间轴变更会让 Layer 1 身份变化、所有 locale 下游失效，必须新 run）。
2. **边界吸附规则**：约 24% 的句界附近有 ≥0.15 秒静音，可把切点吸附到静音中点；其余保留首词 `start`。切片 pad 从 0.08 秒提到 0.25–0.30 秒。
3. Nano（450M）同口径对比：本地听写与低配机部署。
4. 人工听读抽查 Cohere 文本的替换/插入点，判断其文本能否进入 Layer 1 候选。
