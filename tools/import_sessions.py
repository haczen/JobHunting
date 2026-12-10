"""Local-only: import login sessions from protocols/ into the encrypted vault.

Only whitelisted login fields are kept (see jobhunt.accounts.importer).
Prints counts and masked descriptions only, never raw values.
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobhunt import db, vault  # noqa: E402
from jobhunt.accounts import importer, store  # noqa: E402

PROTOCOLS = ROOT / 'protocols'
DATA = ROOT / 'data'
KEY_FILE = ROOT / '.jh_key'
DB_PATH = DATA / 'jobhunt.sqlite'

# filename prefix -> (platform key, alias)
PREFIX = [
    ('51job', 'job51', 'test-51job'),
    ('58', 'wuba58', 'test-58'),
    ('www.zhipin', 'zhipin', 'test-boss'),
    ('\u667a\u8054', 'zhaopin', 'test-zhaopin'),
    ('\u9c7c\u6ce1', 'yupao', 'test-yupao'),
]


def get_key() -> str:
    env = os.environ.get(vault.ENV_KEY)
    if env:
        return env
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding='ascii').strip()
    k = vault.generate_key()
    KEY_FILE.write_text(k, encoding='ascii')
    print('generated new key file (.jh_key, git-ignored)')
    return k


def hdrs(h):
    if isinstance(h, dict):
        return h
    if isinstance(h, str):
        try:
            v = json.loads(h)
            if isinstance(v, dict):
                return v
        except Exception:
            pass
    return {}


def main() -> None:
    key = get_key()
    DATA.mkdir(exist_ok=True)
    conn = db.connect(str(DB_PATH))
    db.init_db(conn)
    store.init_account_tables(conn)
    supported = importer.supported_platforms()
    print('supported platforms:', supported)
    for fn in sorted(os.listdir(PROTOCOLS)):
        hit = next((p for p in PREFIX if fn.startswith(p[0])), None)
        if hit is None:
            continue
        _, plat, alias = hit
        data = json.load(open(PROTOCOLS / fn, encoding='utf-8'))
        entries = []
        ua = ''
        # newest first so the latest value of each field wins
        for x in sorted(data, key=lambda e: e.get('timestamp', 0), reverse=True):
            if x.get('method') == 'OPTIONS':
                continue
            h = hdrs(x.get('request_headers'))
            if not ua:
                ua = next((v for k, v in h.items() if k.lower() == 'user-agent'), '')
            entries.append({'request_headers': h, 'url': x.get('url', '')})
        cred = importer.import_credential(plat, entries=entries, ua=ua)
        if not importer.has_login_material(cred):
            print(plat, 'NO login material found')
            continue
        row = conn.execute('SELECT id FROM acct_accounts WHERE platform=? AND alias=?', (plat, alias)).fetchone()
        if row:
            acc_id = row[0]
            action = 'updated'
        else:
            acc_id = store.add_account(conn, plat, alias, key=key, ua=ua, login_method='import', note='test account imported from capture')
            action = 'created'
        rev = store.save_credential(conn, acc_id, cred, key=key)
        back = store.load_credential(conn, acc_id, key=key)
        ok = back == cred
        print(plat, action, 'id=%s rev=%s' % (acc_id, rev), 'cookies=%d headers=%d params=%d' % (
            len(cred.get('cookies', {})), len(cred.get('headers', {})), len(cred.get('params', {}))),
            'roundtrip_ok=%s' % ok)
        print('   ', importer.describe(plat, cred))
    conn.close()


if __name__ == '__main__':
    main()
