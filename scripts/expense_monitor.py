#!/usr/bin/env python3
"""Daily spending monitor: email Ray the Cathay cycle total once a day.

Plain Python on launchd: no LLM is called, so it costs no tokens.

Read-only on the expense data: it merges today's Gmail notices with the realtime
JSON in memory. Taishin has no per-transaction email, so it is NOT counted.

One mail per day (state in STATE_FILE); the subject flags a newly crossed level.
Default sends; use --dry-run to print the mail instead.
"""
import argparse
import base64
import collections
import datetime as dt
import html
import json
import sys
from email.mime.multipart import MIMEMultipart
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
DETAIL_ROWS = 15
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


def select_rows(rows: list[dict], start: dt.date, end: dt.date) -> list[tuple[dict, str]]:
    """(row, category) pairs inside the cycle that count toward the limit."""
    cathay = ingest.load_cathay_module()
    lo, hi = start.strftime('%Y/%m/%d'), end.strftime('%Y/%m/%d')
    picked = []
    for row in rows:
        if not lo <= row['date'] <= hi:
            continue
        category = ingest.pick_category(row, cathay)
        if category in EXCLUDED:
            continue
        picked.append((row, category))
    return picked


def sum_by_category(picked: list[tuple[dict, str]]) -> collections.Counter:
    by_cat: collections.Counter = collections.Counter()
    for row, category in picked:
        by_cat[category] += row['amount']
    return by_cat


def build_mail(picked: list[tuple[dict, str]], start: dt.date, end: dt.date) -> tuple[float, str]:
    lo, hi = start.strftime('%Y/%m/%d'), end.strftime('%Y/%m/%d')
    by_cat = sum_by_category(picked)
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


def bar(share: float, color: str, height: int = 14) -> str:
    """Horizontal bar as a table so Gmail keeps the width."""
    width = max(1, min(100, round(share * 100)))
    return (f'<table width="100%" cellpadding="0" cellspacing="0" style="background:#eee"><tr>'
            f'<td width="{width}%" height="{height}" style="background:{color};font-size:1px">&nbsp;</td>'
            f'<td style="font-size:1px">&nbsp;</td></tr></table>')


def build_html(picked: list[tuple[dict, str]], start: dt.date, end: dt.date,
               today: dt.date) -> str:
    by_cat = sum_by_category(picked)
    total = sum(by_cat.values())
    left = LIMIT - total
    tone = '#c0392b' if left < 0 else '#2c6e9b'
    out = [
        '<div style="font-family:-apple-system,sans-serif;max-width:600px;color:#222">',
        f'<div style="font-size:13px;color:#666">國泰本期 {start:%m/%d} ~ {end:%m/%d}（不含旅行、Prop Firm、台新）</div>',
        f'<div style="font-size:32px;font-weight:700;color:{tone}">NT${total:,.0f}</div>',
        f'<div style="font-size:14px;margin-bottom:6px">上限 NT${LIMIT:,}・'
        f'{"剩餘" if left >= 0 else "超支"} NT${abs(left):,.0f}・距結帳 {max((end - today).days, 0)} 天</div>',
        bar(total / LIMIT, tone, 18),
        '<h3 style="margin:24px 0 8px">分類</h3><table width="100%" cellpadding="3" cellspacing="0" style="font-size:13px">',
    ]
    top = max(by_cat.values(), default=1)
    for category, value in by_cat.most_common():
        out.append(f'<tr><td width="24%">{html.escape(category)}</td><td width="52%">{bar(value / top, "#2c6e9b")}</td>'
                   f'<td width="24%" align="right">{value:,.0f}（{value / total:.0%}）</td></tr>')
    out.append('</table><h3 style="margin:24px 0 8px">每日花費</h3>'
               '<table width="100%" cellpadding="1" cellspacing="0" style="font-size:12px">')
    daily: collections.Counter = collections.Counter()
    for row, _ in picked:
        daily[row['date']] += row['amount']
    peak = max(daily.values(), default=1)
    day = start
    while day <= min(end, today):
        value = daily[day.strftime('%Y/%m/%d')]
        out.append(f'<tr><td width="14%">{day:%m/%d}</td><td width="68%">'
                   f'{bar(value / peak, "#2c6e9b", 10) if value else ""}</td>'
                   f'<td width="18%" align="right">{value:,.0f}</td></tr>')
        day += dt.timedelta(days=1)
    out.append(f'</table><h3 style="margin:24px 0 8px">最近 {DETAIL_ROWS} 筆</h3>'
               '<table width="100%" cellpadding="4" cellspacing="0" style="font-size:12px">')
    newest = sorted(picked, key=lambda x: (x[0]['date'], x[0].get('time', '')), reverse=True)
    for i, (row, category) in enumerate(newest[:DETAIL_ROWS]):
        out.append(f'<tr style="background:{"#f6f6f6" if i % 2 else "#fff"}">'
                   f'<td width="12%">{row["date"][5:]}</td><td>{html.escape(row["desc"])}</td>'
                   f'<td width="18%">{html.escape(category)}</td>'
                   f'<td width="16%" align="right">{row["amount"]:,.0f}</td></tr>')
    out.append('</table><p style="font-size:13px">提醒：暫停買課程（投資自己）。</p></div>')
    return ''.join(out)


def send_mail(subject: str, body: str, body_html: str) -> None:
    profile = cards.gws(['users', 'getProfile', '--params', json.dumps({'userId': MAIL_TO})])
    msg = MIMEMultipart('alternative')
    msg.attach(MIMEText(body, 'plain', 'utf-8'))
    msg.attach(MIMEText(body_html, 'html', 'utf-8'))
    msg['To'] = profile['emailAddress']
    msg['Subject'] = subject
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    cards.gws(['users', 'messages', 'send', '--params', json.dumps({'userId': 'me'}),
               '--json', json.dumps({'raw': raw})])


def main() -> int:
    parser = argparse.ArgumentParser(description='Daily Cathay spending alert')
    parser.add_argument('--dry-run', action='store_true', help='Print only, send nothing')
    parser.add_argument('--sample', action='store_true', help='Send now, leave alert state alone')
    parser.add_argument('--html-out', help='With --dry-run: also save the HTML here')
    args = parser.parse_args()

    start, end = cycle_range(dt.date.today())
    picked = select_rows(load_rows(), start, end)
    total, body = build_mail(picked, start, end)
    body_html = build_html(picked, start, end, dt.date.today())
    crossed = max((lv for lv in LEVELS if total >= lv), default=0)
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    sent = state.get(str(end), 0)
    today = str(dt.date.today())
    print(f'{dt.datetime.now():%F %T} cycle={start}..{end} total={total:,.0f} '
          f'crossed={crossed} already_flagged={sent}')

    left = LIMIT - total
    subject = f'[支出提醒] 國泰本期 NT${total:,.0f}，{"剩" if left >= 0 else "超支"} NT${abs(left):,.0f}'
    if crossed > sent:
        subject = f'⚠️ 剛過 {crossed:,} 門檻｜{subject}'
    if args.dry_run:
        print(subject)
        print(body)
        if args.html_out:
            Path(args.html_out).write_text(body_html, encoding='utf-8')
        return 0
    if args.sample:
        send_mail(f'[樣本] {subject}', body, body_html)
        print('  sample sent')
        return 0
    if state.get('last_sent') == today:
        print('  already sent today')
        return 0
    send_mail(subject, body, body_html)
    state[str(end)] = max(sent, crossed)
    state['last_sent'] = today
    STATE_FILE.write_text(json.dumps(state))
    print('  mail sent')
    return 0


if __name__ == '__main__':
    sys.exit(main())
