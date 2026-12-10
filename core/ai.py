"""AI chaqiruvi. Ikki rejim:

  claude_cli — shu Mac'dagi `claude` dasturi (Claude obunangiz). Qo'shimcha to'lov yo'q.
  api        — Anthropic API kaliti (console.anthropic.com). SaaS va serverda shu ishlatiladi.
"""
import json, os, re, shutil, subprocess, time

from . import config


class AIError(RuntimeError):
    pass


def _cli(prompt, model, timeout):
    exe = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
    if not os.path.exists(exe):
        raise AIError("`claude` dasturi topilmadi. Sozlamalar → AI bo'limida 'API kaliti' rejimini tanlang.")
    r = subprocess.run([exe, "-p", "--model", model, "--output-format", "text"], input=prompt, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=str(config.ROOT))
    if r.returncode != 0 or not r.stdout.strip():
        raise AIError(f"claude CLI xatosi: {(r.stderr or r.stdout)[-500:]}")
    return r.stdout


def _api(prompt, model, key):
    import anthropic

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
            messages=[{"role": "user", "content": prompt}],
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
    if msg.stop_reason == "refusal":
        raise AIError("AI bu so'rovni rad etdi.")
    return "".join(b.text for b in msg.content if b.type == "text")


NETWORK_HINTS = ("ENOTFOUND", "ECONNRESET", "ETIMEDOUT", "Can't reach", "ulanib bo'lmadi", "overloaded", "529", "limitiga")


def ask(prompt, brand=None, timeout=900, attempts=3) -> str:
    """Tarmoq uzilsa yoki server band bo'lsa, 30 va 60 soniyadan keyin qayta urinadi."""
    for k in range(attempts):
        try:
            return _ask_once(prompt, brand, timeout)
        except AIError as e:
            if k == attempts - 1 or not any(h in str(e) for h in NETWORK_HINTS):
                raise
            time.sleep(30 * (k + 1))


def _ask_once(prompt, brand=None, timeout=900) -> str:
    cfg = config.load(brand)["ai"]
    if cfg.get("rejim") == "api":
        key = config.secrets(brand).get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")
        return _api(prompt, cfg.get("api_model") or "claude-opus-5-5", key)
    return _cli(prompt, cfg.get("cli_model") or "opus", timeout)


def ask_json(prompt, brand=None, retries=2):
    last = None
    for _ in range(retries):
        txt = ask(prompt + "\n\nFaqat bitta JSON obyekt qaytar, undan oldin va keyin hech qanday matn yozma.", brand)
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError as e:
                last = e
    raise AIError(f"AI to'g'ri JSON qaytarmadi: {last}")
