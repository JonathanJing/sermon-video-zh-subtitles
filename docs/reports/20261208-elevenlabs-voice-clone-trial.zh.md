# ElevenLabs 声音克隆试音（2026-12-08）

## 结论先行

**对 Eric 的中文配音，ElevenLabs 的 v3 与 v4 都没过关，不进 Layer 3。**

- **v4**：中文基频比 Eric 高约 4 个半音（189 Hz vs 152 Hz），人耳判为「换了个人」。英文里它反而最像（145 Hz vs 162 Hz），说明克隆成功、跨语种行为失败。
- **v3**：音区对上了（中文 148 Hz），但用户实听仍判定「不好」。
- 参数层面的努力全部无效：`language_code=zh` 把音高推到 194 Hz，stability/similarity 调到 0.9 仍是 186 Hz。
- **生产主线不变**：继续用 Eric 的 Qwen3-TTS SFT checkpoint。

未关闭的问题：**PVC 没测过**（需要讲员本人录同意声明并完成训练），它的表现可能与本轮 IVC 不同；本轮也没有任何机器筛查数字（本机无 ASR／声纹运行时）。

## 1. 问题

能否用 ElevenLabs 克隆 Eric，替换或补充现有 Qwen3-TTS SFT 的中文配音？判据不是「好听」，而是：

1. 人耳听起来是 Eric 本人（音区、音色、语域）；
2. 中文是自然中文（不带英文腔）；
3. 逐句时长可控到现有排程能接受的范围。

## 2. 素材

| 文件 | spec | 用途 |
|---|---|---|
| `artifacts/layer3-voice-ref-20261206/eric-20261206-B75.wav` | 72.6 s，48→24 kHz 单声道，仅 +14 dB 线性增益 | IVC 参考（首选） |
| `eric-20261206-A75.wav` | 72.9 s | 备选参考 |
| `eric-20261206-B28.wav` | 28.3 s | Gemini 用（本轮未用） |
| `artifacts/layer3-voice-ref-20261206/pvc/eric-20261206-pvc-48k.wav` | **31:55**，48 kHz 单声道 | PVC 训练音频 |

全部来自 2026-12-06 主日证道（Eric Geiger，路 2:8–12），母带 SHA-256 `73dfc8a6…`，与 `source.json` 记录复算一致。处理链只有线性增益，没有降噪/EQ/压缩。

## 3. 方法

- 冻结文本取自 [`experiments/layer3-voxcpm2-moss-poc/plan.json`](../../experiments/layer3-voxcpm2-moss-poc/plan.json)，带 `targetTextSha256`，不重新翻译。
- 单元：`zh-u001`、`zh-u005`、`ko-u001`、`es-u001`、`vi-u001`，外加 `zh-u001-repeat`（同 seed 复跑）与英文探针 `en-u001`（用参考音频里同一句话，做同语言对照）。
- 固定 `model_id`、`seed=42`、`output_format=pcm_24000`；裸 PCM 在本地封 44 字节 RIFF。
- 每个单元写收据：`request-id`、`audioSha256`、时长、字符数、响应头 `character-cost`。
- 声学代理指标：基频中位数（自相关，60–400 Hz）、长时平均谱（LTAS，24 个对数带，余弦）。

## 4. 结果

### 4.1 第一次尝试：voice 未训练完

`ahgwrSyiqPFKh4t8la1f` → `HTTP 400 voice_not_fine_tuned`。它是一个尚未完成微调的 PVC 槽位，任何模型都会拒绝它。

### 4.2 v4 六条（voice `DKVAGbidI2sOx8jioYa1`）

| 单元 | 时长 | Qwen SFT 同句 | 句尾静音 |
|---|---:|---:|---:|
| `zh-u001` | 6.80 s | 6.16 s | 0.196 s |
| `zh-u005` | 7.12 s | 7.20 s | 0.283 s |
| `ko-u001` | 8.08 s | 8.64 s | 0.096 s |
| `es-u001` | 7.12 s | — | 0.087 s |
| `vi-u001` | 7.28 s | — | 0.075 s |
| `zh-u001-repeat` | 6.80 s | — | 0.182 s |

首字静音 0；响度 −19.6～−21.4 LUFS，峰值 −2.0～−3.3 dBFS；单请求墙钟 1.36–2.15 s。

### 4.3 根因：v4 在中文里重设音区

| 语音 | Eric 参考 | v4 | v3 |
|---|---:|---:|---:|
| 中文 u001 | 152 Hz | **189 Hz** | 148 Hz |
| 中文 u005 | 152 Hz | **175 Hz** | 148 Hz |
| 韩语 u001 | — | 185 Hz | 180 Hz |
| 西语 u001 | — | 148 Hz | 147 Hz |
| 越南语 u001 | — | 170 Hz | 158 Hz |
| 英文探针 | 162 Hz | 145 Hz | 138 Hz |

同句英文的 LTAS 余弦：Eric↔v4 `0.976`、Eric↔v3 `0.938`、v3↔v4 `0.988`。**共振峰结构都接近 Eric，偏差在基频与语域**——所以这不是「克隆失败」，是 v4 的跨语种原生口音把音高重设了。

### 4.4 模型/参数矩阵（中文 u001，同一 voice）

| 模型 / 参数 | 时长 | F0 |
|---|---:|---:|
| `eleven_v4` | 6.80 s | 188 Hz |
| `eleven_v4` + `language_code=zh` | 6.80 s | 194 Hz |
| `eleven_v4` + stability/similarity 0.9 | 6.80 s | 186 Hz |
| `eleven_multilingual_v2` | 6.18 s | 170 Hz |
| `eleven_v3` | 7.92 s | 151 Hz |

### 4.5 v3 六条与人耳否决

v3 中文 F0 148 Hz（u001）、148 Hz（u005），韩语 180、西语 147、越南语 158、英文 138——音区与 Eric 吻合。时长普遍变长：u001 7.52 s、u005 8.88 s（比 v4 长 0.4–1.8 s）。

**用户实听：v4 音色不对；v3 也不好。** 据此判定 ElevenLabs 的 IVC 路线对本项目中文配音不成立。

## 5. 两个可复用的发现

1. **seed 不是确定性保证**：同文本、同 seed 42 跑两次，时长与字节数完全相同（6.800 s / 326444 字节），但 **99.34% 的采样点不同**，最大差 29126/32768。生产必须冻结首个通过审听的音频并绑定 SHA-256；重跑即新音频，须重过门禁。
2. **句尾静音 0.075–0.283 s**：比 DeepSeek 云 TTS 的 0.286 秒均值小一档，但按 460 单元累积仍会漂，沿用「裁首尾静音到与 Spark 相当」的既有规则即可。

## 6. 成本与请求

- 成功请求 19 次：v4 六条 + 英文探针 + 参数矩阵 5 + v3 六条 + 预设音色连通性探针 1；另有 1 次被拒（`voice_not_fine_tuned`，不计费）。
- 已记录响应头 `character-cost` 合计 231（6 条 v4 共 181 + 英文探针 50）；v3 与矩阵未逐条记录。该字段语义官方文档未确认，按原值记录。
- 全部试音支出低于 $0.05。没有产出任何可用于生产的音频。

## 7. 限制（必须与结论一起读）

- **voice 身份未核实**：API key 只有 `text_to_speech` 权限，缺 `voices_read`，无法读 `category` 与训练信息；无法确认这个 voice 是用 B75 建的 IVC、还是别的来源。
- **没有机器筛查**：本机无 ASR／声纹运行时，`asr_content_similarity`、`wavlm_speaker_cosine` 为空。人耳判断是唯一依据，且是单次判断、无盲测。
- **PVC 未测**：31:55 的训练音频已就绪，但需要讲员本人完成同意验证与训练。
- **只测了一个 voice、一套参考素材**；换参考（A75）或换 PVC 结论可能不同。

## 8. 复现

```sh
python3 -m unittest discover -s experiments/layer3-elevenlabs-poc -p 'test_*.py'
python3 experiments/layer3-elevenlabs-poc/run_elevenlabs_poc.py \
  --voice-id DKVAGbidI2sOx8jioYa1 \
  --out artifacts/layer3-elevenlabs-poc/20261208-audition
python3 experiments/layer3-elevenlabs-poc/run_elevenlabs_poc.py \
  --plan experiments/layer3-elevenlabs-poc/plan-probe-en.json \
  --out artifacts/layer3-elevenlabs-poc/20261208-audition/en-probe
```

密钥从 `ELEVENLABS_API_KEY` 或 1Password `op://Personal/elevenlabs.io API Key/credential` 读入，不落盘。

## 9. 决策与后续

1. **不进 Layer 3**：ElevenLabs 不作为中文配音候选；`productionEligible=false`、`humanApproval=false`。
2. **主线不动**：Eric 的 Qwen3-TTS SFT checkpoint 继续是默认。
3. 若日后要再试，唯一有增量的路径是 **PVC**（需讲员同意验证 + 训练），并且必须先补 `voices_read` 权限，先核实 voice 来源再花钱。
4. 试听与对照材料保留在 ignored 目录：`artifacts/layer3-elevenlabs-poc/20261208-audition/`（`audition.html`、`v3-vs-v4.html`、六语 WAV、收据）。

## 10. 交付类型与状态

交付类型：`experiment`（不是 `dual_pdf`／`live_session`／`four_layer_release`）。
所有产物为机器候选与实验音频，不构成正式 Layer 3 包；未经人耳盲测评估，只有用户单次实听结论。