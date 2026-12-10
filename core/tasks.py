"""Uzoq davom etadigan ishlar (AI reja, Meta qoralama...) uchun fon vazifalari.

Panel ham, AI Office (MCP) ham shu ro'yxatdan foydalanadi: vazifa id qaytadi, holati keyin so'raladi.
"""
import datetime, threading, traceback, uuid

from . import notify

TASKS = {}
_lock = threading.Lock()


def run_task(fn, *a, kim="panel", **kw):
    tid = uuid.uuid4().hex[:10]
    with _lock:
        # eski tugagan vazifalarni tozalash (xotira o'smasin)
        if len(TASKS) > 300:
            for k in [k for k, v in TASKS.items() if v["holat"] != "ishlamoqda"][:150]:
                TASKS.pop(k, None)
        TASKS[tid] = {"holat": "ishlamoqda", "xabar": "Boshlandi…", "kim": kim, "vazifa": getattr(fn, "__name__", "?"),
                      "boshlandi": datetime.datetime.now().isoformat(timespec="seconds")}

    def progress(msg):
        TASKS[tid]["xabar"] = msg

    def body():
        try:
            res = fn(*a, progress=progress, **kw) if "progress" in fn.__code__.co_varnames else fn(*a, **kw)
            TASKS[tid].update(holat="tayyor", natija=res, xabar="Tayyor")
        except Exception as e:  # noqa: BLE001
            TASKS[tid].update(holat="xato", xato=str(e), xabar=str(e))
            notify.log(f"Vazifa xatosi ({kim}):\n" + traceback.format_exc())
    threading.Thread(target=body, daemon=True).start()
    return {"vazifa": tid}


def get(tid):
    return TASKS.get(tid, {"holat": "topilmadi"})
