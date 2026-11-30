<!-- 本文件面向人类读者（GitHub 首页、交接说明）。Agent 不读它，运行规则以 SKILL.md 为准。 -->

# 代码视频导演 · code-video-director

用代码逐帧渲染做**全流程**讲解视频（video-as-code），不调用任何视频生成模型。

给一个专题，从文案到成片一条龙：选效果档 → 定稿 → 六位骨架选卡 → 关系→动作自检 → 三引擎路由 → 可选 AI 配音并自动对齐 → 可选 BGM/音效 → 预检 → 交付。

## 四个必问的决策

开工前不猜这四件事，猜错就是整条片子白做。

| # | 决策 | 默认 | 什么时候可以直接做 |
|---|---|---|---|
| **D0** | 要什么效果 | 按题材回落 | 用户已描述调性；否则问一次三选一 |
| **D1** | 文案与叙事从哪来 | 无 | 用户给的稿能直接念 |
| **D2** | 卡库够不够用 | **够用** | 永远默认卡库；不够用时整镜外包给 `anything-to-explainer`，需用户同意 |
| **D3** | 要不要配音 | 无 | 用户明确说过要 / 不要 |

### D0：效果档（一次三选一，不是问卷）

D1 判定完、写稿之前问一次，把节奏、视觉、声音、引擎倾向打包定下，避免 agent 从 124 张卡里瞎猜调性：

| 档 | 节奏 | 视觉 | 声音 | 引擎倾向 |
|---|---|---|---|---|
| **信息流快剪** | 跳切、单镜 2–4s | 卡库蒙太奇 | 字幕 + 音效（可选 BGM） | shotcraft |
| **讲解稳片** | 中速、单镜 4–7s | 卡库 + 图表 | 配音 + BGM | shotcraft + iart |
| **视觉片头** | 慢、连续运镜 | 整页排版 | BGM 为主 | hyperframes |

用户说"你定"时按题材回落（横评→快剪、科普→稳片、品牌→片头），并说明走哪档。档位只是预设，D3 配音仍以用户显式回答为准。

## 三个引擎

| 引擎 | 本质 | 做什么 | 不做 |
|---|---|---|---|
| **shotcraft** | React + Remotion，124 张镜头配方卡 | 信息流短视频、UI 卡片、榜单、快节奏竖屏、中文字幕 | 单镜头长时间连续生长、曲线跟拍、真人 |
| **iart（light tier）** | 单个 HTML + Canvas `draw(t)` 纯函数 | 曲线 / 柱状 / 粒子，一张画面讲透一件事 | 多镜头叙事、复杂排版 |
| **hyperframes** | HTML + CSS + GSAP → headless Chrome | 复用现成网页、整页排版、连续运镜 | 官方渲染路径不可靠，需自建 seek |

**本技能内部没有"自己写一套组件"这条路。** 卡对不上构图时：换同族卡 → 改卡内文案/配色/坐标 → 整页交给 hyperframes → 都不行才向用户申请，把**这一镜外包给技能 `anything-to-explainer`**。

外包的含义：由它手写组件、单独渲成一个成品 mp4 交回来，CVD 当素材播（`<OffthreadVideo src="shots/s07.mp4">`）。CVD 侧零代码耦合，也绝不留 `src/shots/CUSTOM/` 这类入口。硬约束：只能用在硬切位、全片最多 2 个、不带字幕与音轨。详见 `references/outsource-shot.md`。

## 一条专题怎么走

```bash
# 1 选卡：六位骨架 × 每位的三张候选
python3 scripts/pick_cards.py --topic "AI 订阅套餐横评，价格与额度对比"
python3 scripts/pick_cards.py --topic "..." --json > shots.json

# 有配音时，按句长选卡，让卡长贴着语音，后面几乎不用对齐
python3 scripts/pick_cards.py --topic "..." --dur 3.5

# 2 人工定卡后，路由到引擎
python3 scripts/route.py shots.json

# 3 配音（D3 = 要）
python3 scripts/tts_build.py script.json --out build/
python3 scripts/align_timing.py build/timing.json --shoot shots.json --out build/plan.json

# 4 渲染前先出 3 帧自检
bash scripts/preflight.sh src/index.ts <CompositionId> 0 470 801

# 5 出片后核查规格与关键帧
bash scripts/verify_video.sh out/xxx.mp4 0.5 3.2 8.0
```

六位骨架：钩子（0–4s）→ 定义（4–9s）→ 证据（9–17s）→ 对比（17–25s）→ 结论（25–31s）→ 收尾（31–36s）。专题没有某一位就直接删，别硬凑；需要过渡时插一张 `bridge` 转场卡。超过 36 秒的长片，六位可循环成多个章节。

## 音画对齐：不让画面停下来等声音

卡是定长的（2–8 秒），语音是不等长的（一句话可能 0.8 秒，也可能 6 秒）。对齐的做法不是"画面暂停等配音"，而是**只伸缩卡片的 hold 段**。

设 `r = 音频帧 ÷ 卡帧`：

| r | 做法 |
|---|---|
| 0.92–1.08 | 微伸缩 hold，完整播放 |
| 0.85–0.92 | 缩 hold，完整播放 |
| 1.08–1.55 | 拉 hold，完整播放 |
| **< 0.85** | **截断**：入场播完，播到语音结束就切，末 6 帧淡出 |
| > 1.55 | 换长卡，或拆成两张 |

为什么卡比语音长时截断而不是压缩：压缩要 2 倍速通过中段，画面像被快进；截断只是"镜头没走完就切"，在信息流里是常态。

最省事的做法是**选卡时就选对**——`--dur` 让 r 落在 0.85–1.15，全片几乎不用调。

## 目录

```
SKILL.md                 运行规则：四个决策、六道闸、五档对齐、外挂镜头
references/
  cards-index.md        124 张卡的人读表（卡名/类别/时长/能量/版式/适合位）
  cards-index.json      同内容机器读版，pick_cards.py 直接吃
  intake.md             D0 效果档与 D1/D2/D3 的问法与判定、文案三种入口的流程
  audio-and-timing.md   配音引擎、逐句合成、五档对齐协议与 TS 实现、字幕同步
  outsource-shot.md     外挂镜头：申请四要素、brief 字段、交付契约、四条硬约束
  meaning-to-motion.md  内容关系 → 可视动作映射；定卡后写分镜前读（防逐句贴卡 PPT）
  style-to-card.md      画风原文 → 卡参数六项；跨镜统一与多章风格
  music-and-sound.md    BGM 四案、时间窗、与口播关系、音效卡点、混音
  attribution.md        三份方法文档的外部来源与许可边界
  routing.md            镜头标签定义、完整路由表、混合编排
  pitfalls.md           各引擎启动命令与已验证的崩溃修复（2 核/4GB 必读）
  presets.md            画幅、配色、字体、字幕、命名、渲染命令模板
  cases.md              真实案例的路由结果与复刻保真度
scripts/
  pick_cards.py         专题 → 六位候选卡 + shots 骨架（--dur 按句长筛卡）
  route.py              镜头表 → 引擎，含 14 条自检用例（--test）
  tts_build.py          逐句配音 + 缓存 + timing.json + subs.json
  align_timing.py       音频帧 × 卡帧 → 五档对齐方案 plan.json
  build_cards_index.py  卡库变动后重建索引
  preflight.sh          3 帧预检 + 空帧判定 + 联系表
  verify_video.sh       交付核查：规格 + 关键帧联系表
agents/                 豆包 / OpenAI 的 display_name 与触发策略
```

## 依赖

- Python 3（`pick_cards` / `route` 只用标准库；配音另需 `pip install edge-tts`）
- Node 22 + Remotion 4.0.484 工程（shotcraft 侧）
- ffmpeg / ffprobe（配音拼接、抽帧、规格核查）
- Chrome + puppeteer-core（hyperframes 自建 seek 渲染）

## 已知限制

- 选卡打分是"关键词 × 位亲和 × 能量 × 时长"的规则，不做语义理解；脚本只负责把候选排得有依据，**终选仍需人拍板**。
- `cards-index` 是卡库快照。卡库新增/改名/改时长后跑 `scripts/build_cards_index.py --library <library.json>` 重建。
- 字幕块按字数比例分时（误差通常 <0.15s），不走词级时间戳。
- 配音默认 edge-tts，需要联网；离线场景要自己提供成品音频或换本地 TTS。
- `route.py --test` 的 14 条用例覆盖的是路由边界，不覆盖画面审美。
- hyperframes 官方渲染路径会出 0 帧，必须自建 `seek(t)` 逐帧截图；且 `code-slice-hero`、`chromatic-radial-split` 在本机 seek 无效，`aurora` 需 WebGPU。
- iart 体系只有规格与 starter，没有预置成片样片。
- 文档里的命令用 `python3` / `bash`；Windows 环境换成 `python` / PowerShell。
- **BGM 仍需外部生成**：CVD 只给四案方案、时间窗、卡点与混音原则（`references/music-and-sound.md`），不内置音乐生成器；要音频自行接 ACE-Step 等本机工具。
- **画风能力受卡库限制**：`style-to-card.md` 教怎么在选定卡上落画风，但 124 卡本身的构图/材质范围决定了上限；超出范围走外挂镜头协议。

## 方法层补充（v1.1）

CVD 原有强项是"选卡 → 路由 → 对齐 → 验收"的执行链，缺的是三层方法。已补为纯文档，不改脚本、不改路由规则、不增加运行时依赖：

| 缺口 | 补的文档 | 何时用 |
|---|---|---|
| 选完卡不知道"这一镜靠什么变化承载意思"，容易做成逐句贴卡 | `references/meaning-to-motion.md` | 闸三定卡后、写分镜前 |
| 只会改配色，不会把指定画风落到卡上 | `references/style-to-card.md` | 需要指定画风或复刻参考片时 |
| 完全没有 BGM 层 | `references/music-and-sound.md` | 要音乐/音效时 |

三份文档的方法参考了外部项目并按其骨架重写，来源、快照 commit 与许可边界见 [references/attribution.md](references/attribution.md)：**未复制其代码，未引入其目录结构，不产生运行时依赖。**

## 它不做什么

这是**专题片**，不是人物片。它解释"一件事怎么运转"，不负责"一个人怎么让人记住"。

要拍被辜负、有遗憾、一生坎坷的人物片，用 [person-story-video](https://github.com/109751269-sketch/person-story-video)。

## 安装

把这个文件夹放到技能目录即可：

- 豆包 / 本地 agent：`~/.agents/skills/code-video-director`（Windows 为 `C:\Users\<用户>\.agents\skills\code-video-director`）
- 或工作区：`<workspace>/.user_skills/code-video-director`
- WorkBuddy / CodeBuddy：`~/.codebuddy/skills/code-video-director`

GitHub 镜像：https://github.com/109751269-sketch/code-video-director
