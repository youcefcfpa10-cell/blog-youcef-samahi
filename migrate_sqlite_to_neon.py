"""ترحيل آمن لمحتوى SQLite الحالي إلى PostgreSQL/Neon مرة واحدة.
يشترط أن تكون قاعدة PostgreSQL فارغة من جداول admins/content.
لا يحذف هذا السكربت قاعدة SQLite أو يعدلها.
"""
import os, sqlite3, sys
from pathlib import Path

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    raise SystemExit("ثبت المتطلبات أولاً: pip install -r requirements.txt")

ROOT=Path(__file__).resolve().parent
legacy_candidates = (ROOT/'instance'/'blog.db', ROOT/'instance'/'blog.sqlite3')
default_source = next((candidate for candidate in legacy_candidates if candidate.is_file()), legacy_candidates[0])
source=Path(os.environ.get('SQLITE_SOURCE', str(default_source))).expanduser()
url=os.environ.get('DATABASE_URL','').strip()
if not url.startswith(('postgres://','postgresql://')):
    raise SystemExit('يجب ضبط DATABASE_URL باتصال PostgreSQL/Neon قبل الترحيل.')
if not source.is_file():
    raise SystemExit(f'قاعدة SQLite غير موجودة: {source}')

src=sqlite3.connect(str(source)); src.row_factory=sqlite3.Row
for table in ('admins','content'):
    if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
        raise SystemExit(f'الجدول {table} غير موجود في قاعدة المصدر.')
admins=[dict(r) for r in src.execute('SELECT * FROM admins').fetchall()]
contents=[dict(r) for r in src.execute('SELECT * FROM content').fetchall()]

with psycopg.connect(url, row_factory=dict_row) as dst:
    with dst.cursor() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS admins (
            id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS content (
            id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
            category TEXT DEFAULT '', summary TEXT DEFAULT '', body TEXT DEFAULT '',
            specialty TEXT DEFAULT '', level TEXT DEFAULT '', duration TEXT DEFAULT '',
            video_url TEXT DEFAULT '', cover TEXT DEFAULT '', attachment TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft', created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)""")
        c.execute('SELECT COUNT(*) AS n FROM admins'); target_admins=c.fetchone()['n']
        c.execute('SELECT COUNT(*) AS n FROM content'); target_content=c.fetchone()['n']
        if target_admins or target_content:
            raise SystemExit('أوقفت العملية لحماية البيانات: قاعدة الوجهة ليست فارغة. لم يتم استبدال أي سجل.')
        admin_cols=('id','name','email','password_hash','created_at')
        for r in admins:
            vals=[r.get(k) for k in admin_cols]
            c.execute('INSERT INTO admins (id,name,email,password_hash,created_at) VALUES (%s,%s,%s,%s,%s)',vals)
        content_cols=('id','kind','title','category','summary','body','specialty','level','duration','video_url','cover','attachment','status','created_at','updated_at')
        for r in contents:
            vals=[r.get(k) for k in content_cols]
            c.execute('INSERT INTO content ('+','.join(content_cols)+') VALUES ('+','.join(['%s']*len(content_cols))+')',vals)
        c.execute("SELECT setval(pg_get_serial_sequence('admins','id'), GREATEST(COALESCE((SELECT MAX(id) FROM admins),1),1), EXISTS(SELECT 1 FROM admins))")
        c.execute("SELECT setval(pg_get_serial_sequence('content','id'), GREATEST(COALESCE((SELECT MAX(id) FROM content),1),1), EXISTS(SELECT 1 FROM content))")
print(f'نجح الترحيل: {len(admins)} مدير، {len(contents)} عنصر محتوى.')
print('قاعدة SQLite الأصلية لم تتغير. اختبر تسجيل الدخول والمحتوى قبل اعتماد Neon.')
