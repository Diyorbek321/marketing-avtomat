"""Tayyor videoni qo'lda tuzatish: subtitr iboralari, hook va post matni.

Subtitr yoki hook o'zgarsa, video AI'siz qayta render qilinadi (eski plan.json + tuzatilgan matn).
Faqat post matni o'zgarsa, render kerak emas.
"""
import datetime, json, shutil, subprocess
from pathlib import Path

from core import config


class TahrirError(Exception):
    pass


def _paths(papka, brand=None):
    vdir = config.video_dir(config.load(brand))
    out = vdir / "tayyor" / Path(papka).name
    if not (out / "natija.json").exists():
        raise TahrirError("Video topilmadi")
    nat = json.load(open(out / "natija.json"))
    work = Path(nat.get("ish_papka") or "")
    if work and not work.is_absolute():
        work = vdir / work
    return vdir, out, nat, work


def load(papka, brand=None):
    vdir, out, nat, work = _paths(papka, brand)
    res = {"papka": out.name, "post": nat.get("post") or {}, "format": nat.get("format") or nat.get("manba") or "reels",
           "video": nat.get("video") or "reels.mp4", "iboralar": [], "hook": None, "subtitr_bor": False}
    plan_f, words_f = work / "reels" / "plan.json", work / "reels" / "assets" / "words.json"
    if nat.get("manba") != "avtovideo" and plan_f.exists() and words_f.exists():
        plan, words = json.load(open(plan_f)), json.load(open(words_f))
        for k, p in enumerate(plan.get("phrases", [])):
            a, b = p["w"]
            raw = " ".join(w["text"] for w in words[a:b + 1])
            res["iboralar"].append({"i": k, "text": p.get("text") or raw, "asl": raw,
                                    "start": round(words[a]["start"], 2), "end": round(words[b]["end"], 2)})
        res["hook"] = plan.get("hook")
        res["subtitr_bor"] = True
    return res


def _write_post_txt(out, post):
    if any(k in post for k in ("reklama_matni", "reklama_sarlavha", "auditoriya")):  # zavod formati
        tags = " ".join(post.get("heshteglar") or [])
        txt = (f"SARLAVHA (YouTube Shorts):\n{post.get('sarlavha', '')}\n\n"
               f"POST MATNI (Instagram / Telegram):\n{post.get('matn', '')}\n\n{tags}\n\n"
               f"---------------- TARGET REKLAMA ----------------\n"
               f"Sarlavha: {post.get('reklama_sarlavha', '')}\n\nMatn:\n{post.get('reklama_matni', '')}\n\n"
               f"Auditoriya: {post.get('auditoriya', '')}\n")
    else:
        txt = f"{post.get('sarlavha', '')}\n\n{post.get('matn', '')}\n\n{' '.join(post.get('heshteglar') or [])}\n"
    (out / "post.txt").write_text(txt)


def save(papka, iboralar=None, hook=None, post=None, brand=None, progress=None):
    """iboralar: [{"i": 3, "text": "..."}], hook: {"tag","line1","line2"}, post: {"sarlavha","matn","heshteglar"}."""
    say = progress or (lambda m: None)
    vdir, out, nat, work = _paths(papka, brand)
    changed = []
    if post:
        p = dict(nat.get("post") or {})
        for k in ("sarlavha", "matn", "reklama_sarlavha", "reklama_matni"):
            if k in post and isinstance(post[k], str):
                p[k] = post[k].strip()
        if isinstance(post.get("heshteglar"), list):
            p["heshteglar"] = [t if t.startswith("#") else "#" + t for t in (x.strip() for x in post["heshteglar"]) if t]
        if p != nat.get("post"):
            nat["post"] = p
            _write_post_txt(out, p)
            changed.append("post")

    rerender = False
    if iboralar or hook:
        plan_f = work / "reels" / "plan.json"
        if not plan_f.exists():
            raise TahrirError("Bu videoning ish papkasi topilmadi, subtitrni tuzatib bo'lmaydi (faqat post matni).")
        plan = json.load(open(plan_f))
        old = [p.get("text") for p in plan.get("phrases", [])]
        repl = {}
        for x in iboralar or []:
            i, t = int(x["i"]), " ".join(str(x.get("text", "")).split())
            if 0 <= i < len(plan["phrases"]) and t and t != plan["phrases"][i].get("text"):
                repl[old[i]] = t
                plan["phrases"][i]["text"] = t
                note = plan["phrases"][i].get("note")
                if note and note.get("word", 0) >= len(t.split()):  # so'zlar soni kamaygan bo'lsa urg'u chegaradan chiqmasin
                    note["word"] = len(t.split()) - 1
        if hook and plan.get("hook"):
            for k in ("tag", "line1", "line2"):
                if isinstance(hook.get(k), str) and hook[k].strip() != plan["hook"].get(k):
                    plan["hook"][k] = hook[k].strip()
                    repl["__hook__"] = True
        if repl:
            shutil.copy(plan_f, plan_f.with_suffix(".oldin.json"))
            json.dump(plan, open(plan_f, "w"), ensure_ascii=False, indent=1)
            rerender = True
            changed.append("subtitr")
            ad_f = work / "reklama" / "plan.json"   # reklama roligi ham xuddi shu iboralardan
            if ad_f.exists():
                ad = json.load(open(ad_f))
                for p in ad.get("phrases", []):
                    if p.get("text") in repl:
                        p["text"] = repl[p["text"]]
                if "__hook__" in repl and ad.get("hook") and plan.get("hook"):
                    for k in ("tag", "line1", "line2"):
                        ad["hook"][k] = plan["hook"].get(k, ad["hook"].get(k))
                json.dump(ad, open(ad_f, "w"), ensure_ascii=False, indent=1)

    if rerender:
        from modules import zavod
        say("Reels qayta render qilinmoqda (1–2 daqiqa)…")
        tmp = out / "reels.yangi.mp4"
        d = zavod.render(str(work / "reels"), str(tmp))
        tmp.replace(out / "reels.mp4")
        nat["reels_soniya"] = round(d, 1)
        if nat.get("reklama") and (work / "reklama" / "plan.json").exists():
            say("Reklama roligi qayta render qilinmoqda…")
            tmp = out / "reklama.yangi.mp4"
            zavod.render(str(work / "reklama"), str(tmp))
            tmp.replace(out / "reklama.mp4")
        plan = json.load(open(work / "reels" / "plan.json"))
        words = json.load(open(work / "reels" / "assets" / "words.json"))
        zavod.write_srt(plan["phrases"], words, out / "subtitr.srt")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.3", "-i", str(out / "reels.mp4"), "-frames:v", "1",
                        "-q:v", "2", str(out / "muqova.jpg")], check=False)
    if changed:
        nat["tahrirlangan"] = datetime.datetime.now().isoformat(timespec="seconds")
        if nat.get("holat") == "tasdiqlangan":   # tasdiqlangandan keyin o'zgardi: qayta ko'rish kerak
            nat["holat"] = "yangi"
        json.dump(nat, open(out / "natija.json", "w"), ensure_ascii=False, indent=1)
    return {"papka": out.name, "ozgardi": changed, "render": rerender}
