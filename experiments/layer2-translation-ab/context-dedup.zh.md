# Layer 2 中文翻译输入去重实验

本实验只比较同一篇证道的两种初译输入，不修改周更。主指标是同片的总输入 Token、总 Token、单次 CLI 耗时和逐句盲评偏好。四对各跑一次，不设质量等效结论。人工审核和生产接入另行决定。

## 对照

- 固定 2026-11-08 单讲员证道的 460 个英文单元，复用批准的英文包、原始顺序、中文规则、已登记的系列名和匹配的既有术语。两组都不用历史译文或另一次模型生成的简报。
- A 使用 [translate_parts.py](../sentence-first-agent/translate_parts.py) 生成的四片数据，每句附前 3 后 2。B 按序保留每个目标行的 ID、正文及其他字段，边界处只写一次片外上下文。逐行重建 A 的窗口，任何不一致均停止。两组共用输出格式和自检指令，仅输入布局说明和数据随组变化。
- 每片 115 句，依次 AB、BA、BA、AB，单路串行。Claude 订阅登录，Opus 5.5 high，单次输出上限 16,384 Token。通过 stdin 发送，工具关闭，要求单轮 JSONL。和周更的工具读写、多路并行存在差异。
- 输入按 CLI 的普通输入、缓存写入和缓存读取之和计算。总量再加输出，思考用量已包含在输出内。秒数为本机单次调用的墙钟时长，含进程启动。订阅用量不折算现金。原文数字和译文数字的差异仅作核对提示。

## 在具有原始本地产物的检出中复核

从仓库根执行。目录下保留设计、调用意图、原始返回和盲评，禁止提交。默认只校验和冻结，不调用模型。

```sh
run=artifacts/20261213-l2-context-dedup
exp=experiments/layer2-translation-ab
.venv/bin/python "$exp/context_dedup.py" "$run"
# 显式派发，已完成的调用复用原始响应。有意图无响应则停止，先对账。
.venv/bin/python "$exp/context_dedup.py" "$run" --dispatch
for k in 1 2 3 4; do
  .venv/bin/python "$exp/context_review.py" "$run" --blind "$k"
done
```

两名机器评审各自只看同一份 blind-K.jsonl、中文规则和术语表。每句随机交换左右，保留篇内上下文。逐句先核对保真和句界，再核术语和数字，最后比较口播。只记录有依据的胜者，同文和无明显优劣均记平。每片分别保存 review-K.tsv 和 second-K.tsv，首行用制表符分隔 reviewed、起始 ID、末尾 ID，后续行用制表符分隔 ID、L 或 R、原因。原因以【保真】、【术语】或【口播】开头。两人偏好相同但归因不同的单列为 mixed。不得读取密钥、分组或另一人的意见。

```sh
.venv/bin/python "$exp/context_review.py" "$run"
.venv/bin/python -m pytest -q tests/test_l2_context_dedup.py
```

汇总按句分为双方一致选 A、一致选 B、均判平、仅一人选、方向相反五类。同文数是均判平的子集。两人使用同类模型，结果可能相关。共同错误不会反映在胜负中。切勿把平局解读成无错，或把句数当作独立样本数。
