# 系列各篇标题表

本文件登记已由用户审定的各篇证道标题译名，供每周元数据批准、页面 `title` 字段和海报使用。系列名仍以[系列名称表](series-terminology.zh.md)为准；本表不改动那张表，也不进入冻结翻译政策的哈希。译名是本项目采用的译名，不是 Mariners Church 官方译名。

## 使用方式

- 某周来源确认后，按英文原标题和经文在本表找到该篇；英文标题与官方页面一致时，直接采用本表三语标题作为已批准的本篇标题，不再单独请用户批准标题。讲员、日期、经文等其他元数据仍按[每周发布](tongxing-weekly-release.zh.md)流程核对。
- 页面名称仍按「系列名 · 本篇标题」组合，例如「启示录：耶稣带来的安慰与盼望 · 耶稣得胜」。
- 实际英文标题、经文或排期与本表不符时，不套用本表，按原流程向用户确认，并在这里更新。
- 周六自动周产（`tools/ops/weekly_auto.py`）按主日日期读本表，作为开工页的讲题默认值和页面的系列、经文来源；`publish-intent.json` 的 `title.fromTable` 为真才说明那一次运行的页面取自本表。其他生产路线没有接入本表，登记在这里不证明它们读取过。
- 本表不是开工的前提。某一周还没登记时照常开工，讲题在发布授权之前补进那一期的标题记录（[周更生产 · 讲题可以后补](weekly-auto-production.zh.md#讲题可以后补)）；发布之后再把那一篇补进本表，供海报和后续各周使用。

## 启示录：耶稣带来的安慰与盼望（`revelation-comfort-and-hope`）

来源：[官方系列页](https://www.marinerschurch.org/series/revelation/)，2026-10-24 核对英文标题、经文和已列出的日期、讲员。系列期间为 2026-09-10 至 11-29。第 7–12 周官方页只列标题和经文，未列日期和讲员；下表日期按每周日顺推，生产时以当周来源为准。三语译名由用户于 2026-10-24 审定。

| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |
|---|---|---|---|---|---|---|---|
| 1 | 2026-09-13 | Jesus is with you | 启 1 | Eric Geiger | 耶稣与你同在 | 예수님은 여러분과 함께하십니다 | Jesús está contigo |
| 2 | 2026-09-20 | Jesus promises | 启 2–3 | Eric Geiger | 耶稣赐下应许 | 예수님은 약속하십니다 | Jesús promete |
| 3 | 2026-09-27 | Jesus is worthy | 启 4–5 | Eric Geiger | 耶稣配得敬拜 | 예수님은 경배받기에 합당하십니다 | Jesús es digno de adoración |
| 4 | 2026-10-04 | Jesus judges and keeps | 启 6–8:1 | Eric Geiger | 耶稣审判，也保守 | 예수님은 심판하시고 지키십니다 | Jesús juzga y guarda |
| 5 | 2026-10-11 | Jesus warns | 启 8–9 | Steve Bang Lee | 耶稣发出警戒 | 예수님은 경고하십니다 | Jesús advierte |
| 6 | 2026-10-18 | Jesus sends and resurrects His own | 启 10–11 | Steve Bang Lee | 耶稣差遣属祂的人，并使他们复活 | 예수님은 자기 백성을 보내시고 다시 살리십니다 | Jesús envía y resucita a los suyos |
| 7 | 2026-10-25（推算） | Jesus wins | 启 12–13 | 待核 | 耶稣得胜 | 예수님은 승리하십니다 | Jesús vence |
| 8 | 2026-11-01（推算） | Jesus marks His own | 启 14 | 待核 | 耶稣为属祂的人盖印 | 예수님은 자기 백성에게 인을 치십니다 | Jesús sella a los suyos |

2026-10-31：用户把第 8 周中文标题由「耶稣为属祂的人加上印记」改为「耶稣为属祂的人盖印」；该篇尚未发布，直接更新表内值，韩文／西班牙语不变。
2026-11-07：第 9 周按 2026-11-07 周六 17:30 场实录核对——讲员自述「Eric, why are you apologizing for me?」，用户在同一次对话确认是 Eric Geiger；日期由「推算」改为实际周末 2026-11-08。

| 9 | 2026-11-08 | Jesus is just and will bring sin to its end | 启 15–16 | Eric Geiger | 耶稣是公义的，必终结罪恶 | 예수님은 공의로우시며 죄를 끝내실 것입니다 | Jesús es justo y pondrá fin al pecado |
| 10 | 2026-11-15（推算） | Jesus is better than this world | 启 17–19:10 | 待核 | 耶稣胜过这世界 | 예수님은 이 세상보다 더 귀하십니다 | Jesús es mejor que este mundo |
| 11 | 2026-11-22 | Jesus will return | 启 19:11–21:8 | Eric Geiger | 耶稣必再来 | 예수님은 다시 오실 것입니다 | Jesús volverá |
| 12 | 2026-11-29（推算） | Jesus will make all things new | 启 21:9–21 | Christine Caine | 耶稣必更新万有 | 예수님은 만물을 새롭게 하실 것입니다 | Jesús hará nuevas todas las cosas |

2026-11-28：第 12 周按当晚 17:30 场的 Drive 来源开工；用户在同一次对话确认讲员是 Christine Caine，表内讲员由「待核」改为 Christine Caine，日期仍为推算的 2026-11-29。

### 已发布页面与本表的差异

第 1–6 周在本表登记前已经发布。以下周次的已发布中文标题与本表不同；用户 2026-10-24 决定已发布页面保持原标题，不改目录；这些周次重做或补发时沿用已发布标题，本表写法只作参考。第 4、5 周的已发布写法来自海报提示词和复盘报告，尚未逐条对照线上目录。

| 周次 | 本表 | 已发布 |
|---|---|---|
| 3 | 耶稣配得敬拜 | 耶稣配得 |
| 4 | 耶稣审判，也保守 | 耶稣审判并保守 |
| 5 | 耶稣发出警戒 | 耶稣警告 |
| 6 | 耶稣差遣属祂的人，并使他们复活 | 耶稣差遣并使属祂的人复活 |

## 意想不到的圣诞（`shocking-christmas`）

来源：[官方系列页](https://www.marinerschurch.org/series/shocking-christmas/)（2026-12-03–13）与 2026-12-05 官方 Week 1 小组教材（路加福音 2:8–12，Main Point「God is for the unwanted and the unworthy」）。三语系列名由用户 2026-12-05 审定：中文「意想不到的圣诞」、韩语「뜻밖의 크리스마스」、西语「Una Navidad sorprendente」。

英文本篇标题目前来自 2026-12-05 19:00 PT 发布的 If I Had More Time 第 190 集与系列简介，官网 `/message/` 页面尚未上线；讲员与经文范围也待官网核对。若上线后的英文标题与本表不符，按「使用方式」重新确认，不静默套用。

| 周次 | 日期 | 英文原标题 | 经文 | 讲员 | 中文 | 韩文 | 西班牙语 |
|---|---|---|---|---|---|---|---|
| 1 | 2026-12-06 | Our loving God wants the unwanted | 路 2:8–12 | 待核 | 爱我们的神看重被轻看的人 | 사랑의 하나님은 아무도 원하지 않는 사람들을 원하십니다 | Nuestro Dios de amor quiere a quienes nadie quiere |
| 2 | 2026-12-13 | Our perfect God does the miraculous with imperfect people | 路 1:26–38 | Doug Fields | 我们完美的神借着不完美的人行神迹 | 완전하신 우리 하나님은 불완전한 사람들을 통해 기적을 행하십니다 | Nuestro Dios perfecto hace milagros con personas imperfectas |

2026-12-12：第 2 周按当晚 17:30 场的 Drive 来源开工（Saturday_530pm_Live__1080.mp4，1847.14 秒）。用户在同一次对话确认讲员是 Doug Fields、英文本篇标题为 Our perfect God does the miraculous with imperfect people；经文范围取转录里直接读经的路加福音 1:26–38（天使加百列向马利亚报信，读到「因为，出于神的话，没有一句不带能力的」）。三语标题由助手拟出、用户 2026-12-12 同意：中文「我们完美的神借着不完美的人行神迹」、韩语「완전하신 우리 하나님은 불완전한 사람들을 통해 기적을 행하십니다」、西语「Nuestro Dios perfecto hace milagros con personas imperfectas」。
