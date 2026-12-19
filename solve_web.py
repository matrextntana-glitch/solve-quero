"""سيرفر ويب محلي لتشغيل محرك الحل بدون تليجرام.

التشغيل:
    python solve_web.py [المنفذ]

ثم افتح: http://127.0.0.1:8000
"""

import base64
import json
import logging
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)  # عشان مسارات ملفات JSON النسبية تشتغل صح

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# استيراد محرك البوت بدون تشغيل التلجرام (الـ polling بيشتغل فقط تحت __main__)
import app as botapp  # noqa: E402

# منع تضارب تدوير bot.log مع نسخة البوت التانية لو شغالة على نفس الجهاز
import logging.handlers  # noqa: E402

for _h in list(logging.getLogger().handlers):
    if isinstance(_h, logging.handlers.RotatingFileHandler):
        logging.getLogger().removeHandler(_h)
        try:
            _h.close()
        except Exception:
            pass

HOST = "127.0.0.1"
WEB_USER = os.getenv("WEB_USER", "admin")
WEB_PASSWORD = os.getenv("WEB_PASSWORD", "")  # لو متحدد، الموقع يطلب تسجيل دخول
if not WEB_PASSWORD:
    # بديل عملي على لوحات الاستضافة: ملف web_password.txt جنب البرنامج
    try:
        with open(os.path.join(BASE_DIR, "web_password.txt"), encoding="utf-8") as _fh:
            WEB_PASSWORD = _fh.readline().strip()
    except Exception:
        pass

# ---- الفرصة المجانية الواحدة ----
CONTACT_TEXT = "كلم المالك على تليجرام @Vov_Dz"
CONTACT_URL = "https://t.me/Vov_Dz"

OWNER_KEY = os.getenv("OWNER_KEY", "")
if not OWNER_KEY:
    try:
        # utf-8-sig عشان نشيل علامة BOM اللي ويندوز بيحطها أحياناً
        with open(os.path.join(BASE_DIR, "owner_key.txt"), encoding="utf-8-sig") as _fh:
            OWNER_KEY = _fh.readline().strip()
    except Exception:
        OWNER_KEY = ""

VISITORS_FILE = os.path.join(BASE_DIR, "visitors.json")
CODES_FILE = os.path.join(BASE_DIR, "codes.json")
CHANCES_LOCK = threading.Lock()

JOBS = {}
JOBS_LOCK = threading.Lock()
THREAD_JOBS = {}  # thread id -> job (لتوجيه رسائل logging لسجل المهمة الصحيح)


class _JobLogHandler(logging.Handler):
    """يحوّل رسائل logging الصادرة من خيط المهمة إلى سجل الواجهة."""

    def emit(self, record):
        job = THREAD_JOBS.get(threading.get_ident())
        if job is None:
            return
        try:
            _job_log(job, record.getMessage())
        except Exception:
            pass


logging.getLogger().addHandler(_JobLogHandler())


def _now():
    return time.strftime("%H:%M:%S")


def _job_log(job, line):
    job["log"].append(f"[{_now()}] {line}")
    if len(job["log"]) > 600:
        del job["log"][:300]


def _job_step(job, text):
    """رسالة بسيطة للعميل: الفصل الأول خلص، الفصل التاني خلص..."""
    steps = job.setdefault("steps", [])
    steps.append(f"{text}")
    if len(steps) > 400:
        del steps[:200]


def _finish(job, status, result=None):
    job["status"] = status
    job["result"] = result
    job["finished"] = _now()
    _job_step(job, {"done": "🏁 خلص الحل", "error": "🏁 وقف بسبب خطأ", "stopped": "🏁 اتوقف"}.get(status, "🏁"))


def _load_visitors():
    """بيانات الزوار: {"visitors": {vid: {...}}, "ips": {ip: {"free_used": true}}}"""
    try:
        with open(VISITORS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("visitors"), dict):
            data.setdefault("ips", {})
            return data
    except Exception:
        pass
    return {"visitors": {}, "ips": {}}


def _save_visitors(data):
    try:
        with open(VISITORS_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:
        logging.exception("تعذر حفظ visitors.json")


def _visitor_state(data, key, ip):
    """(used_for_free, credits) مع مراعاة إن الفرصة المجانية واحدة لكل IP كمان."""
    record = data["visitors"].get(key) or {}
    ip_record = data["ips"].get(ip) or {}
    used = bool(record.get("used")) or bool(ip_record.get("free_used"))
    return used, int(record.get("credits") or 0)


def _mark_chance_used(job):
    """بتتحسب المحاولة فقط بعد نجاح الدخول للمنصة (كود/باسورد صح)."""
    key = job.get("vkey")
    ip = job.get("ip")
    if not job.get("count_chance") or not key:
        return
    with CHANCES_LOCK:
        data = _load_visitors()
        record = data["visitors"].get(key) or {}
        ip_record = data["ips"].get(ip) or {}
        if not record.get("used") and not ip_record.get("free_used"):
            record["used"] = True
            ip_record["free_used"] = True
            label = "🎫 تم استخدام الفرصة المجانية"
        elif int(record.get("credits") or 0) > 0:
            record["credits"] = int(record.get("credits") or 0) - 1
            label = f"🎟️ تم خصم محاولة — المتبقي {record['credits']}"
        else:
            return
        record["ip"] = ip
        record["at"] = _now()
        record["job"] = job["id"]
        data["visitors"][key] = record
        data["ips"][ip] = ip_record
        _save_visitors(data)
    _job_step(job, label)


def _load_codes():
    try:
        with open(CODES_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_codes(data):
    try:
        with open(CODES_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:
        logging.exception("تعذر حفظ codes.json")


def _mark_chance_used(job):
    """بتتحسب المحاولة فقط بعد نجاح الدخول للمنصة (كود/باسورد صح)."""
    if not job.get("count_chance") or not job.get("ip"):
        return
    with CHANCES_LOCK:
        chances = _load_chances()
        record = chances.get(job["ip"]) or {}
        if not record.get("used"):
            record["used"] = True
            label = "🎫 تم استخدام الفرصة المجانية"
        elif int(record.get("credits") or 0) > 0:
            record["credits"] = int(record.get("credits") or 0) - 1
            label = f"🎟️ تم خصم محاولة — المتبقي {record['credits']}"
        else:
            return
        record["at"] = _now()
        record["job"] = job["id"]
        chances[job["ip"]] = record
        _save_chances(chances)
    _job_step(job, label)


def _run_qureo(job, meta, student_id, password, chapter_limit):
    engine = botapp.QureoEngine(meta["content_id"], student_id, password)
    _job_log(job, f"🔑 تسجيل الدخول إلى {meta['label']}...")
    ok, err = engine.login()
    if not ok:
        _job_log(job, f"❌ {err}")
        return "error", {"error": err}

    _mark_chance_used(job)
    _job_log(job, "✅ تم تأكيد الجلسة. بدء الحل...")
    _job_step(job, "🚀 بدأ الحل...")
    last = {"t": 0.0, "chapter": None}

    def progress_cb(title, extra=""):
        title = str(title)
        m = re.match(r"فصل\s+(\d+)\s+من\s+(\d+)", title)
        if m:
            idx, total = m.group(1), m.group(2)
            if last["chapter"] and last["chapter"] != idx:
                _job_step(job, f"✅ الفصل {last['chapter']} خلص")
            _job_step(job, f"⏳ شغال على الفصل {idx} من {total}...")
            last["chapter"] = idx
        elif title.startswith("إعادة محاولة"):
            _job_step(job, "🔁 بيعيد محاولة الفصول اللي ما كملتش...")
        elif title.startswith("إعادة الحل"):
            _job_step(job, "💎 بيحاول يكمّل الألماس الناقص...")
        m2 = re.search(r"(\d+)%", str(extra))
        if m2:
            job["percent"] = int(m2.group(1))
        now = time.time()
        if now - last["t"] < 1.0:
            return
        last["t"] = now
        acts = " | ".join(str(a) for a in (engine.activities or [])[-3:])
        line = f"🎯 {title}" + (f" ({extra})" if extra else "")
        if acts:
            line += f" — {acts}"
        _job_log(job, line)

    report = engine.run(
        progress_cb=progress_cb,
        stop_fn=lambda: job["stop"],
        chapter_limit=int(chapter_limit or 0),
        rescore=bool(job.get("rescore")),
    )
    if last["chapter"]:
        _job_step(job, f"✅ الفصل {last['chapter']} خلص")
    job["percent"] = 100

    summary = {
        "ok": bool(report.get("ok")),
        "error": report.get("error") or "",
        "planned": report.get("planned", 0),
        "completed_before": report.get("completed_before", 0),
        "solved_now": report.get("solved_now", 0),
        "locked": len(report.get("locked") or []),
        "failed": len(report.get("failed") or []),
        "skipped": len(report.get("skipped") or []),
        "witness": report.get("witness") or {},
        "limited": bool(report.get("limited")),
        "stopped": bool(report.get("stopped")),
        "elapsed": round(float(report.get("elapsed") or 0), 1),
    }
    _job_log(
        job,
        f"🏁 انتهى الحل: {summary['solved_now']} محلول الآن، "
        f"{summary['completed_before']} كان مكتملاً سابقاً، "
        f"{summary['locked']} مقفول، {summary['failed']} فشل، "
        f"الوقت {summary['elapsed']} ثانية.",
    )
    return ("stopped" if job["stop"] else "done"), summary


def _run_spx(job, meta, login_id, password):
    solver = botapp.SPXSolver(login_id, password, meta["subject"])
    _job_log(job, f"🔑 تسجيل الدخول إلى {meta['label']}...")
    if not solver.login():
        msg = "فشل الدخول للثقافة المالية! تأكد من كود الطالب وكلمة المرور."
        _job_log(job, f"❌ {msg}")
        return "error", {"error": msg}

    _mark_chance_used(job)
    _job_log(job, "✅ تم تسجيل الدخول. بدء الحل...")
    attempted = set()
    completed = total = 0
    solved = 0
    failed = 0
    while not job["stop"]:
        item, completed, total = solver.find_next(attempted)
        if item == "DONE":
            _job_log(job, f"🎓 المنهج مكتمل: {completed}/{total}")
            break
        if not item:
            _job_log(job, f"⚠️ توقف: تعذر جلب العنصر التالي (مكتمل {completed}/{total}).")
            break
        item_id = item.get("id")
        itype = item.get("item_type")
        title = str(item.get("title") or "")[:40]
        attempted.add(str(item_id))
        _job_log(job, f"🎯 ({solved + 1}) {title} [{itype}]")
        if itype == "chapter":
            res = solver.solve_chapter(item_id)
        elif itype == "review":
            solver.solve_review(item_id)
            res = {"ok": True}
        elif itype == "test":
            res = solver.solve_test(item_id)
        else:
            res = {}
        solved += 1
        if not res.get("ok", True):
            failed += 1
            _job_log(
                job,
                f"⚠️ لم يكتمل: {title} "
                f"({res.get('solved', 0)}/{res.get('total', 0)})",
            )

    summary = {
        "ok": (total > 0 and completed >= total and not job["stop"]),
        "solved_now": solved,
        "failed": failed,
        "completed_before": max(completed - solved, 0),
        "planned": total,
        "stopped": bool(job["stop"]),
    }
    _job_log(job, f"🏁 انتهى الحل: {solved} عنصر، مكتمل {completed}/{total}.")
    return ("stopped" if job["stop"] else "done"), summary


ALL_GROUPS = {
    # "كلهم" للشعبة العربية والإنجليزية
    "all": ["js", "python", "spx"],
    "all_en": ["js_en", "py_en", "spx_en"],
}


def _resolve_platforms(platform):
    keys = ALL_GROUPS.get(platform) or [platform]
    return [botapp.PLATFORMS[k] for k in keys if k in botapp.PLATFORMS]


def _run_one(job, meta, login_id, password, chapter_limit):
    """يشغّل مادة واحدة ويرجع (الحالة, الملخص)."""
    if meta.get("kind") == "spx":
        return _run_spx(job, meta, login_id, password)
    status, summary = _run_qureo(job, meta, login_id, password, chapter_limit)
    if job.get("mode") == "full" and status != "stopped":
        # بعد الحل: تعبئة الواجهة تلقائياً (الإجابات الحقيقية لكل درس)
        _job_log(job, "🖌️ بدء ملء الواجهة تلقائياً...")
        status2, summary2 = _fill_ui(job, meta, login_id, password)
        summary = dict(summary or {})
        summary["ui_ok"] = (summary2 or {}).get("solved_now", 0)
        summary["ui_failed"] = (summary2 or {}).get("failed", 0)
        summary["ok"] = bool(summary.get("ok")) and not (summary2 or {}).get("error")
        if status2 == "error":
            status = "error"
        elif status2 == "stopped":
            status = "stopped"
    return status, summary


def _fill_ui(job, meta, login_id, password):
    """إعادة إرسال أكواد الدروس لتعبئة الواجهة، بدون تغيير حالة الفصول."""
    if meta.get("kind") == "spx":
        _job_log(job, f"ℹ️ ملء UI متاح لمواد Qureo فقط — تم تخطي {meta['label']}.")
        return "skipped", {"ok": True, "solved_now": 0, "planned": 0, "error": ""}
    engine = botapp.QureoEngine(meta["content_id"], login_id, password)
    _job_log(job, f"🔑 تسجيل الدخول إلى {meta['label']}...")
    ok, err = engine.login()
    if not ok:
        _job_log(job, f"❌ {err}")
        return "error", {"error": err}
    _mark_chance_used(job)
    _job_log(job, "✅ تم تأكيد الجلسة. بدء ملء الواجهة...")
    last = {"t": 0.0}

    def progress_cb(title, extra=""):
        m = re.search(r"(\d+)/(\d+)", str(extra))
        if m:
            idx, total = int(m.group(1)), int(m.group(2))
            _job_step(job, f"🖌️ الفصل {idx} من {total}: بيظبط الواجهة...")
            if total:
                job["percent"] = int(idx / total * 100)
        now = time.time()
        if now - last["t"] < 0.8:
            return
        last["t"] = now
        _job_log(job, f"🖌️ {title}" + (f" ({extra})" if extra else ""))

    stats = engine.fill_ui(progress_cb=progress_cb, stop_fn=lambda: job["stop"])
    summary = {
        "ok": stats.get("talks_failed", 0) == 0,
        "solved_now": stats.get("talks_ok", 0),
        "failed": stats.get("talks_failed", 0),
        "planned": stats.get("planned", 0),
        "locked": stats.get("locked", 0),
        "partial": stats.get("partial", 0),
        "demo": stats.get("demo", 0),
        "try": stats.get("try", 0),
        "cached": stats.get("partial_cached", 0),
    }
    _job_log(
        job,
        f"🏁 ملء UI: {stats.get('talks_ok', 0)} إجابة مقبولة، "
        f"{stats.get('talks_failed', 0)} مرفوضة، {stats.get('locked', 0)} فصل مقفول، "
        f"من {stats.get('planned', 0)} فصل.",
    )
    _job_step(
        job,
        f"🖌️ الواجهة: {stats.get('talks_ok', 0)} إجابة اتظبطت"
        + (f" — {stats.get('talks_failed', 0)} مرفوضة" if stats.get("talks_failed") else ""),
    )
    job["percent"] = 100
    return ("stopped" if job["stop"] else "done"), summary


def _run_job(job, metas, login_id, password, chapter_limit):
    THREAD_JOBS[threading.get_ident()] = job
    try:
        per_platform = []
        for idx, meta in enumerate(metas):
            if job["stop"]:
                break
            if len(metas) > 1:
                _job_log(job, f"━━━━━ ({idx + 1}/{len(metas)}) {meta['label']} ━━━━━")
            try:
                status, summary = _run_one(job, meta, login_id, password, chapter_limit)
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                _job_log(job, f"💥 خطأ غير متوقع في {meta['label']}: {type(exc).__name__}: {exc}")
                status, summary = "error", {"error": f"{type(exc).__name__}: {exc}"}
            per_platform.append({"platform": meta["label"], "status": status, **(summary or {})})
            if status == "stopped":
                break

        statuses = [p["status"] for p in per_platform]
        if job["stop"]:
            final = "stopped"
        elif statuses and all(s == "error" for s in statuses):
            final = "error"
        else:
            final = "done"

        if len(metas) == 1 and per_platform:
            result = per_platform[0]
        else:
            result = {"items": per_platform}
        _finish(job, final, result)
    finally:
        THREAD_JOBS.pop(threading.get_ident(), None)
        if job["status"] == "running":
            _finish(job, "done", {})


def start_job(data, ip="", count_chance=True, vkey=""):
    platform = str(data.get("platform") or "").strip()
    metas = _resolve_platforms(platform)
    if not metas:
        raise ValueError("اختر مادة صحيحة.")
    login_id = str(data.get("student_id") or "").strip()
    password = str(data.get("password") or "")
    if not login_id or not password:
        raise ValueError("اكتب كود الطالب وكلمة المرور.")
    try:
        chapter_limit = int(data.get("chapter_limit") or 0)
    except (TypeError, ValueError):
        raise ValueError("حد الفصول لازم يكون رقماً.")
    if chapter_limit < 0:
        raise ValueError("حد الفصول لازم يكون 0 أو أكبر.")

    jid = uuid.uuid4().hex[:12]
    mode = str(data.get("mode") or "full")
    if mode not in ("solve", "fill_ui", "full"):
        mode = "full"
    job = {
        "id": jid,
        "status": "running",
        "account": login_id,
        "platform": " + ".join(m.get("label", "") for m in metas),
        "mode": mode,
        "rescore": bool(data.get("rescore")) or mode == "full",
        "ip": ip,
        "vkey": vkey,
        "count_chance": count_chance,
        "log": [],
        "result": None,
        "stop": False,
        "started": _now(),
        "finished": None,
    }
    with JOBS_LOCK:
        JOBS[jid] = job
    threading.Thread(
        target=_run_job,
        args=(job, metas, login_id, password, chapter_limit),
        daemon=True,
    ).start()
    return jid


class Handler(BaseHTTPRequestHandler):
    server_version = "SolveWeb/1.0"

    def _authorized(self):
        if not WEB_PASSWORD:
            return True
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8", "replace")
        except Exception:
            return False
        user, _, pwd = decoded.partition(":")
        return user == WEB_USER and pwd == WEB_PASSWORD

    def _require_auth(self):
        if self._authorized():
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="solve"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _vid(self):
        """معرّف الزائر من الكوكي (ثابت على المتصفح حتى لو الـ IP اتغير)."""
        vid = ""
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                if k == "vid":
                    vid = v
        if re.fullmatch(r"[0-9a-f]{24,32}", vid or ""):
            return vid, False
        return uuid.uuid4().hex, True

    def _visitor_key(self):
        vid, is_new = self._vid()
        return "ip:" + self._client_ip() if is_new else "v:" + vid

    def _forwarded_ip(self):
        ip = self.headers.get("CF-Connecting-IP")
        if not ip:
            forwarded = self.headers.get("X-Forwarded-For") or ""
            ip = forwarded.split(",")[0].strip()
        return ip

    def _client_ip(self):
        return self._forwarded_ip() or self.client_address[0]

    def _is_owner(self):
        # الوصول المباشر من نفس الجهاز بدون بروكسي = المالك
        if not self._forwarded_ip() and self.client_address[0] in ("127.0.0.1", "::1"):
            return True
        if not OWNER_KEY:
            return False
        cookies = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                cookies[k] = v
        if cookies.get("owner_key") == OWNER_KEY:
            return True
        qs = parse_qs(urlparse(self.path).query)
        return (qs.get("owner") or [""])[0] == OWNER_KEY

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        if isinstance(headers, dict):
            headers = list(headers.items())
        for key, val in (headers or []):
            self.send_header(key, val)
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str))

    def do_GET(self):  # noqa: N802
        if not self._require_auth():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            qs = parse_qs(urlparse(self.path).query)
            headers = []
            vid, is_new = self._vid()
            if is_new:
                headers.append(("Set-Cookie", f"vid={vid}; Path=/; Max-Age=31536000"))
            if OWNER_KEY and (qs.get("owner") or [""])[0] == OWNER_KEY:
                headers.append(("Set-Cookie", f"owner_key={OWNER_KEY}; Path=/; Max-Age=31536000"))
            with open(os.path.join(BASE_DIR, "solve_web.html"), "rb") as fh:
                self._send(200, fh.read(), "text/html; charset=utf-8", headers=headers)
        elif path == "/api/me":
            ip = self._client_ip()
            owner = self._is_owner()
            key = self._visitor_key()
            with CHANCES_LOCK:
                data = _load_visitors()
                used, credits = _visitor_state(data, key, ip)
            self._json(200, {
                "owner": owner,
                "chance_used": (used and credits <= 0) and not owner,
                "free_available": (not used) and not owner,
                "credits": 0 if owner else credits,
                "contact": CONTACT_TEXT,
                "contact_url": CONTACT_URL,
            })
        elif path == "/api/platforms":
            self._json(200, {k: v.get("label", k) for k, v in botapp.PLATFORMS.items()})
        elif path == "/api/jobs":
            ip = self._client_ip()
            owner = self._is_owner()
            with JOBS_LOCK:
                items = [
                    {
                        "id": j["id"],
                        "account": j.get("account", ""),
                        "platform": j["platform"],
                        "mode": j.get("mode", "solve"),
                        "status": j["status"],
                        "started": j["started"],
                        "finished": j["finished"],
                    }
                    for j in JOBS.values()
                    if owner or j.get("ip") == ip
                ]
            items.sort(key=lambda x: x["started"], reverse=True)
            self._json(200, {"jobs": items})
        elif path.startswith("/api/jobs/"):
            jid = path.rsplit("/", 1)[-1]
            job = JOBS.get(jid)
            if not job or (not self._is_owner() and job.get("ip") != self._client_ip()):
                self._json(404, {"error": "المهمة غير موجودة"})
                return
            with JOBS_LOCK:
                payload = {
                    "id": jid,
                    "status": job["status"],
                    "platform": job["platform"],
                    "mode": job.get("mode", "solve"),
                    "stop": job["stop"],
                    "started": job["started"],
                    "finished": job["finished"],
                    "percent": job.get("percent", 0),
                    "steps": list(job.get("steps") or []),
                    "log": list(job["log"]),
                    "result": job["result"],
                }
            self._json(200, payload)
        else:
            self._send(404, "Not found", "text/plain; charset=utf-8")

    def do_POST(self):  # noqa: N802
        if not self._require_auth():
            return
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"error": "بيانات غير صالحة"})
            return

        if path == "/api/solve":
            ip = self._client_ip()
            owner = self._is_owner()
            vkey = self._visitor_key()
            if not owner:
                with CHANCES_LOCK:
                    vdata = _load_visitors()
                    used, credits = _visitor_state(vdata, vkey, ip)
                if used and credits <= 0:
                    self._json(403, {
                        "error": "انتهت فرصتك المجانية. لو عايز تشتري كلم المالك.",
                        "contact": CONTACT_TEXT,
                        "contact_url": CONTACT_URL,
                    })
                    return
                with JOBS_LOCK:
                    busy = any(
                        j.get("ip") == ip and j["status"] == "running"
                        for j in JOBS.values()
                    )
                if busy:
                    self._json(429, {"error": "فيه مهمة شغالة بالفعل من نفس الجهاز. استنى تخلص."})
                    return
            try:
                jid = start_job(data, ip=ip, count_chance=not owner, vkey=vkey)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"job_id": jid})
        elif path == "/api/redeem":
            code = str(data.get("code") or "").strip().upper()
            if not code:
                self._json(400, {"error": "اكتب الكود."})
                return
            ip = self._client_ip()
            vkey = self._visitor_key()
            with CHANCES_LOCK:
                codes = _load_codes()
                info = codes.get(code)
                if not info:
                    self._json(404, {"error": "الكود غير صحيح."})
                    return
                if info.get("used_by"):
                    self._json(409, {"error": "الكود مستخدم بالفعل."})
                    return
                info["used_by"] = ip
                info["used_at"] = _now()
                codes[code] = info
                _save_codes(codes)
                vdata = _load_visitors()
                record = vdata["visitors"].get(vkey) or {}
                added = int(info.get("credits") or 0)
                record["credits"] = int(record.get("credits") or 0) + added
                record.setdefault("redeemed", []).append(code)
                record["ip"] = ip
                vdata["visitors"][vkey] = record
                _save_visitors(vdata)
                credits = record["credits"]
            self._json(200, {"ok": True, "credits": credits, "added": added})
        elif path == "/api/codes":
            if not self._is_owner():
                self._json(403, {"error": "للمالك فقط."})
                return
            try:
                credits = int(data.get("credits") or 0)
            except (TypeError, ValueError):
                credits = 0
            if credits <= 0:
                self._json(400, {"error": "حدد عدد المحاولات (1 أو أكثر)."})
                return
            with CHANCES_LOCK:
                codes = _load_codes()
                while True:
                    code = "TP-" + uuid.uuid4().hex[:4].upper() + "-" + uuid.uuid4().hex[:4].upper()
                    if code not in codes:
                        break
                codes[code] = {"credits": credits, "created": _now(), "used_by": None}
                _save_codes(codes)
            self._json(200, {"code": code, "credits": credits})
        elif path.startswith("/api/jobs/") and path.endswith("/stop"):
            parts = path.strip("/").split("/")
            jid = parts[2] if len(parts) > 2 else ""
            job = JOBS.get(jid)
            if not job or (not self._is_owner() and job.get("ip") != self._client_ip()):
                self._json(404, {"error": "المهمة غير موجودة"})
                return
            job["stop"] = True
            _job_log(job, "⏹️ طلب إيقاف من المستخدم...")
            self._json(200, {"ok": True})
        else:
            self._send(404, "Not found", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        pass


def main():
    env_port = os.getenv("PORT") or os.getenv("SERVER_PORT")
    port = 8000
    if env_port:
        try:
            port = int(env_port)
        except ValueError:
            pass
    elif len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    host = os.getenv("HOST") or ("0.0.0.0" if env_port else HOST)
    url = f"http://{host}:{port}/"
    print(f"🌐 سيرفر الويب شغال على: {url}")
    print("   للإيقاف: Ctrl + C")
    if not env_port:
        # فتح المتصفح محلياً فقط، مش على السيرفر المنشور
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
