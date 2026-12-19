"""Bot — النسخة المحسّنة الشاملة (V2).

المحتويات والتحسينات على النسخة القديمة:
  ✅ محاولة مجانية واحدة مشتركة بين العربي واللغات لكل حساب تيليجرام جديد.
  ✅ حل كل الفصول والعناصر المتاحة دون حد 17 أو أي حد تشغيل.
  ✅ إصلاح مشكلة توقف بايثون عند الفصل 20: محرك Qureo V2 (اختيار endpoint الصحيح لكل فصل،
     حل تسلسلي بإعادة المحاولة الذكية، إعادة محاولة الفصول المقفولة، والتحقق النهائي من المنصة).
  ✅ الشعبة الإنجليزية (لغات) كاملة: JavaScript + Python + الثقافة المالية بالإنجليزي،
     باشتراك VIP منفصل تماماً وأوامر خاصة بها وبنك أجوبة مُوثّق.
  ✅ الوضع المجاني: أمر لتشغيل المجاني طول اليوم أو لمدة محددة، وأمر لإيقافه.
  ✅ إشعار فوري للمالك بأي حد استخدم البوت + سجل استخدام بأمر /recent.
  ✅ إكمال الدروس بالتمارين الداخلية (talks) — لكل المسارات.
  ✅ إصلاح رسائل \\n الظاهرة كنص، وحماية من أعطال الرسائل، وسجل دوراني محدود الحجم.
"""

import logging
import logging.handlers
import re
import html
import json
import os
import secrets
import tempfile
import threading
import time
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import site
import sys

# على استضافات لينكس بتنصب pip المكتبات في مجلد الـ user site
# لكن بايثون بيشتغل أحياناً من غير ما يضيف المسار ده لمساره، فنضيفه يدوياً.
if os.name != "nt":
    _user_site = site.getusersitepackages()
    if _user_site and os.path.isdir(_user_site) and _user_site not in sys.path:
        sys.path.insert(0, _user_site)

import requests
import telebot
from telebot import types, apihelper

# ==========================================
# ⚙️ الإعدادات
# ==========================================
BOT_TOKEN = os.getenv("BOT_TOKEN") or "0:web-only"  # نسخة الويب لا تحتاج توكن تليجرام حقيقي
OWNER_ID = int(os.getenv("OWNER_ID", "8713297598"))
OWNER_USERNAMES = ("Vov_Dz",)
OWNER_USERNAME = "@Vov_Dz"
OWNER_USERNAME_TG = OWNER_USERNAMES[0]


def owner_contacts_text():
    return "👑 <b>المالك:</b> " + " | ".join(
        f'<a href="https://t.me/{username}">@{username}</a>' for username in OWNER_USERNAMES
    )

CHANNEL_USERNAME = "@brmgaa9"
GROUP_USERNAME = ""
# لا توجد قناة سجل إضافية؛ إشعارات المالك تُرسل إلى محادثته الخاصة.
COMPLETION_LOG_CHANNEL = ""

SPX_BASE = "https://egy.app.spx-learning-square.com"
SPX_SUBJECT_AR = 7    # الثقافة المالية — عربي
SPX_SUBJECT_EN = 3    # Financial Literacy — English
QUREO_TP = "https://me-tp.qureo.education"
QUREO_PORTAL = "https://me-portal.qureo.education"

CAIRO = ZoneInfo("Africa/Cairo")
# بروكسي اختياري لطلبات المنصة (مفيد لو المعلم/المنصة بترفض IP خارج مصر)
# مثال: QUREO_PROXY=http://user:pass@host:port
QUREO_PROXY = (os.getenv("QUREO_PROXY") or "").strip()
DEFAULT_CHAPTER_LIMIT = 0       # بلا حد: حل كل الفصول المتاحة في المنصة
FREE_MODE_ALL_DAY_SECONDS = 24 * 60 * 60
MAX_FREE_MODE_SECONDS = 7 * 24 * 60 * 60
USAGE_LOG_MAX = 200

# ==========================================
# 🧾 السجلات (دورانية حتى لا يتضخم الملف على Termux)
# ==========================================
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
_file_handler = logging.handlers.RotatingFileHandler("bot.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
_file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logging.getLogger().addHandler(_file_handler)

apihelper.CONNECT_TIMEOUT = 20
apihelper.READ_TIMEOUT = 70
apihelper.RETRY_ON_ERROR = True
apihelper.RETRY_TIMEOUT = 3
apihelper.MAX_RETRIES = 5

if not BOT_TOKEN or BOT_TOKEN == "PUT_YOUR_NEW_BOT_TOKEN_HERE":
    raise RuntimeError("ضع توكن البوت الحقيقي داخل BOT_TOKEN قبل التشغيل.")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
USERS = {}
DB_LOCK = threading.RLock()
RUN_LOCK = threading.RLock()


# ==========================================
# 💾 قاعدة البيانات (حفظ ذرّي + مفاتيح جديدة)
# ==========================================
USERS_FILE = "users_db.json"


def _default_db():
    return {
        "users": [],
        "success": 0,
        "failed": 0,
        "credits": {},            # الشعبة العربية: عدد فرص أو "max"
        "english_credits": {},    # الشعبة الإنجليزية: عدد فرص أو "max" (VIP إنجليزي منفصل)
        "free_granted": {},       # سجل منح المجاني القديم للتوافق
        "free_chance_available": {},  # محاولة مجانية واحدة مشتركة بين العربي واللغات
        "banned": {},
        "admins": [],
        "gift_codes": {},
        "required_channels": [],
        "starts": 0,
        "activity": {},
        "usage_log": [],          # سجل استخدام البوت (لأمر /recent)
        "settings": {
            "chapter_limit": DEFAULT_CHAPTER_LIMIT,   # 0 = بلا حد
            "free_mode": {"active": False, "until": None, "by": None},
        },
    }


def load_db():
    default = _default_db()
    try:
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return default
            for key, value in default.items():
                if key not in data:
                    data[key] = value
                elif isinstance(value, dict) and key == "settings":
                    for sk, sv in value.items():
                        data.setdefault("settings", {}).setdefault(sk, sv)
            return data
    except Exception:
        logging.exception("تعذر قراءة قاعدة بيانات المستخدمين؛ سيتم استخدام قاعدة افتراضية")
    return default


def save_db(data):
    """Atomic write to avoid corrupt JSON if two bot threads save together."""
    try:
        with DB_LOCK:
            folder = os.path.dirname(os.path.abspath(USERS_FILE))
            fd, tmp_path = tempfile.mkstemp(prefix="users_db_", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, USERS_FILE)
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
    except Exception:
        logging.exception("فشل حفظ قاعدة البيانات")


DB = load_db()


# ==========================================
# 🔐 الصلاحيات والفرص والوضع المجاني وحد الفصول
# ==========================================
def is_admin(user_id):
    return int(user_id) == OWNER_ID or str(user_id) in {str(x) for x in DB.get("admins", [])}


def is_owner(user_id):
    return int(user_id) == OWNER_ID


def get_pool(track):
    """قاعدة الفرص حسب الشعبة: ar عربي / en إنجليزي."""
    key = "credits" if track == "ar" else "english_credits"
    return DB.setdefault(key, {})


def get_credits(user_id, track="ar"):
    return get_pool(track).get(str(user_id), 0)


def is_track_vip(user_id, track):
    if is_owner(user_id):
        return True
    return get_credits(user_id, track) == "max"


def get_chapter_limit():
    """إلغاء حد الفصول نهائياً؛ المحرك يكمل كل العناصر التي تكتشفها المنصة."""
    return 0


def set_chapter_limit(value):
    # توافق مع الأمر القديم فقط؛ لا يوجد حد للفصول في هذه النسخة.
    DB.setdefault("settings", {})["chapter_limit"] = 0
    save_db(DB)


def parse_duration(text):
    """يحوّل '2h' أو '30m' أو '1d' أو '90' (دقائق) إلى ثوانٍ. None عند الخطأ."""
    if not text:
        return None
    text = text.strip().lower()
    m = re.fullmatch(r"(\d+)\s*([hmsd]?)", text)
    if not m:
        return None
    value = int(m.group(1))
    unit = m.group(2) or "m"
    if value <= 0:
        return None
    seconds = {"s": value, "m": value * 60, "h": value * 3600, "d": value * 86400}.get(unit)
    return seconds


def get_free_mode():
    """يرجع بيانات الوضع المجاني إن كان نشطاً (مع انتهاء تلقائي)، وإلا None."""
    settings = DB.setdefault("settings", {})
    fm = settings.get("free_mode") or {}
    if not fm.get("active"):
        return None
    until = fm.get("until")
    if until and time.time() > float(until):
        fm["active"] = False
        fm["until"] = None
        save_db(DB)
        return None
    return fm


def set_free_mode(seconds=None, by=None):
    """تشغيل الوضع المجاني. seconds=None يعني طول اليوم (24 ساعة)."""
    if seconds is None:
        seconds = FREE_MODE_ALL_DAY_SECONDS
    seconds = min(int(seconds), MAX_FREE_MODE_SECONDS)
    DB.setdefault("settings", {})["free_mode"] = {
        "active": True,
        "until": time.time() + seconds,
        "by": str(by) if by else None,
    }
    save_db(DB)
    return seconds


def stop_free_mode():
    DB.setdefault("settings", {})["free_mode"] = {"active": False, "until": None, "by": None}
    save_db(DB)


def free_mode_remaining_text():
    fm = get_free_mode()
    if not fm:
        return None
    until = fm.get("until")
    if until:
        remaining = max(0, int(float(until) - time.time()))
        hours, rem = divmod(remaining, 3600)
        minutes = rem // 60
        return f"نشط ✅ (متبقي {hours} ساعة و {minutes} دقيقة)"
    return "نشط ✅ (حتى الإيقاف اليدوي)"


def has_track_access(user_id, track):
    """المجاني مشترك بين المسارين، أما الشحن والـVIP فمستقلان."""
    uid = str(user_id)
    if is_track_vip(user_id, track) or get_free_mode():
        return True
    if DB.setdefault("free_chance_available", {}).get(uid, False):
        return True
    value = get_credits(user_id, track)
    return isinstance(value, int) and value > 0


def consume_credit(user_id, track):
    """يرجع 'free' أو True حسب نوع الخصم، وFalse إذا لم يحدث خصم."""
    uid = str(user_id)
    if is_track_vip(user_id, track) or get_free_mode():
        return False
    with DB_LOCK:
        free = DB.setdefault("free_chance_available", {})
        if free.get(uid, False):
            free[uid] = False
            save_db(DB)
            return "free"
        pool = get_pool(track)
        value = pool.get(uid, 0)
        if isinstance(value, int) and value > 0:
            pool[uid] = value - 1
            save_db(DB)
            return True
    return False


def refund_credit(user_id, track, consumed=True):
    """إرجاع نفس نوع المحاولة التي خُصمت إذا فشل تسجيل الدخول/التجهيز."""
    if not consumed:
        return
    uid = str(user_id)
    with DB_LOCK:
        if consumed == "free":
            DB.setdefault("free_chance_available", {})[uid] = True
        elif not is_track_vip(user_id, track):
            pool = get_pool(track)
            value = pool.get(uid, 0)
            if value != "max":
                pool[uid] = (value if isinstance(value, int) else 0) + 1
        save_db(DB)


def grant_free_chance(user_id):
    """منح محاولة مجانية مشتركة واحدة فقط لحساب تيليجرام جديد."""
    uid = str(user_id)
    if DB.get("free_granted", {}).get(uid):
        return False
    DB.setdefault("free_granted", {})[uid] = True
    DB.setdefault("free_chance_available", {})[uid] = True
    save_db(DB)
    return True


# ==========================================
# 🔔 الإشعارات (قنوات + مالك + سجل استخدام)
# ==========================================
def _safe_send(chat_id, text, **kwargs):
    try:
        bot.send_message(chat_id, text, **kwargs)
        return True
    except Exception as exc:
        logging.warning("تعذر الإرسال إلى %s (%s)", chat_id, type(exc).__name__)
        return False


def log_usage(cid, name, username, subject, student_code, track):
    """تسجيل الاستخدام في قاعدة البيانات + إشعار فوري للمالك."""
    entry = {
        "t": datetime.now(CAIRO).strftime("%Y-%m-%d %H:%M:%S"),
        "cid": cid,
        "name": name or "",
        "username": username or "",
        "subject": subject,
        "code": student_code,
        "track": track,
    }
    log = DB.setdefault("usage_log", [])
    log.append(entry)
    if len(log) > USAGE_LOG_MAX:
        del log[:-USAGE_LOG_MAX]
    save_db(DB)

    if is_owner(cid):
        return  # لا تزعج المالك بإشعارات عن نفسه
    remaining = get_credits(cid, track)
    remaining_text = "لا نهائية (VIP)" if remaining == "max" else f"{remaining} فرصة"
    free_state = free_mode_remaining_text() or "غير نشط"
    limit_text = get_chapter_limit() or "بلا حد"
    message = (
        "📊 <b>حدث استخدام للبوت</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 الاسم: <b>{html.escape(entry['name'] or 'غير معروف')}</b> {html.escape(entry['username'])}\n"
        f"🆔 Telegram ID: <code>{cid}</code>\n"
        f"📚 المادة: <b>{html.escape(subject)}</b>\n"
        f"🧾 كود الطالب: <code>{html.escape(str(student_code))}</code>\n"
        f"🌍 الشعبة: <b>{'الإنجليزية (لغات)' if track == 'en' else 'العربية'}</b>\n"
        f"💰 رصيده قبل الحل: <b>{html.escape(remaining_text)}</b>\n"
        f"🎁 الوضع المجاني: {free_state}\n"
        f"🎯 حل الفصول: <b>كل الفصول المتاحة بلا حد</b>\n"
        f"⏰ الوقت: <code>{entry['t']}</code>\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    _safe_send(OWNER_ID, message, parse_mode="HTML")


def notify_solution_completed(chat_id, student_code, subject, result_text="اكتمل بنجاح"):
    """Send a completion notice without ever including the student's password."""
    state = USERS.get(chat_id, {})
    now = datetime.now(CAIRO).strftime("%Y-%m-%d | %I:%M:%S %p")
    grade = html.escape(str(state.get("grade", "غير محدد")))
    school_type = html.escape(str(state.get("school_type", "غير محدد")))
    safe_subject = html.escape(str(subject))
    safe_code = html.escape(str(student_code))
    message = (
        "✅ <b>تم اكتمال الحل</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📚 المادة: <b>{safe_subject}</b>\n"
        f"🆔 كود الطالب: <code>{safe_code}</code>\n"
        f"👤 Telegram ID: <code>{chat_id}</code>\n"
        f"🏫 الصف: <b>{grade}</b>\n"
        f"📖 النوع: <b>{school_type}</b>\n"
        f"📌 الحالة: <b>{html.escape(result_text)}</b>\n"
        f"⏰ الوقت: <code>{now}</code>\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    try:
        bot.send_message(OWNER_ID, message, parse_mode="HTML")
    except Exception as exc:
        logging.exception("Could not send completion notice to channel (%s)", type(exc).__name__)


# ==========================================
# 🛡️ التحقق من الاشتراك
# ==========================================
def get_required_channels():
    # قناة واحدة فقط حسب إعداد المالك الجديد.
    return [CHANNEL_USERNAME]


def check_subscription(user_id):
    for chat_username in get_required_channels():
        try:
            member = bot.get_chat_member(chat_username, user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception as e:
            # فشل فحص الاشتراك لأسباب تقنية (البوت ليس مشرفاً/انقطاع) لا يقفل البوت على الجميع.
            logging.warning("Subscription check failed for %s: %s", chat_username, type(e).__name__)
            continue
    return True


def send_subscribe_msg(cid):
    markup = types.InlineKeyboardMarkup(row_width=1)
    channels = get_required_channels()
    for index, channel in enumerate(channels, 1):
        target = channel if channel.startswith("@") else channel
        url = "https://t.me/" + target.lstrip("@")
        markup.add(types.InlineKeyboardButton(f"📢 اشتراك {index}", url=url))
    markup.add(types.InlineKeyboardButton("✅ تحقق من الاشتراك", callback_data="check_sub"))
    try:
        bot.send_message(
            cid,
            "⚠️ <b>لاستخدام البوت يجب الاشتراك في القناة أولاً.</b>\n"
            "اشترك في القناة ثم اضغط تحقق.",
            reply_markup=markup,
            parse_mode="HTML",
        )
    except Exception as e:
        logging.warning("Could not send subscription prompt: %s", type(e).__name__)


@bot.callback_query_handler(func=lambda call: call.data == "check_sub")
def callback_check_sub(call):
    # أجب على الزر فوراً قبل فحص الاشتراك.
    try:
        bot.answer_callback_query(call.id)
    except Exception as ack_error:
        logging.debug("Callback acknowledgement failed: %s", ack_error)
    cid = call.message.chat.id
    if check_subscription(cid):
        try:
            bot.delete_message(cid, call.message.message_id)
        except Exception:
            pass
        cmd_start(call.message)
    else:
        bot.send_message(cid, "❌ لازم تشترك في القناة الأول!")


# ==========================================
# 🧹 دوال المطابقة (SPX)
# ==========================================
def canon(t):
    if not t:
        return ""
    t = html.unescape(str(t))
    t = re.sub(r"\[\[.*?\]\]", "", t)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", t)).strip()


def norm(t):
    return canon(t).replace(" ", "").replace('"', "").replace("'", "").replace("`", "").lower()


def load_json(path):
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


STUDY_DATA = load_json("study_data.json")          # بنك الثقافة المالية العربي
ANSWERS_LEVEL = load_json("answers_by_level.json") # بنك مطابق عربي
SPX_EN_BANK = load_json("spx_en_bank.json")        # بنك الثقافة المالية الإنجليزي (أجوبة مباشرة + نصية)


def find_spx_text_answer(question_text):
    """مطابقة نصية بنك الثقافة المالية (عربي: study_data/answers_by_level، إنجليزي: qa)."""
    q_clean = canon(question_text)
    if "levels" in STUDY_DATA:
        for lvl in STUDY_DATA["levels"].values():
            for q in lvl.get("questions", []):
                if canon(q.get("question", "")) == q_clean:
                    return q.get("answer", "")
    for level, qs in ANSWERS_LEVEL.items():
        if isinstance(qs, list):
            for item in qs:
                if isinstance(item, dict) and item.get("answer"):
                    if len(q_clean) > 20 and canon(item["answer"])[:30] in q_clean:
                        return item["answer"]
    if SPX_EN_BANK:
        for item in SPX_EN_BANK.get("qa", []):
            if canon(item.get("q", "")) == q_clean:
                return item.get("a", "")
    return None


def match_option(options, answer_text, is_spx=True):
    if not answer_text:
        return None
    ans_clean = norm(answer_text)
    for opt in options:
        txt = opt.get("text", "") if is_spx else opt.get("content", "")
        if norm(txt) == ans_clean:
            return opt["id"]
    for opt in options:
        txt = opt.get("text", "") if is_spx else opt.get("content", "")
        if ans_clean in norm(txt):
            return opt["id"]
    return None


def match_language_finance_photo_questions(question_text, options):
    """مطابقة الأسئلة الثلاثة المصوّرة في ثقافة اللغات حسب مجموعة الأرقام، لا ترتيب الاختيار."""
    q = norm(question_text)
    targets = [
        ("regardingtheusesofcorporateprofitacompanyhasmade", {"1", "2", "3"}),
        ("consider the following", {"1", "2", "3", "4", "5"}),
        ("whichofthefollowingcombinationscorrectlyidentifiesallthetruestatements", {"1", "2", "3", "5"}),
    ]
    expected = None
    for marker, digits in targets:
        if marker.replace(" ", "") in q:
            expected = digits
            break
    if expected is None:
        return None

    circled = {"①":"1", "②":"2", "③":"3", "④":"4", "⑤":"5", "⑥":"6", "⑦":"7", "⑧":"8", "⑨":"9", "⑩":"10"}
    for opt in options or []:
        text = opt.get("text", "") or opt.get("content", "") or opt.get("label", "")
        found = {circled[ch] for ch in str(text) if ch in circled}
        # بعض استجابات المنصة تعرض الأرقام بصيغة 1, 2, 3 بدلاً من الرموز الدائرية.
        if not found:
            found = set(re.findall(r"(?<!\d)(10|[1-9])(?!\d)", str(text)))
        if found == expected:
            return opt.get("id")
    return None


# ==========================================
# 🤖 محرك SPX (الثقافة المالية — عربي/إنجليزي)
# ==========================================
class SPXSolver:
    def __init__(self, login_id, password, subject=SPX_SUBJECT_AR):
        self.login_id = login_id
        self.password = password
        self.subject = subject
        self.en_direct = {}
        if subject == SPX_SUBJECT_EN:
            self.en_direct = SPX_EN_BANK.get("direct", {})
        self.s = _DefaultTimeoutSession()
        self.s.headers.update({
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "origin": SPX_BASE,
            "referer": f"{SPX_BASE}/subjects/{self.subject}/curriculum",
            "user-agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/139.0.0.0 Mobile Safari/537.36",
        })
        self.token = None

    def _req(self, method, path, **kw):
        url = path if path.startswith("http") else f"{SPX_BASE}{path}"
        try:
            return self.s.request(method, url, timeout=10, **kw)
        except Exception:
            return None

    def _get(self, path):
        r = self._req("GET", path)
        if r and r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        return None

    def _post(self, path, payload=None):
        return self._req("POST", path, json=payload or {})

    def _put(self, path, payload=None):
        return self._req("PUT", path, json=payload or {})

    def login(self):
        r = self._post("/api/v1/auth/login", {"login_id": self.login_id, "password": self.password})
        if not r or r.status_code != 200:
            return False
        try:
            body = r.json()
        except Exception:
            return False
        self.token = body.get("token") or (body.get("data") or {}).get("token")
        if not self.token:
            for c in self.s.cookies:
                if c.name == "learning_token":
                    self.token = c.value
                    break
        if not self.token:
            return False
        self.s.headers["authorization"] = f"Bearer {self.token}"
        return True

    def find_next(self, excluded_ids=None):
        """أول عنصر غير مكتمل ولم نفشل فيه بالفعل خلال التشغيل الحالي."""
        excluded_ids = {str(x) for x in (excluded_ids or set())}
        cur = self._get(f"/api/v1/subjects/{self.subject}/curriculum")
        if not cur or "data" not in cur:
            return None, 0, 0
        total, completed, next_item = 0, 0, None
        for unit in cur["data"]:
            for item in unit.get("items", []):
                total += 1
                if item.get("is_completed"):
                    completed += 1
                elif str(item.get("id")) not in excluded_ids and not next_item:
                    next_item = item
        if next_item:
            return next_item, completed, total
        if completed >= total:
            return "DONE", completed, total
        return None, completed, total

    def solve_chapter(self, chapter_id):
        d = self._get(f"/api/v1/chapters/{chapter_id}/blocks")
        if not d or "data" not in d:
            return {"ok": False, "total": 0, "solved": 0}
        blocks = d["data"].get("blocks", [])
        cleared = set(d["data"].get("chapter", {}).get("cleared_block_ids", []))
        questions = [b for b in blocks if b.get("type") == "question"]

        direct = self.en_direct.get(str(chapter_id), {})
        solved = 0
        for q in questions:
            if q["id"] in cleared:
                solved += 1
                continue
            # 1) مطابقة نص السؤال والإجابة أولاً؛ بنك النص يحتوي الإجابات المصححة
            # ويجب أن تكون له الأولوية على جدول IDs القديم الذي قد يحتوي اختياراً خاطئاً.
            question_text = q.get("question", "") or q.get("content", "")
            matched = match_language_finance_photo_questions(question_text, q.get("options", [])) if self.subject == SPX_SUBJECT_EN else None
            ans_text = find_spx_text_answer(question_text)
            if matched is None:
                matched = match_option(q.get("options", []), ans_text, True) if ans_text else None
            if matched is not None:
                r = self._post(
                    f"/api/v1/chapters/{chapter_id}/answer",
                    {"block_id": q["id"], "selected_option_id": matched, "hint_used": 0},
                )
                if r and r.status_code == 200:
                    try:
                        if r.json().get("data", {}).get("is_correct"):
                            solved += 1
                            continue
                    except Exception:
                        pass
            # 2) جدول IDs القديم يُستخدم فقط عند غياب إجابة نصية مطابقة،
            # حتى لا يسبق إجابة نصية موثقة باختيار قديم غير صحيح.
            if not ans_text:
                direct_opt = direct.get(str(q["id"]))
                if direct_opt is not None:
                    r = self._post(
                        f"/api/v1/chapters/{chapter_id}/answer",
                        {"block_id": q["id"], "selected_option_id": direct_opt, "hint_used": 0},
                    )
                    if r and r.status_code == 200:
                        try:
                            if r.json().get("data", {}).get("is_correct"):
                                solved += 1
                                continue
                        except Exception:
                            pass
            # 3) جرب الخيارات بالتغذية الراجعة من السيرفر (آخر حل)
            for opt in q.get("options", []):
                r = self._post(
                    f"/api/v1/chapters/{chapter_id}/answer",
                    {"block_id": q["id"], "selected_option_id": opt["id"], "hint_used": 0},
                )
                if r and r.status_code == 200:
                    try:
                        ans = r.json().get("data", {})
                        if ans.get("is_correct"):
                            solved += 1
                            break
                        if ans.get("correct_option_id"):
                            self._post(
                                f"/api/v1/chapters/{chapter_id}/answer",
                                {"block_id": q["id"], "selected_option_id": ans["correct_option_id"], "hint_used": 0},
                            )
                            solved += 1
                            break
                    except Exception:
                        pass
        self._post(f"/api/v1/chapters/{chapter_id}/complete")
        return {"ok": solved == len(questions), "solved": solved, "total": len(questions)}

    def solve_review(self, review_id):
        r = self._post(f"/api/v1/reviews/{review_id}/complete")
        return {"ok": r and r.status_code == 200, "solved": 1, "total": 1}

    def solve_test(self, test_id):
        r = self._post(f"/api/v1/tests/{test_id}/start")
        if not r or r.status_code != 200:
            return {"ok": False, "solved": 0, "total": 0}
        try:
            data = r.json()["data"]
            questions_map = data.get("questions", {})
            options_map = data.get("options", {})
            test_questions = data.get("test_questions", [])
        except Exception:
            return {"ok": False, "solved": 0, "total": 0}

        solved = 0
        answers_batch = []
        for tq in test_questions:
            t_id = tq["id"]
            q_id = str(tq["question_id"])
            q_text = questions_map.get(q_id, {}).get("question_text", "")
            options = options_map.get(q_id, [])
            if not q_text or not options:
                continue

            chosen_id = match_language_finance_photo_questions(q_text, options) if self.subject == SPX_SUBJECT_EN else None
            ans_text = find_spx_text_answer(q_text)
            if chosen_id is None:
                chosen_id = match_option(options, ans_text, True) if ans_text else options[0]["id"]
            answers_batch.append((t_id, chosen_id))
            if chosen_id:
                solved += 1

        for t_id, chosen_id in answers_batch:
            self._put(f"/api/v1/tests/{test_id}/questions/{t_id}/answer", {"selected_option_id": chosen_id})

        time.sleep(0.5)
        self._post(f"/api/v1/tests/{test_id}/submit")
        time.sleep(1)
        h = self._get(f"/api/v1/tests/{test_id}/history")
        passed, score = False, 0
        if h and "data" in h:
            for e in h["data"]:
                if e.get("status") == "completed":
                    passed, score = e.get("passed"), e.get("correct_count", 0)
                    break
        return {"ok": passed, "solved": score, "total": len(test_questions)}


class _DefaultTimeoutSession(requests.Session):
    """Bounded request timeouts; retry safe read requests only."""

    def __init__(self):
        super().__init__()
        if QUREO_PROXY:
            self.proxies.update({"http": QUREO_PROXY, "https": QUREO_PROXY})
            logging.info("تم تفعيل بروكسي للمنصة (QUREO_PROXY)")
        try:
            from requests.adapters import HTTPAdapter
            from urllib3.util.retry import Retry

            retry = Retry(
                total=3, connect=3, read=2, status=2,
                backoff_factor=0.8,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=frozenset(["GET", "HEAD", "OPTIONS"]),
                respect_retry_after_header=True,
            )
            adapter = HTTPAdapter(max_retries=retry)
            self.mount("https://", adapter)
            self.mount("http://", adapter)
        except Exception:
            logging.exception("تعذر إعداد إعادة المحاولة لطلبات HTTP")

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (10, 45))
        return super().request(method, url, **kwargs)


def run_spx_tool(cid_tg, message_id, login_id, password, subject=SPX_SUBJECT_AR, label="الثقافة المالية", track="ar"):
    state = USERS.get(cid_tg, {})
    log_usage(cid_tg, state.get("tg_name"), state.get("tg_username"), label, login_id, track)
    track_vip = is_track_vip(cid_tg, track)
    consumed = consume_credit(cid_tg, track)  # الخصم قبل التشغيل (يمنع الاستهلاك المزدوج)
    solver = SPXSolver(login_id, password, subject)
    if not solver.login():
        if consumed:
            refund_credit(cid_tg, track)  # فشل الدخول = لا تُستهلك فرصة
        _edit(cid_tg, message_id, "❌ فشل الدخول للثقافة المالية! تأكد من كود الطالب وكلمة المرور.")
        DB["failed"] += 1
        save_db(DB)
        return {"login_ok": False, "completed": 0, "total": 0}

    activities = ["🚀 بدء..."]
    last_update_time = 0
    fail_count = 0
    solved_in_run = 0
    total, completed = 0, 0
    limit = 0  # حل جميع العناصر المتاحة دون حد
    attempted_ids = set()
    limited = False  # لا يوجد حد للمحاولة في هذا المسار

    while USERS.get(cid_tg, {}).get("running"):
        item, completed, total = solver.find_next()
        if item == "DONE" or not item:
            break
        item_title = item.get("title", "")
        itype = item.get("item_type")
        item_id = item.get("id")
        attempted_ids.add(str(item_id))

        if itype == "chapter":
            res = solver.solve_chapter(item_id)
        elif itype == "review":
            solver.solve_review(item_id)
            res = {"solved": 1, "total": 1}
        elif itype == "test":
            res = solver.solve_test(item_id)
        else:
            res = {}

        solved_in_run += 1
        activities.append(f"✅ {item_title[:20]}")
        if not res.get("ok", True):
            fail_count += 1

        if time.time() - last_update_time > 2:
            percent = int((completed / total) * 100) if total > 0 else 0
            progress_bar = "█" * (percent // 10) + "░" * (10 - (percent // 10))
            limit_line = ""
            status_text = (
                f"⏳ <b>جاري حل {label}...</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"👤 كود: <code>{login_id}</code>\n"
                f"📊 التقدم: <code>[{progress_bar}] {percent}%</code>\n"
                f"🎯 العنصر: <code>{html.escape(item_title[:40])}</code>"
                f"{limit_line}\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📝 <b>آخر النشاطات:</b>\n"
            )
            for act in activities[-4:]:
                status_text += f"• {act}\n"
            _edit(cid_tg, message_id, status_text, reply_markup=make_stop_keyboard())
            last_update_time = time.time()

    stopped_by_user = not USERS.get(cid_tg, {}).get("running", False)
    completed_successfully = (total > 0 and completed >= total and fail_count == 0 and not limited and not stopped_by_user)
    if completed_successfully:
        DB["success"] += 1
    else:
        DB["failed"] += 1
    save_db(DB)
    if completed_successfully:
        notify_solution_completed(cid_tg, login_id, label)

    limit_note = "\n⏸️ <b>تم إيقاف العملية بناءً على طلبك.</b>" if stopped_by_user else ""
    final_text = (
        ("🎉 <b>تم إنهاء " + html.escape(label) + " بنجاح!</b>" if completed_successfully
         else "⚠️ <b>انتهت محاولة " + html.escape(label) + " مع وجود عناصر لم تكتمل.</b>") + "\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 كود: <code>{login_id}</code>\n"
        f"📸 <b>أرسل صورة النتيجة للمالك:</b> {OWNER_USERNAME}"
        f"{limit_note}\n"
        f"📝 <b>ملخص النشاط:</b>\n"
    )
    for act in activities:
        final_text += f"• {act}\n"
    _edit(cid_tg, message_id, final_text)
    return {"login_ok": True, "completed": completed, "total": total, "limited": limited}


# ==========================================
# 🐍☕ محرك Qureo V2 (بايثون + جافا سكريبت — عربي/إنجليزي)
# ==========================================
# المنطق موثّق من مسار مُختبر بالكامل:
#  * اختيار المسار على المنصة بعد الدخول (content_id) — بدون هذا تُقفل الفصول على حسابات كثيرة.
#  * اكتشاف الفصول من حساب الطالب نفسه (وليس أرقام ثابتة).
#  * إكمال الدروس + التمارين الداخلية (talks) من البنك قبل الاختبار.
#  * أسئلة الفصل تُرسل بنفس ترتيب المنصة وبالـendpoint الصحيح:
#      فصول الامتحان → test-questions، فصول المراجعة → review-questions
#    (هذا كان سبب توقف بايثون عند الفصل 20: الفصول 21-25 امتحانات والنسخة القديمة كانت تحرق
#     محاولات الاختيارات عليها ثم تُقفل الفصول التالية).
#  * معالجة prev_question_not_answered بوقف قصير وإعادة إرسال (تلطيف حالة مؤقتة على السيرفر).
#  * التحقق من اكتمال كل فصل بعد الحل، وإعادة محاولة الفصول المقفولة في نهاية التشغيل،
#    ثم قراءة أخيرة من المنصة (شاهد) لعدّ ما اكتمل فعلاً.

QUREO_BANKS = load_json("qureo_banks.json")
LEGACY_QUREO_FILES = {
    "javascript_ar": ("javascript_final_db.json",),
    # بنوك Python من ميزو + قواعد الإجابات الإضافية الموجودة في ملف bot.zip.
    "python_short_ar": (
        "answer_key_merged.json", "master_key.json", "answer_key_final.json",
        "max.json", "qureo_tanya_baccalaureate_python_25.json",
    ),
}


def _legacy_qureo_answers(content_id, chapter_id):
    """احتياطي: أجوبة النسخة القديمة لو نقصت نقطة من البنك الموحد."""
    path = LEGACY_QUREO_FILES.get(content_id)
    if not path:
        return {}
    data = load_json(path)
    ch = (data.get("chapters") or {}).get(str(chapter_id)) or {}
    answers = ch.get("answers") or ch.get("questions") or {}
    return answers


class QureoEngine:
    LOCKED = "locked"

    def __init__(self, content_id, student_id, password):
        self.content_id = content_id
        self.student_id = student_id
        self.password = password
        self.bank = QUREO_BANKS.get(content_id) or {}
        self.lang = self.bank.get("lang") or ("python" if "python" in content_id else "javascript")
        self.exam_seqs = {int(x) for x in self.bank.get("exam_seqs") or []}
        self.section_id = self.bank.get("section_id")
        self.s = _DefaultTimeoutSession()
        self.s.headers.update({
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "origin": QUREO_TP,
            "referer": f"{QUREO_TP}/course/{self.content_id}",
            "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/139.0.0.0 Safari/537.36",
        })
        self.prefix_cache = {}
        # فهرس مسطح لأسئلة البنك (qid -> entry) للاحتياط عند أي انزياح في الترقيم
        self.flat_questions = {}
        for cid_s, ch in self.bank.get("chapters", {}).items():
            for qid, entry in (ch.get("questions") or {}).items():
                self.flat_questions.setdefault(str(qid), entry)
        self.talks = self.bank.get("talks", {})
        self.activities = []
        self.stop_fn = None
        self.progress_cb = None

    # ---------- HTTP helpers ----------
    def _req(self, method, path, **kw):
        url = path if path.startswith("http") else f"{QUREO_TP}{path}"
        try:
            return self.s.request(method, url, timeout=(10, 45), **kw)
        except requests.RequestException as exc:
            logging.warning("Qureo %s %s failed (%s)", method, path, type(exc).__name__)
            return None

    def _get(self, path):
        return self._req("GET", path)

    def _put_json(self, path, payload=None):
        return self._req("PUT", path, json=payload if payload is not None else {})

    def _body(self, response):
        try:
            return response.json() if response is not None else None
        except Exception:
            return None

    # ---------- المصادقة واختيار المسار ----------
    def login(self):
        portal_headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "origin": QUREO_PORTAL,
            "referer": f"{QUREO_PORTAL}/login",
            "user-agent": self.s.headers.get("user-agent", ""),
        }
        try:
            r = self.s.post(
                f"{QUREO_PORTAL}/oauth2/password-login",
                json={"student_id": self.student_id, "password": self.password},
                headers=portal_headers,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            logging.warning("Qureo login network error: %s", type(exc).__name__)
            return False, "تعذر الاتصال بمنصة Qureo. تحقق من الشبكة ثم أعد المحاولة."
        if r.status_code not in (200, 302):
            return False, f"فشل الدخول! رد السيرفر: {r.status_code}. تأكد من كود الطالب وكلمة المرور."
        token = self.s.cookies.get("egy_student_access_token")
        if token:
            self.s.headers["authorization"] = f"Bearer {token}"
        # اختيار المسار (content_id) على المنصة — خطوة أساسية كانت ناقصة في النسخة القديمة.
        self._get(f"/?content_id={self.content_id}")
        self.s.cookies.set("student_selected_content_id", self.content_id, domain="me-tp.qureo.education")
        r_me = self._get("/api/study/students/me")
        if r_me is None or r_me.status_code != 200:
            return False, "تعذر تأكيد جلسة الطالب على المنصة. أعد المحاولة."
        return True, ""

    # ---------- اكتشاف الفصول من حساب الطالب ----------
    def discover(self):
        """يرجع (قائمة [(cid, seq)], إجمالي المنهج)."""
        ordered = []
        if self.section_id:
            r = self._get(f"/api/study/sections/{self.section_id}")
            doc = self._body(r) if (r is not None and r.status_code == 200) else None
            raw = None
            if isinstance(doc, dict):
                raw = doc.get("chapters")
            elif isinstance(doc, list):
                raw = doc
            if isinstance(raw, list):
                chapters = [
                    (int(c["id"]), int(c.get("seq") or 0))
                    for c in raw
                    if isinstance(c, dict) and c.get("id")
                ]
                ordered = sorted(chapters, key=lambda x: x[1])
        if not ordered:
            # احتياطي: قائمة الفصول من البنك (مرتبة بالترتيب الرقمي)
            ordered = sorted(
                ((int(cid), int((ch or {}).get("seq") or idx + 1)) for idx, (cid, ch) in enumerate(
                    sorted(self.bank.get("chapters", {}).items(), key=lambda kv: int(kv[0]))
                )),
                key=lambda x: x[1],
            )
        return ordered

    def student_states(self):
        """حالة فصول الطالب: {cid: row} — للتجاوز الذكي للفصول المكتملة."""
        if not self.section_id:
            return {}
        r = self._get(f"/api/study/students/sections/{self.section_id}/chapters")
        if r is None or r.status_code != 200:
            return {}
        doc = self._body(r)
        if not isinstance(doc, list):
            return {}
        states = {}
        for row in doc:
            if isinstance(row, dict) and row.get("chapter_id") is not None:
                states[int(row["chapter_id"])] = row
        return states

    # ---------- الدروس والتمارين الداخلية ----------
    def _set_chapter_cookie(self, cid):
        """مطابقة سلوك المتصفح (مسار جلسة Cloudflare الخاص بصفحة الفصل)."""
        try:
            self.s.cookies.set("_cf_s_path", f"/contents/chapter/{cid}", domain="me-tp.qureo.education")
        except Exception:
            pass

    def chapter_lectures(self, cid):
        self._set_chapter_cookie(cid)
        man = (self.bank.get("chapters", {}).get(str(cid)) or {})
        lids = man.get("lectures")
        if lids:
            return [int(x) for x in lids]
        r = self._get(f"/api/study/chapters/{cid}")
        if r is None:
            return []
        if r.status_code == 404:
            return None  # الفصل لم يعد موجوداً — تجاوز بهدوء
        if r.status_code == 403:
            return self.LOCKED
        doc = self._body(r) or {}
        lectures = sorted(doc.get("lectures") or [], key=lambda x: int(x.get("seq") or 0))
        return [int(l["id"]) for l in lectures if l.get("id")]

    def complete_lecture(self, lid):
        r = self._put_json(f"/api/study/students/lectures/{lid}")
        body = self._body(r)
        if r is None or (r.status_code not in (200, 204) and not (r.status_code == 400 and isinstance(body, dict) and body.get("already_started"))):
            return False
        for tid, code in self.talks.get(str(lid), []):
            if self.stop_fn and self.stop_fn():
                return True
            payload = {"value": {"try_demo": {"answer": code, "lang": self.lang}}}
            tr = self._put_json(f"/api/study/students/lecture-talks/{tid}", payload)
            if tr is None or tr.status_code not in (200, 204):
                body = ""
                try:
                    body = tr.text[:300] if tr is not None else ""
                except Exception:
                    body = ""
                logging.info(
                    "talk %s returned %s body=%s (continuing)",
                    tid, getattr(tr, "status_code", None), body,
                )
        rc = self._put_json(f"/api/study/students/lectures/{lid}/complete")
        body_c = self._body(rc)
        ok = rc is not None and (
            rc.status_code in (200, 204)
            or (rc.status_code == 400 and isinstance(body_c, dict) and body_c.get("already_completed"))
        )
        return ok

    # ---------- أسئلة الفصل ----------
    def bank_question(self, cid, qid):
        ch = self.bank.get("chapters", {}).get(str(cid))
        entry = None
        if ch:
            entry = (ch.get("questions") or {}).get(str(qid))
        if entry is None:
            entry = self.flat_questions.get(str(qid))
        if entry is None:
            legacy = _legacy_qureo_answers(self.content_id, cid)
            item = legacy.get(str(qid))
            if isinstance(item, dict):
                entry = {"type": item.get("type") or ("choice" if isinstance(item.get("answer"), int) else "description"),
                         "answer": item.get("answer")}
            elif item is not None:
                entry = {"type": "choice" if isinstance(item, int) else "description", "answer": item}
        return entry

    @staticmethod
    def _is_code_answer(value):
        markers = ("\n", "print(", "console.log(", "function ", "def ", "return ", "let ", "const ")
        return isinstance(value, str) and any(mark in value for mark in markers)

    def _augment_python_imports(self, code, starter):
        """يضيف أسطر الاستيراد الموجودة في المربّع النصي للسؤال وناقصة من الجواب (لغة بايثون)."""
        if self.lang != "python" or not starter:
            return code
        missing = []
        for line in starter.splitlines():
            sline = line.strip()
            m = re.match(r"^(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", sline)
            if m and re.search(rf"\b{re.escape(m.group(1))}\b", code) and not re.search(
                rf"^\s*(?:import|from)\s+{re.escape(m.group(1))}\b", code, re.MULTILINE
            ):
                missing.append(sline)
        if missing:
            return "\n".join(missing) + "\n" + code
        return code

    def run_chapter_test(self, cid, seq):
        """يرجع (الحالة, المحلول, الإجمالي): ok / no_test / locked / error / stopped."""
        self._set_chapter_cookie(cid)
        r = self._get(f"/api/study/chapters/{cid}/test")
        if r is None:
            return "error", 0, 0
        if r.status_code == 404:
            return "no_test", 0, 0
        if r.status_code == 403:
            return self.LOCKED, 0, 0
        if r.status_code != 200:
            return "error", 0, 0
        qs = self._body(r)
        if not isinstance(qs, list) or not qs:
            return "no_test", 0, 0

        r_open = self._put_json(f"/api/study/students/chapters/{cid}/test")
        body_open = self._body(r_open)
        if r_open is None or (r_open.status_code not in (200, 204) and not (
            r_open.status_code == 400 and isinstance(body_open, dict) and body_open.get("already_started")
        )):
            return "error", 0, len(qs)

        is_exam = seq in self.exam_seqs
        default_prefix = "test-questions" if is_exam else "review-questions"
        alt_prefix = "review-questions" if is_exam else "test-questions"
        solved = 0
        unresolved = 0

        for q in qs:  # نفس ترتيب المنصة بالضبط — إعادة الترتيب تُسقط الحل
            if self.stop_fn and self.stop_fn():
                return "stopped", solved, len(qs)
            q_info = q.get("question") or {}
            qid = str(q_info.get("id") or "")
            if not qid:
                continue
            entry = self.bank_question(cid, qid)
            choices = q.get("choices") or []

            if entry is not None and not self._is_code_answer(entry.get("answer")):
                answer_type = entry.get("type", "choice")
            elif entry is not None:
                answer_type = "description"
            elif q_info.get("type") == "choice" and choices:
                answer_type = "choice"
            else:
                answer_type = "description"

            payload = None
            if answer_type == "choice":
                if entry is not None:
                    try:
                        payload = {"choice_id": int(entry["answer"])}
                    except (TypeError, ValueError):
                        payload = None
                elif not is_exam:
                    # أمان فقط في فصول المراجعة (بدون بنك): جرّب الخيارات بالترتيب
                    for ch_ in choices:
                        try:
                            cand = {"choice_id": int(ch_["id"])}
                        except (KeyError, TypeError, ValueError):
                            continue
                        rr = self._put_json(f"/api/study/students/review-questions/{qid}/answer/choice", cand)
                        if rr is not None and rr.status_code in (200, 204):
                            payload = None
                            solved += 1
                            break
                    else:
                        unresolved += 1
                    continue
                else:
                    unresolved += 1  # لا نحرق محاولات الامتحانات أبداً بدون جواب موثق
                    continue
                if payload is None:
                    unresolved += 1
                    continue
                suffix = "answer/choice"
            else:
                if entry is None:
                    unresolved += 1
                    continue
                code_str = str(entry["answer"])
                descs = q.get("descriptions") or []
                starter = str((descs[0] or {}).get("code") or "") if descs and isinstance(descs[0], dict) else ""
                code_str = self._augment_python_imports(code_str, starter)
                payload = {"answer_code": code_str}
                suffix = "answer/description"

            prefixes = [self.prefix_cache.get(cid), default_prefix, alt_prefix]
            seen = []
            for p in prefixes:
                if p and p not in seen:
                    seen.append(p)

            done = False
            for prefix in seen:
                url = f"/api/study/students/{prefix}/{qid}/{suffix}"
                rr = self._put_json(url, payload)
                attempts = 0
                while rr is not None and rr.status_code == 400 and attempts < 2:
                    body = self._body(rr) or {}
                    if body.get("already_answered"):
                        rr = None
                        done = True
                        break
                    if body.get("prev_question_not_answered"):
                        # المنصة أحياناً تتأخر في تسجيل السؤال السابق — وقفة قصيرة وإعادة الإرسال تُصلحها.
                        time.sleep(0.6)
                        rr = self._put_json(url, payload)
                        attempts += 1
                        continue
                    break
                if done:
                    self.prefix_cache[cid] = prefix
                    break
                if rr is not None and rr.status_code in (200, 204):
                    self.prefix_cache[cid] = prefix
                    done = True
                    break
                if rr is not None and rr.status_code not in (200, 204):
                    continue  # جرّب الـendpoint البديل
            if done:
                solved += 1
            else:
                unresolved += 1
            logging.info(
                "Qureo question %s type=%s bank=%s choices=%d -> %s",
                qid, answer_type, entry is not None, len(choices),
                "answered" if done else "UNRESOLVED",
            )
            time.sleep(0.05)

        return ("ok" if unresolved == 0 else "partial"), solved, len(qs)

    # ---------- ملء واجهة الدروس (إعادة إرسال إجابات الـ talks) ----------
    def _lecture_doc(self, lid):
        r = self._get(f"/api/study/students/lectures/{lid}")
        if r is None or r.status_code != 200:
            return None
        return self._body(r)

    @staticmethod
    def _talk_blocks(doc):
        """يستخرج قائمة بلوكات الدرس من مستند الدرس بأشكاله المحتملة."""
        if isinstance(doc, dict):
            for key in ("talks", "blocks", "items", "contents"):
                value = doc.get(key)
                if isinstance(value, list):
                    return value
            for key in ("lecture", "info", "data"):
                inner = doc.get(key)
                if isinstance(inner, (dict, list)):
                    found = QureoEngine._talk_blocks(inner)
                    if found:
                        return found
        if isinstance(doc, list):
            return doc
        return []

    @staticmethod
    def _index_talk_content(doc):
        """فهرس talk id -> عقدة المحتوى (كود/فراغات) من مستند المنهج."""
        index = {}
        if doc is None:
            return index
        stack = [doc]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                nid = node.get("id") or node.get("talk_id")
                if nid is not None and ("codes" in node or "body" in node):
                    index.setdefault(str(nid), node)
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
        return index

    @staticmethod
    def _align_placeholders(template, placeholders, final_code):
        """يستخرج قيمة كل فراغ بمقارنة القالب (فيه أسماء الفراغات) بالكود النهائي."""
        names = [str(ph.get("name")) for ph in placeholders if isinstance(ph, dict) and ph.get("name")]
        if not names:
            return None
        partial = template
        values = {}
        cursor = 0
        for name in names:
            pos = partial.find(name)
            if pos < 0:
                return None
            prefix = partial[:pos]
            suffix = partial[pos + len(name):]
            if prefix:
                idx = final_code.find(prefix, cursor)
                if idx < 0:
                    return None
                start = idx + len(prefix)
            else:
                start = cursor
            end = -1
            for length in (40, 24, 16, 10, 6, 3, 1):
                tail = suffix[:length]
                if not tail:
                    end = len(final_code)
                    break
                found = final_code.find(tail, start)
                if found >= 0:
                    end = found
                    break
            if end < 0:
                return None
            values[name] = final_code[start:end]
            cursor = end
            partial = partial[:pos] + values[name] + partial[pos + len(name):]
        return [{"name": n, "code": values[n]} for n in names]

    def _send_talk(self, tid, payload, stats, label):
        tr = self._put_json(f"/api/study/students/lecture-talks/{tid}", payload)
        ok = tr is not None and tr.status_code in (200, 204)
        body = ""
        try:
            body = (tr.text or "")[:200] if tr is not None else ""
        except Exception:
            pass
        if ok:
            stats["talks_ok"] += 1
            logging.info("fill_ui: talk %s [%s] saved -> %s", tid, label, body or "(empty)")
        else:
            stats["talks_failed"] += 1
            logging.info(
                "fill_ui: talk %s [%s] FAILED %s %s",
                tid, label, getattr(tr, "status_code", None), body,
            )
        return ok

    def fill_ui(self, progress_cb=None, stop_fn=None):
        """يعيد إرسال إجابات الدروس لكل الفصول حتى المكتملة، لتعبئة الواجهة.

        بيستخدم try_partial لدروس الفراغات (part) و try_demo لغيرها،
        من غير ما يعلّم أي درس كمكتمل أو يغيّر حالة الفصول.
        """
        stats = {"chapters": 0, "planned": 0, "talks_ok": 0, "talks_failed": 0,
                 "locked": 0, "partial": 0, "demo": 0, "try": 0, "partial_cached": 0, "blocked": 0}
        # كاش إجابات الفراغات (try_partial) الملتقطة من أي حساب شغّلناه
        cache_path = "partial_cache.json"
        try:
            with open(cache_path, encoding="utf-8") as fh:
                partial_cache = json.load(fh)
            if not isinstance(partial_cache, dict):
                partial_cache = {}
        except Exception:
            partial_cache = {}
        cache_dirty = False
        ordered = self.discover()
        stats["planned"] = len(ordered)
        dumped = 0
        content_dumped = False
        content_match_dumped = False
        for idx, (cid, _seq) in enumerate(ordered, 1):
            if stop_fn and stop_fn():
                break
            stats["chapters"] += 1
            if progress_cb:
                progress_cb(f"ملء UI للفصل {cid}", f"{idx}/{stats['planned']}")
            lectures = self.chapter_lectures(cid)
            if lectures is None:
                continue
            if lectures == self.LOCKED:
                stats["locked"] += 1
                logging.info("fill_ui: chapter %s locked", cid)
                continue
            # محتوى المنهج (فيه القوالب وأسماء الفراغات) إن كان متاحاً
            content_index = {}
            try:
                self._set_chapter_cookie(cid)
                rc = self._get(f"/api/study/chapters/{cid}")
                if rc is not None and rc.status_code == 200:
                    content_doc = self._body(rc)
                    content_index = self._index_talk_content(content_doc)
                    if not content_dumped:
                        content_dumped = True
                        try:
                            csample = json.dumps(content_doc, ensure_ascii=False)[:2500]
                        except Exception:
                            csample = str(content_doc)[:2500]
                        logging.info("fill_ui: chapter %s content sample=%s keys=%d", cid, csample, len(content_index))
            except Exception:
                content_index = {}
            for lid in lectures:
                if stop_fn and stop_fn():
                    break
                # لازم الدرس يبدأ الأول قبل حفظ إجابات الـ talks (وإلا المنصة ترد lecture_not_started)
                r_start = self._put_json(f"/api/study/students/lectures/{lid}")
                start_code = getattr(r_start, "status_code", None)
                if start_code == 400:
                    start_body = self._body(r_start) or {}
                    if start_body.get("prev_lecture_not_completed") or start_body.get("prev_chapter_not_completed"):
                        stats["blocked"] = stats.get("blocked", 0) + 1
                        logging.info("fill_ui: lecture %s blocked (previous not completed)", lid)
                        continue
                elif start_code not in (200, 204):
                    logging.info("fill_ui: start lecture %s -> %s", lid, start_code)
                bank = {str(t): c for t, c in (self.talks.get(str(lid)) or [])}
                doc = self._lecture_doc(lid)
                if doc is not None:
                    try:
                        dtxt = json.dumps(doc, ensure_ascii=False)
                    except Exception:
                        dtxt = str(doc)
                    # عيّنة من أول دروس + أي درس فيه قالب فراغات
                    if dumped < 3 or "fitbBlock" in dtxt or "placeholders" in dtxt:
                        dumped += 1
                        logging.info("fill_ui: lecture %s sample=%s", lid, dtxt[:3000])
                blocks = self._talk_blocks(doc) if doc is not None else []
                handled = set()
                for block in blocks:
                    if not isinstance(block, dict):
                        continue
                    tid = str(block.get("talk_id") or block.get("id") or "")
                    if not tid:
                        continue
                    handled.add(tid)
                    value = block.get("value")
                    vkey = None
                    vlang = None
                    if isinstance(value, dict) and value:
                        vkey = next(iter(value))
                        inner = value.get(vkey)
                        if isinstance(inner, dict) and inner.get("lang"):
                            vlang = inner["lang"]
                        vtxt = json.dumps(value, ensure_ascii=False)
                        if vkey == "try_partial" or '"answers"' in vtxt:
                            logging.info("fill_ui: stored talk %s value=%s", tid, vtxt[:400])
                            inner_val = value.get(vkey) if vkey else None
                            if isinstance(inner_val, dict) and inner_val.get("answers"):
                                partial_cache[tid] = {vkey: inner_val}
                                cache_dirty = True
                            continue  # إجابة فراغات موجودة بالفعل — لا نكتب فوقها
                        if vkey != "try_demo":
                            logging.info("fill_ui: stored talk %s type=%s", tid, vkey)
                    code = bank.get(tid)
                    if code is None:
                        continue
                    content = content_index.get(tid) or {}
                    if content and not content_match_dumped:
                        content_match_dumped = True
                        try:
                            ctxt = json.dumps(content, ensure_ascii=False)[:2000]
                        except Exception:
                            ctxt = str(content)[:2000]
                        logging.info("fill_ui: talk %s content=%s", tid, ctxt)
                    body = content.get("body") if isinstance(content.get("body"), dict) else content
                    code_items = body.get("codes") if isinstance(body, dict) else None
                    if not isinstance(code_items, list):
                        code_items = []
                    editable = next(
                        (c for c in code_items if isinstance(c, dict) and c.get("editable")),
                        code_items[0] if code_items and isinstance(code_items[0], dict) else {},
                    )
                    placeholders = editable.get("placeholders") or []
                    template = str(editable.get("code") or "")
                    names = [
                        str(ph.get("name")) for ph in placeholders
                        if isinstance(ph, dict) and ph.get("name")
                    ] if isinstance(placeholders, list) else []
                    if not names and template:
                        # أسماء الفراغات الافتراضية في قوالب المنصة: fitbBlock1, fitbBlock2...
                        names = re.findall(r"fitbBlock\d+", template)
                    payload = None
                    label = "demo"
                    if names:
                        answers = self._align_placeholders(
                            template, [{"name": n} for n in names], str(code)
                        )
                        if answers:
                            payload = {"value": {"try_partial": {
                                "lang": editable.get("lang") or self.lang,
                                "answers": answers,
                            }}}
                            label = "partial"
                            stats["partial"] += 1
                    if payload is None and tid in partial_cache:
                        # عندنا إجابة فراغات موثوقة لنفس الدرس من حساب تاني
                        payload = {"value": partial_cache[tid]}
                        label = "partial(cache)"
                        stats["partial_cached"] += 1
                    if payload is None:
                        lang = vlang or self.lang
                        if vkey == "try":
                            # الدرس متخزن بنوع "try" — الواجهة بتقرأ من نفس المفتاح
                            payload = {"value": {"try": {"answer": str(code), "lang": lang}}}
                            label = "try"
                            stats["try"] = stats.get("try", 0) + 1
                        else:
                            payload = {"value": {"try_demo": {"answer": str(code), "lang": lang}}}
                            stats["demo"] += 1
                    self._send_talk(tid, payload, stats, label)
                    if stop_fn and stop_fn():
                        break
                # احتياط: إجابات في البنك مش ظاهرة في مستند الدرس
                for tid, code in bank.items():
                    if tid in handled or (stop_fn and stop_fn()):
                        continue
                    self._send_talk(
                        tid,
                        {"value": {"try_demo": {"answer": str(code), "lang": self.lang}}},
                        stats, "demo",
                    )
                    stats["demo"] += 1
            time.sleep(0.05)
        if cache_dirty:
            try:
                with open(cache_path, "w", encoding="utf-8") as fh:
                    json.dump(partial_cache, fh, ensure_ascii=False, indent=1)
                logging.info("fill_ui: partial_cache saved (%d entries)", len(partial_cache))
            except Exception:
                logging.exception("fill_ui: تعذر حفظ partial_cache.json")
        return stats

    # ---------- التحقق من اكتمال الفصل ----------
    def check_status(self, cid):
        self._set_chapter_cookie(cid)
        r = self._get(f"/api/study/students/chapters/{cid}")
        if r is not None and r.status_code == 200:
            data = self._body(r)
            if isinstance(data, dict):
                return int(data.get("best_correct_count") or 0), data.get("completed_at") is not None
        return 0, False

    # ---------- الحلقة الرئيسية ----------
    def run(self, progress_cb=None, stop_fn=None, chapter_limit=0, rescore=False):
        self.progress_cb = progress_cb
        self.stop_fn = stop_fn
        t0 = time.time()
        report = {
            "login_ok": True, "ok": False, "completed_before": 0, "solved_now": 0,
            "planned": 0, "failed": [], "locked": [], "skipped": [], "limited": False,
            "stopped": False, "witness": {}, "elapsed": 0.0,
        }

        def progress(title, extra=""):
            if progress_cb:
                progress_cb(title, extra)

        ordered = self.discover()
        report["planned"] = len(ordered)
        if not self.bank.get("chapters"):
            report["bank_missing"] = True
            report["error"] = "ملف بنك الأجوبة qureo_banks.json غير موجود أو فارغ."
            return report
        if not ordered:
            report["error"] = "تعذر اكتشاف فصول المنهج من المنصة."
            return report
        states = self.student_states()

        todo = []
        done_before = 0
        for cid, seq in ordered:
            row = states.get(cid) or {}
            if row.get("completed_at"):
                done_before += 1
            else:
                todo.append((cid, seq))
        report["completed_before"] = done_before

        solved_in_run = 0
        failed_chapters = []
        locked_chapters = []
        skipped_chapters = []

        def attempt_chapter(cid, seq):
            """يحل فصلاً واحداً بالكامل. يرجع 'ok' | 'partial' | 'locked' | 'error'."""
            lectures = self.chapter_lectures(cid)
            if lectures is None:
                skipped_chapters.append(cid)
                return "ok"
            if lectures == self.LOCKED:
                return "locked"
            lec_failed = 0
            for lid in lectures:
                if self.stop_fn and self.stop_fn():
                    return "stopped"
                if not self.complete_lecture(lid):
                    lec_failed += 1
            status, solved, total = self.run_chapter_test(cid, seq)
            if status == "stopped":
                return "stopped"
            if status == self.LOCKED:
                return "locked"
            if status == "error":
                return "error"
            # تحقق نهائي من اكتمال الفصل على المنصة
            best, completed = self.check_status(cid)
            if not completed:
                time.sleep(1.0)
                best, completed = self.check_status(cid)
            if completed:
                return "ok"
            if status == "ok" and lec_failed == 0:
                # كل الأسئلة قُبلت لكن المنصة لم تُعلن الاكتمال — محاولة تحقق أخيرة
                time.sleep(2.0)
                best, completed = self.check_status(cid)
                if completed:
                    return "ok"
            return "partial"

        progress("بدء الحل...")
        total_planned = len(todo)
        attempted = 0
        index = 0
        while index < len(todo):
            if self.stop_fn and self.stop_fn():
                report["stopped"] = True
                break
            cid, seq = todo[index]
            index += 1
            if chapter_limit and attempted >= chapter_limit:
                report["limited"] = True
                break

            percent = int(((done_before + solved_in_run) / max(1, len(ordered))) * 100)
            progress(
                f"فصل {index} من {total_planned}" + (f" (حد التشغيل: {attempted + 1}/{chapter_limit})" if chapter_limit else ""),
                f"{percent}%",
            )

            attempted += 1
            result = attempt_chapter(cid, seq)
            if result == "stopped":
                report["stopped"] = True
                break
            if result == "locked":
                locked_chapters.append((cid, seq))
                self.activities.append(f"🔒 فصل {index} (مقفول — سيُعاد في النهاية)")
            elif result == "error":
                failed_chapters.append((cid, seq))
                self.activities.append(f"⚠️ فصل {index} (خطأ)")
            elif result == "partial":
                failed_chapters.append((cid, seq))
                self.activities.append(f"❌ فصل {index} (غير مكتمل)")
            else:
                solved_in_run += 1
                self.activities.append(f"✅ فصل {index} (PERFECT)")
            time.sleep(0.2)

        # إعادة محاولة الفصول المقفولة والفاشلة على دورات متعددة:
        # المقفولة تُفتح بعد اكتمال ما قبلها، فبنعيد مرتّبة بالترتيب الدراسي
        # وبنكرر لحد ما مفيش أي تقدم (كل دورة كاملة بتقرّبنا من 210/210).
        for retry_round in range(3):
            retry_list = list(dict.fromkeys(locked_chapters + failed_chapters))
            if not retry_list or report["stopped"] or report["limited"]:
                break
            retry_list.sort(key=lambda x: x[1])
            progress(f"إعادة محاولة الفصول غير المكتملة (دورة {retry_round + 1})...")
            progressed = False
            for cid, seq in retry_list:
                if self.stop_fn and self.stop_fn():
                    break
                result = attempt_chapter(cid, seq)
                if result == "ok":
                    progressed = True
                    solved_in_run += 1
                    if (cid, seq) in locked_chapters:
                        locked_chapters.remove((cid, seq))
                    if (cid, seq) in failed_chapters:
                        failed_chapters.remove((cid, seq))
                    self.activities.append(f"✅ فصل {cid} (أُكمل عند الإعادة)")
            if not progressed:
                break

        # إعادة الحل الاختيارية: محاولة تحسين ألماس الفصول المكتملة
        # (بيشتغل لما الحساب "محلول" بالفعل لكن الألماس أقل من الحد الأقصى).
        if rescore and not report["stopped"] and not report["limited"]:
            states_r = self.student_states()
            observed_max = max(
                [int((row or {}).get("diamond") or 0) for row in states_r.values()] or [0]
            )
            low_diamond = [
                (cid, seq) for cid, seq in ordered
                if (states_r.get(cid) or {}).get("completed_at")
                and int((states_r.get(cid) or {}).get("diamond") or 0) < observed_max
            ]
            if low_diamond:
                progress(f"إعادة الحل لتحسين الألماس ({len(low_diamond)} فصل)...")
                for cid, seq in low_diamond:
                    if self.stop_fn and self.stop_fn():
                        break
                    before = int(((self.student_states().get(cid) or {}).get("diamond")) or 0)
                    result = attempt_chapter(cid, seq)
                    after = int(((self.student_states().get(cid) or {}).get("diamond")) or 0)
                    if after > before:
                        self.activities.append(f"💎 فصل {cid}: {before} ← {after}")
                    else:
                        self.activities.append(f"• فصل {cid}: إعادة ({result}) بدون زيادة")
            else:
                self.activities.append("💎 كل الفصول وصلت لأقصى ألماس متاح")

        # الشاهد النهائي: عدّ من المنصة نفسها
        states_final = self.student_states()
        completed_count = sum(1 for row in states_final.values() if row.get("completed_at"))
        diamonds = sum(int(row.get("diamond") or 0) for row in states_final.values())
        achievable = len(ordered) - len(skipped_chapters)
        report["witness"] = {"completed": completed_count, "total": len(ordered), "diamonds": diamonds}
        report["solved_now"] = solved_in_run
        report["failed"] = [cid for cid, _ in failed_chapters]
        report["locked"] = [cid for cid, _ in locked_chapters]
        report["skipped"] = skipped_chapters
        report["ok"] = (
            not report["stopped"]
            and not report["limited"]
            and not failed_chapters
            and not locked_chapters
            and achievable > 0
            and completed_count >= achievable
        )
        report["elapsed"] = round(time.time() - t0, 1)
        return report


# ==========================================
# 🎨 أدوات الرسائل
# ==========================================
def _edit(chat_id, message_id, text, reply_markup=None):
    """تعديل رسالة بهدوء (يتجاهل 'message is not modified' ويفضّل عدم الفشل)."""
    try:
        bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup, parse_mode="HTML")
        return True
    except Exception as exc:
        text_str = str(exc)
        if "message is not modified" in text_str:
            return True
        logging.warning("تعذر تعديل الرسالة (%s)", type(exc).__name__)
        try:
            bot.send_message(chat_id, text, reply_markup=reply_markup, parse_mode="HTML")
            return True
        except Exception:
            return False


def edit_prompt_message(chat_id, message_id, text, reply_markup=None, parse_mode="HTML"):
    """Edit a text prompt; if that fails, send a replacement text message."""
    return _edit(chat_id, message_id, text, reply_markup)


def make_stop_keyboard():
    """زر إيقاف يظهر أثناء تشغيل أي محرك حل."""
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(types.InlineKeyboardButton("⏹️ إيقاف العملية", callback_data="stop_solve"))
    return markup


def make_progress_editor(cid, message_id):
    """محدّث تقدم مُقيَّد زمنياً (أقل من تعديل كل ثانيتين)."""
    last = {"t": 0.0}

    def progress_cb(title, extra=""):
        now = time.time()
        if now - last["t"] < 2:
            return
        last["t"] = now
        percent = extra or ""
        total_chapters = ""
        text = (
            f"⏳ <b>جاري الحل...</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 {html.escape(str(title))}\n"
            f"📊 التقدم: <code>{html.escape(str(percent))}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>آخر النشاطات:</b>\n"
        )
        engine_activities = CURRENT_ENGINE_ACTIVITIES.get(cid) or []
        for act in engine_activities[-4:]:
            text += f"• {act}\n"
        _edit(cid, message_id, text, reply_markup=make_stop_keyboard())

    return progress_cb


CURRENT_ENGINE_ACTIVITIES = {}


def run_solver_worker(cid, target, args):
    try:
        target(*args)
    except Exception as exc:
        logging.exception("Solver worker failed: %s", type(exc).__name__)
        try:
            bot.send_message(cid, "⚠️ حصل خطأ أثناء التنفيذ. راجع سجل التشغيل ثم أعد المحاولة.")
        except Exception:
            pass
    finally:
        state = USERS.get(cid)
        if state is not None:
            state["running"] = False
            state.pop("password", None)
            state.pop("login_id", None)
        CURRENT_ENGINE_ACTIVITIES.pop(cid, None)


def start_solver_thread(cid, target, args):
    threading.Thread(target=run_solver_worker, args=(cid, target, args), daemon=True).start()


# ==========================================
# 🚀 تشغيل محرك Qureo داخل خيط الحل
# ==========================================
def run_qureo_tool(cid_tg, message_id, student_id, password, content_id, platform_label, track, chapter_limit=0):
    state = USERS.get(cid_tg, {})
    log_usage(cid_tg, state.get("tg_name"), state.get("tg_username"), platform_label, student_id, track)
    track_vip = is_track_vip(cid_tg, track)
    consumed = consume_credit(cid_tg, track)  # الخصم قبل التشغيل (يمنع الاستهلاك المزدوج)
    CURRENT_ENGINE_ACTIVITIES[cid_tg] = ["🚀 بدء..."]

    engine = QureoEngine(content_id, student_id, password)
    progress_cb = make_progress_editor(cid_tg, message_id)
    stop_fn = lambda: not USERS.get(cid_tg, {}).get("running", False)

    ok_login, err_login = engine.login()
    if not ok_login:
        if consumed:
            refund_credit(cid_tg, track)  # فشل الدخول = لا تُستهلك فرصة (عدالة للمستخدم)
        DB["failed"] += 1
        save_db(DB)
        _edit(cid_tg, message_id, f"❌ {html.escape(err_login)}")
        CURRENT_ENGINE_ACTIVITIES.pop(cid_tg, None)
        return

    # مشاركة قائمة النشاطات حية مع محدّث التقدم
    CURRENT_ENGINE_ACTIVITIES[cid_tg] = engine.activities

    limit = int(chapter_limit or 0)
    try:
        report = engine.run(progress_cb=progress_cb, stop_fn=stop_fn, chapter_limit=limit)
    except Exception:
        logging.exception("Qureo engine crashed")
        report = {"ok": False, "limited": False, "stopped": False, "witness": {},
                  "solved_now": 0, "failed": [], "locked": [], "skipped": []}
        engine.activities.append("⚠️ خطأ غير متوقع أثناء الحل")

    if report.get("bank_missing") and report.get("solved_now", 0) == 0 and not report.get("completed_before"):
        if consumed:
            refund_credit(cid_tg, track)  # عطل تثبيت (بنك مفقود) = لا تُستهلك فرصة
        _edit(cid_tg, message_id, f"❌ {html.escape(report.get('error') or 'بنك الأجوبة غير متوفر.')}\nراجع المالك لتثبيت ملف qureo_banks.json")
        DB["failed"] += 1
        save_db(DB)
        return

    if report["ok"]:
        DB["success"] += 1
    else:
        DB["failed"] += 1
    save_db(DB)

    witness = report.get("witness") or {}
    completed_successfully = report["ok"]
    if completed_successfully:
        notify_solution_completed(cid_tg, student_id, platform_label)

    limit_note = ""
    if report["limited"]:
        limit_note = (
            f"\n🎯 <b>تم إيقاف الحل عند حد التشغيل ({limit} فصل).</b>\n"
            f"<i>شغّل مرة أخرى (فرصة جديدة) لإكمال الباقي، أو رقِّ حسابك لـ VIP لحل غير محدود.</i>"
        )
    stopped_note = "\n⏸️ <b>أوقف المستخدم الحل يدوياً.</b>" if report["stopped"] else ""
    witness_line = ""
    if witness:
        witness_line = (
            f"\n🏅 تحقق المنصة: <code>{witness.get('completed', 0)}/{witness.get('total', 0)}</code> فصل مكتمل"
            f" — {witness.get('diamonds', 0)} ماسة"
        )

    final_text = (
        ("🎉 <b>تم إنهاء " + html.escape(platform_label) + " بنجاح!</b>"
         if completed_successfully else
         "⚠️ <b>انتهت محاولة " + html.escape(platform_label) + " مع وجود عناصر لم تكتمل.</b>") + "\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 كود: <code>{student_id}</code>\n"
        f"📸 <b>أرسل صورة النتيجة للمالك:</b> {OWNER_USERNAME}\n"
        f"{witness_line}{limit_note}{stopped_note}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>ملخص النشاط:</b>\n"
    )
    for act in engine.activities:
        final_text += f"• {act}\n"
    _edit(cid_tg, message_id, final_text)


# ==========================================
# 🎨 الواجهة (الأزرار)
# ==========================================
PRICING_AR_TEXT = (
    "⚠️ <b>استخدمت المحاولة المجانية المتاحة لك، ومش معاك محاولات تانية حالياً.</b>\n\n"
    "تقدر تتواصل مع المالك لشراء محاولات إضافية أو الاشتراك في VIP للحصول على عدد لا نهائي من المحاولات.\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "💎 <b>اشتراك VIP أسبوعي:</b> 150 ج.م — محاولات لا نهائية\n"
    "💎 <b>اشتراك VIP شهري:</b> 450 ج.م — محاولات لا نهائية\n"
    "🎟️ <b>محاولة واحدة:</b> 20 ج.م\n"
    "🎟️ <b>3 محاولات:</b> 50 ج.م\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "👇 <b>للتواصل مع المالك والشراء:</b>\n"
    + owner_contacts_text()
)

PRICING_EN_TEXT = (
    "⚠️ <b>استخدمت المحاولة المجانية المتاحة لك، ومش معاك محاولات تانية حالياً.</b>\n\n"
    "تقدر تتواصل مع المالك لشراء محاولات إضافية أو الاشتراك في VIP للحصول على عدد لا نهائي من المحاولات.\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "💎 <b>اشتراك VIP أسبوعي:</b> 150 ج.م — محاولات لا نهائية\n"
    "💎 <b>اشتراك VIP شهري:</b> 450 ج.م — محاولات لا نهائية\n"
    "🎟️ <b>محاولة واحدة:</b> 20 ج.م\n"
    "🎟️ <b>3 محاولات:</b> 50 ج.م\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "👇 <b>للتواصل مع المالك والشراء:</b>\n"
    + owner_contacts_text()
)


def _pricing_markup():
    markup = types.InlineKeyboardMarkup(row_width=1)
    for username in OWNER_USERNAMES:
        markup.add(types.InlineKeyboardButton(f"👑 المالك @{username}", url=f"https://t.me/{username}"))
    markup.add(types.InlineKeyboardButton("📊 إحصائياتي", callback_data="my_stats"))
    return markup

def send_no_credit(cid, message_id, track):
    text = PRICING_EN_TEXT if track == "en" else PRICING_AR_TEXT
    edit_prompt_message(cid, message_id, text, reply_markup=_pricing_markup())


def get_main_keyboard(chat_id):
    # واجهة رئيسية أنيقة: اختيار الدراسة أولاً، ثم الخدمات والحساب والدعم.
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        types.InlineKeyboardButton("📚 أولى ثانوي", callback_data="grade_first"),
        types.InlineKeyboardButton("📚 ثانية ثانوي", callback_data="grade_second"),
    )
    markup.add(types.InlineKeyboardButton("🛠️ ثانوي فني", callback_data="track_technical"))
    markup.add(types.InlineKeyboardButton("🇬🇧 الشعبة الإنجليزية • لغات", callback_data="track_english"))
    markup.add(types.InlineKeyboardButton("🌐 حل لغات إضافي", url="https://t.me/JJJ_JJJ00"))
    markup.row(
        types.InlineKeyboardButton("📊 إحصائياتي", callback_data="my_stats"),
        types.InlineKeyboardButton("🎉 المسابقة", callback_data="competition"),
    )
    markup.row(
        types.InlineKeyboardButton("🎟️ استرداد كود", callback_data="redeem_help"),
        types.InlineKeyboardButton("💎 شراء المحاولات", url=f"https://t.me/{OWNER_USERNAMES[0]}"),
    )
    markup.add(types.InlineKeyboardButton("🆘 الدعم الفني", url=f"https://t.me/{OWNER_USERNAMES[0]}"))
    return markup


def get_grade_keyboard(track="ar"):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(types.InlineKeyboardButton("📚 أولى ثانوي", callback_data="grade_first"), types.InlineKeyboardButton("📚 ثانية ثانوي", callback_data="grade_second"))
    markup.add(types.InlineKeyboardButton("⬅️ رجوع", callback_data="back_main"))
    return markup


def get_type_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        types.InlineKeyboardButton("🏫 عام", callback_data="type_general"),
        types.InlineKeyboardButton("🕌 أزهر", callback_data="type_azhar"),
    )
    markup.add(types.InlineKeyboardButton("⬅️ رجوع", callback_data="back_main"))
    return markup


def get_subject_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=1)
    grade = USERS.get(_menu_cid, {}).get("grade", "") if "_menu_cid" in globals() else ""
    school = USERS.get(_menu_cid, {}).get("school_type", "") if "_menu_cid" in globals() else ""
    technical = school == "فني"
    first = "أولى" in grade
    markup.add(types.InlineKeyboardButton("☕ JavaScript", callback_data="sel_js"))
    if not first:
        markup.add(types.InlineKeyboardButton("🐍 Python", callback_data="sel_python"))
        if not technical:
            markup.add(types.InlineKeyboardButton("💼 الثقافة المالية", callback_data="sel_spx"))
    markup.add(types.InlineKeyboardButton("⬅️ رجوع", callback_data="back_type"))
    return markup


def get_english_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=1)
    grade = USERS.get(_menu_cid, {}).get("grade", "") if "_menu_cid" in globals() else ""
    markup.add(types.InlineKeyboardButton("☕ JavaScript (إنجليزي)", callback_data="sel_js_en"))
    if "ثانية" in grade:
        markup.add(types.InlineKeyboardButton("🐍 Python (إنجليزي)", callback_data="sel_py_en"))
        markup.add(types.InlineKeyboardButton("💼 الثقافة المالية (إنجليزي)", callback_data="sel_spx_en"))
    markup.add(types.InlineKeyboardButton("⬅️ رجوع", callback_data="back_main"))
    return markup


def get_chapter_limit_keyboard(platform_key):
    markup = types.InlineKeyboardMarkup(row_width=2)
    limits = (17, 42) if platform_key in ("js", "js_en") and "أولى" in USERS.get(_menu_cid, {}).get("grade", "") else (30, 54) if platform_key in ("js", "js_en") else (12, 25)
    for n in limits:
        markup.add(types.InlineKeyboardButton(f"📚 {n} فصل", callback_data=f"limit_{n}"))
    markup.add(types.InlineKeyboardButton("⬅️ رجوع للمواد", callback_data="back_subjects"))
    return markup


# ==========================================
# 🧠 استقبال الأزرار
# ==========================================
@bot.callback_query_handler(func=lambda c: True)
def cb(call):
    # أجب على ضغطة الزر فوراً حتى لا تنتهي صلاحية callback query.
    try:
        bot.answer_callback_query(call.id)
    except Exception as ack_error:
        logging.debug("Callback acknowledgement failed: %s", ack_error)

    if not call.message:
        return
    cid = call.message.chat.id
    if cid not in USERS:
        USERS.setdefault(cid, {"running": False})

    data = call.data
    global _menu_cid
    _menu_cid = cid

    if data in ("grade_first", "grade_second"):
        USERS[cid]["grade"] = "أولى ثانوي" if data == "grade_first" else "ثانية ثانوي"
        if USERS[cid].get("school_type") not in ("فني", "لغات"):
            USERS[cid].pop("school_type", None)
        USERS[cid].pop("platform", None)
        if USERS[cid].get("school_type") in ("فني", "لغات"):
            edit_prompt_message(cid, call.message.message_id, f"✅ اخترت <b>{USERS[cid]['grade']}</b>\n\nاختر المادة:", reply_markup=get_english_keyboard() if USERS[cid].get("school_type") == "لغات" else get_subject_keyboard())
        else:
            edit_prompt_message(cid, call.message.message_id, f"✅ اخترت <b>{USERS[cid]['grade']}</b>\n\nاختر النوع:", reply_markup=get_type_keyboard())

    elif data in ("type_general", "type_azhar", "type_technical"):
        USERS[cid]["school_type"] = {"type_general":"عام", "type_azhar":"أزهر", "type_technical":"فني"}[data]
        USERS[cid]["track"] = "ar"
        USERS[cid].pop("platform", None)
        edit_prompt_message(cid, call.message.message_id,
            "✅ اخترت <b>" + html.escape(USERS[cid]["school_type"]) + "</b>\n\nاختر المادة:",
            reply_markup=get_subject_keyboard())

    elif data == "track_technical":
        USERS[cid]["track"] = "ar"
        USERS[cid]["school_type"] = "فني"
        USERS[cid].pop("platform", None)
        edit_prompt_message(cid, call.message.message_id, "🛠️ <b>ثانوي فني</b>\n\nاختر الصف:", reply_markup=get_grade_keyboard("technical"))

    elif data == "track_english":
        USERS[cid]["school_type"] = "لغات"
        USERS[cid]["track"] = "en"
        USERS[cid].pop("platform", None)
        edit_prompt_message(cid, call.message.message_id, "🇬🇧 <b>الشعبة الإنجليزية (لغات)</b>\n\nاختر الصف:", reply_markup=get_grade_keyboard("english"))

    elif data == "back_main":
        USERS[cid].pop("grade", None)
        USERS[cid].pop("school_type", None)
        USERS[cid].pop("track", None)
        USERS[cid].pop("platform", None)
        edit_prompt_message(cid, call.message.message_id,
            "👋 <b>أهلاً بك في البوت!</b>\n\nاختر الصف أو الشعبة:",
            reply_markup=get_main_keyboard(cid))

    elif data == "back_type":
        if USERS[cid].get("school_type") in ("فني", "لغات"):
            edit_prompt_message(cid, call.message.message_id, "اختر الصف:", reply_markup=get_grade_keyboard())
        else:
            edit_prompt_message(cid, call.message.message_id,
                f"✅ اخترت <b>{html.escape(USERS[cid].get('grade', 'الصف الدراسي'))}</b>\n\nاختر النوع:",
                reply_markup=get_type_keyboard())

    elif data == "redeem_help":
        bot.send_message(
            cid,
            "🎟️ <b>استرداد كود الشحن</b>\n\n"
            "أرسل كود الشحن هنا بالشكل التالي: <code>ABO-XXXXXXXX</code>\n"
            "وسيتم تفعيله تلقائياً إذا كان صالحاً.",
            parse_mode="HTML",
        )

    elif data == "competition":
        bot.send_message(cid, "🎉 المسابقة قريباً! تابع البوت لمعرفة موعد انطلاقها.")

    elif data in ("sel_js", "sel_python", "sel_spx", "sel_js_en", "sel_py_en", "sel_spx_en"):
        USERS[cid].pop("login_id", None)
        USERS[cid].pop("password", None)
        USERS[cid]["platform"] = {
            "sel_js": "js", "sel_python": "python", "sel_spx": "spx",
            "sel_js_en": "js_en", "sel_py_en": "py_en", "sel_spx_en": "spx_en",
        }[data]
        label = SUBJECT_LABELS[USERS[cid]["platform"]]
        if USERS[cid]["platform"] in ("js", "python", "js_en", "py_en"):
            edit_prompt_message(cid, call.message.message_id, f"✅ اخترت <b>{html.escape(label)}</b>\n\nاختر حد الفصول:", reply_markup=get_chapter_limit_keyboard(USERS[cid]["platform"]))
        else:
            USERS[cid]["chapter_limit"] = 0
            edit_prompt_message(cid, call.message.message_id, f"✅ اخترت <b>{html.escape(label)}</b>\n\n📝 أرسل كود الطالب:")

    elif data.startswith("limit_"):
        try:
            USERS[cid]["chapter_limit"] = int(data.split("_", 1)[1])
        except ValueError:
            return
        edit_prompt_message(cid, call.message.message_id, f"✅ تم اختيار حد <b>{USERS[cid]['chapter_limit']}</b> فصل.\n\n📝 أرسل كود الطالب:")

    elif data == "back_subjects":
        edit_prompt_message(cid, call.message.message_id, "اختر المادة:", reply_markup=get_english_keyboard() if USERS[cid].get("track") == "en" else get_subject_keyboard())

    elif data == "stop_solve":
        state = USERS.get(cid, {})
        if state.get("running"):
            state["running"] = False
            _edit(cid, call.message.message_id,
                  "⏳ <b>وصل طلب الإيقاف.</b>\nسيتم إنهاء العملية عند أقرب نقطة آمنة.")
            try:
                bot.answer_callback_query(call.id, "تم إرسال طلب الإيقاف")
            except Exception:
                pass
        else:
            bot.answer_callback_query(call.id, "لا توجد عملية تعمل حالياً")

    elif data == "start_solve":
        _cb_start_solve(call)

    elif data == "my_stats":
        ar = get_credits(cid, "ar")
        en = get_credits(cid, "en")
        def fmt(v):
            return "💎 لا نهائية (VIP)" if v == "max" else f"{v} فرصة"
        free_state = free_mode_remaining_text() or "غير نشط"
        bot.send_message(
            cid,
            "📊 <b>إحصائياتك</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🌍 الشعبة العربية: <b>{fmt(ar)}</b>\n"
            f"🇬🇧 الشعبة الإنجليزية (لغات): <b>{fmt(en)}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🎁 الوضع المجاني: {free_state}\n"
            "🎯 حل الفصول: <b>كل الفصول المتاحة بلا حد</b>",
            parse_mode="HTML",
        )


def _cb_start_solve(call):
    cid = call.message.chat.id
    state = USERS.get(cid, {})
    platform_key = state.get("platform")
    if platform_key not in SUBJECT_LABELS:
        bot.send_message(cid, "⚠️ اختار المادة الأول من الأزرار.")
        return
    meta = PLATFORMS[platform_key]
    track = meta["track"]

    with RUN_LOCK:
        if state.get("running"):
            bot.send_message(cid, "⏳ العملية تعمل بالفعل.")
            return
        # فحص الصلاحية داخل القفل لمنع سباق الخصم المزدوج
        if not has_track_access(cid, track):
            _no_access_response(call, cid, track)
            return
        if "login_id" not in state or "password" not in state:
            bot.send_message(cid, "⚠️ البيانات ناقصة. أرسل بيانات الدخول أولاً.")
            return
        state["running"] = True

    # حفظ بيانات المُرسل لسجل الاستخدام (اللوج نفسه بيحصل داخل الـworker)
    from_user = call.from_user
    state["tg_name"] = (from_user.first_name or "") if from_user else ""
    state["tg_username"] = ("@" + from_user.username) if (from_user and from_user.username) else ""

    msg_id = call.message.message_id
    if meta["kind"] == "spx":
        start_solver_thread(cid, run_spx_tool,
                            (cid, msg_id, state["login_id"], state["password"], meta["subject"], meta["label"], track))
    else:
        start_solver_thread(cid, run_qureo_tool,
                            (cid, msg_id, state["login_id"], state["password"], meta["content_id"], meta["label"], track, int(state.get("chapter_limit", 0))))


def _no_access_response(call, cid, track):
    # الفرصة المجانية تُمنح مرة واحدة فقط عند أول /start — من استهلكها يشتري أو يرقّى لـ VIP.
    send_no_credit(cid, call.message.message_id, track)


# ==========================================
# 🗺️ خريطة المواد
# ==========================================
SUBJECT_LABELS = {
    "js": "JavaScript",
    "python": "Python",
    "spx": "الثقافة المالية",
    "js_en": "JavaScript (إنجليزي)",
    "py_en": "Python (إنجليزي)",
    "spx_en": "الثقافة المالية (إنجليزي)",
}

PLATFORMS = {
    "js": {"track": "ar", "kind": "qureo", "content_id": "javascript_ar", "label": "JavaScript"},
    "python": {"track": "ar", "kind": "qureo", "content_id": "python_short_ar", "label": "Python"},
    "spx": {"track": "ar", "kind": "spx", "subject": SPX_SUBJECT_AR, "label": "الثقافة المالية"},
    "js_en": {"track": "en", "kind": "qureo", "content_id": "javascript_en", "label": "JavaScript (إنجليزي)"},
    "py_en": {"track": "en", "kind": "qureo", "content_id": "python_short_en", "label": "Python (إنجليزي)"},
    "spx_en": {"track": "en", "kind": "spx", "subject": SPX_SUBJECT_EN, "label": "الثقافة المالية (إنجليزي)"},
}


# ==========================================
# 🏁 /start + الفرصة المجانية
# ==========================================
@bot.message_handler(commands=["start", "help"])
def cmd_start(msg):
    cid = msg.chat.id

    # ⭐ التأكد إن الشخص مش محظور
    if DB.get("banned", {}).get(str(cid)):
        try:
            bot.send_message(cid, "🚫 <b>عذراً، أنت محظور من استخدام البوت.</b>", parse_mode="HTML")
        except Exception:
            pass
        return

    if not check_subscription(cid):
        send_subscribe_msg(cid)
        return

    # ابدأ جلسة اختيار جديدة عند /start إذا لم تكن هناك عملية حل جارية.
    if USERS.get(cid, {}).get("running"):
        bot.send_message(cid, "⏳ عندك عملية حل شغالة بالفعل. انتظر حتى تنتهي.")
        return
    USERS[cid] = {"running": False}

    is_new_user = cid not in DB["users"]
    if is_new_user:
        DB["users"].append(cid)
        DB["starts"] = int(DB.get("starts", 0)) + 1
        # ⭐ محاولة مجانية واحدة مشتركة بين العربي واللغات، تُمنح مرة واحدة للحساب
        granted = grant_free_chance(cid)
        save_db(DB)
    DB.setdefault("activity", {})
    DB["activity"][str(cid)] = int(DB["activity"].get(str(cid), 0)) + 1
    save_db(DB)
    name = msg.from_user.first_name

    # ⭐ التحقق لو هو VIP (لأي شعبة)
    ar_vip = get_credits(cid, "ar") == "max"
    en_vip = get_credits(cid, "en") == "max"
    free_state = free_mode_remaining_text()

    if cid == OWNER_ID:
        title_text = f"👑 أهلاً بك يا مالك البوت، <b>{html.escape(name or '')}</b>!"
    elif ar_vip and en_vip:
        title_text = f"💎 أهلاً بك يا <b>{html.escape(name or '')}</b> في البوت!\n(عضو VIP — الشعبتين: فرص لا نهائية)"
    elif ar_vip:
        title_text = f"💎 أهلاً بك يا <b>{html.escape(name or '')}</b> في البوت!\n(عضو VIP - فرص لا نهائية)"
    elif en_vip:
        title_text = f"💎 أهلاً بك يا <b>{html.escape(name or '')}</b> في البوت!\n(عضو VIP إنجليزي - فرص لا نهائية)"
    else:
        title_text = f"👋 أهلاً بك يا <b>{html.escape(name or '')}</b> في البوت!"

    extras = []
    if DB.setdefault("free_chance_available", {}).get(str(cid), False):
        extras.append("🎁 <b>لديك محاولة مجانية واحدة — استخدمها في العربي أو اللغات فقط.</b>")
    if free_state:
        extras.append(f"🎁 <b>الوضع المجاني العام: {free_state}</b>")
    ar_left = get_credits(cid, "ar")
    if isinstance(ar_left, int) and ar_left > 0:
        extras.append(f"🎟️ رصيدك: <b>{ar_left}</b> فرصة (الشعبة العربية)")
    en_left = get_credits(cid, "en")
    if isinstance(en_left, int) and en_left > 0:
        extras.append(f"🎟️ رصيدك (الشعبة الإنجليزية): <b>{en_left}</b> فرصة")

    full_caption = title_text + "\n\nاختر الصف أو الشعبة:"
    if extras:
        full_caption += "\n\n" + "\n".join(extras)
    if msg.text and msg.text.strip().startswith("/help"):
        full_caption += (
            "\n\nℹ️ <b>طريقة الاستخدام:</b>\n"
            "1️⃣ اختر المسار العربي أو اللغات.\n"
            "2️⃣ اختر النوع ثم المادة.\n"
            "3️⃣ أرسل كود الطالب ثم كلمة المرور.\n"
            "4️⃣ اضغط «بدء الحل التلقائي» وانتظر النتيجة.\n\n"
            "🎟️ معك كود فرص؟ أرسله هنا مباشرة لتفعيله."
        )

    # واجهة نصية فقط: لا GIF ولا صور.
    bot.send_message(cid, full_caption, reply_markup=get_main_keyboard(cid), parse_mode="HTML")


# ==========================================
# 👑 أوامر المالك والأدمن
# ==========================================
@bot.message_handler(commands=["cmds"])
def cmd_owner_commands(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    limit_now = get_chapter_limit()
    free_state = free_mode_remaining_text() or "غير نشط"
    text = (
        f"👑 <b>أوامر المالك</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <code>/cmd</code> - الإحصائيات ولوحة الحالة\n"
        f"➕ <code>/solve [ID] [العدد]</code> - إضافة فرص (الشعبة العربية)\n"
        f"💎 <code>/vip [ID]</code> - تفعيل VIP (الشعبة العربية)\n"
        f"📋 <code>/viplist</code> للحكومي، <code>/viplist0</code> للغات، <code>/viplists</code> للاثنين\n"
        f"❌ <code>/unvip [ID]</code> - إزالة VIP (الشعبة العربية)\n"
        f"🔄 <code>/reset [ID]</code> - تصفير الفرص (الشعبة العربية)\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🇬🇧 <b>اللغات (كل أوامر العربي مع 0):</b>\n"
        f"💎 <code>/vip0 [ID]</code> و <code>/unvip0 [ID]</code> - إدارة VIP اللغات\n"
        f"➕ <code>/solve0 [ID] [العدد]</code> - إضافة رصيد اللغات\n"
        f"🔄 <code>/reset0 [ID]</code> - تصفير رصيد اللغات\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🎁 <b>المحاولة المجانية:</b> واحدة مشتركة بين العربي واللغات لكل مستخدم جديد.\n"
        f"🎁 <b>الوضع المجاني العام:</b> الحالة الآن: {free_state}\n"
        f"⏰ <code>/freeall</code> - مجاني طول اليوم (24 ساعة)\n"
        f"⏱️ <code>/freeall [مدة]</code> - مجاني لمدة محددة (مثل 2h أو 30m أو 1d)\n"
        f"🛑 <code>/stopfree</code> - إيقاف الوضع المجاني فوراً\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <b>الفصول:</b> حل كل الفصول المتاحة تلقائياً بلا حد.\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🚫 <code>/ban [ID]</code> - حظر مستخدم\n"
        f"📢 <code>/broadcast [رسالتك]</code> - إذاعة\n"
        f"👮 <code>/addadmin [ID]</code> و <code>/deladmin [ID]</code> - إدارة الأدمنز\n"
        f"👮 <code>/admins</code> - عرض الأدمنز\n"
        f"🎟️ <code>/makecode [الفرص] [الاستخدامات]</code> - كود عربي، و<code>/makecode0</code> للغات\n"
        f"🗑️ <code>/delcode [الكود]</code> / <code>/delcode0 [الكود]</code> - حذف كود\n"
        f"📋 <code>/codes</code> / <code>/codes0</code> - عرض الأكواد\n"
        f"📦 <code>/addall [العدد]</code> و <code>/addall0 [العدد]</code> - إضافة رصيد للجميع\n"
        f"👥 <code>/users</code> - إحصائيات المستخدمين\n"
        f"🕘 <code>/recent [العدد]</code> - آخر من استخدم البوت\n"
        f"📢 <code>/addsub</code> و <code>/delsub</code> و <code>/subs</code> - قنوات الاشتراك الإجباري\n"
    )
    bot.send_message(cid, text, parse_mode="HTML")


@bot.message_handler(commands=["viplist", "viplist0", "viplists"])
def cmd_owner_vip_list(msg):
    """List active VIP accounts by track. /viplist=government, /viplist0=languages."""
    if not is_admin(msg.chat.id):
        return
    command = (msg.text or "").split()[0].split("@")[0].lower()
    db = load_db()
    if command == "/viplist":
        tracks = [("ar", "حكومي", db.get("credits", {}))]
    elif command == "/viplist0":
        tracks = [("en", "لغات", db.get("english_credits", {}))]
    else:
        tracks = [
            ("ar", "حكومي", db.get("credits", {})),
            ("en", "لغات", db.get("english_credits", {})),
        ]
    for _track, label, pool in tracks:
        ids = sorted(str(uid) for uid, value in (pool or {}).items() if value == "max")
        lines = [f"💎 <b>مشتركو VIP — {label}</b>", f"👥 العدد: <code>{len(ids)}</code>", "━━━━━━━━━━━━━━━━━━"]
        lines.extend(f"• <code>{html.escape(uid)}</code>" for uid in ids)
        if not ids:
            lines.append("لا يوجد مشتركون VIP حالياً.")
        # Telegram message size safety; send in manageable chunks.
        chunk = ""
        for line in lines:
            if len(chunk) + len(line) + 1 > 3500:
                bot.send_message(msg.chat.id, chunk, parse_mode="HTML")
                chunk = ""
            chunk += line + "\n"
        if chunk:
            bot.send_message(msg.chat.id, chunk, parse_mode="HTML")


@bot.message_handler(commands=["vip", "vip0"])
def cmd_owner_vip(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    try:
        args = msg.text.split()[1:]
        if not args:
            bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/vip 8549348815</code>", parse_mode="HTML")
            return
        target_id = args[0]
        track = "en" if msg.text.split()[0].split("@")[0].lower() == "/vip0" else "ar"
        get_pool(track)[target_id] = "max"
        save_db(DB)
        track_label = "اللغات" if track == "en" else "العربي"
        bot.reply_to(msg, f"💎 تم تفعيل <b>VIP</b> للطالب <code>{html.escape(target_id)}</code> — {track_label} فقط.", parse_mode="HTML")
    except Exception as e:
        bot.reply_to(msg, f"⚠️ خطأ: {e}")


@bot.message_handler(commands=["unvip", "unvip0"])
def cmd_owner_unvip(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    try:
        args = msg.text.split()[1:]
        if not args:
            return
        target_id = args[0]
        track = "en" if msg.text.split()[0].split("@")[0].lower() == "/unvip0" else "ar"
        pool = get_pool(track)
        if pool.get(target_id) == "max":
            pool.pop(target_id, None)
            save_db(DB)
            bot.reply_to(msg, f"✅ تم إزالة الـ VIP من الطالب <code>{html.escape(target_id)}</code> ({'اللغات' if track == 'en' else 'العربي'}).", parse_mode="HTML")
        else:
            bot.reply_to(msg, "⚠️ هذا الطالب ليس VIP بالفعل.")
    except Exception as e:
        bot.reply_to(msg, f"⚠️ خطأ: {e}")


@bot.message_handler(commands=["vipen"])
def cmd_owner_vip_en(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if not args:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/vipen 8549348815</code>", parse_mode="HTML")
        return
    target_id = args[0]
    get_pool("en")[target_id] = "max"
    save_db(DB)
    bot.reply_to(msg, f"🇬🇧💎 تم تفعيل <b>VIP الشعبة الإنجليزية</b> للطالب <code>{html.escape(target_id)}</code>.\n<i>اشتراك منفصل تماماً عن الشعبة العربية.</i>", parse_mode="HTML")


@bot.message_handler(commands=["unvipen"])
def cmd_owner_unvip_en(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if not args:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/unvipen 8549348815</code>", parse_mode="HTML")
        return
    target_id = args[0]
    pool = get_pool("en")
    if pool.get(target_id) == "max":
        pool.pop(target_id, None)
        save_db(DB)
        bot.reply_to(msg, f"✅ تم إزالة VIP الإنجليزي من الطالب <code>{html.escape(target_id)}</code>.", parse_mode="HTML")
    else:
        bot.reply_to(msg, "⚠️ هذا الطالب ليس VIP إنجليزي بالفعل.")


@bot.message_handler(commands=["ensolve"])
def cmd_owner_add_en_credit(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if len(args) < 2:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/ensolve 8549348815 10</code>", parse_mode="HTML")
        return
    target_id, amount = args[0], args[1]
    try:
        amount = int(amount)
    except ValueError:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/ensolve 8549348815 10</code>", parse_mode="HTML")
        return
    pool = get_pool("en")
    if pool.get(target_id) == "max":
        bot.reply_to(msg, "⚠️ هذا الطالب VIP إنجليزي بالفعل.")
        return
    pool[target_id] = (pool.get(target_id) if isinstance(pool.get(target_id), int) else 0) + amount
    save_db(DB)
    bot.reply_to(msg, f"🇬🇧✅ تم إضافة <code>{amount}</code> فرصة إنجليزي للطالب <code>{html.escape(target_id)}</code>.", parse_mode="HTML")


@bot.message_handler(commands=["enreset"])
def cmd_owner_reset_en(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if not args:
        return
    target_id = args[0]
    get_pool("en")[target_id] = 0
    save_db(DB)
    bot.reply_to(msg, f"🇬🇧🔄 تم تصفير فرص الإنجليزي للطالب <code>{html.escape(target_id)}</code>.", parse_mode="HTML")


@bot.message_handler(commands=["addall", "addall0"])
def cmd_add_credits_all(msg):
    """إضافة رصيد جماعي فوق الرصيد الحالي وإشعار كل مستخدم يمكن مراسلته."""
    if not is_admin(msg.chat.id):
        return
    parts = (msg.text or "").split()
    if len(parts) != 2:
        bot.reply_to(msg, "الاستخدام: <code>/addall 5</code> للعربي أو <code>/addall0 5</code> للغات.", parse_mode="HTML")
        return
    try:
        amount = int(parts[1])
        if amount <= 0 or amount > 100000:
            raise ValueError
    except ValueError:
        bot.reply_to(msg, "⚠️ أدخل عدداً صحيحاً من 1 إلى 100000.")
        return
    track = "en" if parts[0].split("@")[0].lower() == "/addall0" else "ar"
    pool = get_pool(track)
    users = list(dict.fromkeys(str(x) for x in DB.get("users", [])))
    added = 0
    for uid in users:
        if DB.get("banned", {}).get(uid) or pool.get(uid) == "max":
            continue
        old = pool.get(uid, 0)
        pool[uid] = (old if isinstance(old, int) and old > 0 else 0) + amount
        added += 1
    save_db(DB)
    label = "اللغات" if track == "en" else "العربي"
    sent = failed = 0
    status = bot.reply_to(msg, f"⏳ تم إضافة {amount} محاولة لمسار {label} إلى {added} مستخدم. جاري إرسال الإشعارات...")
    for uid in users:
        if DB.get("banned", {}).get(uid) or pool.get(uid) == "max":
            continue
        try:
            current = pool.get(uid, 0)
            bot.send_message(int(uid), f"🎁 تم إضافة <b>{amount}</b> محاولة إلى رصيد {label}.\nرصيدك الحالي: <b>{current}</b> محاولة.", parse_mode="HTML")
            sent += 1
            time.sleep(0.04)
        except Exception:
            failed += 1
    try:
        bot.edit_message_text(f"✅ اكتملت الإضافة الجماعية ({label}).\n➕ تمت الإضافة إلى: <b>{added}</b> مستخدم\n📨 تم إرسال الإشعار: <b>{sent}</b>\n⚠️ تعذر الإشعار: <b>{failed}</b>", msg.chat.id, status.message_id, parse_mode="HTML")
    except Exception:
        bot.send_message(msg.chat.id, f"اكتملت الإضافة. تمت الإضافة: {added} | إشعارات ناجحة: {sent} | فاشلة: {failed}")


@bot.message_handler(commands=["ban"])
def cmd_owner_ban(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if not args:
        return
    target_id = args[0]
    DB.setdefault("banned", {})[target_id] = True
    save_db(DB)
    bot.reply_to(msg, f"🚫 تم حظر الطالب <code>{html.escape(target_id)}</code> من استخدام البوت.", parse_mode="HTML")


@bot.message_handler(commands=["reset", "reset0"])
def cmd_owner_reset(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if not args:
        return
    target_id = args[0]
    track = "en" if msg.text.split()[0].split("@")[0].lower() == "/reset0" else "ar"
    get_pool(track)[target_id] = 0
    save_db(DB)
    bot.reply_to(msg, f"🔄 تم تصفير فرص الطالب <code>{html.escape(target_id)}</code> ({'اللغات' if track == 'en' else 'العربي'}).", parse_mode="HTML")


@bot.message_handler(commands=["solve", "solve0"])
def cmd_owner_add_credit(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    if len(args) < 2:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/solve 8549348815 10</code>", parse_mode="HTML")
        return
    target_id = args[0]
    track = "en" if msg.text.split()[0].split("@")[0].lower() == "/solve0" else "ar"
    try:
        amount = int(args[1])
    except ValueError:
        bot.reply_to(msg, "⚠️ <b>الاستخدام الصحيح:</b>\n<code>/solve 8549348815 10</code>", parse_mode="HTML")
        return
    pool = get_pool(track)
    if pool.get(target_id) == "max":
        bot.reply_to(msg, "⚠️ هذا الطالب VIP بالفعل.")
        return
    pool[target_id] = (pool.get(target_id) if isinstance(pool.get(target_id), int) else 0) + amount
    save_db(DB)
    bot.reply_to(msg, f"✅ تم إضافة <code>{amount}</code> فرصة للطالب <code>{html.escape(target_id)}</code> ({'اللغات' if track == 'en' else 'العربي'}).", parse_mode="HTML")


@bot.message_handler(commands=["freeall"])
def cmd_free_all(msg):
    """مجاني طول اليوم (بدون مدة) أو لمدة محددة: /freeall 2h — /freeall 30m — /freeall 1d"""
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    seconds = None
    if args:
        seconds = parse_duration(args[0])
        if seconds is None:
            bot.reply_to(msg,
                "⚠️ <b>الاستخدام الصحيح:</b>\n"
                "<code>/freeall</code> — مجاني طول اليوم (24 ساعة)\n"
                "<code>/freeall 2h</code> — لمدة ساعتين\n"
                "<code>/freeall 30m</code> — لمدة 30 دقيقة\n"
                "<code>/freeall 1d</code> — ليوم كامل",
                parse_mode="HTML")
            return
    seconds = set_free_mode(seconds, by=cid)
    remaining = f"{seconds // 3600} ساعة و {(seconds % 3600) // 60} دقيقة"
    bot.reply_to(msg,
        f"🎁 <b>تم تشغيل الوضع المجاني!</b>\n"
        f"المدة: <b>{remaining}</b>\n\n"
        f"كل المستخدمين (غير المحظورين) يستطيعون الحل بلا حدود.\n"
        f"للإيقاف الفوري: <code>/stopfree</code>",
        parse_mode="HTML")
    logging.info("Free mode activated by %s for %s seconds", cid, seconds)


@bot.message_handler(commands=["stopfree"])
def cmd_stop_free(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    was_active = get_free_mode() is not None
    stop_free_mode()
    if was_active:
        bot.reply_to(msg, "🛑 <b>تم إيقاف الوضع المجاني.</b> عاد البوت لنظامه العادي (VIP/فرص).", parse_mode="HTML")
    else:
        bot.reply_to(msg, "ℹ️ الوضع المجاني غير نشط بالفعل.", parse_mode="HTML")


@bot.message_handler(commands=["setlimit"])
def cmd_set_limit(msg):
    if not is_admin(msg.chat.id):
        return
    set_chapter_limit(0)
    bot.reply_to(msg, "♾️ حد الفصول ملغي نهائياً في هذه النسخة؛ البوت يحل كل الفصول المتاحة على المنصة.", parse_mode="HTML")


@bot.message_handler(commands=["limit"])
def cmd_show_limit(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    limit_now = get_chapter_limit()
    free_state = free_mode_remaining_text() or "غير نشط"
    bot.reply_to(msg,
        f"🎯 حل الفصول: <b>كل الفصول المتاحة بلا حد</b>\n🎁 الوضع المجاني العام: {free_state}",
        parse_mode="HTML")


@bot.message_handler(commands=["recent"])
def cmd_recent_usage(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    args = msg.text.split()[1:]
    count = 10
    if args:
        try:
            count = max(1, min(50, int(args[0])))
        except ValueError:
            pass
    log = DB.get("usage_log", [])[-count:]
    log = list(reversed(log))
    if not log:
        bot.send_message(cid, "🕘 لا يوجد استخدام مسجل بعد.")
        return
    lines = ["🕘 <b>آخر استخدامات البوت:</b>\n"]
    for entry in log:
        track_icon = "🇬🇧" if entry.get("track") == "en" else "🌍"
        lines.append(
            f"{track_icon} <b>{html.escape(str(entry.get('name') or 'غير معروف'))}</b> "
            f"{html.escape(str(entry.get('username') or ''))} (<code>{entry.get('cid')}</code>)\n"
            f"    📚 {html.escape(str(entry.get('subject')))} — كود: <code>{html.escape(str(entry.get('code')))}</code>\n"
            f"    ⏰ {entry.get('t')}"
        )
    bot.send_message(cid, "\n".join(lines), parse_mode="HTML")


@bot.message_handler(commands=["makecode", "makecode0"])
def cmd_make_gift_code(msg):
    if not is_admin(msg.chat.id):
        return
    parts = (msg.text or "").split()
    kind = "en" if parts[0].split("@")[0].lower() == "/makecode0" else "ar"
    if parts and parts[-1].lower() == "en":
        kind = "en"
        parts = parts[:-1]
    if len(parts) not in (2, 3):
        bot.reply_to(msg,
            "الاستخدام:\n<code>/makecode 10</code> كود يمنح 10 فرص لمستخدم واحد.\n"
            "<code>/makecode 10 5</code> كود يمنح 10 فرص ويمكن استخدامه 5 مرات.\n"
            "<code>/makecode 10 5 en</code> كود فرص الشعبة الإنجليزية.",
            parse_mode="HTML")
        return
    try:
        credits = int(parts[1])
        uses = int(parts[2]) if len(parts) == 3 else 1
        if not (1 <= credits <= 100000 and 1 <= uses <= 10000):
            raise ValueError
    except ValueError:
        bot.reply_to(msg, "⚠️ أدخل عدد فرص واستخدامات صحيحاً (1 أو أكثر). ")
        return
    codes = DB.setdefault("gift_codes", {})
    while True:
        gift_code = "ABO-" + secrets.token_hex(4).upper()
        if gift_code not in codes:
            break
    codes[gift_code] = {
        "credits": credits,
        "uses_left": uses,
        "used_by": [],
        "kind": kind,
        "created_by": str(msg.from_user.id),
        "created_at": datetime.now(CAIRO).isoformat(),
    }
    save_db(DB)
    kind_text = "الشعبة الإنجليزية 🇬🇧" if kind == "en" else "الشعبة العربية 🌍"
    bot.reply_to(msg,
        f"🎟️ <b>تم إنشاء الكود</b>\nالكود: <code>{gift_code}</code>\n"
        f"الفرص لكل مستخدم: <b>{credits}</b>\nعدد مرات الاستخدام: <b>{uses}</b>\nالشعبة: {kind_text}",
        parse_mode="HTML")


@bot.message_handler(commands=["delcode", "delcode0"])
def cmd_delete_gift_code(msg):
    if not is_admin(msg.chat.id):
        return
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) != 2:
        bot.reply_to(msg, "الاستخدام: <code>/delcode ABO-XXXXXXXX</code>", parse_mode="HTML")
        return
    code_key = parts[1].strip().upper()
    if DB.setdefault("gift_codes", {}).pop(code_key, None) is None:
        bot.reply_to(msg, "الكود غير موجود.")
        return
    save_db(DB)
    bot.reply_to(msg, f"🗑️ تم حذف الكود <code>{html.escape(code_key)}</code>.", parse_mode="HTML")


@bot.message_handler(commands=["codes", "codes0"])
def cmd_list_gift_codes(msg):
    if not is_admin(msg.chat.id):
        return
    codes = DB.setdefault("gift_codes", {})
    language_only = msg.text.split()[0].split("@")[0].lower() == "/codes0"
    codes = {k: v for k, v in codes.items() if (v.get("kind", "ar") == "en") == language_only}
    if not codes:
        bot.send_message(msg.chat.id, "📋 لا توجد أكواد لهذا المسار.")
        return
    lines = []
    for k, v in list(codes.items())[:50]:
        kind_icon = "🇬🇧" if v.get("kind") == "en" else "🌍"
        lines.append(f"• <code>{html.escape(k)}</code> {kind_icon} — {v.get('credits', 0)} فرصة — {v.get('uses_left', 0)} استخدام")
    bot.send_message(msg.chat.id, "🎟️ <b>الأكواد:</b>\n" + "\n".join(lines), parse_mode="HTML")


@bot.message_handler(commands=["addadmin"])
def cmd_add_admin(msg):
    if msg.chat.id != OWNER_ID:
        return
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(msg, "الاستخدام: /addadmin USER_ID")
        return
    target = str(int(parts[1]))
    admins = {str(x) for x in DB.get("admins", [])}
    admins.add(target)
    DB["admins"] = sorted(admins)
    save_db(DB)
    bot.reply_to(msg, f"✅ تم إضافة الأدمن <code>{target}</code>")


@bot.message_handler(commands=["deladmin"])
def cmd_del_admin(msg):
    if msg.chat.id != OWNER_ID:
        return
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(msg, "الاستخدام: /deladmin USER_ID")
        return
    target = str(int(parts[1]))
    DB["admins"] = [str(x) for x in DB.get("admins", []) if str(x) != target]
    save_db(DB)
    bot.reply_to(msg, f"✅ تم حذف الأدمن <code>{target}</code>")


@bot.message_handler(commands=["admins"])
def cmd_list_admins(msg):
    if msg.chat.id != OWNER_ID:
        return
    rows = "\n".join(f"• <code>{html.escape(str(x))}</code>" for x in DB.get("admins", [])) or "لا يوجد أدمنز إضافيين."
    bot.send_message(msg.chat.id, "👮 <b>الأدمنز:</b>\n" + rows)


@bot.message_handler(commands=["cmd"])
def cmd_owner_stats(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    db = load_db()
    en_pool = db.get("english_credits", {})
    ar_pool = db.get("credits", {})
    en_vip_count = sum(1 for v in en_pool.values() if v == "max")
    ar_vip_count = sum(1 for v in ar_pool.values() if v == "max")
    free_count = sum(1 for v in db.get("free_granted", {}).values() if v)
    free_state = free_mode_remaining_text() or "غير نشط"
    limit_now = get_chapter_limit()
    text = (
        f"👑 <b>لوحة تحكم البوت</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 إجمالي المستخدمين: <code>{len(db.get('users', []))}</code>\n"
        f"✅ عمليات ناجحة: <code>{db.get('success', 0)}</code>\n"
        f"❌ عمليات فاشلة: <code>{db.get('failed', 0)}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 VIP الشعبة العربية: <code>{ar_vip_count}</code>\n"
        f"🇬🇧 VIP الشعبة الإنجليزية: <code>{en_vip_count}</code>\n"
        f"🎁 مستلمو الفرصة المجانية: <code>{free_count}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🎁 الوضع المجاني: <b>{free_state}</b>\n"
        f"🎯 حل الفصول: <b>كل الفصول المتاحة بلا حد</b>\n"
    )
    bot.send_message(cid, text, parse_mode="HTML")


@bot.message_handler(commands=["addsub"])
def cmd_add_required_channel(msg):
    if not is_admin(msg.chat.id):
        return
    parts = (msg.text or "").split()
    if len(parts) != 2:
        bot.reply_to(msg, "الاستخدام: /addsub @channel")
        return
    channel = parts[1].strip()
    if not channel.startswith("@") and not channel.lstrip("-").isdigit():
        bot.reply_to(msg, "أرسل يوزر القناة مثل @my_channel أو ID رقمي.")
        return
    channels = DB.setdefault("required_channels", [])
    if channel in channels:
        bot.reply_to(msg, "القناة موجودة بالفعل في الاشتراك الإجباري.")
        return
    channels.append(channel)
    save_db(DB)
    bot.reply_to(msg, f"✅ تمت إضافة {html.escape(channel)} للاشتراك الإجباري. تأكد أن البوت مشرف فيها.")


@bot.message_handler(commands=["delsub"])
def cmd_del_required_channel(msg):
    if not is_admin(msg.chat.id):
        return
    parts = (msg.text or "").split()
    if len(parts) != 2:
        bot.reply_to(msg, "الاستخدام: /delsub @channel")
        return
    channel = parts[1].strip()
    channels = DB.setdefault("required_channels", [])
    if channel not in channels:
        bot.reply_to(msg, "القناة غير موجودة ضمن القنوات المضافة بالأوامر.")
        return
    channels.remove(channel)
    save_db(DB)
    bot.reply_to(msg, f"✅ تمت إزالة {html.escape(channel)}. القناة المطلوبة الوحيدة هي @brmgaa9.")


@bot.message_handler(commands=["subs"])
def cmd_list_required_channels(msg):
    if not is_admin(msg.chat.id):
        return
    rows = [f"• {html.escape(str(x))}" for x in get_required_channels()]
    bot.send_message(msg.chat.id, "📢 <b>قنوات الاشتراك الإجباري:</b>\n" + "\n".join(rows), parse_mode="HTML")


@bot.message_handler(commands=["users"])
def cmd_users_count(msg):
    if not is_admin(msg.chat.id):
        return
    users = DB.get("users", [])
    active = sum(1 for _, v in DB.get("activity", {}).items() if int(v) > 0)
    free_granted = sum(1 for v in DB.get("free_granted", {}).values() if v)
    bot.send_message(msg.chat.id,
        "👥 <b>إحصائيات المستخدمين</b>\n"
        f"الإجمالي: <code>{len(users)}</code>\n"
        f"بدأوا استخدام البوت: <code>{DB.get('starts', len(users))}</code>\n"
        f"مستخدمون لديهم نشاط مسجل: <code>{active}</code>\n"
        f"مستلمو الفرصة المجانية: <code>{free_granted}</code>",
        parse_mode="HTML")


@bot.message_handler(commands=["broadcast"])
def cmd_owner_broadcast(msg):
    cid = msg.chat.id
    if not is_admin(cid):
        return
    text_to_send = msg.text.replace("/broadcast", "").strip()
    if not text_to_send:
        bot.reply_to(msg, "⚠️ <b>الاستخدام:</b> <code>/broadcast رسالتك هنا</code>", parse_mode="HTML")
        return
    db = load_db()
    users = db.get("users", [])
    if not users:
        bot.reply_to(msg, "⚠️ مفيش مستخدمين مسجلين.")
        return
    sent_count = 0
    failed_count = 0
    status_msg = bot.reply_to(msg, f"⏳ جاري الإرسال لـ {len(users)} مستخدم...")
    for user_id in users:
        try:
            bot.send_message(user_id, f"📢 <b>رسالة إدارية:</b>\n\n{html.escape(text_to_send)}", parse_mode="HTML")
            sent_count += 1
            time.sleep(0.05)
        except Exception:
            failed_count += 1
    try:
        bot.edit_message_text(
            f"✅ <b>تمت الإذاعة!</b>\n\n📤 تم الإرسال لـ: <code>{sent_count}</code>\n🚫 فشل الإرسال لـ: <code>{failed_count}</code>",
            chat_id=cid, message_id=status_msg.message_id, parse_mode="HTML",
        )
    except Exception:
        pass


# ==========================================
# 🎟️ استبدال أكواد الفرص (عربي/إنجليزي حسب نوع الكود)
# ==========================================
@bot.message_handler(func=lambda msg: bool(msg.text) and msg.text.strip().upper().startswith("ABO-"))
def redeem_gift_code(msg):
    cid = msg.chat.id
    key = msg.text.strip().upper()
    if DB.get("banned", {}).get(str(cid)):
        return
    if not check_subscription(cid):
        send_subscribe_msg(cid)
        return
    info = DB.setdefault("gift_codes", {}).get(key)
    if not isinstance(info, dict) or int(info.get("uses_left", 0)) <= 0:
        bot.reply_to(msg, "❌ الكود غير صحيح أو انتهت مرات استخدامه.")
        return
    used = {str(x) for x in info.setdefault("used_by", [])}
    if str(cid) in used:
        bot.reply_to(msg, "⚠️ استخدمت هذا الكود من قبل.")
        return
    try:
        grant = int(info.get("credits", 0))
    except (TypeError, ValueError):
        grant = 0
    if grant <= 0:
        bot.reply_to(msg, "❌ الكود غير صالح.")
        return
    kind = info.get("kind", "ar")
    pool = get_pool(kind)
    current = pool.get(str(cid), 0)
    if current == "max":
        bot.reply_to(msg, "💎 لديك فرص غير محدودة بالفعل.")
        return
    if not isinstance(current, int):
        current = 0
    pool[str(cid)] = current + grant
    info["used_by"].append(str(cid))
    info["uses_left"] = max(0, int(info["uses_left"]) - 1)
    save_db(DB)
    kind_text = "الشعبة الإنجليزية 🇬🇧" if kind == "en" else "الشعبة العربية 🌍"
    bot.reply_to(msg,
        f"🎉 تم تفعيل الكود! أضيفت <b>{grant}</b> فرصة ({kind_text}). رصيدك الآن: <b>{pool[str(cid)]}</b>.",
        parse_mode="HTML")


# ==========================================
# 🆔 استقبال الكود والباسورد
# ==========================================
@bot.message_handler(func=lambda msg: msg.chat.id in USERS and "login_id" not in USERS[msg.chat.id])
def step_id(msg):
    cid = msg.chat.id
    if not msg.text or msg.text.startswith("/"):
        return
    if DB.get("banned", {}).get(str(cid)):
        return
    if not check_subscription(cid):
        send_subscribe_msg(cid)
        return
    state = USERS.setdefault(cid, {"running": False})
    platform_key = state.get("platform")
    if platform_key not in PLATFORMS:
        bot.send_message(cid, "⚠️ اختار المادة الأول من الأزرار (/start).")
        return
    track = PLATFORMS[platform_key]["track"]
    if not has_track_access(cid, track):
        # الفرصة المجانية مُنحت مرة واحدة عند أول /start — من استهلكها يشتري أو يرقّى لـ VIP.
        bot.send_message(cid, PRICING_EN_TEXT if track == "en" else PRICING_AR_TEXT, reply_markup=_pricing_markup(), parse_mode="HTML")
        return
    state["login_id"] = msg.text.strip()
    m = bot.send_message(cid, "🔑 أرسل كلمة المرور:")
    bot.register_next_step_handler(m, step_pass)


def step_pass(msg):
    cid = msg.chat.id
    if not msg.text:
        bot.send_message(cid, "⚠️ كلمة المرور غير صالحة. ابدأ من جديد بـ /start")
        return
    pw = msg.text.strip()
    try:
        bot.delete_message(cid, msg.message_id)
    except Exception:
        pass
    state = USERS.get(cid)
    if not state or "platform" not in state:
        bot.send_message(cid, "⚠️ الجلسة انتهت، يرجى إرسال /start من جديد.")
        return
    platform_key = state["platform"]
    meta = PLATFORMS[platform_key]
    track = meta["track"]
    state["password"] = pw

    if not has_track_access(cid, track):
        markup = _pricing_markup()
        text = PRICING_EN_TEXT if track == "en" else PRICING_AR_TEXT
        bot.send_message(cid, text, reply_markup=markup, parse_mode="HTML")
        return

    selected_limit = int(state.get("chapter_limit", 0) or 0)
    limit_note = f"\n🎯 حد الحل المختار: {selected_limit} فصل." if selected_limit else "\n♾️ سيتم حل كل الفصول المتاحة على المنصة."
    markup = types.InlineKeyboardMarkup().add(types.InlineKeyboardButton("🚀 بدء الحل التلقائي", callback_data="start_solve"))
    bot.send_message(
        cid,
        f"✅ <b>تم حفظ البيانات! ({html.escape(meta['label'])})</b>\n\nاضغط لبدء الحل.{limit_note}",
        reply_markup=markup,
        parse_mode="HTML",
    )


# ==========================================
# 🚀 تشغيل البوت
# ==========================================
if __name__ == "__main__":
    print("👑 Bot V2 (JS + Python + SPX + English Division) Started...")
    print(f"🎯 حد الفصول: {get_chapter_limit() or 'بلا حد'} | 🎁 الوضع المجاني: {free_mode_remaining_text() or 'غير نشط'}")
    # infinity_polling already handles reconnection internally.
    bot.infinity_polling(
        timeout=20,
        long_polling_timeout=50,
        skip_pending=False,
        logger_level=logging.ERROR,
        restart_on_change=False,
    )
