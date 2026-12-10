"""Dispatch DeepSeek workers (via local magpie) to build jobhunt according to docs/CONTRACT.md.

Usage: python tools/orchestrate.py [all|0|1|2]
"""
import concurrent.futures as cf
import fnmatch
import pathlib
import re
import sys
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOGS = ROOT / 'docs' / 'logs'
MAGPIE = 'http://127.0.0.1:3425/v1/chat/completions'
MODELS = ['group/deepseek-v4.1-flash', 'deepseek/deepseek-v4.1-flash']

ROLES = {
    'CORE': {
        'own': ['jobhunt/__init__.py', 'jobhunt/models.py', 'jobhunt/db.py', 'jobhunt/config.py',
                'jobhunt/vault.py', 'tests/test_core_*.py', 'requirements.txt', 'config.example.toml'],
        'task': 'Implement models.py (all pydantic models incl. salary normalisation helper parse_salary(text)->(min,max) and fingerprint()), '
                'db.py (all tables and CRUD in the contract, upsert_job returns True when new), config.py, vault.py (Fernet encrypt/decrypt of credential dicts, key from env JH_KEY, helper to generate a key). '
                'Also write requirements.txt and config.example.toml. Tests: tests/test_core_models.py, tests/test_core_db.py, tests/test_core_vault.py.',
    },
    'ADAPTER': {
        'own': ['jobhunt/adapters/*.py', 'tests/test_adapter_*.py', 'tests/fixtures/job51_*.json'],
        'task': 'Implement adapters/__init__.py (get_adapter), base.py (PlatformAdapter, CaptchaRequired, throttle), job51.py per contract section 5, stubs.py for the other four platforms. '
                'Build tests/fixtures/job51_recommend.json with 3 hand-made sample items and test search() with httpx.MockTransport (no network, throttle must be injectable/disable-able in tests).',
    },
    'MATCH': {
        'own': ['jobhunt/match/*.py', 'tests/test_match_*.py'],
        'task': 'Implement match/filters.py (hard filters from an intent), skills.py (extract skills from JD text with a built-in vocabulary of common IT/office/service skills plus regex; return normalised lowercase set), scoring.py (score per contract section 6, return dict with score, hit_skills, missing_skills, reasons). Tests for each.',
    },
    'RESUME': {
        'own': ['jobhunt/resume/*.py', 'tests/test_resume_*.py'],
        'task': 'Implement resume/llm.py (chat() calling magpie with retry and fallback model, injectable httpx client) and resume/builder.py (select and rank profile items by JD relevance, optional LLM rewording, mandatory validation that no skill outside profile_skills appears, fallback to unrewritten text, output Markdown; DOCX export via python-docx if installed). Tests use a fake llm.',
    },
    'WEB': {
        'own': ['jobhunt/web/*.py', 'jobhunt/web/static/*', 'tests/test_web_*.py'],
        'task': 'Implement FastAPI app (web/app.py) with /api/jobs (filter+sort by score), /api/jobs/{platform}/{job_id}, /api/profile (skills and items CRUD), /api/intents, /api/resume (generate for a job), /api/accounts (status only, never return credentials), /api/stats. '
                'Plus static/index.html: a single-page dashboard in plain JS with tabs Jobs, Profile, Resume, Accounts, Stats. Tests with fastapi TestClient and a temp sqlite db.',
    },
    'CLI': {
        'own': ['jobhunt/cli.py', 'jobhunt/scheduler.py', 'tests/test_cli_*.py', 'README.md'],
        'task': 'Implement cli.py (sniff, rank, resume, serve subcommands using argparse) and scheduler.py (periodic sniff loop per platform with throttle, pause platform on CaptchaRequired, injectable sleep/clock for tests). Write README.md with setup and usage. Tests for cli parsing and scheduler pause logic.',
    },
}
PHASES = [['CORE'], ['ADAPTER', 'MATCH', 'RESUME'], ['WEB', 'CLI']]
SYSTEM = ('You are a senior Python engineer on a team. Follow the contract exactly. '
          'Output ONLY file blocks in the format ```file:relative/path then content then closing ```. '
          'Never put triple backticks inside file contents. Do not edit files you do not own.')


def read_existing(limit=60000):
    parts, total = [], 0
    for p in sorted((ROOT / 'jobhunt').rglob('*.py')):
        t = p.read_text(encoding='utf-8')
        if total + len(t) > limit:
            break
        total += len(t)
        parts.append('### ' + p.relative_to(ROOT).as_posix() + '\n' + t)
    return '\n\n'.join(parts)


def call(prompt):
    last = ''
    for model in MODELS:
        for attempt in range(3):
            try:
                r = httpx.post(MAGPIE, timeout=600, json={
                    'model': model, 'max_tokens': 32000, 'stream': False,
                    'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': prompt}]})
                r.raise_for_status()
                text = r.json()['choices'][0]['message']['content'] or ''
                if '```file:' in text:
                    return model, text
                last = 'no file blocks in reply'
            except Exception as e:  # noqa: BLE001
                last = repr(e)
            time.sleep(2 + attempt * 3)
    raise RuntimeError('all models failed: ' + last)


def run_role(role):
    spec = ROLES[role]
    contract = (ROOT / 'docs' / 'CONTRACT.md').read_text(encoding='utf-8')
    existing = read_existing()
    prompt = ('# CONTRACT\n' + contract + '\n\n# ALREADY WRITTEN CODE (do not rewrite, import from it)\n' + (existing or '(none yet)') +
              '\n\n# YOUR ROLE: ' + role + '\nYou may only write files matching: ' + ', '.join(spec['own']) +
              '\nTask: ' + spec['task'] + '\nWrite complete, runnable files.')
    model, text = call(prompt)
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / (role + '.txt')).write_text(text, encoding='utf-8')
    written, rejected = [], []
    for rel, body in re.findall(r'```file:([^\n]+)\n(.*?)\n```', text, re.S):
        rel = rel.strip().replace('\\', '/')
        dest = (ROOT / rel).resolve()
        ok = ROOT in dest.parents and any(fnmatch.fnmatch(rel, pat) for pat in spec['own'])
        if not ok:
            rejected.append(rel)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body + '\n', encoding='utf-8')
        written.append(rel)
    return role, model, written, rejected


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else 'all'
    idx = range(len(PHASES)) if arg == 'all' else [int(arg)]
    for i in idx:
        print('== phase', i, PHASES[i], flush=True)
        with cf.ThreadPoolExecutor(max_workers=len(PHASES[i])) as ex:
            futs = {ex.submit(run_role, r): r for r in PHASES[i]}
            for f in cf.as_completed(futs):
                try:
                    role, model, written, rejected = f.result()
                    print('[OK]', role, model, 'written', len(written), written, 'rejected', rejected, flush=True)
                except Exception as e:  # noqa: BLE001
                    print('[FAIL]', futs[f], e, flush=True)


if __name__ == '__main__':
    main()
