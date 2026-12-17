#!/usr/bin/env python3
"""ekspert-reels: prepare a raw talking-head clip.

  python3 -I prep.py <raw_video> <project_dir> [--lang uz] [--gap 0.35] [--pad 0.08] [--no-cut]

Writes into <project_dir>/assets/:
  source.mp4    9:16 1080x1920 30fps H.264, silences removed (jump-cut), audio at -14 LUFS
  words.json    [{"i":0,"text":"Qanday","start":0.12,"end":0.5}, ...] on the CUT timeline
  segments.json the kept [start,end] ranges of the raw file (for reference)
  transcript.txt plain text, one line per pause-separated phrase (for Claude to read and plan)
"""
import json, os, subprocess, sys, tempfile, argparse

MODEL = os.path.expanduser("~/.cache/whisper/ggml-large-v3-q5_0.bin")

def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", path])
    d = json.loads(out)
    st = d["streams"][0]
    w, h = st["width"], st["height"]
    rot = 0
    for sd in st.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", 0) or 0)
    if abs(rot) in (90, 270):
        w, h = h, w
    return w, h, float(d["format"]["duration"])

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I rejimida ham uzmatn topilsin
import uzmatn  # noqa: E402


def transcribe(wav, lang, out_base):
    extra = ["--prompt", uzmatn.joriy()] if lang == "uz" else []
    run(["whisper-cli", "-m", MODEL, "-f", wav, "-l", lang, "-ml", "1", "-sow", "-oj", "-of", out_base] + extra)
    d = json.load(open(out_base + ".json"))
    words = []
    for s in d["transcription"]:
        t = uzmatn.fix(s["text"].strip(), lang)
        if not t or t.startswith("[") or t in ("♪", "�"):
            continue
        a, b = s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000
        if b <= a:
            b = a + 0.05
        # glue pure punctuation onto the previous word
        if words and all(ch in ".,!?;:…—-«»\"'" for ch in t):
            words[-1]["text"] += t
            words[-1]["end"] = max(words[-1]["end"], b)
            continue
        words.append({"text": t, "start": a, "end": b})
    return uzmatn.drop_echo(words) if lang == "uz" else words

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw"); ap.add_argument("project")
    ap.add_argument("--lang", default="uz")
    ap.add_argument("--gap", type=float, default=0.35, help="pauses longer than this are cut")
    ap.add_argument("--pad", type=float, default=0.08, help="breathing room kept around speech")
    ap.add_argument("--no-cut", action="store_true")
    a = ap.parse_args()

    assets = os.path.join(a.project, "assets"); os.makedirs(assets, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="er_")
    w, h, dur = probe(a.raw)

    # 1) transcribe the raw audio
    wav = os.path.join(tmp, "raw.wav")
    run(["ffmpeg", "-y", "-i", a.raw, "-ar", "16000", "-ac", "1", wav])
    words = transcribe(wav, a.lang, os.path.join(tmp, "raw"))
    if not words:
        sys.exit("no speech found")

    # 2) keep ranges = speech, merging pauses shorter than --gap
    if a.no_cut:
        segs = [[0.0, dur]]
    else:
        segs = []
        for wd in words:
            s0, s1 = max(0.0, wd["start"] - a.pad), min(dur, wd["end"] + a.pad)
            if segs and s0 - segs[-1][1] < a.gap:
                segs[-1][1] = max(segs[-1][1], s1)
            else:
                segs.append([s0, s1])

    # 3) cut + reframe to 9:16 + normalise, in one ffmpeg pass
    vf_frame = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p"
    parts, labels = [], []
    for k, (s0, s1) in enumerate(segs):
        parts.append(f"[0:v]trim=start={s0:.3f}:end={s1:.3f},setpts=PTS-STARTPTS[v{k}];"
                     f"[0:a]atrim=start={s0:.3f}:end={s1:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d=0.02,afade=t=out:st={max(0,s1-s0-0.02):.3f}:d=0.02[a{k}];")
        labels.append(f"[v{k}][a{k}]")
    fc = "".join(parts) + "".join(labels) + f"concat=n={len(segs)}:v=1:a=1[vc][ac];" \
         f"[vc]{vf_frame}[vo];[ac]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[ao]"
    fc_file = os.path.join(tmp, "fc.txt"); open(fc_file, "w").write(fc)
    out = os.path.join(assets, "source.mp4")
    run(["ffmpeg", "-y", "-i", a.raw, "-/filter_complex", fc_file, "-map", "[vo]", "-map", "[ao]",
         "-c:v", "libx264", "-crf", "17", "-preset", "medium", "-g", "30",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out])

    # 4) map word times onto the cut timeline
    offsets, acc = [], 0.0
    for s0, s1 in segs:
        offsets.append((s0, s1, acc)); acc += s1 - s0
    def remap(t):
        for s0, s1, base in offsets:
            if s0 - 1e-6 <= t <= s1 + 1e-6:
                return round(base + (t - s0), 3)
        best = min(offsets, key=lambda o: min(abs(t - o[0]), abs(t - o[1])))
        return round(best[2] + (min(max(t, best[0]), best[1]) - best[0]), 3)
    cut_words = [{"i": i, "text": wd["text"], "start": remap(wd["start"]), "end": remap(wd["end"])}
                 for i, wd in enumerate(words)]

    json.dump(cut_words, open(os.path.join(assets, "words.json"), "w"), ensure_ascii=False, indent=0)
    json.dump(segs, open(os.path.join(assets, "segments.json"), "w"))
    # readable transcript: break where the original had a pause
    lines, cur = [], []
    for k, wd in enumerate(words):
        if cur and wd["start"] - words[k - 1]["end"] > 0.25:
            lines.append(cur); cur = []
        cur.append(k)
    if cur: lines.append(cur)
    with open(os.path.join(assets, "transcript.txt"), "w") as f:
        for ln in lines:
            f.write(f"[{cut_words[ln[0]]['start']:6.2f}] " +
                    " ".join(f"{cut_words[k]['text']}#{k}" for k in ln) + "\n")
    new_dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                             "-of", "csv=p=0", out]).decode())
    print(json.dumps({"raw_duration": round(dur, 2), "cut_duration": round(new_dur, 2),
                      "removed": round(dur - new_dur, 2), "segments": len(segs), "words": len(words),
                      "source": f"{w}x{h}"}))

if __name__ == "__main__":
    main()
