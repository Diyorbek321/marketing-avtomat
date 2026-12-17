#!/usr/bin/env python3
"""ekspert-reels: turn plan.json + assets/words.json into a HyperFrames project.

  python3 -I build.py <project_dir>

plan.json (in the project dir) — see ../SKILL.md "plan.json" for every field:
{
  "hook":    {"tag": "QANDAY QILIB", "line1": "KAMBAG'AL BO'LISH", "line2": "MUMKIN?", "dur": 2.8},
  "phrases": [{"w": [5, 8], "text": "Har kuni abetgacha uxlang",
               "note": {"text": "uxlang", "style": "tag", "word": 3}}],
  "sections":[{"at": 12.0, "end": 20.0, "label": "#1"}],
  "broll":   [{"start": 3.0, "end": 5.4, "src": "assets/broll/b1.mp4", "title": "CHUNKI NIMANI", "subtitle": "..."}],
  "flashes": [12.0],
  "punches": [{"at": 7.1, "until": 9.0, "scale": 1.14}],
  "outro":   {"username": "@name", "avatar": "assets/brand/avatar.jpg", "cta": "Obuna bo'lish", "dur": 3.2},
  "logo":    "assets/brand/logo.png",
  "music":   {"src": "assets/music.mp3", "volume": 0.12},
  "vizual":  {"asosiy": "#c8161f", "asosiy_toq": "#8e1219", "ikkinchi": "#2f7bf6"}
}
"""
import html, json, os, subprocess, sys

SFX_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sfx")
RED, RED_DARK, BLUE = "#c8161f", "#8e1219", "#2f7bf6"

def esc(s): return html.escape(s, quote=True)

def dur_of(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", p]).decode())

def main():
    proj = os.path.abspath(sys.argv[1])
    plan = json.load(open(os.path.join(proj, "plan.json")))
    global RED, RED_DARK, BLUE  # brend ranglari: plan.vizual (zavod sozlamalardan qo'yadi)
    viz = plan.get("vizual") or {}
    RED, RED_DARK, BLUE = viz.get("asosiy", RED), viz.get("asosiy_toq", RED_DARK), viz.get("ikkinchi", BLUE)
    words = json.load(open(os.path.join(proj, "assets/words.json")))
    D = round(dur_of(os.path.join(proj, "assets/source.mp4")), 3)
    os.makedirs(os.path.join(proj, "compositions"), exist_ok=True)
    os.makedirs(os.path.join(proj, "assets/sfx"), exist_ok=True)

    hook = plan.get("hook")
    hook_dur = float(hook.get("dur", 2.8)) if hook else 0.0
    outro = plan.get("outro")
    outro_dur = float(outro.get("dur", 3.2)) if outro else 0.0
    outro_start = round(D - outro_dur, 3) if outro else D

    # ---------- phrases -> timed words ----------
    phr = []
    for p in plan.get("phrases", []):
        w0, w1 = p["w"]
        wl = words[w0:w1 + 1]
        toks = (p.get("text") or " ".join(w["text"] for w in wl)).split()
        if len(toks) == len(wl):
            times = [w["start"] for w in wl]
        else:  # spread the corrected words over the spoken span by length
            a, b = wl[0]["start"], wl[-1]["end"]
            tot = sum(len(t) + 1 for t in toks); acc = 0; times = []
            for t in toks:
                times.append(a + (b - a) * acc / tot); acc += len(t) + 1
        phr.append({"toks": toks, "times": times, "start": max(0.0, wl[0]["start"] - 0.06),
                    "last_end": wl[-1]["end"], "note": p.get("note")})
    for k, p in enumerate(phr):
        nxt = phr[k + 1]["start"] if k + 1 < len(phr) else min(D, p["last_end"] + 0.6)
        p["end"] = min(nxt, outro_start)
    phr = [p for p in phr if p["start"] >= hook_dur - 0.05 and p["start"] < outro_start]

    # ---------- captions scene ----------
    cap_html, cap_js = [], []
    for k, p in enumerate(phr):
        spans = " ".join(f'<span class="cw" id="c{k}w{j}">{esc(t)}</span>' for j, t in enumerate(p["toks"]))
        note_html = ""
        n = p.get("note")
        if n:
            cls = "note-tag" if n.get("style") == "tag" else "note-serif"
            note_html = f'<div class="{cls}" id="c{k}n"><span>{esc(n["text"])}</span></div>'
        cap_html.append(f'    <div class="cap" id="c{k}"><div class="cmain">{spans}</div>{note_html}</div>')
        s, e = p["start"], p["end"]
        cap_js.append(f'    tl.set("#c{k}", {{ opacity: 1, visibility: "visible" }}, {s:.3f});')
        for j, t in enumerate(p["times"]):
            cap_js.append(f'    tl.to("#c{k}w{j}", {{ color: "#ffffff", duration: 0.08, ease: "none" }}, {max(s, t):.3f});')
        if n:
            j = int(n.get("word", max(0, len(p["toks"]) - 1)))
            nt = n.get("at", p["times"][min(j, len(p["times"]) - 1)])
            if n.get("style") == "tag":
                cap_js.append(f'    tl.fromTo("#c{k}n", {{ opacity: 0, scale: 0.6, rotation: -14 }}, {{ opacity: 1, scale: 1, rotation: -4, duration: 0.2, ease: "back.out(3)", immediateRender: false }}, {max(s, nt):.3f});')
            else:
                cap_js.append(f'    tl.fromTo("#c{k}n", {{ opacity: 0, x: -24 }}, {{ opacity: 1, x: 0, duration: 0.22, ease: "power3.out", immediateRender: false }}, {max(s, nt):.3f});')
        cap_js.append(f'    tl.set("#c{k}", {{ opacity: 0, visibility: "hidden" }}, {e:.3f});')

    captions = f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; pointer-events: none; }}
    .cap {{ position: absolute; left: 60px; top: 930px; width: 900px; opacity: 0; visibility: hidden; overflow: visible; }}
    .cmain {{ font-family: "Inter"; font-weight: 800; font-size: 92px; line-height: 0.95; letter-spacing: -0.045em;
      text-shadow: 0 6px 28px rgba(0,0,0,.45); }}
    .cw {{ color: rgba(255,255,255,.42); }}
    .note-serif {{ margin-top: 18px; }}
    .note-serif span {{ display: inline-block; background: {RED_DARK}; color: #fff; font-family: "Playfair Display";
      font-style: italic; font-weight: 400; font-size: 42px; line-height: 1.15; padding: 4px 16px 8px; }}
    .note-tag {{ position: absolute; left: 0; right: 0; top: 34px; text-align: center; }}
    .note-tag span {{ display: inline-block; background: {RED}; color: #fff; font-family: "Inter"; font-weight: 700;
      font-size: 56px; line-height: 1.1; padding: 4px 20px 8px; border-radius: 8px; box-shadow: 0 8px 24px rgba(0,0,0,.35); }}
  </style>
  <div id="root" data-composition-id="captions" data-width="1080" data-height="1920" data-layout-allow-overlap>
{chr(10).join(cap_html)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
{chr(10).join(cap_js)}
    window.__timelines["captions"] = tl;
  </script>
</template>
'''
    open(os.path.join(proj, "compositions/captions.html"), "w").write(captions)

    # ---------- hook scene ----------
    hosts = []
    def host(cid, start, dur, lane, kind="graphics"):
        hosts.append(f'      <div id="{cid}" data-composition-id="{cid}" data-composition-src="compositions/{cid}.html" '
                     f'data-start="{start:.3f}" data-duration="{dur:.3f}" data-track-index="{lane}" '
                     f'data-track-kind="{kind}" data-width="1080" data-height="1920"></div>')
    if hook:
        open(os.path.join(proj, "compositions/hook.html"), "w").write(f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; pointer-events: none; }}
    #hk {{ position: absolute; left: 0; right: 0; top: 1130px; display: flex; justify-content: center; }}
    #hk-card {{ position: relative; background: #fff; border-radius: 10px; padding: 26px 40px 22px; text-align: center;
      box-shadow: 0 14px 40px rgba(0,0,0,.35); max-width: 900px; }}
    #hk-tag {{ position: absolute; left: -10px; top: -30px; background: {RED}; color: #fff; font-family: "Inter";
      font-weight: 900; font-size: 30px; padding: 4px 14px; border-radius: 6px; letter-spacing: -0.01em; white-space: nowrap; }}
    .hk-l {{ font-family: "Inter"; font-weight: 900; font-size: 64px; line-height: 1.0; letter-spacing: -0.035em; color: #121212; }}
    #hk-l2 {{ color: {RED}; }}
  </style>
  <div id="root" data-composition-id="hook" data-width="1080" data-height="1920">
    <div id="hk" class="clip" data-start="0" data-duration="{hook_dur:.3f}" data-track-index="0">
      <div id="hk-card"><div id="hk-tag">{esc(hook.get("tag",""))}</div>
        <div class="hk-l" id="hk-l1">{esc(hook.get("line1",""))}</div><div class="hk-l" id="hk-l2">{esc(hook.get("line2",""))}</div></div>
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#hk-card", {{ scale: 1 }}, {{ scale: 1.04, duration: {hook_dur:.3f}, ease: "sine.inOut" }}, 0);
    tl.to("#hk-card", {{ opacity: 0, scale: 0.92, duration: 0.15, ease: "power2.in" }}, {hook_dur - 0.16:.3f});
    window.__timelines["hook"] = tl;
  </script>
</template>
''')
        host("hook", 0, hook_dur, 3)

    # ---------- section labels ----------
    secs = plan.get("sections", [])
    if secs:
        sh, sj = [], []
        for k, s in enumerate(secs):
            st = float(s["at"]); en = float(s.get("end", secs[k + 1]["at"] if k + 1 < len(secs) else outro_start))
            sh.append(f'    <div id="sec{k}" class="sec clip" data-start="{st:.3f}" data-duration="{en - st:.3f}" data-track-index="0">{esc(s["label"])}</div>')
            sj.append(f'    tl.fromTo("#sec{k}", {{ opacity: 0, y: -40 }}, {{ opacity: 1, y: 0, duration: 0.22, ease: "power3.out" }}, {st:.3f});')
        open(os.path.join(proj, "compositions/sections.html"), "w").write(f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; pointer-events: none; }}
    .sec {{ position: absolute; left: 60px; top: 300px; font-family: "League Gothic"; font-size: 260px; line-height: .85;
      color: #fff; text-shadow: 0 8px 30px rgba(0,0,0,.4); }}
  </style>
  <div id="root" data-composition-id="sections" data-width="1080" data-height="1920">
{chr(10).join(sh)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
{chr(10).join(sj)}
    window.__timelines["sections"] = tl;
  </script>
</template>
''')
        host("sections", 0, outro_start, 3)

    # ---------- outro ----------
    if outro:
        av = outro.get("avatar")
        uname = outro.get("username", "")
        av_html = (f'<img id="ou-av" src="{esc(av)}" alt="" />' if av and os.path.exists(os.path.join(proj, av))
                   else f'<div id="ou-av" class="ou-ini">{esc((uname.strip("@")[:1] or "?").upper())}</div>')
        open(os.path.join(proj, "compositions/outro.html"), "w").write(f'''<template>
  <style>
    #root {{ position: absolute; inset: 0; pointer-events: none; }}
    #ou {{ position: absolute; left: 0; right: 0; top: 1020px; display: flex; flex-direction: column; align-items: center; gap: 14px; }}
    #ou-av {{ width: 230px; height: 230px; border-radius: 50%; border: 7px solid #fff; object-fit: cover; box-shadow: 0 12px 36px rgba(0,0,0,.4); }}
    .ou-ini {{ background: {RED}; color: #fff; font-family: "Inter"; font-weight: 900; font-size: 120px; display: flex; align-items: center; justify-content: center; }}
    #ou-name {{ margin-top: -40px; background: #fff; color: #111; font-family: "Inter"; font-weight: 700; font-size: 32px; padding: 6px 20px; border-radius: 999px; }}
    #ou-btn {{ background: {BLUE}; color: #fff; font-family: "Inter"; font-weight: 700; font-size: 30px; padding: 8px 26px; border-radius: 999px; }}
  </style>
  <div id="root" data-composition-id="outro" data-width="1080" data-height="1920">
    <div id="ou" class="clip" data-start="0" data-duration="{outro_dur:.3f}" data-track-index="0">
      {av_html}<div id="ou-name">{esc(uname)}</div><div id="ou-btn">{esc(outro.get("cta", "Obuna bo‘lish"))}</div>
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#ou-av", {{ opacity: 0, scale: 0.4 }}, {{ opacity: 1, scale: 1, duration: 0.35, ease: "back.out(2.2)" }}, 0.05);
    tl.fromTo("#ou-name", {{ opacity: 0, y: 20 }}, {{ opacity: 1, y: 0, duration: 0.25, ease: "power2.out" }}, 0.35);
    tl.fromTo("#ou-btn", {{ opacity: 0, scale: 0.6 }}, {{ opacity: 1, scale: 1, duration: 0.3, ease: "back.out(2.5)" }}, 0.6);
    tl.to("#ou-btn", {{ scale: 0.9, duration: 0.12, ease: "power2.in", yoyo: true, repeat: 1 }}, 1.4);
    window.__timelines["outro"] = tl;
  </script>
</template>
''')
        host("outro", outro_start, outro_dur, 3)

    host("captions", 0, outro_start if outro else D, 4, "captions")

    # ---------- root: speaker, b-roll, flashes, sfx ----------
    media, js, sfx = [], [], []
    sfx_used = set()
    def s(name, t, vol, lane=8):
        if t < 0 or t >= D: return
        sfx_used.add(name)
        d = dur_of(os.path.join(SFX_SRC, name + ".mp3"))
        d = min(d, D - t)
        sfx.append(f'      <audio id="sfx{len(sfx)}" class="clip" src="assets/sfx/{name}.mp3" data-start="{t:.3f}" '
                   f'data-duration="{d:.3f}" data-track-index="{lane}" data-volume="{vol}"></audio>')

    if hook: s("pop", 0.05, 0.45)
    whoosh = ["whoosh-short", "whoosh", "whoosh-short"]
    for k, b in enumerate(plan.get("broll", [])):
        st, en = float(b["start"]), float(b["end"]); du = en - st
        src = b["src"]; is_img = src.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
        tag = (f'<img id="br{k}" class="clip br" src="{esc(src)}" alt="" data-start="{st:.3f}" data-duration="{du:.3f}" data-track-index="1" />'
               if is_img else
               f'<video id="br{k}" class="clip br" src="{esc(src)}" muted playsinline data-start="{st:.3f}" data-duration="{du:.3f}" data-track-index="1"></video>')
        media.append("        " + tag)
        js.append(f'      tl.fromTo("#br{k}", {{ scale: 1.0 }}, {{ scale: {1.12 if is_img else 1.06}, duration: {du:.3f}, ease: "none" }}, {st:.3f});')
        if b.get("title"):
            media.append(f'        <div id="brt{k}" class="clip brt" data-start="{st:.3f}" data-duration="{du:.3f}" data-track-index="2">'
                         f'<div class="brt-t">{esc(b["title"])}</div>' +
                         (f'<div class="brt-s">{esc(b["subtitle"])}</div>' if b.get("subtitle") else "") + '</div>')
            js.append(f'      tl.fromTo("#brt{k} .brt-t", {{ opacity: 0, scale: 1.25 }}, {{ opacity: 1, scale: 1, duration: 0.25, ease: "power3.out" }}, {st + 0.05:.3f});')
        s(whoosh[k % 3], st - 0.12, 0.35)
    for k, t in enumerate(plan.get("flashes", [])):
        media.append(f'        <div id="fl{k}" class="clip flash" data-start="{max(0, t - 0.1):.3f}" data-duration="0.45" data-track-index="5" data-layout-ignore></div>')
        js.append(f'      tl.fromTo("#fl{k}", {{ opacity: 0 }}, {{ opacity: 0.95, duration: 0.08, ease: "power2.out" }}, {max(0, t - 0.1):.3f});')
        js.append(f'      tl.to("#fl{k}", {{ opacity: 0, duration: 0.3, ease: "power2.in" }}, {max(0, t - 0.02):.3f});')
        s("impact-bass-1", max(0, t - 0.1), 0.35, lane=9)
    for p in plan.get("punches", []):
        js.append(f'      tl.set("#spk-punch", {{ scale: {p.get("scale", 1.14)} }}, {p["at"]:.3f});')
        js.append(f'      tl.set("#spk-punch", {{ scale: 1 }}, {p.get("until", p["at"] + 1.5):.3f});')
    if outro: s("pop", outro_start + 0.05, 0.4)

    logo = plan.get("logo")
    logo_html = (f'      <img id="logo" class="clip" src="{esc(logo)}" alt="" data-start="0" data-duration="{D:.3f}" data-track-index="6" />'
                 if logo and os.path.exists(os.path.join(proj, logo)) else "")
    music = plan.get("music")
    music_html = ""
    if music and os.path.exists(os.path.join(proj, music["src"])):
        music_html = (f'      <audio id="music" class="clip" src="{esc(music["src"])}" data-start="0" data-duration="{D:.3f}" '
                      f'data-track-index="7" data-volume="{music.get("volume", 0.12)}" data-fade-out="1.5"></audio>')

    for name in sfx_used:
        dst = os.path.join(proj, "assets/sfx", name + ".mp3")
        if not os.path.exists(dst):
            subprocess.run(["cp", os.path.join(SFX_SRC, name + ".mp3"), dst], check=True)

    index = f'''<!doctype html>
<html lang="uz" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #000; }}
      #root {{ position: relative; width: 100%; height: 100%; }}
      #stage {{ position: absolute; inset: 0; overflow: hidden; }}
      #spk-punch, #spk-push {{ position: absolute; inset: 0; transform-origin: 540px 640px; }}
      #spk {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
      #broll {{ position: absolute; inset: 0; overflow: hidden; }}
      .br {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }}
      .brt {{ position: absolute; left: 60px; right: 60px; top: 380px; text-align: center; }}
      .brt-t {{ font-family: "League Gothic"; font-size: 170px; line-height: .9; color: #fff; text-shadow: 0 8px 30px rgba(0,0,0,.5); }}
      .brt-s {{ margin-top: 10px; font-family: "Inter"; font-weight: 700; font-size: 44px; line-height: 1.1; color: #fff; letter-spacing: -0.02em; }}
      .flash {{ position: absolute; inset: 0; background: radial-gradient(circle at 50% 40%, #fff6d8 0%, #ffb347 45%, #ff7a18 100%); mix-blend-mode: screen; opacity: 0; }}
      #logo {{ position: absolute; left: 485px; top: 1660px; width: 110px; height: 116px; object-fit: contain; opacity: .8; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{D:.3f}" data-width="1080" data-height="1920">
      <div id="stage"><div id="spk-punch"><div id="spk-push">
        <video id="spk" class="clip" src="assets/source.mp4" data-start="0" data-duration="{D:.3f}" data-track-index="0" data-has-audio="true" playsinline></video>
      </div></div></div>
      <div id="broll">
{chr(10).join(media)}
      </div>
{logo_html}
{chr(10).join(hosts)}
{music_html}
{chr(10).join(sfx)}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#spk-push", {{ scale: 1.0 }}, {{ scale: 1.06, duration: {D:.3f}, ease: "none" }}, 0);
{chr(10).join(js)}
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
'''
    open(os.path.join(proj, "index.html"), "w").write(index)
    print(json.dumps({"duration": D, "phrases": len(phr), "broll": len(plan.get("broll", [])),
                      "sections": len(secs), "flashes": len(plan.get("flashes", [])), "outro_start": outro_start}))

if __name__ == "__main__":
    main()
