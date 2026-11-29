# 配音与时长对齐

这份文档解决一个问题：**加了配音之后，怎么让 124 张定长卡和不等长的语音对上，而且看不出接缝。**

---

## 一、先明确一件事：谁迁就谁

**音频是硬约束，画面是弹性预算。**

- 语速不能为了凑画面而改超过 ±8%，否则听着赶或者拖，观众第一秒就出戏。
- 画面可以为了凑音频而伸缩，因为观众对"这张卡多停了半秒"几乎无感。

所以流程是：**先出音频 → 量每句多长 → 再去改卡片的时长**。反过来（先定画面再让 TTS 凑）一定会把语速搞坏。

---

## 二、配音引擎

默认 `edge-tts`：免费、无需 key、有词级边界（字幕节拍最准）、中文质量稳定。

```bash
pip install edge-tts
```

| 引擎 | 何时用 | 代价 |
|---|---|---|
| **edge（默认）** | 中文、要词边界、要免费 | 需要联网 |
| 用户提供的成品音频 | 用户已有配音、或有指定主播 | 要手填时间轴 |
| 本地 TTS（kokoro/piper） | 无网络、隐私要求 | 音色一般、要装模型 |

**音色默认 `zh-CN-YunjianNeural`（男声、沉稳）**，语速 `-6%`（讲解片比原速慢一点更稳）。女声用 `zh-CN-XiaoxiaoNeural`。

不要提供一长串音色让人选。两个候选足够。

---

## 三、逐句合成，不要整段合成

整段合成只有一个总时长，没有句子边界，字幕只能靠估算，一定会漂。

逐句合成才能拿到：每句的精确起止时间 → 字幕精确 → 卡片时长精确。

```bash
python3 scripts/tts_build.py script.json --out build/
```

产出：

```
build/
  lines/l01.mp3 … l14.mp3     逐句音频（带缓存，改一句只重跑一句）
  voice.wav                    拼接后的整轨（48k / 单声道 → 立体声）
  timing.json                  每句起止帧 + 原始时长 + 绑定的卡
```

`timing.json` 结构：

```json
{
  "fps": 30,
  "voice": "zh-CN-YunjianNeural",
  "rate": "-6%",
  "total_frames": 1104,
  "lines": [
    {"id": 1, "text": "你付三十块，种豆的人拿到三毛。", "card": "crane-rise-reveal",
     "audio_sec": 3.42, "start": 12, "end": 115, "frames": 103},
    {"id": 2, "text": "这不是中间商黑心，是一条链太长。", "card": "card-stack",
     "audio_sec": 3.10, "start": 127, "end": 220, "frames": 93}
  ]
}
```

**句间留白**：句与句之间留 0.3–0.4 秒（9–12 帧）。太短听着赶，太长像卡顿。段末（换章节）留 0.8 秒。

**首尾**：开头留 0.4 秒（12 帧）静默再开口，结尾留 1 秒（30 帧）让最后一张卡定格。

---

## 四、核心：时长对齐协议

### 4.1 为什么不能"暂停等待"

最直觉的做法是：卡播完了，画面停住，等这句话念完。

**这个做法是错的。** 原因有三个：

1. 最后一帧钉在屏幕上，人眼立刻察觉"视频卡了"
2. 停顿超过 1 秒，观众手指就划走了
3. 停顿时长不可控——一句话可能停 2 秒，也可能停 0.2 秒，节奏全乱

它只能作为**最后兜底**，且必须挂在"本身还在动的卡"上（缓慢推近、粒子漂浮），纯静止字卡绝对不能用。

### 4.2 正解：只伸缩 hold 段

任何一张动效卡，时间轴都隐含三段：

```
[ 入场 in ]────────[ 停留 hold ]────────[ 出场 out ]
   0.4s                可变                0.4s
```

- **入场**：元素飞入、构建、生长。节奏是手调的，改了就毁。
- **停留**：画面已经成型，只是停在那里让人看清。**这一段可以任意伸缩，观众察觉不到。**
- **出场**：淡出、撤场、转场。同样不能动。

所以对齐的做法是：**入场和出场按原速播，只把停留段拉长或缩短。**

### 4.3 实现：时间重映射，不改卡

124 张卡不可能逐张改时间轴。用一个重映射函数，把"播放进度"非线性地映射到"原卡时间"：

```ts
// 输入：当前帧 n（0..target-1），原卡帧数 cardFrames，目标帧数 target
// 输出：应该显示原卡的第几帧
export function remapFrame(n: number, cardFrames: number, target: number): number {
  if (target === cardFrames) return n;            // 不需要对齐

  const head = Math.round(cardFrames * 0.15);     // 入场，原速
  const tail = Math.round(cardFrames * 0.15);     // 出场，原速
  const midSrc = cardFrames - head - tail;        // hold 原长
  const midDst = target - head - tail;            // hold 目标长

  // 目标太短，中段被压没了 → 调用方应改走拆镜，不该走到这里
  if (midDst <= 0) return Math.min(cardFrames - 1, Math.round(n * cardFrames / target));

  if (n < head) return n;                                    // 入场段 1:1
  if (n >= target - tail) return cardFrames - (target - n);  // 出场段 1:1

  const t = (n - head) / midDst;                             // 0..1
  return Math.round(head + t * midSrc);                      // 中段线性缩放
}
```

用法：卡片的 composition 里所有 `useCurrentFrame()` 换成 `remapFrame(useCurrentFrame(), CARD_FRAMES, TARGET_FRAMES)` 的结果。

这一段不改变卡的任何代码，只改"喂给卡的帧号"。

### 4.4 五档处理

不能无限拉伸。**卡比语音长时，优先截断；卡比语音短时，优先换卡。** 压缩只在 8% 以内使用。

设 `r = 音频帧 ÷ 卡帧`：

| r | 模式 | 做法 | 完整播放？ |
|---|---|---|---|
| 0.92 – 1.08 | `micro` | 微伸缩 hold | 是 |
| 0.85 – 0.92 | `shrink` | 缩 hold 到 0.79–1.0× | 是 |
| 1.08 – 1.55 | `stretch` | 拉 hold 到 1.0–1.8× | 是 |
| **< 0.85** | `cut` | **截断**：入场 1:1 播完，hold 播到语音结束就切，末尾 6 帧淡出 | 否 |
| > 1.55 | `split` | 换一张更长的卡，或拆成两张 | — |

为什么 r < 0.85 用截断而不是压缩：一张 5.5 秒的卡配 3.5 秒的语音，若压缩 hold 对齐，中段要以 2 倍速通过，画面像被快进。截断只丢掉"出场"，入场和 hold 的前段都是原速，观众看到的是"镜头没走完就切"——这在信息流里是常态，不会觉得异常。

为什么 r > 0.85 才允许完整播放：8% 以内的 hold 伸缩肉眼不可辨，超过 8% 就进入"感觉得到"的区间。给一个明确的分界，比让模型每次凭感觉判断更稳。

**最优解是不需要对齐**：选卡时就按句长选（`pick_cards.py --dur 3.5`），r 落在 0.85–1.15，全片几乎不用调。

### 4.5 计算

```bash
python3 scripts/align_timing.py build/timing.json --shoot shots.json --out build/plan.json
```

它做四件事：

1. 读每句的 `frames`（音频帧数）和绑定的卡的 `card_frames`（卡库原始帧数）
2. 算 `r = frames / card_frames`
3. 按五档判定 `mode`（`native` / `micro` / `shrink` / `stretch` / `cut` / `split`）
4. 输出 `plan.json`：每卡的 `from` / `to` / `target_frames` / `head` / `tail` / `mid_src` / `mid_dst` / `fade_out`

`plan.json` 真实输出：

```json
{
 "fps": 30,
 "total_frames": 558,
 "shots": [
  {"id": 1, "card": "crane-rise-reveal", "card_frames": 165,
   "target_frames": 106, "from": 12, "to": 118,
   "mode": "cut", "delta": -0.358,
   "head": 25, "tail": 0, "mid_src": 140, "mid_dst": 81,
   "hold_speed": 1.0, "fade_out": 6, "fallback": null},
  {"id": 3, "card": "chart-live-moves", "card_frames": 192,
   "target_frames": 151, "from": 250, "to": 401,
   "mode": "shrink", "delta": -0.214,
   "head": 29, "tail": 29, "mid_src": 134, "mid_dst": 93,
   "hold_speed": 0.69, "fade_out": 0, "fallback": null}
 ],
 "warnings": [
  {"shot": 4, "card": "fracture",
   "msg": "只播到 15%，画面刚入场就切了，观众看不清是什么；换一张 0.8s 左右的卡"}
 ]
}
```

`cut` 模式的工程侧用法：**不做 remap**，直接让这个镜头的 `durationInFrames = target_frames`，末尾 6 帧叠一个 opacity 1→0 的淡出层。卡本身一行代码都不用改。

`micro` / `shrink` / `stretch` 才用 `remapFrame`。

`warnings` 分两级：带 `"level": "info"` 的是提示（截断属正常），不带的必须处理。

### 4.6 卡比语音短怎么办（r > 1.55）

不能靠"停住画面"等，也不能硬拉到 2 倍慢。

两个正解：

1. **换一张更长的卡**：`pick_cards.py --dur <句长>` 直接筛，124 张里几乎总有接近的
2. **拆成两张卡**：这句话前半用一个镜头、后半用另一个，中间插一张 bridge；长句本来就该有两个视觉落点

**不要**给句子加停顿来填满画面——那是把音频搞坏，而且停顿听起来像卡带。

### 4.7 卡比语音长怎么办（r < 0.85）

最常见的情况。**截断，不压缩。**

- 入场按原速播完（观众要看清楚这是什么）
- hold 播到语音结束就切
- 出场丢掉，用 6 帧淡出盖住接缝

例外：如果只播到 45% 以下，说明这张卡对这句话来说太大——1 个字配 5 秒的卡。这时不是截断的问题，是**选错卡**，换一张短的。

`align_timing.py` 会对 < 45% 的截断报 error 级警告，就是拦这个。

---

## 五、字幕同步

有配音时，字幕不能按"平均分配"排，要按词边界。

`tts_build.py` 按**字数比例**把一句的时长切给各字幕块，产出：

```
build/subs.json   每块字幕的 [start_frame, end_frame]
```

字数比例是可靠的近似：中文语音的语速在同一句内基本均匀，块与块之间又都在标点处断开，实测误差通常在 0.15 秒内，肉眼不可辨。

想更准可以走词级时间戳（`edge-tts` 的 `WordBoundary` 事件），但收益很小、代码复杂度高，默认不做。真正要精确对齐的是**句子**边界，那个由逐句合成保证。

规则：

1. **一块字幕 ≤16 字**，超过就切（在标点处切，不在词中间切）
2. 字幕**跟着音频走**，不跟着画面走。一句话跨两张卡时，字幕连续，不重置
3. 字幕**提前 2 帧出现、延后 2 帧消失**，避免和语音严丝合缝导致的"跳字"感
4. 字幕基线固定，**不随卡片变化**——这是全片统一感的来源

---

## 六、没有配音时

`plan.json` 退化成"每卡原时长累加"：

```json
{"id": 1, "card": "crane-rise-reveal", "card_frames": 165,
 "target_frames": 165, "from": 0, "to": 165, "mode": "native", "scale": 1.0}
```

工程照旧读 `plan.json`，不需要分支。这样"有配音"和"没配音"走同一套代码，只是 `target_frames` 的来源不同。

---

## 七、常见故障

| 现象 | 原因 | 处理 |
|---|---|---|
| 字幕比声音慢半拍 | 用了整段合成，时间靠估算 | 改逐句合成 |
| 每句开头吞字 | 句首静音被裁太狠 | 句首保留 0.15s，不要裁到 0 |
| 画面明显卡住 | hold_speed < 0.45 | 拆镜或换短卡，别硬拉 |
| 画面像快进 | hold_speed > 1.8 | 换长卡，或拆成两卡 |
| 音画总长对不上 | 句间 gap 没算进 total_frames | `total_frames` 由 `timing.json` 决定，不要手算 |
| 换音色后字幕全错 | 缓存键没含音色 | 缓存键必须含 engine + voice + rate |
