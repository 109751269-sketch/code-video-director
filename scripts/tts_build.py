#!/usr/bin/env python3
"""逐句配音 + 时间轴生成（CVD 音频层）。

用法：
    python3 scripts/tts_build.py script.json --out build/
    python3 scripts/tts_build.py script.json --out build/ --voice zh-CN-XiaoxiaoNeural --rate -6%

输入 script.json：
    {
      "title": "...", "fps": 30,
      "voice": {"engine": "edge", "name": "zh-CN-YunjianNeural", "rate": "-6%"},
      "lines": [
        {"id": 1, "text": "你付三十块，种豆的人拿到三毛。",
         "sub": ["你付三十块", "种豆的人拿到三毛"], "card": "crane-rise-reveal"}
      ]
    }

输出：
    build/lines/l01.mp3 …      逐句音频（改一句只重跑一句）
    build/voice.wav            拼接后的整轨（48k 立体声 16bit）
    build/timing.json          每句起止帧 + 音频时长 + 绑定的卡
    build/subs.json            每块字幕的起止帧

依赖：edge-tts（pip install edge-tts）、ffmpeg / ffprobe。
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def need(binary):
    if shutil.which(binary) is None:
        sys.exit(f"缺少依赖：{binary}。请先安装（ffmpeg 通常 apt install ffmpeg）。")


def probe_duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path])
    try:
        return float(r.stdout.strip())
    except ValueError:
        sys.exit(f"读不到音频时长：{path}\n{r.stderr[:300]}")


async def synth(text, voice, rate, path):
    """合成一句，返回词边界列表（拿不到就返回空）。"""
    try:
        import edge_tts
    except ImportError:
        sys.exit("缺少 edge-tts，请先执行：pip install edge-tts")

    kwargs = {"rate": rate}
    try:
        comm = edge_tts.Communicate(text, voice, boundary="WordBoundary", **kwargs)
    except TypeError:
        comm = edge_tts.Communicate(text, voice, **kwargs)

    audio = bytearray()
    words = []
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
        elif chunk["type"] == "WordBoundary":
            words.append({
                "t": chunk["offset"] / 1e7,
                "d": chunk["duration"] / 1e7,
                "w": chunk.get("text", ""),
            })
    if not audio:
        raise RuntimeError("edge-tts 返回空音频（端点偶发，重试即可）")
    with open(path, "wb") as f:
        f.write(bytes(audio))
    return words


def trim_tail_silence(path):
    """裁掉句尾静音，留 0.08s。失败则保留原文件。"""
    tmp = path + ".trim.mp3"
    r = run(["ffmpeg", "-y", "-i", path, "-af",
             "silenceremove=stop_periods=-1:stop_duration=0.08:stop_threshold=-45dB",
             "-c:a", "libmp3lame", "-q:a", "4", tmp])
    if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 2000:
        os.replace(tmp, path)
    elif os.path.exists(tmp):
        os.remove(tmp)


def make_silence(path, seconds):
    r = run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
             "-t", f"{seconds:.3f}", "-c:a", "libmp3lame", "-q:a", "4", path])
    if r.returncode != 0:
        sys.exit(f"生成静音失败：{r.stderr[:300]}")


def concat(parts, out_path):
    lst = out_path + ".list.txt"
    with open(lst, "w", encoding="utf-8") as f:
        for p in parts:
            f.write("file '%s'\n" % os.path.abspath(p).replace("'", "'\\''"))
    r = run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst,
             "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", out_path])
    os.remove(lst)
    if r.returncode != 0:
        sys.exit(f"拼接失败：{r.stderr[-500:]}")


def split_sub_blocks(line, start_frame, frames):
    """把一句的帧区间按字幕块的字数比例切开。"""
    subs = line.get("sub") or [line["text"]]
    subs = [s for s in subs if s.strip()]
    if not subs:
        subs = [line["text"]]
    weights = [max(1, len(re.sub(r"\s", "", s))) for s in subs]
    total = sum(weights)
    out, cursor = [], start_frame
    for i, (s, w) in enumerate(zip(subs, weights)):
        if i == len(subs) - 1:
            end = start_frame + frames
        else:
            end = cursor + max(1, round(frames * w / total))
        out.append({"text": s, "start": cursor, "end": end})
        cursor = end
    return out


async def main_async(args):
    with open(args.script, encoding="utf-8") as f:
        script = json.load(f)

    fps = int(script.get("fps", 30))
    vcfg = script.get("voice", {}) or {}
    voice = args.voice or vcfg.get("name") or "zh-CN-YunjianNeural"
    rate = args.rate or vcfg.get("rate") or "-6%"
    lines = script.get("lines", [])
    if not lines:
        sys.exit("script.json 里没有 lines")

    out_dir = args.out
    lines_dir = os.path.join(out_dir, "lines")
    cache_dir = os.path.join(out_dir, "cache")
    for d in (out_dir, lines_dir, cache_dir):
        os.makedirs(d, exist_ok=True)

    # 1. 逐句合成（带缓存：文本 + 音色 + 语速）
    parts = []
    gap_path = os.path.join(cache_dir, f"gap_{args.gap}f.mp3")
    make_silence(gap_path, args.gap / fps)

    metas = []
    for idx, line in enumerate(lines, 1):
        text = line["text"].strip()
        key = hashlib.sha1(f"{text}|{voice}|{rate}".encode()).hexdigest()[:16]
        cached = os.path.join(cache_dir, f"{key}.mp3")
        target = os.path.join(lines_dir, f"l{idx:02d}.mp3")

        if os.path.exists(cached) and os.path.getsize(cached) > 2000:
            shutil.copyfile(cached, target)
            print(f"  [cache] {idx:02d} {text[:18]}")
        else:
            print(f"  [synth] {idx:02d} {text[:18]}")
            try:
                await synth(text, voice, rate, target)
            except Exception as e:
                sys.exit(f"第 {idx} 句合成失败：{e}")
            trim_tail_silence(target)
            shutil.copyfile(target, cached)

        sec = probe_duration(target)
        metas.append({"id": line.get("id", idx), "text": text, "card": line.get("card", ""),
                      "sub": line.get("sub"), "sec": sec, "path": target})

    # 2. 排轴
    cursor = args.lead
    for m in metas:
        m["frames"] = max(1, round(m["sec"] * fps))
        m["start"] = cursor
        m["end"] = cursor + m["frames"]
        cursor = m["end"] + args.gap

    total_frames = cursor - args.gap + args.tail
    if total_frames % 2:            # H.264 要求偶数
        total_frames += 1

    # 3. 拼接整轨（句前统一铺 lead，句间铺 gap）
    parts.append(os.path.join(cache_dir, "lead.mp3"))
    make_silence(parts[0], args.lead / fps)
    for i, m in enumerate(metas):
        parts.append(m["path"])
        if i < len(metas) - 1:
            parts.append(gap_path)
    tail_path = os.path.join(cache_dir, "tail.mp3")
    make_silence(tail_path, args.tail / fps)
    parts.append(tail_path)

    voice_wav = os.path.join(out_dir, "voice.wav")
    concat(parts, voice_wav)

    # 4. 落时间轴
    timing = {
        "fps": fps,
        "voice": voice,
        "rate": rate,
        "gap": args.gap,
        "lead": args.lead,
        "tail": args.tail,
        "total_frames": total_frames,
        "voice_wav": os.path.relpath(voice_wav, out_dir),
        "lines": [{"id": m["id"], "text": m["text"], "card": m["card"],
                   "audio_sec": round(m["sec"], 3), "frames": m["frames"],
                   "start": m["start"], "end": m["end"]} for m in metas],
    }
    with open(os.path.join(out_dir, "timing.json"), "w", encoding="utf-8") as f:
        json.dump(timing, f, ensure_ascii=False, indent=1)

    # 5. 字幕块
    subs = []
    for m in metas:
        subs.extend(split_sub_blocks(m, m["start"], m["frames"]))
    with open(os.path.join(out_dir, "subs.json"), "w", encoding="utf-8") as f:
        json.dump({"fps": fps, "blocks": subs}, f, ensure_ascii=False, indent=1)

    # 6. 汇总量
    real = probe_duration(voice_wav)
    print(f"\n完成：{len(metas)} 句 / {total_frames} 帧 / {total_frames / fps:.2f}s")
    print(f"整轨实测 {real:.2f}s（差 {abs(real - total_frames / fps):.3f}s，>0.3s 要查 gap 设置）")
    print(f"输出：{out_dir}/voice.wav, timing.json, subs.json")

    short = [m for m in metas if m["frames"] < fps * 0.8]
    if short:
        print("\n注意：以下句子短于 0.8s，字幕会一闪而过：")
        for m in short:
            print(f"  - 第 {m['id']} 句（{m['sec']:.2f}s）：{m['text']}")


def main():
    p = argparse.ArgumentParser(description="逐句配音 + 时间轴（CVD 音频层）")
    p.add_argument("script", help="script.json 路径")
    p.add_argument("--out", default="build", help="输出目录（默认 build/）")
    p.add_argument("--voice", help="音色，覆盖 script.json 里的设置")
    p.add_argument("--rate", help="语速，如 -6%%，覆盖 script.json")
    p.add_argument("--gap", type=int, default=10, help="句间静音帧（默认 10 ≈ 0.33s）")
    p.add_argument("--lead", type=int, default=12, help="开头静默帧（默认 12 ≈ 0.4s）")
    p.add_argument("--tail", type=int, default=30, help="片尾留白帧（默认 30 = 1s）")
    args = p.parse_args()

    need("ffmpeg")
    need("ffprobe")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
