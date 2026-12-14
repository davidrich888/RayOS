#!/usr/bin/env python3
"""Ingest Cathay real-time card notifications into expense-transactions.json.

Why: Cathay/Taishin statements only cover up to the statement cut-off date
(~14th/month). The daily job `credit-card-expense` writes
credit-card-realtime-expenses.json, which nothing imported, leaving a gap from
the last statement date to today.

Rows are tagged card='realtime-provisional'. Two other places clean them up so
the later statement does not double count (statement descriptions differ, so
(date, desc, amount) dedup cannot catch it):
  - sync_cathay_expense.merge_transactions drops provisional rows covered by a
    new statement.
  - sync_personal_db.sync_expenses deletes provisional rows no longer in the JSON.

Default is dry-run. Pass --apply to write.
"""
import argparse
import collections
import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPTS_DIR.parent / 'data'
TRANSACTIONS_FILE = DATA_DIR / 'expense-transactions.json'
REALTIME_FILE = DATA_DIR / 'credit-card-realtime-expenses.json'
PROVISIONAL = 'realtime-provisional'

RAY_CATEGORIES = {
    '餐飲', '交通', 'AI/SaaS', '購物', '旅行', 'Prop Firm', 'Apple', '事業',
    '生活', '交易', '娛樂', '健身', '投資自己', '保險', '約會',
}

# Bank-style categories -> Ray's budget categories (only used when the keyword
# classifier returns 其他).
BANK_CATEGORY_MAP = {
    '線上付款': '其他',
    '體育用品': '購物',
    '交通∕運輸': '交通',
    '服飾∕鞋∕精品': '購物',
    '一般購物': '購物',
    '電信服務': '生活',
    '醫療救護∕整型': '生活',
    '家電∕３Ｃ通訊': '購物',
}


def load_cathay_module():
    """Reuse classify()/should_skip() from the Cathay sync script."""
    spec = importlib.util.spec_from_file_location(
        'sync_cathay_expense', SCRIPTS_DIR / 'sync_cathay_expense.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Manual labels confirmed by Ray for merchants the bank does not name: (date, amount) -> category
MANUAL_OVERRIDES = {('2026/12/05', 5661.0): '約會'}  # ski gear bought for girlfriend


def pick_category(row: dict, cathay) -> str:
    manual = MANUAL_OVERRIDES.get((row.get('date'), float(row.get('amount', 0))))
    if manual:
        return manual
    current = row.get('category', '')
    classified = cathay.classify(row['desc'])
    if classified != '其他':
        return classified
    if current in RAY_CATEGORIES:
        return current
    return (BANK_CATEGORY_MAP.get(current)
            or BANK_CATEGORY_MAP.get(row.get('bank_category', ''))
            or '其他')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--apply', action='store_true', help='write to JSON (default: dry-run)')
    args = parser.parse_args()

    cathay = load_cathay_module()
    existing = json.loads(TRANSACTIONS_FILE.read_text())
    realtime = json.loads(REALTIME_FILE.read_text())

    statement_rows = [t for t in existing if t.get('card') != PROVISIONAL]
    old_provisional = len(existing) - len(statement_rows)
    # Cathay statement cut-off only: a Taishin statement says nothing about Cathay rows.
    cutoff = max(t['date'] for t in statement_rows if t.get('card') != 'taishin')
    print(f'statement rows={len(statement_rows)}  old provisional rows={old_provisional}  cutoff={cutoff}')

    seen_keys = {(t['date'], t['desc'], round(t['amount'], 2)) for t in statement_rows}
    fresh, skipped, collapsed = [], 0, 0
    for row in realtime:
        if row['date'] <= cutoff:
            continue
        if cathay.should_skip(row['desc'], row['amount']):
            skipped += 1
            continue
        key = (row['date'], row['desc'], round(row['amount'], 2))
        if key in seen_keys:
            collapsed += 1
            continue
        seen_keys.add(key)
        fresh.append({
            'amount': row['amount'],
            'category': pick_category(row, cathay),
            'date': row['date'],
            'desc': row['desc'],
            'month': row['month'],
            'card': PROVISIONAL,
        })

    total = sum(t['amount'] for t in fresh)
    print(f'to ingest={len(fresh)} rows, NT${total:,.0f}  (skipped by SKIP_PATTERNS={skipped}, '
          f'identical (date,desc,amount) collapsed={collapsed})')
    print(f'date range: {min(t["date"] for t in fresh)} -> {max(t["date"] for t in fresh)}')
    by_cat = collections.defaultdict(float)
    for t in fresh:
        by_cat[t['category']] += t['amount']
    for cat, amount in sorted(by_cat.items(), key=lambda kv: -kv[1]):
        print(f'  {cat:10s} {amount:>10,.0f}')

    if not args.apply:
        print('\nDRY-RUN: nothing written. Re-run with --apply.')
        return 0

    merged = statement_rows + fresh
    merged.sort(key=lambda t: t['date'])
    TRANSACTIONS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2))
    print(f'\nWROTE {TRANSACTIONS_FILE.name}: total {len(merged)} rows')
    # Refresh the RayOS frontend's monthly preload so the dashboard shows new rows.
    cathay.update_data_js(merged)
    print('UPDATED js/data.js PRELOAD_EXPENSE_MONTHLY')
    return 0


if __name__ == '__main__':
    sys.exit(main())
