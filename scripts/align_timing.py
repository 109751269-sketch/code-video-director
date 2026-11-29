#!/usr/bin/env python3
"""时长对齐：把每句音频的帧数，对到每张卡的原始帧数上。

用法：
    python3 scripts/align_timing.py build/timing.json --shoot shots.json --out build/plan.json

不给 --shoot 时，卡片时长从 references/cards-index.json 的 secs 字段取。

对齐规则（按 r = 音频帧 / 卡帧 判定，命中即停）：
    0.92 – 1.08        micro     极小伸缩，肉眼不可辨
    0.65 – 0.92        shrink    卡略长：只缩 hold，中段略快，入场出场原速
    1.08 – 1.60        stretch   卡略短：只拉 hold，中段略慢
    < 0.65             cut       卡太长：截断播放（入场完整、hold 播一半就切），末尾 6 帧淡出
    > 1.60             split     卡太短：一张卡承载不了，换长卡或拆成两张

为什么不是"无限压缩"：5 秒的卡配 3 秒的语音，若靠压缩 hold 对齐，中段要 2 倍速通过，
画面像被快进。截断更自然——信息流里"镜头没走完就切"是常态，观众不会觉得异常。

输出 plan.json：每卡的 from / to / target_frames / mode / head / tail / mid_src / mid_dst / hold_speed。
工程侧用 remapFrame(n, card_frames, target_frames) 消费（cut 模式不需要 remap，直接截），
见 references/audio-and-timing.md。
"""

import argparse
import json
import os
import sys

HEAD_RATIO = 0.15      # 入场占卡长比例，与卡库动效惯例一致
TAIL_RATIO = 0.15      # 出场占卡长比例
HOLD_MIN = 0.45        # hold 最慢速度，再慢就"卡住"
HOLD_MAX = 1.80        # hold 最快速度，再快就"快进"
CUT_FADE = 6           # 截断时末尾淡出帧数，盖住硬切接缝


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def card_seconds_map(cards_path):
    data = load_json(cards_path)
    out = {}
    for c in data.get("cards", []):
        if isinstance(c.get("secs"), (int, float)):
            out[c["name"]] = float(c["secs"])
    return out


def shots_override(shots_path):
    """shots.json 里若显式给了 dur（秒）或 card_frames，优先用它。"""
    if not shots_path or not os.path.exists(shots_path):
        return {}
    data = load_json(shots_path)
    out = {}
    for s in data.get("shots", []):
        key = s.get("card") or s.get("name")
        if not key:
            continue
        if isinstance(s.get("card_frames"), int):
            out[key] = {"frames": s["card_frames"]}
        elif isinstance(s.get("dur"), (int, float)):
            out[key] = {"seconds": float(s["dur"])}
    return out


def classify(r):
    # 完整播放优先：差额能靠 hold 微伸缩吸收的，就不截断（保住精心做的出场）
    if 0.92 <= r <= 1.08:
        return "micro"
    if 0.85 <= r < 0.92:
        return "shrink"
    if 1.08 < r <= 1.55:
        return "stretch"
    if r < 0.85:
        return "cut"
    return "split"


def solve(card_frames, target, mode):
    """算 remap 参数。卡太短时回退到线性缩放，避免除零。"""
    head = round(card_frames * HEAD_RATIO)
    tail = round(card_frames * TAIL_RATIO)

    if mode == "cut":
        # 截断：从头 1:1 播到 target 就切，出场天然被裁掉，靠末尾淡出兜住接缝
        return {"head": head, "tail": 0,
                "mid_src": max(0, card_frames - head),
                "mid_dst": max(0, target - head),
                "hold_speed": 1.0, "fade_out": CUT_FADE, "fallback": None}

    mid_src = max(0, card_frames - head - tail)
    mid_dst = target - head - tail

    if mid_src <= 0 or mid_dst <= 0:
        return {"head": head, "tail": tail, "mid_src": mid_src, "mid_dst": mid_dst,
                "hold_speed": None, "fade_out": 0, "fallback": "linear"}

    return {"head": head, "tail": tail, "mid_src": mid_src, "mid_dst": mid_dst,
            "hold_speed": round(mid_dst / mid_src, 3), "fade_out": 0, "fallback": None}


def main():
    p = argparse.ArgumentParser(description="音频 × 卡长 → 对齐方案")
    p.add_argument("timing", help="tts_build.py 产出的 timing.json")
    p.add_argument("--shoot", help="shots.json（可选，覆盖卡片时长）")
    p.add_argument("--cards", default=None, help="cards-index.json 路径")
    p.add_argument("--out", default=None, help="plan.json 输出路径")
    p.add_argument("--fps", type=int, default=None, help="帧率，默认取 timing.json")
    args = p.parse_args()

    timing = load_json(args.timing)
    fps = args.fps or int(timing.get("fps", 30))

    cards_path = args.cards or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "references", "cards-index.json")
    secs = card_seconds_map(cards_path) if os.path.exists(cards_path) else {}
    over = shots_override(args.shoot)

    plan_shots = []
    warnings = []

    # frames 与 start/end 一致性检查：改了 frames 却没重排 start/end 时，
    # plan.json 会静默错位（画面按旧轴走，音频按新轴走），而且事后查不出来。
    # 重排时**保留每句之间原有的间隔**——章节末多停 1.5s 是刻意的，不是错位。
    _lines = timing.get("lines", [])
    _lead = int(timing.get("lead", 0))
    _gap = int(timing.get("gap", 0))
    # 先记下每句与上一句的实际间隔（首句用 lead）
    _spacing = []
    _prev_end = None
    for _l in _lines:
        _s = int(_l.get("start", 0))
        _spacing.append(_lead if _prev_end is None else max(0, _s - _prev_end))
        _prev_end = int(_l.get("end", _s + int(_l["frames"])))

    _cur = _lead
    _drift = 0
    for _i, _l in enumerate(_lines):
        if int(_l.get("start", _cur)) != _cur or int(_l.get("end", 0)) != _cur + int(_l["frames"]):
            _drift += 1
        _l["start"] = _cur
        _l["end"] = _cur + int(_l["frames"])
        _cur = _l["end"] + (_spacing[_i + 1] if _i + 1 < len(_spacing) else _gap)
    if _drift:
        warnings.append({
            "shot": 0, "level": "info",
            "msg": f"timing.json 里有 {_drift} 句的 start/end 与 frames 不一致，已按 frames 重排轴（保留原有句间隔）",
        })

    for line in timing.get("lines", []):
        sid = line["id"]
        card = line.get("card") or ""
        target = int(line["frames"])

        # 外挂镜头：卡库没有这张卡，由技能 anything-to-explainer 渲成成品 mp4。
        # 它的时长天然等于音频帧数（画面跟着声音走），不需要 remap，也不需要逼近卡库时长。
        is_external = (
            card in ("outsource", "external")
            or line.get("source") == "anything-to-explainer"
        )
        if is_external:
            entry = {
                "id": sid, "card": card or "outsource",
                "card_frames": target, "target_frames": target,
                "from": int(line["start"]), "to": int(line["end"]),
                "mode": "external", "delta": 0.0,
                "head": 0, "tail": 0, "mid_src": 0, "mid_dst": 0,
                "hold_speed": None, "fallback": None,
                "source": "anything-to-explainer", "needs_mp4": True,
            }
            plan_shots.append(entry)
            continue

        if card in over:
            if "frames" in over[card]:
                card_frames = over[card]["frames"]
            else:
                card_frames = round(over[card]["seconds"] * fps)
        elif card in secs:
            card_frames = round(secs[card] * fps)
        else:
            card_frames = target
            if card:
                warnings.append({"shot": sid, "card": card,
                                 "msg": "卡库里没有这张卡，按 native 处理（时长=音频）"})

        if card_frames <= 0:
            card_frames = target

        d = (target - card_frames) / card_frames
        r = target / card_frames
        mode = classify(r) if card_frames != target else "native"
        remap = solve(card_frames, target, mode)

        entry = {
            "id": sid,
            "card": card,
            "card_frames": card_frames,
            "target_frames": target,
            "from": int(line["start"]),
            "to": int(line["end"]),
            "mode": mode,
            "delta": round(d, 3),
            **remap,
        }
        plan_shots.append(entry)

        hs = remap.get("hold_speed")
        if mode in ("micro", "shrink", "stretch") and hs is not None and (hs < HOLD_MIN or hs > HOLD_MAX):
            warnings.append({
                "shot": sid, "card": card,
                "msg": f"hold_speed={hs} 越界（{HOLD_MIN}–{HOLD_MAX}），画面会{'卡住' if hs < HOLD_MIN else '快进'}，建议换时长更接近的卡",
            })
        if mode == "cut":
            cut_pct = round(100 * target / card_frames)
            if cut_pct < 45:
                warnings.append({
                    "shot": sid, "card": card,
                    "msg": f"只播到 {cut_pct}%，画面刚入场就切了，观众看不清是什么；换一张 {target / fps:.1f}s 左右的卡，或把这张卡留给更长的句子",
                })
            else:
                warnings.append({
                    "shot": sid, "card": card,
                    "msg": f"卡播到 {cut_pct}%（截断，出场被裁），属正常快剪；若想播完整张卡，换一张 {target / fps:.1f}s 左右的卡",
                    "level": "info",
                })
        if mode == "split":
            warnings.append({
                "shot": sid, "card": card,
                "msg": f"音频比这张卡长 {d:+.0%}，一张卡承载不了；换一张 {target / fps:.1f}s 的卡，或把这句话拆成两张卡",
            })
        if remap.get("fallback") == "linear":
            warnings.append({
                "shot": sid, "card": card,
                "msg": "卡太短，hold 段装不下入场+出场，已回退线性缩放；观感会变，建议换卡",
            })

    total = max((s["to"] for s in plan_shots), default=0)
    if not _drift:
        total = max(total, int(timing.get("total_frames", 0)))
    elif _lines:
        # 重排过轴就以重排结果为准，旧 total_frames 已经不可信
        total = max(total, _cur - _gap + int(timing.get("tail", 0)))
    if total % 2:
        total += 1

    ext = [s for s in plan_shots if s.get("mode") == "external"]
    plan = {
        "fps": fps,
        "total_frames": total,
        "duration_sec": round(total / fps, 2),
        "voice_wav": timing.get("voice_wav", "voice.wav"),
        "shots": plan_shots,
        "external_shots": [{"id": s["id"], "frames": s["target_frames"], "source": s["source"]} for s in ext],
        "warnings": warnings,
    }

    out_path = args.out or os.path.join(os.path.dirname(args.timing), "plan.json")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)

    # 打印
    print(f"{'#':>3} {'卡名':<26}{'音频':>6}{'卡帧':>7}{'比例':>7}{'模式':>10}{'hold':>8}")
    print("-" * 70)
    for s in plan_shots:
        hs = "-" if s.get("hold_speed") is None else f"{s['hold_speed']:.2f}"
        r = s["target_frames"] / s["card_frames"] if s["card_frames"] else 1.0
        print(f"{s['id']:>3} {s['card'][:24]:<26}{s['target_frames']:>6}{s['card_frames']:>7}{r:>7.2f}{s['mode']:>10}{hs:>8}")

    print(f"\n总长 {total} 帧 / {total / fps:.2f}s / fps={fps}")
    print(f"方案：{out_path}")

    if ext:
        print(f"\n{len(ext)} 个外挂镜头（卡库没有，须由技能 anything-to-explainer 渲成 mp4）：")
        for s in ext:
            print(f"  → 第 {s['id']} 句  {s['target_frames']} 帧  "
                  f"({s['target_frames'] / fps:.2f}s)  从第 {s['from']} 帧起")
        print("  生成 brief：python3 scripts/make_brief.py %s --shots shots.json" % out_path)
        if len(ext) > 2:
            print("  ⚠ 超过 2 个外挂镜头：说明这条片子与卡库不匹配，考虑整片改用 anything-to-explainer")

    errs = [w for w in warnings if w.get("level") != "info"]
    infos = [w for w in warnings if w.get("level") == "info"]
    if errs:
        print(f"\n{len(errs)} 条警告（要处理，否则画面会出问题）：")
        for w in errs:
            _c = f"[{w['card']}] " if w.get('card') else ""
            _id = f"第 {w['shot']} 句 " if w.get('shot') else ""
            print(f"  ! {_id}{_c}{w['msg']}")
    if infos:
        print(f"\n{len(infos)} 条提示（不影响出片）：")
        for w in infos:
            _c = f"[{w['card']}] " if w.get('card') else ""
            _id = f"第 {w['shot']} 句 " if w.get('shot') else ""
            print(f"  · {_id}{_c}{w['msg']}")
    if not errs:
        print("\n无阻塞问题：所有卡片都在安全区间内。")


if __name__ == "__main__":
    main()
