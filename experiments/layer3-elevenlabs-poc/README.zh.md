# Layer 3 · ElevenLabs POC

> **状态：已收尾，结论为否定（2026-12-08）。** v4 中文音区高约 4 个半音；v3 音区对但人耳仍不接受。ElevenLabs 不进入 Layer 3。
> 报告：[`docs/reports/20261208-elevenlabs-voice-clone-trial.zh.md`](../../docs/reports/20261208-elevenlabs-voice-clone-trial.zh.md)　过程记录：[`RESULTS-2026-12-08.zh.md`](RESULTS-2026-12-08.zh.md)

本目录保留为可复现的实验装置（plan、runner、离线测试）；再次试音只需换 `--voice-id`。
状态：`productionEligible=false`、`humanApproval=false`。只做试音与机器筛查，不生成正式 Target-Language Audio Package。

## 冻结对象

| 项 | 取值 |
|---|---|
| provider | `elevenlabs` |
| model | `eleven_v4`（固定，不用 Turbo/Multilingual v2） |
| voice | `ahgwrSyiqPFKh4t8la1f`（待核验 category） |
| seed | `42`（官方 best-effort，不是确定性保证） |
| output | `pcm_24000` → 本地封 44 字节 RIFF WAV |
| 单元 | zh u001 / zh u005 / ko / es / vi + zh u001 复跑 |

文本与 `targetTextSha256` 取自 [`experiments/layer3-voxcpm2-moss-poc/plan.json`](../layer3-voxcpm2-moss-poc/plan.json)，不重新翻译。

## 运行

```sh
# 密钥：ELEVENLABS_API_KEY，或 1Password `op://Personal/ElevenLabs/password`
python3 experiments/layer3-elevenlabs-poc/run_elevenlabs_poc.py --dry-run --out /tmp/el-dry
python3 experiments/layer3-elevenlabs-poc/run_elevenlabs_poc.py --out artifacts/layer3-elevenlabs-poc/20261208-audition
python3 -m unittest discover -s experiments/layer3-elevenlabs-poc -p 'test_*.py'
```

同一 unit 若已有收据且 `targetTextSha256` 相符则复用，不重复付费；失败不静默重试。

## 门禁

- `decode_ok`：WAV 完整解码。
- `asr_content_similarity`：Qwen3-ASR 回转写与目标文本比对。
- `wavlm_speaker_cosine`：与 Eric 参考音的声纹余弦。
- `duration_delta`：与英文锚点目标时长的差。
- 人耳：与 Eric Qwen3-TTS SFT 同名单元盲听对比。

机器筛查通过不等于听审通过；`humanApproval` 始终为 `false`，除非有具名人工收据。