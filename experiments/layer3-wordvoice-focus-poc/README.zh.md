# 单句词级焦点 POC：WordVoice x 现有讲员音色

状态（2026-12-08）：四轮已跑完。温和档保住了音色但重音听不出来；夸张档能改变声学量却破坏音色。建议停止在 WordVoice 上调参，转回 Qwen checkpoint 的字符级韵律标记微调。详见 [RESULTS-2026-12-08.zh.md](RESULTS-2026-12-08.zh.md)。
本目录是 shadow POC：`humanApproval=false`、`productionEligible=false`，不产生任何可发布音频，也不注册 adapter。

## 决策

| 问题 | 决定 | 依据 |
|---|---|---|
| 为什么是 WordVoice | 目前唯一「开源 + Apache-2.0 + **中文字级**五维显式控制（时长/边界/能量/音高/调型）」的可跑模型 | `plan.json` 的 `model`；IndexTTS-2.5 / CosyVoice3 / Qwen3-TTS 都只到句级 instruct |
| 为什么先做单句 | 先证「焦点能不能被显式放上去」，再谈整篇；把时长、同步、接缝、ASR 全部隔离在外 | 本文「五臂」 |
| 为什么是 block-59-u006 | 它就是 2026-09-22 用户听审指出不自然的原始样本，且已有 Layer 1 两侧停顿与既有 Qwen 基线 | [多语言 Prosody POC](../../docs/multilingual-prosody-poc.zh.md) |
| 为什么 A0 不重合成 | 直接引用既有 unit-0005.wav（3.04s，已绑 hash），避免把「重跑差异」混进「模型差异」 | `plan.json` 的 `binding.baseline` |

## 五臂（同一句、同一参考音色、同一文本）

| 臂 | 引擎 | 控制 | 隔离的变量 |
|---|---|---|---|
| A0 | Qwen3-TTS Eric SFT | 无（既有音频） | 基线 |
| W0 | WordVoice 零样本克隆 | 自由模式 | 换模型 + 换音色 |
| W1 | WordVoice | 焦点词 dur 乘 1.2 | 时长单独能否承载强调 |
| W2 | WordVoice | 焦点词 eng 0.88 / pit +0.30，邻字 eng 0.38 / pit -0.10 | 对比式强调（不拉时长） |
| W3 | WordVoice | W2 加 bnd=b4（声(4) 后、了(7) 后） | 强调与源语停顿的相互作用 |

每个臂只动一个变量；W0 与 A0 的差值必须单独报告，不能算成控制效果。

## 映射规则（确定性，不含 LLM）

`focus_control.py` 只做三件事：规范化中文字序列、解析焦点跨度、生成控制字典。

1. **焦点跨度**：压倒了 对应字符 5-7（去标点后 13 字）；由 plan.json 声明并在校验时与解析结果比对，不一致直接拒绝。
2. **时长**：dur = round(基线每字时长 x 1.2 / 40ms) x 40ms。基线每字时长是**估计值** 3.04s / 13 = 233.85ms（非实测），所以 dur=280ms；40ms 量化与单字 1400ms 上限由模型决定。
3. **对比式强调**：焦点字抬高能量与音高，**邻字压低**。只有对比才会被听成「重读」；把整句抬高只会变成「喊」。
4. **停顿**：只把 b4（大于 0.4s）放在 Layer 1 有停顿证据的两个位置；bnd 是**类别不是秒数**，不能复制 1.20s / 0.61s。
5. **不复制 F0 曲线**：中文有声调，搬英文音高轮廓会压掉字调。这与阿里云「削弱源语语调」的产品证据、以及 2026-09-22 的接缝负反馈一致。

## 门线（三条分开报）

| 门线 | 判据 | 失败标签 |
|---|---|---|
| 焦点命中 | 至少一个 W 臂盲听命中不少于 2/3 且高于 A0 | focus_not_landed |
| 自然度 | 1-5 分不低于 A0 超过 0.5；无「一顿一顿/机械」 | naturalness_failed |
| 音色 | WavLM cosine 与 A0 差值不超过 0.05，且「是否同一人」不少于 2/3 | timbre_failed |

ASR 回转写**只**作为 diagnostic 记录：机器音频听审已于 2026-10-28 退役，不得当作门禁。

## 本轮已实测

- 离线测试 15 项通过：`python3 -m unittest test_focus_control`
- 冻结调用已 emit 到 `artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006/calls.json`（4 个 W 臂）
- 盲听页 builder 在临时目录 smoke 通过（5 候选、5 播放器、答案折叠），临时目录已删除

    unit        block-59-u006
    chars(13)   而 他 的 吼 声 压 倒 了 撒 但 的 吼 声
    focus       压倒了  span=[5, 7]
    per-char    233.85 ms (baseline 估计值，非实测)
    W0  free mode (no control)
    W1  dur={"5": 280, "6": 280, "7": 280}
    W2  eng={"4": 0.38, "5": 0.88, "6": 0.88, "7": 0.88, "8": 0.38}  pit={"4": -0.1, "5": 0.3, "6": 0.3, "7": 0.3, "8": -0.1}
    W3  eng=(同 W2)  bnd={"4": "b4", "7": "b4"}

## 本机（mbp16，Apple Silicon）实测

环境：macOS 27.2.1 / arm64 / 10 核 / 64 GiB；torch 2.3.1（MPS 可用，但 CosyVoice 代码只认 cuda/cpu，本轮走 CPU）。

### 安装（不要 pip install -e .）

pyproject 里含 onnxruntime_gpu、tensorrt_cu12、deepspeed、verl、ttsfrd、piper_phonemize 等 Linux-only 依赖，直接安装会在 macOS 失败。实测可用集合：

    uv python install 3.10 && uv venv --python 3.10 .venv-wv
    uv pip install --python .venv-wv/bin/python "torch==2.3.1" "torchaudio==2.3.1" "numpy<2"
    uv pip install --python .venv-wv/bin/python onnxruntime openai-whisper inflect hyperpyyaml \
      modelscope wetext torchcrepe "librosa==0.10.2" scipy matplotlib pypinyin cn2an \
      "num2words==0.5.14" einops omegaconf conformer diffusers "transformers==4.51.3" \
      safetensors tokenizers tiktoken "x_transformers==2.11.24" pyyaml regex rich six \
      hydra-core "lightning==2.2.4" gdown pyarrow jiwer kaldialign s3tokenizer rootutils \
      wget zhon pyworld "setuptools==75.8.0"

四个必须记住的坑：

1. setuptools 84 起移除了 pkg_resources，而 Matcha-TTS 的 instantiators 还在 import 它；必须锁 setuptools==75.8.0。
2. hydra-core、lightning、gdown 不在 pyproject 的显式安装路径上，但 import 链会缺；缺一个就报 ModuleNotFoundError。
3. get_dsp.extract_words_dsp 把 CREPE 的 device 硬编码成 cuda；本仓用 wordvoice_local.py 在进程内替换该函数，不修改上游文件。
4. 权重共约 3.9 GB（mms_fa 1.26 GB + Fun-CosyVoice3-0.5B 2.7 GB + WordVoice 0.5B），实测下载约 3 分钟。

### 运行

    cd experiments/layer3-wordvoice-focus-poc
    ../../artifacts/layer3-wordvoice-focus-poc/.venv-wv/bin/python render_wordvoice.py \
      --plan plan.json --out-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006 \
      --allow-missing-source-plan --execute \
      --wordvoice-repo ../../artifacts/layer3-wordvoice-focus-poc/WordVoice-main --device cpu
    ../../artifacts/layer3-wordvoice-focus-poc/.venv-wv/bin/python diagnose_focus.py \
      --plan plan.json --run-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006 \
      --wordvoice-repo ../../artifacts/layer3-wordvoice-focus-poc/WordVoice-main
    python3 build_listen_page.py --run-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006

单臂约 53 秒（含约 12 秒模型加载，RTF 约 5.7）；五臂合计约 5 分钟；--arms 可只跑子集，收据会合并而不是覆盖。

### 五臂产物（24 kHz）

| 臂 | 时长 | RMS | 峰值 | 控制维度 |
|---|---:|---:|---:|---|
| A0 | 3.04s | 0.126 | 0.86 | 无（既有 Qwen 音频） |
| W0 | 4.20s | 0.152 | 0.99 | 自由模式 |
| W1 | 3.64s | 0.166 | 0.99 | dur |
| W2 | 4.32s | 0.147 | 0.91 | eng, pit |
| W3 | 5.56s | 0.136 | 0.99 | bnd, eng, pit |

盲听页：artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006/listen.html（5 候选、顺序按 plan hash 打乱、答案折叠）。

### 声学 shadow 诊断（不是门线）

以下数字属于**第一轮（英文参考音，已否决）**；第二轮中文参考音的对比见 [RESULTS-2026-12-08.zh.md](RESULTS-2026-12-08.zh.md)。

用 MMS-FA 对每条音频做字级对齐后统计焦点字（压/倒/了）与邻字（声/撒）的 RMS 与中位 F0：

| 臂 | 焦点减邻字 | 焦点 F0 | 邻字 F0 |
|---|---:|---:|---:|
| A0 | -0.08 dB | 117.8 Hz | 138.4 Hz |
| W0 | +2.02 dB | 139.5 Hz | 141.6 Hz |
| W1 | +1.10 dB | 136.1 Hz | 151.6 Hz |
| W2 | -2.80 dB | 196.2 Hz | 216.4 Hz |
| W3 | -3.60 dB | 210.5 Hz | 179.3 Hz |

三条读出来的事实：

1. W2/W3 的焦点字比邻字更轻，与请求方向相反；不能声称控制生效。
2. W2/W3 的整句 F0 从约 130 Hz 抬到约 200 Hz，同一讲员不该有这种位移；显式 pit/eng 改变的是整句发声方式，而不是三个字。
3. W1 反而比 W0 更短（3.64s vs 4.20s），说明 dur 值进入了整句规划，不是只作用于焦点词。

注意：这些数字依赖 MMS-FA 对生成音频的字级对齐（无人工 Gold），只作弱证据；强调本身仍只能由人耳判断。

### 仍未验证

- **没有任何人工听审**：五条音频都还没被听过，音色像不像讲员、有没有接缝、重音听感如何，全部 pending。
- 没有做 ABX 或 MUSHRA，也没有 WavLM 相似度（本机没有那份权重）。
- 上表的三条读法还须先排除对齐误差：若 MMS-FA 在这几条音频上对错位，焦点字的 RMS 就不可信。

## 在其它主机上执行（Linux + GPU）

    # 1) 环境（一次性）
    git clone https://github.com/XXH333/WordVoice-main.git && cd WordVoice-main
    conda create -n wordvoice python=3.10 -y && conda activate wordvoice
    pip install -e . && pip install num2words==0.5.14 x_transformers==2.11.24
    bash download_models.sh          # CosyVoice3-0.5B / mms_fa / WordVoice-base-0.5B

    # 2) 回仓库跑
    cd <repo>/experiments/layer3-wordvoice-focus-poc
    python3 render_wordvoice.py --plan plan.json \
      --out-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006 \
      --execute --wordvoice-repo ~/WordVoice-main
    python3 build_listen_page.py --run-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006

`--execute` 会在落盘前记录 plan hash、音频 hash、时长、控制字典与代码 commit；改 plan 或改 hash 会被拒绝覆盖。

## 局域网盲听（手机/其它电脑可直接打开）

    python3 serve_review.py --run-dir ../../artifacts/layer3-wordvoice-focus-poc/2026-12-08-u006 --port 8801

启动后打印所有可用地址（en0 局域网 IP、第二块网卡、Tailscale 的 100.x），页面与 WAV 同目录直接服务。

- 页面上的「提交这条」会 POST 到 /api/answers，按 JSONL 追加进 answers.jsonl，带设备名、客户端地址与 UTC 时间；/api/answers/summary 返回条数。
- 端口冲突要自己避开：本机 8765 被一个 12-03 就在跑的 Python 占着，8790 被 node 占着，撞上会直接报 Errno 48。给 --port 0 可以用系统分配的临时端口，启动日志会打印实际端口。
- 只想给局域网：--host 192.168.1.164。绑 0.0.0.0 会连 Tailscale 接口一起暴露。
- 系统防火墙处于开启状态（stealth off）；手机打不开时先看「允许传入连接」里有没有 Python 的条目。
- 页面里的候选身份仍然折叠，顺序在 blind-order.json；提交只带候选序号，分析时按该文件回连 armId。

## 风险与判停

| 风险 | 处理 |
|---|---|
| 参考片段 12.96s 含 5 句英文，MMS-FA 可能对齐失败或漂移 | 退到首句 0-3s 片段加对应文本重试；对齐失败会表现为克隆音色崩坏 |
| durFactor 1.2 可能不够或过头 | W1 只是对照臂；要梯度时用 slow/neutral/fast 三个候选实测时长再选，不二次调参硬凑 |
| bnd=b4 无上界，总时长可能明显变长 | 记录实测差值，不裁切、不拉伸；越界只报告 |
| 零样本不等于单讲员 SFT | 若 W0 音色明显不像讲员，判 timbre_failed，先解决音色（在 WordVoice 上做单讲员 SFT）再谈控制 |
| 中文之外不可用 | WordVoice 只支持 zh/en；韩语/西语必须另找后端，本 POC 结论不得外推 |

## 下一步

1. 单句五臂跑通，按三条门线出 RESULTS-2026-12-08.zh.md（即使失败也写）。
2. 焦点命中成立，扩到 5 句（不同焦点词、含 2 字词与专名）。
3. 仍成立，才讨论以 DEV-EXP-002 的 challenger 方式注册 adapter；正式替换 Qwen 需要同输入盲听 A/B。
4. 若要正式用于三语：WordVoice 只解 zh；ko/es 走 CosyVoice3 instruct 或另找词级方案。

## 文件

| 文件 | 作用 |
|---|---|
| plan.json | 冻结绑定：单元、文本、基线音频、参考音色、五臂参数、门线 |
| focus_control.py | 校验绑定 + 解析焦点 + 生成控制字典（无 torch，可在本机跑） |
| render_wordvoice.py | 生成 calls.json；在 GPU 主机 --execute 调 WordVoice eval() 并写收据 |
| build_listen_page.py | 打乱顺序的盲听页（答案折叠） |
| test_focus_control.py | 15 项离线测试（含篡改拒绝） |