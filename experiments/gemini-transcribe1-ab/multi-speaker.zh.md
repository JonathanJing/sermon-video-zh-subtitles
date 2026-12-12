# Gemini Transcribe 1 多讲员离线核查

目标是分开衡量英文内容、讲员归属和换人时间。程序只读已有响应和参考句表，输出匿名统计，不提供上传、付费或生产批准入口。

## 测试条件

[Google 官方说明](https://ai.google.dev/gemini-api/docs/transcribe#speaker-diarization)限定讲员区分每次最多 15 分钟、最多 8 人。要同时得到逐词时间与匿名讲员，使用 `gemini-transcribe-1`、`temperature=0`，并在 `generationConfig.audioTranscriptionConfig` 中设置如下参数。

```json
{
  "mode": "VERBATIM",
  "languageCodes": ["en-US"],
  "wordTimestamp": true,
  "diarization": true
}
```

模型按 `parts[].audioTranscription.speakerLabel` 标记讲员。同一讲员可以连续占多个 part。匿名标签只在当次响应内解释。跨片同名标签可能代表不同的人。绑定到真人、长录音分片和交接给配音仍需单独核查。单讲员 v6 的候选入口会拒绝开启讲员区分的请求。实验不得复用周六单讲员上传及预算授权。

## 参考与时钟

选取双人和三人播客各开头 870 秒。切片均来自各期原视频直解的 16 kHz、16 位单声道 PCM。校验原视频的 SHA-256、时长、窗口批准、英文包与锚点绑定，核对三语最终 `sentences.jsonl` 相同。历史双人样本的 A/B 目录名为 12-02，来源上传日为 2026-11-29。旧 en-US 缓存从 64 kbps MP3 解码，使用该缓存自身的音轨核验。音轨编码和上下文长度有差异，不能把指标变化全部归因于讲员开关。

参考 JSON 为按时间排序的数组。最终句表的 `start`、`end` 加回 `clip.json` 的 `mediaStart`，再减去待测音频的切片起点。仅保留完整落入窗口的句子。按 `sourceUnitId` 核对另一份锚点表，保留归属分歧。每行如下。

```json
{"english":"An example.","start":1.2,"end":1.9,"wordCount":2,"speakerId":"A","alternative":"A"}
```

- `speakerId` 来自实际配音表，`alternative` 来自原播客锚点表，`wordCount` 是原句的词条数。英文批准、讲员映射和逐词说话人标注的范围不同。讲员一致率只反映与已有分配的吻合程度。
- 主评测按连续同人的句子合并轮次。换人时间取下一轮首句开始，短轮次指换入后整轮不超过 3 个原始词条。另列两份表都认可的换人点，要求前后两句的讲员均一致。三人样本中两表有分歧的 29 句全部在 3 词以内。
- 各片按末个完整参考句的结束时间截取假设词流，按词起点判断，避免把下一个残句计为插入。旧整期缓存可用 `--until 870` 在同一口径下复测。v6 解析检查仍覆盖输入的原始响应全文。

## 运行与解读

沿用 [A/B 实验](README.zh.md)的 `rapidfuzz` 环境。将参考表及原始响应保存在忽略目录，示例使用 870 秒音频。

```bash
.venv/bin/python experiments/gemini-transcribe1-ab/audit_speakers.py \
  "$REFERENCE_JSON" "$RAW_RESPONSE_JSON" --seconds 870
```

1. 英文按原 A/B 的英文分词规则做 Levenshtein 对齐。`wer` 计入插入、删除、替换。`referenceLexicalCoverage` 按参考讲员分别统计对齐相同的词数，不罚额外插话。无法从该比例推断模型认出了讲员。
2. `changesAfterPunctuation` 只查换人前末词是否成功对齐且带可结束句子的标点。`incomingWithin200ms` 只核对换人后首词成功对齐时的起点。两者都不需要讲员标签。无标签的响应返回 `attribution=null`。
3. 有匿名标签时，整片一次性寻找使对齐词一致数最多的一对一映射。额外标签计错。映射是事后最佳匹配，不能证明能自动识别姓名。`alignedAgreement` 仅覆盖成功对齐的词，`allReferenceCorrectShare` 使用全部参考词作分母。`consensusCorrect` 只计两表归属一致的词，沿用主映射。
4. 真正的换人匹配要求前后讲员方向均正确，按时间顺序一对一匹配，分别报告 ±200、500 和 1000 毫秒内的命中数。以全部参考换人数计算召回，以全部预测换人数计算精确率。另看短轮次中超过半数参考词同时命中文字和讲员的轮数。
5. `v6WordParser` 检查原始词表是否满足既有单讲员解析条件。即使解析拒绝，仍保留可核验的原始诊断，禁止把零时长词补成虚构时间或将诊断结果送入生产。
