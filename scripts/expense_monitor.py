#!/usr/bin/env python3
"""Daily spending monitor: email Ray when the Cathay cycle total crosses a level.

Read-only on the expense data: it merges today's Gmail notices with the realtime
JSON in memory. Taishin has no per-transaction email, so it is NOT counted.

Each level is mailed once per cycle (state in STATE_FILE).
Default sends; use --dry-run to print the mail instead.
"""
import argparse
import base64
import collections
import datetime as dt
import json
import sys
from email.mime.text import MIMEText
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
import ingest_realtime_expense as ingest  # noqa: E402
import sync_credit_card_expenses as cards  # noqa: E402

# ---- settings (edit here) ----
LIMIT = 50_000
LEVELS = (35_000, 45_000, 50_000)   # NT$, cumulative within one cycle
CATHAY_CLOSING_DAY = 18
EXCLUDED = {'旅行', 'Prop Firm'}
MAIL_TO = 'me'
STATE_FILE = Path.home() / '.rayos-expense-alert.json'


def cycle_range(today: dt.date) -> tuple[dt.date, dt.date]:
    """Billing cycle containing today: (closing day + 1) .. closing day."""
    end = today.replace(day=CATHAY_CLOSING_DAY)
    if today.day > CATHAY_CLOSING_DAY:
        end = (end.replace(day=1) + dt.timedelta(days=32)).replace(day=CATHAY_CLOSING_DAY)
    prev_end = (end.replace(day=1) - dt.timedelta(days=1)).replace(day=CATHAY_CLOSING_DAY)
    return prev_end + dt.timedelta(days=1), end


def load_rows() -> list[dict]:
    """Stored rows plus anything in Gmail that the 08:05 sync has not seen yet."""
    rows = json.loads(cards.TRANSACTIONS_FILE.read_text())
    seen = {cards.dedup_key(t) for t in rows}
    for mid in cards.list_cathay_message_ids(5):
        for t in cards.parse_message(cards.get_message(mid)):
            if cards.dedup_key(t) not in seen:
                rows.append(t)
                seen.add(cards.dedup_key(t))
    return rows


def build_mail(rows: list[dict], start: dt.date, end: dt.date) -> tuple[float, str]:
    cathay = ingest.load_cathay_module()
    lo, hi = start.strftime('%Y/%m/%d'), end.strftime('%Y/%m/%d')
    by_cat: collections.Counter = collections.Counter()
    picked = []
    for row in rows:
        if not lo <= row['date'] <= hi:
            continue
        category = ingest.pick_category(row, cathay)
        if category in EXCLUDED:
            continue
        by_cat[category] += row['amount']
        picked.append((row, category))
    total = sum(by_cat.values())
    biggest = sorted(picked, key=lambda x: -x[0]['amount'])[:5]
    left = LIMIT - total
    days_left = max((end - dt.date.today()).days, 0)
    lines = [
        f'國泰本期 {lo} ~ {hi}（不含旅行、Prop Firm）',
        f'累計 NT${total:,.0f} / 上限 NT${LIMIT:,}',
        f'{"剩餘" if left >= 0 else "超支"} NT${abs(left):,.0f}，距結帳 {days_left} 天',
        '', '分類：',
        *[f'  {c}  NT${v:,.0f}' for c, v in by_cat.most_common(6)],
        '', '最大 5 筆：',
        *[f'  {r["date"][5:]} {r["desc"]} NT${r["amount"]:,.0f}（{c}）' for r, c in biggest],
        '', '提醒：暫停買課程（投資自己）。',
        '未含：台新卡（沒有即時消費信）、房租轉帳。',
    ]
    return total, '\n'.join(lines)


def send_mail(subject: str, body: str) -> None:
    profile = cards.gws(['users', 'getProfile', '--params', json.dumps({'userId': MAIL_TO})])
    msg = MIMEText(body, 'plain', 'utf-8')
    msg['To'] = profile['emailAddress']
    msg['Subject'] = subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    cards.gws(['users', 'messages', 'send', '--params', json.dumps({'userId': 'me'}),
               '--json', json.dumps({'raw': raw})])


def main() -> int:
    parser = argparse.ArgumentParser(description='Daily Cathay spending alert')
    parser.add_argument('--dry-run', action='store_true', help='Print only, send nothing')
    args = parser.parse_args()

    start, end = cycle_range(dt.date.today())
    total, body = build_mail(load_rows(), start, end)
    crossed = max((lv for lv in LEVELS if total >= lv), default=0)
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    sent = state.get(str(end), 0)
    print(f'{dt.datetime.now():%F %T} cycle={start}..{end} total={total:,.0f} '
          f'crossed={crossed} already_sent={sent}')

    subject = f'[支出警示] 國泰本期 NT${total:,.0f}（已過 {crossed:,} 門檻）'
    if args.dry_run:
        print(subject)
        print(body)
        return 0
    if crossed > sent:
        send_mail(subject, body)
        state[str(end)] = crossed
        STATE_FILE.write_text(json.dumps(state))
        print('  mail sent')
    return 0


if __name__ == '__main__':
    sys.exit(main())
