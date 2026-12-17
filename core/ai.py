"""AI chaqiruvi. Ikki rejim:

  claude_cli — shu Mac'dagi `claude` dasturi (Claude obunangiz). Qo'shimcha to'lov yo'q.
  api        — Anthropic API kaliti (console.anthropic.com). SaaS va serverda shu ishlatiladi.
"""
import json, os, re, shutil, subprocess, time

from . import config, xarajat


class AIError(RuntimeError):
    pass


def _cli(prompt, model, timeout, images=None):
    exe = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
    if not os.path.exists(exe):
        raise AIError("`claude` dasturi topilmadi. Sozlamalar → AI bo'limida 'API kaliti' rejimini tanlang.")
    cmd = [exe, "-p", "--model", model, "--output-format", "text"]
    if images:  # rasmlarni CLI Read vositasi bilan o'qiydi: faqat shu papkalarga ruxsat
        for d in sorted({os.path.dirname(os.path.abspath(i)) for i in images}):
            cmd += ["--add-dir", d]
        cmd += ["--allowedTools", "Read"]
        prompt = ("Javob berishdan oldin quyidagi rasmlarning HAR BIRINI Read vositasi bilan ochib ko'r:\n"
                  + "\n".join(os.path.abspath(i) for i in images) + "\n\n" + prompt)
    r = subprocess.run(cmd, input=prompt, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=str(config.ROOT))
    if r.returncode != 0 or not r.stdout.strip():
        raise AIError(f"claude CLI xatosi: {(r.stderr or r.stdout)[-500:]}")
    return r.stdout


def _api(prompt, model, key, images=None, brand=None):
    import anthropic, base64

    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    try:
        # Uzun javoblar uchun stream: HTTP timeout'ga tushmaydi.
        # fallbacks="default": model xavfsizlik sababli rad etsa, API o'zi boshqa modelda qayta urinadi.
        with client.beta.messages.stream(
            model=model,
            max_tokens=32000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": [
                *({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                               "data": base64.b64encode(open(i, "rb").read()).decode()}}
                  for i in (images or [])),
                {"type": "text", "text": prompt}]}],
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AIError("Anthropic API kaliti noto'g'ri yoki o'chirilgan.")
    except anthropic.RateLimitError:
        raise AIError("Anthropic limitiga yetildi, birozdan keyin qayta urinib ko'ring.")
    except anthropic.APIStatusError as e:
        raise AIError(f"Anthropic API xatosi {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise AIError("Anthropic serveriga ulanib bo'lmadi (internetni tekshiring).")
    try:
        xarajat.anthropic_yoz(brand, getattr(msg, "model", None) or model, msg.usage)
    except Exception:  # noqa: BLE001  daftar xatosi video ishini to'xtatmasin
        pass
    if msg.stop_reason == "refusal":
        raise AIError("AI bu so'rovni rad etdi.")
    return "".join(b.text for b in msg.content if b.type == "text")


NETWORK_HINTS = ("ENOTFOUND", "ECONNRESET", "ETIMEDOUT", "Can't reach", "ulanib bo'lmadi", "overloaded", "529", "limitiga")


def ask(prompt, brand=None, timeout=900, attempts=3, images=None) -> str:
    """Tarmoq uzilsa yoki server band bo'lsa, 30 va 60 soniyadan keyin qayta urinadi."""
    for k in range(attempts):
        try:
            return _ask_once(prompt, brand, timeout, images)
        except AIError as e:
            if k == attempts - 1 or not any(h in str(e) for h in NETWORK_HINTS):
                raise
            time.sleep(30 * (k + 1))


def _ask_once(prompt, brand=None, timeout=900, images=None) -> str:
    cfg = config.load(brand)["ai"]
    if cfg.get("rejim") == "api":
        key = config.secrets(brand).get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")
        return _api(prompt, cfg.get("api_model") or "claude-opus-5-5", key, images, brand)
    return _cli(prompt, cfg.get("cli_model") or "opus", timeout, images)


def ask_json(prompt, brand=None, retries=2, images=None, timeout=900):
    last = None
    for _ in range(retries):
        txt = ask(prompt + "\n\nFaqat bitta JSON obyekt qaytar, undan oldin va keyin hech qanday matn yozma.", brand,
                  timeout=timeout, images=images)
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError as e:
                last = e
    raise AIError(f"AI to'g'ri JSON qaytarmadi: {last}")
