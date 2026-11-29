#!/usr/bin/env python3
"""从 plan.json 生成外挂镜头的 brief.json（交给技能 anything-to-explainer 用）。

    python3 scripts/make_brief.py build/plan.json --shots shots.json --out briefs/
    python3 scripts/make_brief.py build/plan.json --canvas 1920x1080 --content 160,120,1600,700

为什么要有这个脚本：帧数必须一帧不差地交出去。手抄 plan.json 里的 target_frames
最容易抄错一帧，而差一帧 = 全片音画错位。所以让脚本抄。

产出 briefs/<shot_id>.json，字段严格按 references/outsource-shot.md：
    shot_id / desc / style{palette,accent,bg,content_area} / canvas / fps / frames / out

desc 为空时会显式报警：没有描述就交出去，B 只能靠猜，返工一次比问一句贵得多。
"""
import argparse
import json
import os
import sys

EXTERNAL = ("outsource", "external", "anything-to-explainer")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan", help="align_timing.py 产出的 plan.json")
    ap.add_argument("--shots", help="shots.json，用来取镜头的一两句描述")
    ap.add_argument("--out", default="briefs", help="brief 输出目录（默认 briefs/）")
    ap.add_argument("--mp4-dir", default="shots", help="外挂 mp4 的落地目录（写进 brief.out）")
    ap.add_argument("--canvas", default="1080x1920", help="画幅，必须与 composition 一致")
    ap.add_argument("--palette", default="midnight")
    ap.add_argument("--accent", default="#662DF8")
    ap.add_argument("--bg", default="#000000")
    ap.add_argument("--content", default=None,
                    help="内容安全区 x,y,w,h（默认按画幅推：左右各 10%%，上 8%%，高 52%%）")
    args = ap.parse_args()

    plan = load(args.plan)
    fps = int(plan.get("fps", 30))

    w, h = (int(x) for x in args.canvas.lower().split("x"))
    if args.content:
        area = [int(x) for x in args.content.split(",")]
        if len(area) != 4:
            sys.exit("--content 要写成 x,y,w,h")
    else:
        # 安全区默认：左右各留 10%，上边留 8%，高度取 52%——下方留给字幕带
        area = [round(w * 0.10), round(h * 0.08), round(w * 0.80), round(h * 0.52)]

    notes = {}
    if args.shots and os.path.exists(args.shots):
        sj = load(args.shots)
        for s in sj.get("shots", []):
            notes[str(s.get("id"))] = s.get("note") or s.get("desc") or ""

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.mp4_dir, exist_ok=True)
    mp4_dir = os.path.abspath(args.mp4_dir)

    made, missing = [], []
    for s in plan.get("shots", []):
        if s.get("mode") != "external" and s.get("source") not in EXTERNAL:
            continue
        sid = "s%02d" % int(s["id"])
        desc = notes.get(str(s["id"]), "").strip()
        brief = {
            "shot_id": sid,
            "desc": desc,
            "style": {
                "palette": args.palette,
                "accent": args.accent,
                "bg": args.bg,
                "content_area": area,
            },
            "canvas": args.canvas,
            "fps": fps,
            "frames": int(s["target_frames"]),
            "out": os.path.join(mp4_dir, sid + ".mp4"),
        }
        path = os.path.join(args.out, sid + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(brief, f, ensure_ascii=False, indent=1)
        made.append((sid, brief["frames"], path))
        if not desc:
            missing.append(sid)

    if not made:
        print("这个 plan 里没有外挂镜头（card 写 outsource 或用 --shots 标 source 才会被识别）。")
        return 0

    print(f"{len(made)} 个外挂镜头 brief 已生成 → {args.out}/")
    print(f"{'镜头':<6}{'帧数':>6}  时长    文件")
    print("-" * 62)
    for sid, frames, path in made:
        print(f"{sid:<6}{frames:>6}  {frames / fps:>5.2f}s  {path}")

    if missing:
        print(f"\n⚠ 这几个镜头没有 desc：{', '.join(missing)}")
        print("  交出去之前必须补一句「要画什么」，否则 B 只能猜。补法：写进 shots.json 的 note，")
        print("  或直接改 briefs/<id>.json 的 desc 字段。")

    print("\n交给 B：bash <anything-to-explainer>/scripts/render_one.sh " + os.path.join(args.out, made[0][0] + ".json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
