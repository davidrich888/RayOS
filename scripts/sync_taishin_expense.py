#!/usr/bin/env python3
"""
Sync Taishin credit card statement to RayOS expense tracker.

Flow:
  1. Gmail MCP or manual URL → get statement link
  2. Playwright opens link → screenshot captcha → Claude Vision reads it
  3. Enter password + captcha → login → scrape transaction table
  4. Classify transactions using EXPENSE_CATEGORIES
  5. Merge with existing expense-transactions.json
  6. Regenerate PRELOAD_EXPENSE_MONTHLY in data.js
  7. TG notification with summary

Usage:
  # From saved HTML file (skip scraping)
  python3 sync_taishin_expense.py --html /path/to/statement.html

  # From URL (Playwright auto-login)
  python3 sync_taishin_expense.py --url "https://..."

  # Full auto: search Gmail for latest statement
  python3 sync_taishin_expense.py --auto
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ==================== PATHS ====================

SCRIPT_DIR = Path(__file__).parent
RAYOS_DIR = SCRIPT_DIR.parent
DATA_DIR = RAYOS_DIR / 'data'
TRANSACTIONS_FILE = DATA_DIR / 'expense-transactions.json'
DATA_JS_FILE = RAYOS_DIR / 'js' / 'data.js'
ARCHIVE_DIR = RAYOS_DIR / 'archive' / 'expense-bills'
ENV_FILE = RAYOS_DIR / '.env'
WORKSPACE_ENV = RAYOS_DIR.parent / '.env'

# ==================== ENV ====================

def load_env():
    """Load .env files into os.environ. Tries Project_RayOS first then workspace root."""
    for env_path in [ENV_FILE, WORKSPACE_ENV]:
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, val = line.split('=', 1)
                    _k = key.strip()
                    os.environ[_k] = os.environ.get(_k) or val.strip()

load_env()

# ==================== CLASSIFICATION (reuse from reparse_expense.py) ====================

EXPENSE_CATEGORIES = {
    'Prop Firm': [
        'E8 FUNDING', 'E8FUNDING', 'TOPSTEP', 'APEX TRADER', 'APEX FUNDING',
        'APEXTRADERFUNDING', 'FTMO', 'FUNDEDNEXT', 'FXIFY', 'THE5ERS', '5%ERS',
        'PROPW', 'TRADEIFY', 'LUCID TRADING', 'TRADERSCONNECT', 'TAKEPROFITTRADER',
        'TRADESYNCER', 'KIT.COM', 'SIM2FUNDED',
        'ALPHA CAPITAL', 'ALPHACAPITAL', 'FUNDINGPIPS',
    ],
    # Trading tools / brokers — separate from Prop Firm challenge fees (Ray 2026-07-06)
    '交易': ['TRADINGVIEW', 'TRADEZELLA', 'MT5'],
    '事業': [
        'SKOOL.COM', 'SKOOL', 'TELLA', 'STREAMYARD', 'CAPCUT', 'CAPCUTO',
        'SUBEASY', 'MANYCHAT', 'CANVA', 'FUNNEL MASTE', 'ZAC PHUA',
        'ROLL TO REEL',
    ],
    'AI/SaaS': ['GOOGLE ONE', 'GOOGLE*GOOGLE*ONE', 'GOOGLE G1AI', 'METRICOOL', 
        'ANTHROPIC', 'CLAUDE.AI', 'N8N', 'PADDLE',
        'APIFY', 'ELEVENLABS', 'UPPIT', 'OPENAI', 'MIDJOURNEY',
        'VERCEL',
        'GOOGLE*CLOUD', 'GOOGLE CLOUD', 'GOOGLE*WORKSPACE', 'GSUITE',
        'ZOOM.COM', 'DESCRIPT', 'AMAZON PRIME',
        'SCRIBD', 'NAME-CHEAP', 'NAMECHEAP', 'METACOPIER', 'FORMFLOW', '2CO.COM',
        'METAQUOTES', 'MQL5', 'RAPIDAPI', 'PAXCLOUD', 'NOKIA',
        'GOOGLE*GOOGLE ONE', 'GOOGLE *GOOGLE ONE',
        'GOOGLE WORKSPACE', 'GOOGLE CHROME',
    ],
    '約會': [
        'TINDER', 'BUMBLE', 'COFFEE MEETS BAGEL', 'CMB ',
        '浪琴文創', '薆悅', 'MOTEL', '汽車旅館', 'VILLA', '六星旅館',
    ],
    'Apple': ['APPLE.COM/BILL', 'APPLE.COM'],
    '交通': [
        'UBER ', 'UBER*', 'GOGORO', 'MOBILE SUICA', 'SUICA', '台灣大車隊',
        'GRAB.COM', 'GRAB ',
        '加油站', '中油', '高鐵', 'CHARGESPOT', '城市車旅',
        'ALPHA FLIGHT', 'JR EAST',
        '格上', '租車', 'IRENT', 'ZIPCAR', '和運',
    ],
    '餐飲': ['SOZAI', 'RISORISO', '里頌', '刁民酸菜魚', '哈塔牛排', 'AROITHAI', '老裁縫', '麥當勞', 'CAMA太平', 
        'UBEREATS', '優食', 'FOODPANDA', '7-ELEVEN', '全家便利', '萊爾富',
        'STARBUCKS', '星巴克', 'MOS-', 'MOS ', 'CAFE', 'SUSHI', 'HANDROLL',
        '全聯', '義美', 'PUTIEN', 'MUNCHIZ', 'XIAOLONGKAN', 'HOTPOT',
        'GRILL', 'HOUSE KOREAN', 'ARABICA', 'BOOST JUICE', '拉麵',
        '燒肉', '鍋物', 'OMAKASE', '日嚐', '木門咖啡', '波奇',
        'GELATO', 'DEAN&DELUCA', 'MCD', 'BREAD STREET',
        '統一超商', 'SEVEN-ELEVEN', 'FAMILYMART', 'MINISTOP',
        '鐵板燒', '食事', '壽司', 'ICHIRAN', 'UNATOTO', '冒煙的喬',
        '丰禾', 'HUN混', 'CUPPAVV', '起家', 'DONUT',
        'LOUISA', 'HECHO', '厝秘',
        'YAKINIKU', 'IMAHAN', 'KAITENZUSHI', 'JAPAN MEAT',
        'SUTANDOJISEDAI',
        'FOODCOOP', 'HANGETSU', 'GINGER FARM', 'KUA SA WAT',
        'GOOD BY SICILY', 'YUZU HOUSE', 'MUUM MUUM',
        'MILES STUTZERLENB', 'TANBAYA', 'UMEIYA',
        '可不可',
        '美食', '餐飲', '肝新', '嵩SUNG',
        '淡定的蚌', 'IHERB', '巧味膳房',
    ],
    '旅行': ['VIATOR', 'EVA AIR', 
        'AIRBNB', 'BOOKING.COM', 'AGODA', '航空', 'AIRLINES', 'HOTEL', '飯店', 'KLOOK',
        'KIWI.COM', 'STARLUX', 'FLYSCOOT', 'TOKYO', 'SHIBUYA', 'EKKAMAI', '易遊網',
        'TRIP.COM', 'BANGKO', 'BANGKOK', 'DUBAI', 'DUTY FREE', 'DUTY_FREE', 'RYANAIR',
        'SALA RATTANAKOSIN', 'ICONSIAM', 'EMQUARTIER', 'EMSPHERE', 'SIAM',
        'PARAGON', 'SUKHUMVIT', 'THONGLOR', 'ASIATIQUE', 'KING POWER',
        'SUVARNA', 'AIR ARABIA', 'NARITA', 'EDELWEISS', 'SOUTH COAST',
        'SNOWIN', '滑雪', 'PRINCE HOTEL', 'SOLAMACHI', '行旅',
        'WAYSIM', '酷遊天',
        'FUSOU', 'SNOWBOARD', 'MURASAKISPORTS',
        'ISHIUCHI', 'RESORTCENTER', 'DONQUIJOTE', 'DON QUIJOTE',
        'KASIKORN', 'HUAIKHWANG', 'PINK DOT NAEBA', 'RESTHAUSE',
        'EDOGAWABASHI', 'AIS BY OUTLET',
    ],
    '保險': ['國泰人壽', '保險', 'TOKIO MARINE'],
    '投資自己': ['WHOP*', 'JIANGTHEONE', 
        'WORLDGY', 'WORLDGYM', 'WORLD GY', 'JETTS FITNESS', 'NU TRITION DEPOT',
        'BOXING', '拳擊', 'UDEMY', 'COURSERA', 'MAVEN', 'COHORT', 'ACADEMY',
        'AAAACCELERATOR', 'NEW MARKET SOLUTIONS', 'CREATOR COLLEGE',
    ],
    '健身': [],
    '購物': ['SHOPEEPAY', 'READMOO', '讀墨', 
        'PCHOME', '蝦皮', 'LALAPORT', 'GLOBAL MALL', '環球',
        '富邦MOMO', 'MOMO購物', '無印良品', 'MUJI', '金典', '勤美',
        'CONVERSE', '大魯閣', '台灣菸酒', '連加', 'HOLA',
        'TSUTAYA', 'BURTON', 'J STREAM', 'K區',
        'WHSMITH', 'PIKZELS', 'CHANCHAO', '昇昌',
        'DOPE & DIRTY', 'THE COACH', 'SABINA',
        'DUFRY', '采盟', 'JAPANESE SOUVENIR',
        '新光三越',
    ],
    '生活': [
        '遠傳電信', '遠傳電', '電話費', '寶雅', '屈臣氏', '佑全', '三商藥局',
        '小北百貨', '全家福', '寶島眼鏡', '昇昌', '燦坤', '年費',
        'SALON', 'WORLDVAPESHOP',
        '歐萊德',
    ],
    '娛樂': [
        '威秀影城', '秀泰', 'GOOGLE*YOUTUBE', 'GOOGLE *YOUTUBE', 'GOOGLE*TV', 'LINE STO',
        'DECATHLON', '迪卡儂', '大有運動',
        'YASMIN NIGHT', 'CLOUD NINE',
    ],
}

SKIP_PATTERNS = ['CUBEAPP', 'RICHART', '上期帳單']
FOREIGN_FEE_PATTERNS = ['國外交易手續費', '國外交易服務費']
# 優步 defaults to Uber Eats (餐飲); only a taxi-fleet marker makes it a ride (交通)
UBER_RIDE_MARKERS = ['車隊', 'TAXI', '福爾摩沙', '小黃']


def normalize(text: str) -> str:
    """Full-width to half-width + uppercase, strip PUA chars."""
    result = unicodedata.normalize('NFKC', text)
    # Strip Private Use Area characters (U+E000-U+F8FF) that break substring matching
    result = ''.join(c for c in result if not ('\uE000' <= c <= '\uF8FF'))
    return result.upper().strip()


def classify(desc: str) -> str:
    """Classify a transaction description into a category."""
    norm = normalize(desc)
    for pat in FOREIGN_FEE_PATTERNS:
        if pat in norm:
            return '國外手續費'
    # Uber/優步: food-delivery by default; ride-hailing only when a taxi-fleet
    # marker is present (優步 is almost always Uber Eats — Ray 2026-07-06).
    if '優步' in norm:
        return '交通' if any(m in norm for m in UBER_RIDE_MARKERS) else '餐飲'
    if 'UBER *EATS' in norm or 'UBEREATS' in norm:
        return '餐飲'
    for cat, keywords in EXPENSE_CATEGORIES.items():
        for kw in keywords:
            if kw in norm:
                return cat
    return '其他'


def should_skip(desc: str) -> bool:
    """Check if this row should be skipped."""
    norm = normalize(desc)
    return any(pat in norm for pat in SKIP_PATTERNS)


def roc_to_ad(roc_date: str) -> str:
    """Convert ROC date (115/03/17) to AD date (2026/03/17)."""
    parts = roc_date.strip().split('/')
    if len(parts) == 3:
        year = int(parts[0]) + 1911
        return f"{year}/{parts[1]}/{parts[2]}"
    return roc_date


# ==================== HTML PARSING ====================

def parse_taishin_html(html_content: str) -> list[dict]:
    """Parse Taishin credit card statement HTML (responsive div layout).

    Page structure:
      div.table → div.rows (header)
      div.table → div.rows (card section header, e.g. "Richart卡...")
      div.table → div.rows → span.cell × 8 (transaction data)

    Cell order in data rows:
      [0] desc  [1] date(ROC)  [2] amount(NTD)  [3] posting_date
      [4] fx_date  [5] location  [6] currency  [7] fx_amount
    """
    soup = BeautifulSoup(html_content, 'lxml')
    transactions = []

    # Find all div.table containers
    table_divs = soup.find_all('div', class_='table')

    for td in table_divs:
        rows = td.find_all('div', class_='rows')

        for row in rows:
            cells = row.find_all('span', class_='cell')

            # Skip non-data rows (headers, card section names, etc.)
            if len(cells) < 3:
                continue

            desc_text = cells[0].get_text(strip=True)
            date_text = cells[1].get_text(strip=True)
            amount_text = cells[2].get_text(strip=True)

            # Validate ROC date format (11x/MM/DD)
            if not re.match(r'\d{2,3}/\d{2}/\d{2}', date_text):
                continue

            # Parse amount (NTD)
            amount_clean = amount_text.replace(',', '').replace(' ', '').replace('−', '-').strip()
            try:
                amount = float(amount_clean)
            except ValueError:
                continue

            if amount == 0:
                continue

            # Normalize and classify
            norm_desc = normalize(desc_text)

            if should_skip(norm_desc):
                continue

            # Convert ROC → AD date
            ad_date = roc_to_ad(date_text)
            parts = ad_date.split('/')
            month_key = f"{parts[0]}/{parts[1]}"

            category = classify(desc_text)

            transactions.append({
                'date': ad_date,
                'desc': norm_desc,
                'amount': amount,
                'category': category,
                'month': month_key,
            })

    print(f"  Parsed {len(transactions)} transactions from HTML")
    return transactions


# ==================== GMAIL URL DOWNLOAD ====================

def download_taishin_url_from_gmail() -> str:
    """Use gws CLI to find latest Taishin statement email and extract the link URL."""
    print("  Searching Gmail for latest Taishin statement...")

    # 1) Search latest Taishin CREDIT-CARD statement email.
    # The same sender (webmaster@bhurecv) also sends "綜合對帳單" (a bank-account
    # statement delivered as an encrypted PDF with NO OnlineBill link). Without the
    # subject filter, maxResults:1 grabs whichever arrived last and may pick the
    # bank statement, breaking OnlineBill extraction. "信用卡行動帳單" is the credit
    # card statement, which carries the OnlineBill.aspx link this flow needs.
    result = subprocess.run(
        ['gws', 'gmail', 'users', 'messages', 'list', '--params', json.dumps({
            'userId': 'me',
            'q': 'from:webmaster@bhurecv.taishinbank.com.tw subject:信用卡行動帳單',
            'maxResults': 1,
        })],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gws search failed: {result.stderr}")

    data = json.loads(result.stdout)
    # gws can exit 0 yet return an API error payload (e.g. expired OAuth token).
    # Surface it explicitly instead of the misleading "no email found" below.
    if isinstance(data, dict) and 'error' in data:
        raise RuntimeError(f"gws API error: {data['error'].get('message', data['error'])}")
    messages = data.get('messages', [])
    if not messages:
        raise RuntimeError("No Taishin statement email found in Gmail")

    msg_id = messages[0]['id']
    print(f"  Found message: {msg_id}")

    # 2) Fetch full message body
    result = subprocess.run(
        ['gws', 'gmail', 'users', 'messages', 'get', '--params', json.dumps({
            'userId': 'me', 'id': msg_id, 'format': 'full',
        })],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gws get failed: {result.stderr}")
    msg = json.loads(result.stdout)

    headers = msg.get('payload', {}).get('headers', [])
    subject = next((h['value'] for h in headers if h['name'] == 'Subject'), 'unknown')
    print(f"  Subject: {subject}")

    # 3) Walk MIME tree, collect every body part as text
    def collect_bodies(part: dict) -> list[str]:
        chunks: list[str] = []
        body_data = part.get('body', {}).get('data', '')
        if body_data:
            try:
                decoded = base64.urlsafe_b64decode(body_data + '==').decode('utf-8', errors='replace')
                chunks.append(decoded)
            except Exception:
                pass
        for sub in part.get('parts', []):
            chunks.extend(collect_bodies(sub))
        return chunks

    bodies = collect_bodies(msg.get('payload', {}))
    if not bodies:
        raise RuntimeError("No readable body in Taishin email")

    full_text = '\n'.join(bodies)

    # 4) Extract the statement link — must be the OnlineBill.aspx URL.
    # The email also contains header/banner images on bhurecv.taishinbank.com.tw,
    # so a plain "taishin" substring match grabs a header.jpg and the login page
    # never loads. Match the actual bill endpoint and pick the longest variant
    # (the plain-text part line-wraps it; the HTML href has the full query string).
    urls = re.findall(r'https://[^\s"\'<>]+', full_text)
    candidates = [u for u in urls if 'onlinebill.aspx' in u.lower()]
    if not candidates:
        preview = full_text[:300].replace('\n', ' ')
        raise RuntimeError(f"No Taishin OnlineBill URL found in email body ({len(urls)} URLs total). Preview: {preview}")

    target_url = max(candidates, key=len).replace('&amp;', '&').rstrip('.,)>')
    print(f"  URL: {target_url[:90]}...")
    return target_url


# ==================== PLAYWRIGHT SCRAPING ====================

def scrape_taishin_statement(url: str) -> str:
    """Use Playwright (real Chrome) to login and scrape the statement.

    Key: must use channel='chrome' — Taishin blocks Playwright's bundled Chromium.
    Captcha: screenshot the captcha image → Claude Vision API reads the 5 digits.
    Retry up to MAX_ATTEMPTS times if captcha OCR fails.
    """
    from playwright.sync_api import sync_playwright

    # Taishin OnlineBill login password (#pdf_auto_no). Since the 2024-12 (民國113/12)
    # statement, natural persons use: last 2 digits of national ID + birthday MMDD = 6
    # digits (e.g. ID A22****13, born Aug 3 → "130803"). NOT the full ID. Set this
    # 6-digit value in .env as TAISHIN_BILL_PASSWORD.
    password = os.environ.get('TAISHIN_BILL_PASSWORD', '')
    if not password:
        print("ERROR: TAISHIN_BILL_PASSWORD not set in .env (need 身分證後2碼+生日MMDD = 6 digits)")
        sys.exit(1)

    anthropic_key = os.environ.get('ANTHROPIC_API_KEY', '')
    if not anthropic_key:
        print("ERROR: ANTHROPIC_API_KEY not set in .env")
        sys.exit(1)

    MAX_ATTEMPTS = 8
    import time

    with sync_playwright() as p:
        # Must use real Chrome — Taishin blocks Chromium AND headless automation.
        # headless=False is required: Taishin's login returns "認證失敗" for headless
        # sessions even with a correct password + captcha (verified 2026-05-20).
        browser = p.chromium.launch(channel='chrome', headless=False)
        context = browser.new_context(
            viewport={'width': 1280, 'height': 900},
            # 3x DPI so the small captcha element screenshots at high resolution —
            # Claude Vision misreads the low-res ~150x40px default badly (5/5 fails
            # observed 2026-05-20), sharp 3x screenshots read reliably.
            device_scale_factor=3,
            user_agent=(
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/131.0.0.0 Safari/537.36'
            ),
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )
        page = context.new_page()

        for attempt in range(1, MAX_ATTEMPTS + 1):
            print(f"  Login attempt {attempt}/{MAX_ATTEMPTS}...")

            if attempt == 1:
                page.goto(url, wait_until='networkidle', timeout=30000)
            else:
                page.reload(wait_until='networkidle')
            time.sleep(2)

            # Screenshot captcha image element
            captcha_el = page.query_selector('img[src*="CaptchaImage"]')
            if not captcha_el:
                print("  ERROR: Captcha image not found")
                continue

            cap_path = f'/tmp/taishin_cap_{attempt}.png'
            captcha_el.screenshot(path=cap_path)
            captcha = read_captcha_vision(cap_path, anthropic_key)
            print(f"  Captcha: {captcha}")

            if len(captcha) != 5:
                print(f"  Bad captcha length ({len(captcha)}), retrying...")
                continue

            # Real keystrokes, NOT fill(). Taishin rejects programmatic value-set:
            # verified 2026-05-20 that manual typing in the very same automated
            # browser logs in, but page.fill() (which sets .value + only an input
            # event) yields 認證失敗 even with a correct password + captcha. type()
            # fires keydown/keypress/keyup/input per char so the form's anti-bot
            # accepts the input.
            page.click('#pdf_auto_no')
            page.type('#pdf_auto_no', password, delay=120)
            page.click('#txtVcode')
            page.type('#txtVcode', captcha, delay=120)
            time.sleep(0.3)
            page.click('#btnView')
            time.sleep(4)

            # Check result. A wrong password lands on a page reading "登入密碼錯誤"
            # while a wrong captcha reads "認證失敗". Bail immediately on a password
            # error (retrying with the same password just risks a lockout); only the
            # captcha case is worth retrying. The page also has no transaction table,
            # so without this check the old code treated the error page as success
            # and silently parsed 0 transactions.
            body_text = page.inner_text('body')
            if '密碼錯誤' in body_text:
                print("  登入密碼錯誤 — wrong password, aborting (check TAISHIN_BILL_PASSWORD"
                      " = 身分證後2碼+生日MMDD, 6 digits)")
                browser.close()
                sys.exit(1)
            if '認證失敗' in body_text:
                print("  認證失敗 (captcha misread?), retrying...")
                continue

            # Success
            print("  Login successful!")
            page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
            time.sleep(1)

            page_html = page.content()

            # Archive the HTML
            save_path = ARCHIVE_DIR / f'taishin_web_{get_current_bill_month()}.html'
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_text(page_html, encoding='utf-8')
            print(f"  Archived HTML to {save_path}")

            browser.close()
            return page_html

        # All attempts failed
        print(f"  ERROR: Failed after {MAX_ATTEMPTS} attempts")
        browser.close()
        sys.exit(1)


def read_captcha_vision(screenshot_path: str, api_key: str) -> str:
    """Use Claude Vision API to read captcha from cropped image."""
    import anthropic

    with open(screenshot_path, 'rb') as f:
        img_data = base64.b64encode(f.read()).decode('utf-8')

    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model='claude-haiku-4-5-20251001',
        max_tokens=50,
        messages=[{
            'role': 'user',
            'content': [
                {
                    'type': 'image',
                    'source': {
                        'type': 'base64',
                        'media_type': 'image/png',
                        'data': img_data,
                    },
                },
                {
                    'type': 'text',
                    'text': (
                        'Read the CAPTCHA digits in this image. '
                        'There are EXACTLY 5 digits. Return ONLY the 5 digits.'
                    ),
                },
            ],
        }],
    )

    digits = re.findall(r'\d', response.content[0].text.strip())
    return ''.join(digits[:5])


# ==================== DATA MERGE ====================

def load_existing_transactions() -> list[dict]:
    """Load existing transactions from JSON."""
    if TRANSACTIONS_FILE.exists():
        return json.loads(TRANSACTIONS_FILE.read_text(encoding='utf-8'))
    return []


def merge_transactions(existing: list[dict], new_txns: list[dict]) -> list[dict]:
    """Merge new transactions into existing, avoiding duplicates."""
    # Detect and remove pre-existing duplicates first
    seen: dict[str, int] = {}
    pre_dupes = 0
    clean_existing = []
    for t in existing:
        key = f"{t['date']}|{t['desc']}|{t['amount']}"
        if key in seen:
            pre_dupes += 1
        else:
            seen[key] = len(clean_existing)
            clean_existing.append(t)

    if pre_dupes > 0:
        print(f"  ⚠️ Found {pre_dupes} pre-existing duplicates in JSON — removed")
        send_tg_alert(f"⚠️ 信用卡 JSON 發現 {pre_dupes} 筆重複資料，已自動清除")
    existing = clean_existing

    existing_keys = set(seen.keys())
    added = 0
    for t in new_txns:
        key = f"{t['date']}|{t['desc']}|{t['amount']}"
        if key not in existing_keys:
            existing.append({**t, 'card': 'taishin'})  # ingest_realtime_expense relies on this
            existing_keys.add(key)
            added += 1

    print(f"  Merged: {added} new transactions added ({len(new_txns)} total in batch)")

    # Sort by date
    existing.sort(key=lambda x: x['date'])
    return existing


def save_transactions(transactions: list[dict]):
    """Save transactions to JSON file."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TRANSACTIONS_FILE.write_text(
        json.dumps(transactions, ensure_ascii=False, indent=2),
        encoding='utf-8'
    )
    print(f"  Saved {len(transactions)} transactions to {TRANSACTIONS_FILE}")


def regenerate_data_js(transactions: list[dict]):
    """Regenerate PRELOAD_EXPENSE_MONTHLY in data.js."""
    # Aggregate by month
    monthly = defaultdict(lambda: {'total': 0, 'count': 0, 'categories': defaultdict(int)})

    for txn in transactions:
        if txn['amount'] <= 0:
            continue
        m = monthly[txn['month']]
        m['total'] += txn['amount']
        m['count'] += 1
        m['categories'][txn['category']] += txn['amount']

    # Build JS string
    sorted_months = sorted(monthly.keys())
    lines = ['const PRELOAD_EXPENSE_MONTHLY = [']
    for month in sorted_months:
        m = monthly[month]
        cats = sorted(m['categories'].items(), key=lambda x: -x[1])
        cat_str = ', '.join(f"'{c}': {int(round(a))}" for c, a in cats)
        lines.append(
            f"    {{ month: '{month}', total: {int(round(m['total']))}, "
            f"count: {m['count']}, categories: {{ {cat_str} }} }},"
        )
    lines.append('];')
    new_block = '\n'.join(lines)

    # Replace in data.js
    content = DATA_JS_FILE.read_text(encoding='utf-8')

    # Find and replace the PRELOAD_EXPENSE_MONTHLY block
    pattern = r'const PRELOAD_EXPENSE_MONTHLY = \[.*?\];'
    if re.search(pattern, content, re.DOTALL):
        content = re.sub(pattern, new_block, content, flags=re.DOTALL)
    else:
        # Append if not found
        content += '\n\n' + new_block + '\n'

    DATA_JS_FILE.write_text(content, encoding='utf-8')
    print(f"  Updated PRELOAD_EXPENSE_MONTHLY in {DATA_JS_FILE}")

    # Print summary
    print("\n  Monthly Summary:")
    for month in sorted_months:
        m = monthly[month]
        print(f"    {month}: NT${m['total']:,.0f} ({m['count']} txns)")


# ==================== TG ALERT ====================

def send_tg_alert(message: str):
    """Send an alert to Telegram when anomalies are detected."""
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    chat_id = os.environ.get('TELEGRAM_CHAT_ID', '')
    if not token or not chat_id:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={'chat_id': chat_id, 'parse_mode': 'Markdown', 'text': message},
            timeout=10,
        )
    except Exception:
        pass


# ==================== NOTION SYNC ====================

NOTION_EXPENSE_DB = '69291a3a-230f-4483-811f-8072dae1b31c'
NOTION_API = 'https://api.notion.com/v1'
NOTION_VERSION = '2022-06-28'

# Map script categories → Notion column names
CATEGORY_TO_NOTION = {
    'Prop Firm': 'Prop Firm',
    '事業': '事業',
    'AI/SaaS': 'AI/SaaS',
    'Apple': 'Apple',
    '交通': '交通',
    '餐飲': '餐飲',
    '旅行': '旅行',
    '保險': '保險',
    '健身': '健身',
    '投資自己': '投資自己',
    '購物': '購物',
    '生活': '生活',
    '娛樂': '娛樂',
    '國外手續費': '國外手續費',
    '其他': '其他',
}


def sync_to_notion(all_transactions: list[dict]) -> int:
    """Sync monthly expense aggregates to Notion DB.

    Notion DB schema: 月份(title), 總支出, 筆數, + one column per category.
    Creates new month rows or updates existing ones.
    Returns number of rows created/updated.
    """
    token = os.environ.get('NOTION_TOKEN', '')
    if not token:
        print("  Notion sync skipped (no NOTION_TOKEN)")
        return 0

    headers = {
        'Authorization': f'Bearer {token}',
        'Content-Type': 'application/json',
        'Notion-Version': NOTION_VERSION,
    }

    # Aggregate all transactions by month
    monthly = defaultdict(lambda: {'total': 0, 'count': 0, 'categories': defaultdict(int)})
    for t in all_transactions:
        if t['amount'] <= 0:
            continue
        m = monthly[t['month']]
        m['total'] += t['amount']
        m['count'] += 1
        m['categories'][t['category']] += t['amount']

    # Query existing Notion rows to find page IDs for update
    existing_pages = {}  # month → page_id
    cursor = None
    while True:
        body = {'page_size': 100}
        if cursor:
            body['start_cursor'] = cursor
        resp = requests.post(
            f'{NOTION_API}/databases/{NOTION_EXPENSE_DB}/query',
            headers=headers, json=body,
        )
        if not resp.ok:
            print(f"  Notion query error: {resp.status_code} {resp.text[:100]}")
            return 0

        data = resp.json()
        for page in data.get('results', []):
            props = page['properties']
            title_arr = props.get('月份', {}).get('title', [])
            month_text = title_arr[0].get('plain_text', '') if title_arr else ''
            if month_text:
                existing_pages[month_text] = page['id']

        cursor = data.get('next_cursor')
        if not cursor:
            break

    print(f"  Notion: {len(existing_pages)} existing month rows")

    changed = 0
    for month_key in sorted(monthly.keys()):
        m = monthly[month_key]

        # Build properties
        props = {
            '總支出': {'number': int(round(m['total']))},
            '筆數': {'number': m['count']},
        }
        # Add each category column
        for script_cat, notion_col in CATEGORY_TO_NOTION.items():
            val = int(round(m['categories'].get(script_cat, 0)))
            props[notion_col] = {'number': val if val > 0 else 0}

        if month_key in existing_pages:
            # Update existing row
            page_id = existing_pages[month_key]
            resp = requests.patch(
                f'{NOTION_API}/pages/{page_id}',
                headers=headers,
                json={'properties': props},
            )
            if resp.ok:
                changed += 1
            else:
                print(f"  Notion update error ({month_key}): {resp.status_code}")
        else:
            # Create new row
            props['月份'] = {'title': [{'text': {'content': month_key}}]}
            resp = requests.post(
                f'{NOTION_API}/pages',
                headers=headers,
                json={'parent': {'database_id': NOTION_EXPENSE_DB}, 'properties': props},
            )
            if resp.ok:
                changed += 1
                print(f"  Notion: created new row for {month_key}")
            else:
                print(f"  Notion create error ({month_key}): {resp.status_code}")

    print(f"  Notion: {changed} monthly rows created/updated")

    # Also sync individual transactions to 刷卡明細 DB
    detail_count = sync_transactions_to_notion(all_transactions, headers)
    return changed + detail_count


NOTION_DETAIL_DB = 'ca2878aa-4fa1-473a-8776-f4d8f9d16d59'


def sync_transactions_to_notion(transactions: list[dict], headers: dict) -> int:
    """Sync individual transactions to Notion 刷卡明細 DB.

    Schema: 描述(title), 分類(select), 日期(date), 月份(rich_text), 金額(number)
    Deduplicates by checking existing entries for the same months.
    """
    # Provisional Cathay rows are excluded: the Cathay statement writes them later
    # under different descriptions, which would double them in Notion.
    positive = [t for t in transactions
                if t['amount'] > 0 and t.get('card') != 'realtime-provisional']
    months = set(t['month'] for t in positive)

    # Query existing entries for dedup
    existing_keys = set()
    for month in months:
        cursor = None
        while True:
            body = {
                'filter': {'property': '月份', 'rich_text': {'equals': month}},
                'page_size': 100,
            }
            if cursor:
                body['start_cursor'] = cursor

            resp = requests.post(
                f'{NOTION_API}/databases/{NOTION_DETAIL_DB}/query',
                headers=headers, json=body,
            )
            if not resp.ok:
                print(f"  Notion detail query error: {resp.status_code}")
                return 0

            data = resp.json()
            for page in data.get('results', []):
                props = page['properties']
                desc_arr = props.get('描述', {}).get('title', [])
                desc = desc_arr[0].get('plain_text', '') if desc_arr else ''
                amount = props.get('金額', {}).get('number', 0) or 0
                date_obj = props.get('日期', {}).get('date') or {}
                date_str = date_obj.get('start', '')
                # Normalize amount to int so 635 (Notion int) == 635.0 (JSON float)
                existing_keys.add(f"{date_str}|{desc}|{int(round(amount))}")

            cursor = data.get('next_cursor')
            if not cursor:
                break

    print(f"  Notion detail: {len(existing_keys)} existing transactions")

    # Create missing transactions
    created = 0
    for t in positive:
        notion_date = t['date'].replace('/', '-')
        key = f"{notion_date}|{t['desc']}|{int(round(t['amount']))}"
        if key in existing_keys:
            continue

        resp = requests.post(
            f'{NOTION_API}/pages', headers=headers,
            json={
                'parent': {'database_id': NOTION_DETAIL_DB},
                'properties': {
                    '描述': {'title': [{'text': {'content': t['desc']}}]},
                    '分類': {'select': {'name': t['category']}},
                    '日期': {'date': {'start': notion_date}},
                    '月份': {'rich_text': [{'text': {'content': t['month']}}]},
                    '金額': {'number': int(round(t['amount']))},
                },
            },
        )
        if resp.ok:
            created += 1
        else:
            err = resp.json().get('message', '')[:60]
            print(f"  Notion detail create error: {err}")
            continue

    print(f"  Notion detail: {created} new transactions created")
    return created


# ==================== TELEGRAM ====================

def send_telegram(message: str):
    """Send Telegram notification."""
    bot_token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    chat_id = os.environ.get('TELEGRAM_CHAT_ID', '')

    if not bot_token or not chat_id:
        print("  TG notification skipped (no token/chat_id)")
        return

    url = f'https://api.telegram.org/bot{bot_token}/sendMessage'
    resp = requests.post(url, data={
        'chat_id': chat_id,
        'parse_mode': 'Markdown',
        'text': message,
    })

    if resp.ok:
        print("  TG notification sent")
    else:
        print(f"  TG notification failed: {resp.text}")


# ==================== HELPERS ====================

def get_current_bill_month() -> str:
    """Get current bill month string (e.g., '202604')."""
    from datetime import datetime
    now = datetime.now()
    return now.strftime('%Y%m')


def build_summary(new_txns: list[dict]) -> str:
    """Build a summary message for TG notification."""
    if not new_txns:
        return "台新帳單同步完成，但沒有新交易。"

    total = sum(t['amount'] for t in new_txns if t['amount'] > 0)
    count = len([t for t in new_txns if t['amount'] > 0])
    months = set(t['month'] for t in new_txns)

    # Top categories
    cat_totals = defaultdict(float)
    for t in new_txns:
        if t['amount'] > 0:
            cat_totals[t['category']] += t['amount']
    top_cats = sorted(cat_totals.items(), key=lambda x: -x[1])[:5]
    cat_lines = '\n'.join(f"  {c}: NT${int(a):,}" for c, a in top_cats)

    return (
        f"💳 *台新帳單同步完成*\n\n"
        f"月份: {', '.join(sorted(months))}\n"
        f"筆數: {count} 筆\n"
        f"總額: NT${int(total):,}\n\n"
        f"*Top 5 分類:*\n{cat_lines}"
    )


# ==================== MAIN ====================

def main():
    parser = argparse.ArgumentParser(description='Sync Taishin credit card statement')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--html', type=str, help='Path to saved statement HTML file')
    group.add_argument('--url', type=str, help='Statement URL (will use Playwright)')
    group.add_argument('--auto', action='store_true', help='Auto-detect from Gmail')
    args = parser.parse_args()

    print("=" * 60)
    print("Taishin Credit Card Statement Sync")
    print("=" * 60)

    # Step 1: Get HTML content
    if args.html:
        print(f"\n[1/4] Reading HTML from file: {args.html}")
        html_content = Path(args.html).read_text(encoding='utf-8')

    elif args.url:
        print(f"\n[1/4] Scraping statement from URL...")
        html_content = scrape_taishin_statement(args.url)

    elif args.auto:
        print("\n[1/4] Auto mode: searching Gmail for latest statement...")
        try:
            statement_url = download_taishin_url_from_gmail()
        except Exception as exc:
            err = f"Taishin auto Gmail lookup failed: {exc}"
            print(f"  ERROR: {err}")
            send_telegram(f"⚠️ 台新帳單自動同步失敗\n\n{err}")
            sys.exit(1)
        html_content = scrape_taishin_statement(statement_url)

    # Step 2: Parse transactions
    print("\n[2/4] Parsing transaction table...")
    new_txns = parse_taishin_html(html_content)

    if not new_txns:
        print("  No transactions found in HTML!")
        print("  This might mean the HTML structure has changed.")
        print("  Check the HTML file manually.")
        sys.exit(1)

    # Filter positive amounts only for reporting
    positive_txns = [t for t in new_txns if t['amount'] > 0]
    negative_txns = [t for t in new_txns if t['amount'] < 0]
    print(f"  Positive: {len(positive_txns)}, Negative/refund: {len(negative_txns)}")

    # Step 3: Merge with existing data
    print("\n[3/5] Merging with existing transactions...")
    existing = load_existing_transactions()
    print(f"  Existing: {len(existing)} transactions")

    merged = merge_transactions(existing, new_txns)
    save_transactions(merged)

    # Regenerate data.js
    # Only use positive amounts for the monthly aggregate
    positive_merged = [t for t in merged if t['amount'] > 0]
    regenerate_data_js(positive_merged)

    # Step 4: Sync to Notion (monthly aggregates)
    print("\n[4/5] Syncing to Notion expense database...")
    notion_created = sync_to_notion(merged)

    # Step 5: Notify
    print("\n[5/5] Sending notification...")
    summary = build_summary(new_txns)
    if notion_created > 0:
        summary += f"\n\n📝 Notion: {notion_created} 筆新增"
    print(f"\n{summary}")
    send_telegram(summary)

    print("\n" + "=" * 60)
    print("Done! Remember to: cd Project_RayOS && git add -A && git commit && git push")
    print("=" * 60)


if __name__ == '__main__':
    # Any non-zero exit or crash must alert — a silent failure once let the
    # expense tracker rot for ~2 months (env var wiped, no one saw the log).
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            send_tg_alert(
                "⚠️ *台新 expense sync 失敗*\n"
                f"exit code {e.code}\n"
                "log: ~/Library/Logs/taishin-expense.log\n"
                "常見原因：TAISHIN_BILL_PASSWORD 不見了(身分證後2碼+生日MMDD)、gws token 過期、驗證碼連錯"
            )
        raise
    except Exception as e:
        send_tg_alert(
            "⚠️ *台新 expense sync 失敗*\n"
            f"{type(e).__name__}: {str(e)[:300]}\n"
            "log: ~/Library/Logs/taishin-expense.log"
        )
        raise
