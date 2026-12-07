from flask import Flask, request, jsonify, session, send_from_directory, send_file, abort, Response
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from pathlib import Path
from functools import wraps
from contextlib import contextmanager
from xml.sax.saxutils import escape as xml_escape
import io
import sqlite3
import secrets
import os
import re
import smtplib
import time
from email.message import EmailMessage
from urllib.parse import urlparse
from dotenv import load_dotenv

# تحميل إعدادات البيئة المحلية من ملف .env بجانب app.py إن وجد.
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
USE_POSTGRES = DATABASE_URL.startswith("postgresql://")

# =========================================================
# المسارات وقاعدة البيانات
# =========================================================

ROOT = Path(__file__).resolve().parent

# على Render Free لا يوجد قرص دائم؛ تُستخدم مسارات مؤقتة للملفات التشغيلية فقط.
DATA = Path(os.environ.get("DATA_DIR", "/tmp/samahi-data")).expanduser()
UPLOADS = Path(os.environ.get("UPLOAD_DIR", "/tmp/samahi-uploads")).expanduser()
DATA.mkdir(parents=True, exist_ok=True)
UPLOADS.mkdir(parents=True, exist_ok=True)

# ملف السيرة الذاتية الأصلي يُخزّن في Cloudinary كملف raw من نوع authenticated.
CV_ORIGINAL_PUBLIC_ID = os.environ.get("CV_ORIGINAL_PUBLIC_ID", "").strip()
CV_ORIGINAL_FILENAME = "samahi-youcef-cv.pdf"

# دعم مسار قاعدة بيانات صريح، مع الحفاظ على قاعدة النسخة المحلية القديمة.
NEW_DB = Path(os.environ.get("DB_PATH", str(DATA / "blog.sqlite3"))).expanduser()
LEGACY_DB = ROOT / "instance" / "blog.db"
DB = NEW_DB if NEW_DB.exists() or not LEGACY_DB.exists() or os.environ.get("DB_PATH") else LEGACY_DB
DB.parent.mkdir(parents=True, exist_ok=True)

ALLOWED = {
    "png", "jpg", "jpeg", "gif", "webp",
    "pdf", "doc", "docx", "xls", "xlsx",
    "ppt", "pptx", "mp4", "webm"
}
CONTENT_KINDS = {"article", "lesson", "course", "file", "video"}
CONTACT_RATE_LIMIT = {}

# =========================================================
# إعداد Flask والجلسات
# =========================================================

app = Flask(__name__, static_folder=None)

secret_key = os.environ.get("SECRET_KEY", "").strip()
if not secret_key:
    secret_file = DATA / "secret_key"
    if secret_file.exists():
        secret_key = secret_file.read_text(encoding="utf-8").strip()
    if not secret_key:
        secret_key = secrets.token_hex(32)
        secret_file.write_text(secret_key, encoding="utf-8")

app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1" if os.environ.get("RENDER") else "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
    MAX_CONTENT_LENGTH=25 * 1024 * 1024,
    JSON_AS_ASCII=False
)

# =========================================================
# طبقة اتصال موحدة: SQLite محلياً أو PostgreSQL/Neon
# =========================================================

class Row(dict):
    """صف يدعم الوصول بالاسم وبالفهرس لتوافق SQLite وPostgreSQL."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class CursorAdapter:
    def __init__(self, cursor, lastrowid=None):
        self.cursor = cursor
        self.lastrowid = lastrowid
        self.rowcount = cursor.rowcount

    def fetchone(self):
        row = self.cursor.fetchone()
        return Row(row) if row is not None and isinstance(row, dict) else row

    def fetchall(self):
        rows = self.cursor.fetchall()
        return [Row(x) if isinstance(x, dict) else x for x in rows]


class ConnectionAdapter:
    def __init__(self, connection, postgres=False):
        self.connection, self.postgres = connection, postgres

    def execute(self, sql, params=()):
        if self.postgres and sql.strip().upper().startswith('BEGIN IMMEDIATE'):
            cur = self.connection.cursor()
            cur.execute('SELECT pg_advisory_xact_lock(734829104)')
            return CursorAdapter(cur)

        if self.postgres and sql.strip().upper().startswith("PRAGMA TABLE_INFO(CONTENT)"):
            cur = self.connection.cursor()
            cur.execute(
                "SELECT column_name AS name FROM information_schema.columns "
                "WHERE table_schema=current_schema() AND table_name='content' "
                "ORDER BY ordinal_position"
            )
            return CursorAdapter(cur)

        query = sql
        if self.postgres:
            query = query.replace('?', '%s')
            is_insert = bool(
                re.match(r'\s*INSERT\s+INTO\s+(admins|content)\b', query, re.I)
            ) and 'RETURNING' not in query.upper()

            if is_insert:
                query = query.rstrip().rstrip(';') + ' RETURNING id'

            cur = self.connection.cursor()
            cur.execute(query, params)
            lastrowid = None

            if is_insert:
                result = cur.fetchone()
                lastrowid = result['id'] if isinstance(result, dict) else result[0]

            return CursorAdapter(cur, lastrowid)

        cur = self.connection.execute(query, params)
        return CursorAdapter(cur, getattr(cur, 'lastrowid', None))

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


@contextmanager
def db():
    if USE_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=15
        )
        connection = ConnectionAdapter(raw, True)
    else:
        raw = sqlite3.connect(str(DB), timeout=30)
        raw.row_factory = sqlite3.Row
        connection = ConnectionAdapter(raw, False)

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db():
    with db() as c:
        if USE_POSTGRES:
            c.execute("""CREATE TABLE IF NOT EXISTS admins (
                id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)""")

            c.execute("""CREATE TABLE IF NOT EXISTS content (
                id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
                category TEXT DEFAULT '', summary TEXT DEFAULT '', body TEXT DEFAULT '',
                specialty TEXT DEFAULT '', level TEXT DEFAULT '', duration TEXT DEFAULT '',
                video_url TEXT DEFAULT '', cover TEXT DEFAULT '', attachment TEXT DEFAULT '',
                attachment_source TEXT DEFAULT 'cloudinary', attachment_name TEXT DEFAULT '',
                attachment_description TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft', created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)""")

            existing = {
                row['name']
                for row in c.execute('PRAGMA table_info(content)').fetchall()
            }

            migrations = {
                'kind': "TEXT NOT NULL DEFAULT 'article'",
                'title': "TEXT NOT NULL DEFAULT ''",
                'category': "TEXT DEFAULT ''",
                'summary': "TEXT DEFAULT ''",
                'body': "TEXT DEFAULT ''",
                'specialty': "TEXT DEFAULT ''",
                'level': "TEXT DEFAULT ''",
                'duration': "TEXT DEFAULT ''",
                'video_url': "TEXT DEFAULT ''",
                'cover': "TEXT DEFAULT ''",
                'attachment': "TEXT DEFAULT ''",
                'attachment_source': "TEXT DEFAULT 'cloudinary'",
                'attachment_name': "TEXT DEFAULT ''",
                'attachment_description': "TEXT DEFAULT ''",
                'status': "TEXT NOT NULL DEFAULT 'draft'",
                'created_at': 'TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP',
                'updated_at': 'TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP'
            }

            for col, definition in migrations.items():
                if col not in existing:
                    c.execute(f'ALTER TABLE content ADD COLUMN {col} {definition}')
        else:
            c.execute("""CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

            c.execute("""CREATE TABLE IF NOT EXISTS content (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL,
                category TEXT DEFAULT '', summary TEXT DEFAULT '', body TEXT DEFAULT '',
                specialty TEXT DEFAULT '', level TEXT DEFAULT '', duration TEXT DEFAULT '',
                video_url TEXT DEFAULT '', cover TEXT DEFAULT '', attachment TEXT DEFAULT '',
                attachment_source TEXT DEFAULT 'cloudinary', attachment_name TEXT DEFAULT '',
                attachment_description TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

            content_columns = {
                row['name']
                for row in c.execute('PRAGMA table_info(content)').fetchall()
            }

            migrations = {
                'kind': "TEXT NOT NULL DEFAULT 'article'",
                'title': "TEXT NOT NULL DEFAULT ''",
                'category': "TEXT DEFAULT ''",
                'summary': "TEXT DEFAULT ''",
                'body': "TEXT DEFAULT ''",
                'specialty': "TEXT DEFAULT ''",
                'level': "TEXT DEFAULT ''",
                'duration': "TEXT DEFAULT ''",
                'video_url': "TEXT DEFAULT ''",
                'cover': "TEXT DEFAULT ''",
                'attachment': "TEXT DEFAULT ''",
                'attachment_source': "TEXT DEFAULT 'cloudinary'",
                'attachment_name': "TEXT DEFAULT ''",
                'attachment_description': "TEXT DEFAULT ''",
                'status': "TEXT NOT NULL DEFAULT 'draft'",
                'created_at': 'TEXT DEFAULT CURRENT_TIMESTAMP',
                'updated_at': 'TEXT DEFAULT CURRENT_TIMESTAMP'
            }

            for column, definition in migrations.items():
                if column not in content_columns:
                    c.execute(f'ALTER TABLE content ADD COLUMN {column} {definition}')

        # ترحيل الدروس النموذجية الستة مرة واحدة إلى قاعدة البيانات.
        # لا يُعاد إدخال أي درس موجود، لذلك لا تتكرر السجلات عند إعادة التشغيل.
        legacy_lessons = [
            ("مدخل إلى الإعلام الآلي", "الإعلام الآلي", "تقديم عام لمفهوم الإعلام الآلي ومكونات الحاسوب والفرق بين المكونات المادية والبرمجيات.", "الإعلام الآلي", "الأول", "ساعتان", "2026-11-20"),
            ("مبادئ التخطيط البيداغوجي", "البيداغوجيا", "التعرف على المبادئ الأساسية للتخطيط البيداغوجي وتنظيم الأنشطة التعليمية وتحقيق الأهداف.", "البيداغوجيا", "عام", "3 ساعات", "2026-10-15"),
            ("أساسيات قواعد البيانات", "الإعلام الآلي", "التعرف على مفهوم قواعد البيانات ومكوناتها ودورها في تخزين المعلومات وتنظيمها.", "الإعلام الآلي", "الثاني", "4 ساعات", "2026-09-10"),
            ("مبادئ تطوير تطبيقات الويب", "التطوير الرقمي", "مدخل إلى تطوير صفحات الويب والتعرف على دور لغات وتقنيات بناء واجهات المواقع الإلكترونية.", "التطوير الرقمي", "الثالث", "5 ساعات", "2026-08-05"),
            ("تنظيم المعلومات والوثائق الإدارية", "التسيير", "التعرف على أساليب تنظيم الوثائق والمعلومات وأهمية الترتيب والأرشفة في العمل الإداري.", "التسيير", "الثاني", "ساعتان", "2026-07-12"),
            ("مبادئ التقييم في التكوين المهني", "التكوين المهني", "عرض تمهيدي حول التقييم وأهميته في متابعة التعلمات والتحقق من مدى تحقيق الأهداف.", "التكوين المهني", "عام", "ساعتان", "2026-06-01"),
        ]
        for title, category, summary, specialty, level, duration, lesson_date in legacy_lessons:
            exists = c.execute(
                "SELECT id FROM content WHERE kind=? AND title=? LIMIT 1",
                ("lesson", title)
            ).fetchone()
            if not exists:
                c.execute(
                    "INSERT INTO content (kind, title, category, summary, specialty, level, duration, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'published', ?, ?)",
                    ("lesson", title, category, summary, specialty, level, duration, lesson_date, lesson_date)
                )


init_db()

# =========================================================
# أدوات مساعدة
# =========================================================

def row_dict(row):
    return dict(row)


def get_json():
    return request.get_json(silent=True) or {}


def valid_email(email):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email or ""))


def get_csrf_token():
    if not session.get("csrf_token"):
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def admin_count():
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM admins").fetchone()[0]


def is_private_storage(target):
    """يمنع تقديم ملفات التخزين الخاص حتى بعد تجاوز بادئة العنوان."""
    candidates = (
        DATA,
        UPLOADS,
        ROOT / "instance",
        ROOT / "uploads",
        ROOT / "private",
    )

    try:
        resolved = target.resolve()
    except OSError:
        return True

    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue

        if resolved == root or root in resolved.parents:
            return True

    return False


# =========================================================
# المصادقة والحماية
# =========================================================

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return jsonify(error="يلزم تسجيل الدخول أولاً."), 401
        return fn(*args, **kwargs)
    return wrapper


def csrf_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token")

        if not expected or not supplied or not secrets.compare_digest(expected, supplied):
            return jsonify(error="انتهت صلاحية الطلب. حدّث الصفحة وحاول مجدداً."), 403

        return fn(*args, **kwargs)
    return wrapper


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"

    return response


# =========================================================
# صفحات الموقع والملفات الثابتة
# =========================================================

# =========================================================
# SEO: Sitemap و Robots.txt
# =========================================================

SITE_URL = os.environ.get(
    "SITE_URL",
    "https://samahi-educational-blog.onrender.com"
).strip().rstrip("/")


@app.get("/sitemap.xml")
def sitemap():
    static_pages = [
        "/",
        "/about.html",
        "/cv.html",
        "/articles.html",
        "/lessons.html",
        "/courses.html",
        "/videos.html",
        "/files.html",
        "/contact.html",
    ]

    urls = []

    for page in static_pages:
        urls.append(f"{SITE_URL}{page}")

    with db() as c:
        rows = c.execute("""
            SELECT id, kind, updated_at, created_at
            FROM content
            WHERE status = 'published'
            ORDER BY updated_at DESC
        """).fetchall()

    for row in rows:
        item = row_dict(row)

        kind = item.get("kind")
        item_id = item.get("id")

        if not item_id:
            continue

        if kind not in CONTENT_KINDS:
            continue

        if kind == "article":
            page = f"/article-single.html?id={item_id}"
        else:
            page = f"/content.html?id={item_id}"

        urls.append(f"{SITE_URL}{page}")

    entries = []

    for url in urls:
        entries.append(
            f"<url><loc>{xml_escape(url)}</loc></url>"
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(entries)
        + '</urlset>'
    )

    return Response(
        xml,
        mimetype="application/xml",
        headers={"Cache-Control": "public, max-age=300"}
    )


@app.get("/robots.txt")
def robots():
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin-dashboard.html\n"
        "Disallow: /admin-auth.html\n"
        "Disallow: /api/admin/\n"
        f"Sitemap: {SITE_URL}/sitemap.xml\n"
    )

    return Response(content, mimetype="text/plain")

@app.get("/")
def home():
    return send_from_directory(ROOT, "index.html")


@app.get("/<path:name>")
def pages(name):
    if name.startswith(("instance/", "uploads/", "__pycache__/")) or name.startswith("."):
        abort(404)

    # لا تُرسل لوحة الإدارة إلى زائر؛ لا يكفي إخفاء واجهات API فقط.
    if name == "admin-dashboard.html" and not session.get("admin_id"):
        return __import__("flask").redirect("/admin-auth.html")

    target = (ROOT / name).resolve()
    root_resolved = ROOT.resolve()

    if target != root_resolved and root_resolved not in target.parents:
        abort(404)

    if is_private_storage(target):
        abort(404)

    if not target.is_file():
        abort(404)

    return send_from_directory(target.parent, target.name)


# =========================================================
# حالة إعداد المدير الأول
# =========================================================

@app.get("/health")
def health():
    try:
        with db() as c:
            c.execute("SELECT 1")
        return jsonify(ok=True, database="postgresql" if USE_POSTGRES else "sqlite")
    except Exception:
        app.logger.exception("Health check failed")
        return jsonify(ok=False), 503


@app.get("/api/setup/status")
def setup_status():
    count = admin_count()
    return jsonify(
        admin_exists=(count > 0),
        registration_open=(count == 0)
    )


@app.get("/api/csrf")
def csrf_endpoint():
    return jsonify(token=get_csrf_token())


# =========================================================
# إنشاء المدير الأول فقط
# =========================================================

@app.post("/api/auth/register")
@csrf_required
def register():
    data = get_json()

    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not isinstance(password, str):
        return jsonify(error="كلمة المرور غير صالحة."), 400

    if len(name) < 2 or len(name) > 100:
        return jsonify(error="يرجى إدخال اسم صحيح يتراوح بين حرفين و100 حرف."), 400

    if len(email) > 254 or not valid_email(email):
        return jsonify(error="يرجى إدخال بريد إلكتروني صحيح."), 400

    if len(password) < 10 or len(password) > 128:
        return jsonify(error="يجب أن تتكون كلمة المرور من 10 أحرف على الأقل."), 400

    password_hash = generate_password_hash(password)

    try:
        with db() as c:
            # يمنع طلبين متزامنين من إنشاء مديرين أولين
            c.execute("BEGIN IMMEDIATE")
            count = c.execute("SELECT COUNT(*) FROM admins").fetchone()[0]

            if count:
                c.rollback()
                return jsonify(
                    error="تم إنشاء حساب المدير مسبقاً. التسجيل مغلق؛ استخدم تسجيل الدخول."
                ), 403

            cur = c.execute(
                "INSERT INTO admins (name, email, password_hash) VALUES (?, ?, ?)",
                (name, email, password_hash)
            )
            admin_id = cur.lastrowid
            c.commit()

    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            return jsonify(error="هذا البريد الإلكتروني مستخدم بالفعل."), 409

        app.logger.exception("Registration database error")
        return jsonify(
            error="تعذر حفظ الحساب في قاعدة البيانات. راجع سجل تشغيل التطبيق."
        ), 500

    session.clear()
    session.permanent = True
    session["admin_id"] = admin_id
    session["admin_name"] = name
    session["csrf_token"] = secrets.token_urlsafe(32)

    return jsonify(
        ok=True,
        message="تم إنشاء حساب المدير بنجاح.",
        redirect="/admin-dashboard.html"
    ), 201


# =========================================================
# تسجيل الدخول بالبريد الإلكتروني أو الاسم
# =========================================================

@app.post("/api/auth/login")
@csrf_required
def login():
    data = get_json()

    identity = str(
        data.get("email") or data.get("username") or ""
    ).strip().casefold()

    password = data.get("password") or ""

    if not identity or not isinstance(password, str) or not password:
        return jsonify(
            error="أدخل البريد الإلكتروني وكلمة المرور."
        ), 400

    try:
        # البحث عن حساب المدير
        with db() as c:
            admin = c.execute(
                """
                SELECT *
                FROM admins
                WHERE lower(email) = lower(?)
                ORDER BY id
                LIMIT 1
                """,
                (identity,)
            ).fetchone()

        # التشخيص الأول: هل تم العثور على المدير؟
        app.logger.info(
            "ADMIN_LOGIN_DIAGNOSTIC: found=%s",
            bool(admin)
        )

        if not admin:
            app.logger.warning(
                "ADMIN_LOGIN_FAILED: account_not_found"
            )
            return jsonify(
                error="بيانات الدخول غير صحيحة."
            ), 401

        # التحقق من وجود كلمة المرور المشفرة
        stored_hash = admin["password_hash"]

        if not stored_hash:
            app.logger.error(
                "ADMIN_LOGIN_FAILED: password_hash_missing"
            )
            return jsonify(
                error="تعذر التحقق من حساب المدير."
            ), 500

        # التشخيص الثاني: طريقة التشفير فقط، دون كشف قيمة التشفير
        app.logger.info(
            "ADMIN_LOGIN_HASH_METHOD: %s",
            stored_hash.split("$", 1)[0]
        )

        # التحقق من كلمة المرور
        password_valid = check_password_hash(
            stored_hash,
            password
        )

        app.logger.info(
            "ADMIN_LOGIN_PASSWORD_CHECK: %s",
            password_valid
        )

        if not password_valid:
            app.logger.warning(
                "ADMIN_LOGIN_FAILED: password_mismatch"
            )
            return jsonify(
                error="بيانات الدخول غير صحيحة."
            ), 401

        # إنشاء جلسة المدير بعد نجاح التحقق
        session.clear()
        session.permanent = True
        session["admin_id"] = admin["id"]
        session["admin_name"] = admin["name"]
        session["csrf_token"] = secrets.token_urlsafe(32)

        app.logger.info(
            "ADMIN_LOGIN_SUCCESS: admin_id=%s",
            admin["id"]
        )

        return jsonify(
            ok=True,
            redirect="/admin-dashboard.html"
        )

    except Exception:
        app.logger.exception(
            "ADMIN_LOGIN_DATABASE_OR_SERVER_ERROR"
        )

        return jsonify(
            error="حدث خطأ أثناء التحقق من بيانات الدخول. يرجى المحاولة لاحقاً."
        ), 500


@app.post("/api/auth/recover")
@csrf_required
def recover_admin_password():
    """إعادة تهيئة بيانات المدير باستخدام رمز مالك المشروع فقط.

    إذا كان جدول admins يحتوي على سجل، تُحدّث بيانات أقدم سجل مدير دون
    المساس بالمحتوى أو الملفات. وإذا كان فارغاً، يُنشأ المدير الأول.
    لا يُكشف هذا المسار إلا لمن يملك ADMIN_RECOVERY_TOKEN من إعدادات الخادم.
    """
    recovery_secret = os.environ.get("ADMIN_RECOVERY_TOKEN", "").strip()
    if not recovery_secret:
        return jsonify(error="ميزة إعادة تهيئة المدير غير مفعلة. أضف ADMIN_RECOVERY_TOKEN إلى إعدادات Render أو ملف .env المحلي."), 503

    data = get_json()
    name = str(data.get("name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    token = str(data.get("token") or "")
    password = data.get("password") or ""

    if not secrets.compare_digest(token, recovery_secret):
        return jsonify(error="رمز إعادة التهيئة غير صحيح."), 403
    if len(name) < 2 or len(name) > 100:
        return jsonify(error="يرجى إدخال اسم صحيح يتراوح بين حرفين و100 حرف."), 400
    if len(email) > 254 or not valid_email(email):
        return jsonify(error="يرجى إدخال بريد إلكتروني صحيح."), 400
    if not isinstance(password, str) or len(password) < 10 or len(password) > 128:
        return jsonify(error="يجب أن تتكون كلمة المرور الجديدة من 10 إلى 128 حرفاً."), 400

    try:
        new_hash = generate_password_hash(password)
        with db() as c:
            # قفل متسق مع عملية التسجيل الأولى لمنع التحديثات المتزامنة.
            c.execute("BEGIN IMMEDIATE")
            existing = c.execute("SELECT id FROM admins ORDER BY id LIMIT 1").fetchone()
            if existing:
                admin_id = existing["id"]
                # تحديث أقدم حساب مدير إلى بيانات المالك الجديدة دون حذف بقية البيانات.
                c.execute(
                    "UPDATE admins SET name = ?, email = ?, password_hash = ? WHERE id = ?",
                    (name, email, new_hash, admin_id)
                )
                result_message = "تم تحديث بيانات حساب المدير بنجاح. يمكنك تسجيل الدخول بالبيانات الجديدة."
            else:
                cur = c.execute(
                    "INSERT INTO admins (name, email, password_hash) VALUES (?, ?, ?)",
                    (name, email, new_hash)
                )
                admin_id = cur.lastrowid
                result_message = "تم إنشاء حساب المدير بنجاح. يمكنك تسجيل الدخول الآن."
            c.commit()

        session.clear()
        return jsonify(ok=True, message=result_message, admin_id=admin_id)
    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            return jsonify(error="هذا البريد الإلكتروني مستخدم في حساب مدير آخر. استخدم بريداً مختلفاً."), 409
        app.logger.exception("ADMIN_ACCOUNT_REINITIALIZATION_FAILED")
        return jsonify(error="تعذرت إعادة تهيئة حساب المدير بسبب خطأ في قاعدة البيانات."), 500


@app.post("/api/auth/logout")
@admin_required
@csrf_required
def logout():
    session.clear()
    return jsonify(ok=True, redirect="/admin-auth.html")


@app.get("/api/admin/me")
@admin_required
def me():
    return jsonify(
        name=session.get("admin_name"),
        cv_download="/api/admin/cv/original",
    )


# =========================================================
# تنزيل السيرة الذاتية الأصلية من Cloudinary
# =========================================================

@app.get("/api/admin/cv/original")
@admin_required
def download_original_cv():
    """تنزيل PDF الأصلي من Cloudinary بعد التحقق من جلسة المدير على الخادم."""
    if not CV_ORIGINAL_PUBLIC_ID:
        return jsonify(error="ملف السيرة الذاتية الأصلي غير مُعد بعد."), 404

    try:
        import urllib.request
        import cloudinary
        import cloudinary.utils

        signed_url, _ = cloudinary.utils.cloudinary_url(
            CV_ORIGINAL_PUBLIC_ID,
            resource_type="raw",
            type="authenticated",
            secure=True,
            sign_url=True,
            fetch_format=None
        )

        with urllib.request.urlopen(signed_url, timeout=30) as upstream:
            pdf_bytes = upstream.read()

        if not pdf_bytes:
            return jsonify(error="ملف السيرة الذاتية الأصلي غير متاح حالياً."), 404

        response = send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=CV_ORIGINAL_FILENAME,
            conditional=False,
            max_age=0
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    except Exception:
        app.logger.exception("CV download failed")
        return jsonify(
            error="تعذر جلب ملف السيرة الذاتية الأصلي من التخزين السحابي."
        ), 502


# =========================================================
# المحتوى العام
# =========================================================

@app.get("/api/content")
def public_content():
    kind = request.args.get("kind", "")

    if kind not in CONTENT_KINDS:
        return jsonify(items=[])

    with db() as c:
        rows = c.execute(
            "SELECT * FROM content WHERE kind=? AND status='published' ORDER BY created_at DESC",
            (kind,)
        ).fetchall()

    return jsonify(items=[row_dict(row) for row in rows])


@app.get("/api/content/item/<int:item_id>")
def public_item(item_id):
    with db() as c:
        row = c.execute(
            "SELECT * FROM content WHERE id=? AND status='published'",
            (item_id,)
        ).fetchone()

    if not row:
        return jsonify(item=None), 404

    return jsonify(item=row_dict(row))



# =========================================================
# نموذج الاتصال العام (لا يكشف بريد أو هاتف صاحب المدونة)
# =========================================================
@app.post("/api/contact")
def receive_contact_message():
    data = request.get_json(silent=True) or request.form
    # حقل مخفي لمكافحة الرسائل الآلية
    if str(data.get("website") or "").strip():
        return jsonify(ok=True, message="تم استلام رسالتك."), 200

    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    now = time.time()
    recent = [stamp for stamp in CONTACT_RATE_LIMIT.get(ip, []) if now - stamp < 3600]
    if len(recent) >= 5:
        return jsonify(error="تم تجاوز عدد المحاولات المسموح. حاول لاحقاً."), 429

    name = str(data.get("name") or "").strip()[:100]
    sender_email = str(data.get("email") or "").strip()[:150].lower()
    subject = str(data.get("subject") or "").strip()[:150]
    message = str(data.get("message") or "").strip()[:5000]
    if not name or not valid_email(sender_email) or not subject or not message:
        return jsonify(error="يرجى ملء الحقول بصورة صحيحة."), 400

    host = os.environ.get("SMTP_HOST", "").strip()
    recipient = os.environ.get("CONTACT_TO_EMAIL", "").strip()
    username = os.environ.get("SMTP_USERNAME", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    if not all([host, recipient, username, password]):
        app.logger.error("Contact form email settings are incomplete")
        return jsonify(error="نموذج الاتصال غير مهيأ بعد. يرجى المحاولة لاحقاً."), 503

    email_message = EmailMessage()
    email_message["Subject"] = f"[مدونة سماحي] {subject}"
    email_message["From"] = os.environ.get("SMTP_FROM_EMAIL", username)
    email_message["To"] = recipient
    email_message["Reply-To"] = sender_email
    email_message.set_content(f"الاسم: {name}\nالبريد المرسل: {sender_email}\n\n{message}")

    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
        if os.environ.get("SMTP_USE_SSL", "0") == "1":
            with smtplib.SMTP_SSL(host, port, timeout=20) as smtp:
                smtp.login(username, password)
                smtp.send_message(email_message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.starttls()
                smtp.login(username, password)
                smtp.send_message(email_message)
    except Exception:
        app.logger.exception("Contact form delivery failed")
        return jsonify(error="تعذر إرسال الرسالة حالياً. حاول لاحقاً."), 502

    recent.append(now)
    CONTACT_RATE_LIMIT[ip] = recent
    return jsonify(ok=True, message="تم إرسال رسالتك بنجاح."), 200


# =========================================================
# إدارة المحتوى
# =========================================================

@app.get("/api/admin/content")
@admin_required
def admin_content():
    with db() as c:
        rows = c.execute("SELECT * FROM content ORDER BY created_at DESC").fetchall()

    return jsonify(items=[row_dict(row) for row in rows])


@app.post("/api/admin/upload")
@admin_required
@csrf_required
def upload():
    uploaded_file = request.files.get("file")

    if not uploaded_file or not uploaded_file.filename:
        return jsonify(error="اختر ملفاً أولاً."), 400

    if "." not in uploaded_file.filename:
        return jsonify(error="امتداد الملف غير صالح."), 400

    ext = uploaded_file.filename.rsplit(".", 1)[-1].lower()

    if ext not in ALLOWED:
        return jsonify(error="نوع الملف غير مسموح."), 400

    safe_name = secure_filename(uploaded_file.filename) or ("upload." + ext)
    filename = secrets.token_hex(12) + "_" + safe_name

    # إذا ضُبط Cloudinary تُحفظ الوسائط خارج نظام ملفات الخادم المؤقت.
    if os.environ.get("CLOUDINARY_URL"):
        try:
            import cloudinary
            import cloudinary.uploader

            result = cloudinary.uploader.upload(
                uploaded_file,
                resource_type="auto",
                folder=os.environ.get("CLOUDINARY_FOLDER", "samahi-blog"),
                public_id=Path(filename).stem,
                use_filename=False,
                unique_filename=False
            )

            return jsonify(
                url=result["secure_url"],
                filename=uploaded_file.filename,
                storage="cloudinary"
            )

        except Exception:
            app.logger.exception("Cloudinary upload failed")
            return jsonify(
                error="تعذر رفع الملف إلى خدمة التخزين السحابي. تحقق من إعداد CLOUDINARY_URL."
            ), 502

    uploaded_file.save(UPLOADS / filename)

    return jsonify(
        url="/uploads/" + filename,
        filename=uploaded_file.filename,
        storage="cloudinary-fallback-local"
    )


@app.get("/uploads/<path:filename>")
def uploaded(filename):
    return send_from_directory(UPLOADS, filename, as_attachment=False)


@app.post("/api/admin/content")
@admin_required
@csrf_required
def create_content():
    data = get_json()
    kind = data.get("kind")
    title = str(data.get("title") or "").strip()

    if kind not in CONTENT_KINDS or not title:
        return jsonify(error="نوع المحتوى والعنوان مطلوبان."), 400

    attachment_source = str(data.get("attachment_source") or "cloudinary").strip()
    attachment = str(data.get("attachment") or "").strip()
    if attachment_source not in {"cloudinary", "external"}:
        return jsonify(error="مصدر الملف غير صالح."), 400
    if attachment_source == "external":
        parsed = urlparse(attachment)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in {"drive.google.com", "docs.google.com"}:
            return jsonify(error="يجب إدخال رابط HTTPS صالح من Google Drive."), 400
        if not str(data.get("attachment_name") or "").strip():
            return jsonify(error="اسم الملف مطلوب."), 400

    fields = [
        "category", "summary", "body", "specialty", "level",
        "duration", "video_url", "cover", "attachment",
        "attachment_source", "attachment_name", "attachment_description"
    ]

    values = [kind, title]
    values.extend(str(data.get(field) or "").strip() for field in fields)
    values.append("published" if data.get("status") == "published" else "draft")

    with db() as c:
        cur = c.execute("""
            INSERT INTO content (
                kind, title, category, summary, body, specialty, level,
                duration, video_url, cover, attachment, attachment_source,
                attachment_name, attachment_description, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, values)

        item = c.execute(
            "SELECT * FROM content WHERE id=?",
            (cur.lastrowid,)
        ).fetchone()

    return jsonify(item=row_dict(item)), 201


@app.put("/api/admin/content/<int:item_id>")
@admin_required
@csrf_required
def update_content(item_id):
    data = get_json()
    title = str(data.get("title") or "").strip()

    if not title:
        return jsonify(error="العنوان مطلوب."), 400

    attachment_source = str(data.get("attachment_source") or "cloudinary").strip()
    attachment = str(data.get("attachment") or "").strip()
    if attachment_source not in {"cloudinary", "external"}:
        return jsonify(error="مصدر الملف غير صالح."), 400
    if attachment_source == "external":
        parsed = urlparse(attachment)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in {"drive.google.com", "docs.google.com"}:
            return jsonify(error="يجب إدخال رابط HTTPS صالح من Google Drive."), 400
        if not str(data.get("attachment_name") or "").strip():
            return jsonify(error="اسم الملف مطلوب."), 400

    keys = [
        "category", "summary", "body", "specialty", "level",
        "duration", "video_url", "cover", "attachment",
        "attachment_source", "attachment_name", "attachment_description"
    ]

    with db() as c:
        # إذا لم يرسل نموذج التعديل غلافاً جديداً، احتفظ بالغلاف المحفوظ
        # بدلاً من استبداله بنص فارغ وإجبار المدير على رفع الصورة مجدداً.
        existing = c.execute(
            "SELECT cover, attachment, attachment_source, attachment_name, attachment_description FROM content WHERE id=?",
            (item_id,)
        ).fetchone()

        if not existing:
            return jsonify(error="العنصر غير موجود."), 404

        values = [title]
        for key in keys:
            value = data.get(key)
            if key == "cover" and not str(value or "").strip():
                value = existing["cover"] or ""
            if key in {"attachment", "attachment_source", "attachment_name", "attachment_description"} and value is None:
                value = existing[key] or ""
            values.append(str(value or "").strip())

        values.append("published" if data.get("status") == "published" else "draft")
        values.append(item_id)

        cur = c.execute("""
            UPDATE content
            SET title=?, category=?, summary=?, body=?, specialty=?, level=?,
                duration=?, video_url=?, cover=?, attachment=?, attachment_source=?,
                attachment_name=?, attachment_description=?, status=?,
                updated_at=CURRENT_TIMESTAMP
            WHERE id=?
        """, values)

        if cur.rowcount == 0:
            return jsonify(error="العنصر غير موجود."), 404

        item = c.execute(
            "SELECT * FROM content WHERE id=?",
            (item_id,)
        ).fetchone()

    return jsonify(item=row_dict(item))


@app.delete("/api/admin/content/<int:item_id>")
@admin_required
@csrf_required
def delete_content(item_id):
    with db() as c:
        cur = c.execute("DELETE FROM content WHERE id=?", (item_id,))

    if cur.rowcount == 0:
        return jsonify(error="العنصر غير موجود."), 404

    return jsonify(ok=True)


# =========================================================
# تشغيل التطبيق
# =========================================================

if __name__ == "__main__":
    app.run(
        host=os.environ.get(
            "HOST",
            "0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1"
        ),
        port=int(os.environ.get("PORT", "5000")),
        debug=False
    )
