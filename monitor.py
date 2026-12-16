import argparse
import html
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_DIR = Path(__file__).resolve().parent
REQUEST_TIMEOUT = 30
MAX_KNOWN_IDS = 5000
SEND_DELAY_SECONDS = 0.6

SPECIAL_PATTERN = re.compile(r"(?:বিশেষ|special)", re.IGNORECASE)
BCS_PATTERN = re.compile(r"(?:বি\.?\s*সি\.?\s*এস|বিসিএস|b\.?c\.?s)", re.IGNORECASE)
OBJECT_ID_PATTERN = re.compile(r"(?:-|/)([0-9a-f]{24})(?:/)?$", re.IGNORECASE)


@dataclass(frozen=True)
class NoticeSource:
    """Configuration for a BPSC notice listing page."""

    name: str
    category_label: str
    url: str


EXAM_SOURCES = (
    NoticeSource(
        name="psc_exams_all",
        category_label="পরীক্ষা নোটিশ",
        url="https://bpsc.gov.bd/pages/psc-exams",
    ),
    NoticeSource(
        name="psc_exams_bcs",
        category_label="বিসিএস পরীক্ষা",
        url="https://bpsc.gov.bd/pages/psc-exams?filters=%7B%22exam_type%22%3A%20%22691995ee933eb65569ddc1ba%22%7D",
    ),
    NoticeSource(
        name="psc_exams_non_cadre",
        category_label="নন-ক্যাডার পরীক্ষা",
        url="https://bpsc.gov.bd/pages/psc-exams?filters=%7B%22exam_type%22%3A%20%22691995ee933eb65569ddc1bb%22%7D",
    ),
    NoticeSource(
        name="psc_exams_departmental",
        category_label="বিভাগীয় পরীক্ষা",
        url="https://bpsc.gov.bd/pages/psc-exams?filters=%7B%22exam_type%22%3A%20%22691995ee933eb65569ddc1bc%22%7D",
    ),
    NoticeSource(
        name="psc_exams_senior_scale",
        category_label="সিনিয়র স্কেল পরীক্ষা",
        url="https://bpsc.gov.bd/pages/psc-exams?filters=%7B%22exam_type%22%3A%20%22691995ee933eb65569ddc1bd%22%7D",
    ),
)

NOTICE_SOURCE = NoticeSource(
    name="notices",
    category_label="সাধারণ নোটিশ",
    url="https://bpsc.gov.bd/pages/notices",
)

CIRCULAR_SOURCE = NoticeSource(
    name="notification_circulars",
    category_label="প্রজ্ঞাপন/পরিপত্র",
    url="https://bpsc.gov.bd/pages/notification-circulars",
)


def is_truthy(value: str | None, default: bool = False) -> bool:
    """Parse common boolean environment variable values."""
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE lines from .env without overriding existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def encode_url(raw_url: str) -> str:
    """Percent-encode non-ASCII path segments so Telegram links work reliably."""
    parts = urlsplit(raw_url.strip())
    encoded_path = quote(unquote(parts.path), safe="/%:@")
    return urlunsplit((parts.scheme, parts.netloc, encoded_path, parts.query, parts.fragment))


def extract_notice_id(detail_url: str, fallback_url: str) -> str:
    """Derive a stable notice identifier from BPSC's trailing 24-hex ObjectID or URL."""
    for candidate in (detail_url, fallback_url):
        if not candidate:
            continue
        path = unquote(urlsplit(candidate).path).rstrip("/")
        match = OBJECT_ID_PATTERN.search(path)
        if match:
            return f"bpsc:{match.group(1).lower()}"
    return detail_url or fallback_url


def build_session() -> requests.Session:
    """Create an HTTP session with retry handling for transient GET errors."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (compatible; BPSCNoticeMonitor/2.0)",
    })
    return session


def _resolve_column_indices(header_cells: list[str]) -> dict[str, int]:
    """Map semantic table fields to column indices using BPSC Bengali headers."""
    indices: dict[str, int] = {}
    for idx, label in enumerate(header_cells):
        text = label.strip().lower()
        if "শিরোনাম" in text or "title" in text:
            indices.setdefault("title", idx)
        elif any(k in text for k in ("পিডিএফ", "ফাইল", "সংযুক্তি", "attachment", "file")):
            indices.setdefault("files", idx)
        elif "ধরণ" in text or "type" in text:
            indices.setdefault("category", idx)
        elif "তারিখ" in text or "date" in text:
            indices.setdefault("published", idx)
        elif "কার্যকলাপ" in text or "action" in text:
            indices.setdefault("detail", idx)
    return indices


def parse_notices_html(html_text: str, source: NoticeSource, special_only: bool = False) -> list[dict]:
    """Parse notices from a BPSC HTML listing page into normalized dictionaries."""
    soup = BeautifulSoup(html_text, "html.parser")
    items: list[dict] = []

    for table in soup.select("table"):
        rows = table.select("tr")
        if not rows:
            continue

        first_cells = [
            " ".join(cell.stripped_strings)
            for cell in rows[0].find_all(["td", "th"], recursive=False)
        ]
        col_map = _resolve_column_indices(first_cells)
        has_header = "title" in col_map
        data_rows = rows[1:] if has_header else rows

        title_idx = col_map.get("title", 1)
        files_idx = col_map.get("files", 2)
        category_idx = col_map.get("category")
        published_idx = col_map.get("published", 4)
        detail_idx = col_map.get("detail")

        for row in data_rows:
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) <= title_idx:
                continue

            title = " ".join(cells[title_idx].stripped_strings)
            if not title or title == "শিরোনাম":
                continue

            if special_only and not (SPECIAL_PATTERN.search(title) and BCS_PATTERN.search(title)):
                continue

            pdf_urls: list[str] = []
            if files_idx is not None and files_idx < len(cells):
                for anchor in cells[files_idx].find_all("a", href=True):
                    resolved = encode_url(urljoin(source.url, anchor["href"]))
                    if resolved not in pdf_urls:
                        pdf_urls.append(resolved)

            detail_url = ""
            if detail_idx is not None and detail_idx < len(cells):
                detail_anchor = cells[detail_idx].find("a", href=True)
                if detail_anchor:
                    detail_url = encode_url(urljoin(source.url, detail_anchor["href"]))

            if not detail_url:
                for anchor in row.find_all("a", href=True):
                    candidate = encode_url(urljoin(source.url, anchor["href"]))
                    if candidate.lower().endswith(".pdf"):
                        if candidate not in pdf_urls:
                            pdf_urls.append(candidate)
                    elif not detail_url:
                        detail_url = candidate

            if not detail_url and not pdf_urls:
                continue

            category = ""
            if category_idx is not None and category_idx < len(cells):
                category = " ".join(cells[category_idx].stripped_strings)
            if not category:
                category = source.category_label

            published = ""
            if published_idx is not None and published_idx < len(cells):
                published = " ".join(cells[published_idx].stripped_strings)

            notice_id = extract_notice_id(detail_url, pdf_urls[0] if pdf_urls else "")
            items.append({
                "id": notice_id,
                "title": title,
                "category": category,
                "published": published,
                "detail_url": detail_url,
                "pdf_urls": pdf_urls,
                "source": source.name,
            })

    return items


def get_sources(include_circulars: bool = True) -> list[NoticeSource]:
    """Return the active list of BPSC notice sources."""
    sources = list(EXAM_SOURCES) + [NOTICE_SOURCE]
    if include_circulars:
        sources.append(CIRCULAR_SOURCE)
    return sources


def fetch_all_items(
    session: requests.Session,
    sources: list[NoticeSource],
    special_only: bool = False,
) -> tuple[list[dict], int]:
    """Fetch notices from all configured BPSC pages and deduplicate by ID."""
    unique: dict[str, dict] = {}
    failed_sources = 0

    for source in sources:
        try:
            response = session.get(source.url, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            parsed = parse_notices_html(response.text, source, special_only=special_only)
            for item in parsed:
                existing = unique.get(item["id"])
                if existing is None:
                    unique[item["id"]] = item
                else:
                    # Prefer specific exam_type label and merge any extra PDFs.
                    if existing["category"] == "পরীক্ষা নোটিশ" and item["category"] != "পরীক্ষা নোটিশ":
                        existing["category"] = item["category"]
                    for pdf_url in item["pdf_urls"]:
                        if pdf_url not in existing["pdf_urls"]:
                            existing["pdf_urls"].append(pdf_url)
        except requests.RequestException as exc:
            failed_sources += 1
            print(f"Warning: failed to fetch {source.name} ({source.url}): {exc}", file=sys.stderr)

    return list(unique.values()), failed_sources


def format_telegram_message(item: dict, max_title_len: int = 1500) -> str:
    """Format a BPSC notice dictionary into an HTML-safe Telegram message or caption."""
    raw_title = item["title"]
    if len(raw_title) > max_title_len:
        raw_title = raw_title[: max_title_len - 3] + "..."
    title = html.escape(raw_title)
    category = html.escape(item.get("category") or "BPSC নোটিশ")
    published = html.escape(item.get("published") or "পেজে উল্লেখ নেই")

    lines = [
        "🔔 <b>নতুন BPSC আপডেট</b>",
        "",
        f"🏷️ <b>ধরণ:</b> {category}",
        f"📌 <b>শিরোনাম:</b> {title}",
        f"📅 <b>প্রকাশের তারিখ:</b> {published}",
        "",
    ]

    detail_url = item.get("detail_url")
    if detail_url:
        lines.append(f'🔗 <a href="{html.escape(detail_url, quote=True)}">বিস্তারিত নোটিশ দেখুন</a>')

    pdf_urls = item.get("pdf_urls") or []
    if len(pdf_urls) == 1:
        lines.append(f'📄 <a href="{html.escape(pdf_urls[0], quote=True)}">PDF ডাউনলোড করুন</a>')
    elif len(pdf_urls) > 1:
        for idx, pdf_url in enumerate(pdf_urls, start=1):
            lines.append(f'📄 <a href="{html.escape(pdf_url, quote=True)}">PDF ডাউনলোড ({idx})</a>')

    lines.extend(["", "<i>সূত্র: বাংলাদেশ সরকারী কর্ম কমিশন (bpsc.gov.bd)</i>"])
    return "\n".join(lines)


def _post_telegram(session: requests.Session, method: str, payload: dict, token: str) -> dict:
    """Call a Telegram Bot API POST method with 429 rate-limit retry handling."""
    endpoint = f"https://api.telegram.org/bot{token}/{method}"
    for attempt in range(4):
        response = session.post(endpoint, json=payload, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429 and attempt < 3:
            retry_after = 5
            try:
                retry_after = int(response.json().get("parameters", {}).get("retry_after", 5))
            except (ValueError, TypeError):
                pass
            time.sleep(min(max(retry_after, 1), 60))
            continue

        if not response.ok:
            raise requests.HTTPError(
                f"{response.status_code} {response.reason}: {response.text[:300]}",
                response=response,
            )
        result = response.json()
        if not result.get("ok"):
            raise RuntimeError(f"Telegram API error: {result}")
        return result
    raise RuntimeError(f"Telegram API {method} failed after retries")


def send_telegram(session: requests.Session, text: str, token: str, chat_id: str) -> None:
    """Send an HTML text message via the Telegram Bot API."""
    _post_telegram(
        session,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        token,
    )


def send_telegram_notice(session: requests.Session, item: dict, token: str, chat_id: str) -> str:
    """Send a BPSC notice with its attached PDF when possible, falling back to text."""
    pdf_urls = item.get("pdf_urls") or []
    if pdf_urls:
        try:
            _post_telegram(
                session,
                "sendDocument",
                {
                    "chat_id": chat_id,
                    "document": pdf_urls[0],
                    "caption": format_telegram_message(item, max_title_len=650),
                    "parse_mode": "HTML",
                },
                token,
            )
            return "document"
        except (requests.RequestException, RuntimeError) as exc:
            print(
                f"Warning: sendDocument failed for '{item['title'][:50]}' ({exc}); falling back to text alert.",
                file=sys.stderr,
            )

    send_telegram(session, format_telegram_message(item), token, chat_id)
    return "message"


def resolve_state_path() -> Path:
    """Resolve the state file path relative to the script directory when relative."""
    raw = os.environ.get("STATE_FILE", "").strip()
    if not raw:
        return BASE_DIR / "bpsc_state.json"
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else BASE_DIR / candidate


def load_known_ids(state_file: Path) -> list[str]:
    """Load previously recorded notice IDs from JSON state."""
    data = json.loads(state_file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("known_ids"), list):
        raise ValueError("State JSON must contain a 'known_ids' list")
    return [str(entry) for entry in data["known_ids"]]


def save_known_ids(state_file: Path, known_ids: list[str]) -> None:
    """Persist deduplicated notice IDs bounded to MAX_KNOWN_IDS."""
    deduped = list(dict.fromkeys(known_ids))
    if len(deduped) > MAX_KNOWN_IDS:
        deduped = deduped[-MAX_KNOWN_IDS:]
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps({"known_ids": deduped}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def run_monitor(
    dry_run: bool = False,
    init_baseline: bool = False,
    test_telegram: bool = False,
    send_existing: bool = False,
    skip_ids: set[str] | None = None,
) -> int:
    """Execute one BPSC notice check cycle or Telegram connectivity test."""
    session = build_session()

    if test_telegram:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID.", file=sys.stderr)
            return 1
        test_msg = (
            "✅ <b>BPSC Notice Monitor সংযোগ সফল হয়েছে!</b>\n\n"
            "এখন থেকে BPSC ওয়েবসাইটের নতুন নোটিশ ও ফলাফল প্রকাশিত হলে এখানে অটোমেটিক আপডেট পাঠানো হবে।"
        )
        send_telegram(session, test_msg, token, chat_id)
        print("Test message sent to Telegram successfully.")
        return 0

    special_only = is_truthy(os.environ.get("BPSC_SPECIAL_ONLY"), default=False)
    include_circulars = is_truthy(os.environ.get("BPSC_INCLUDE_CIRCULARS"), default=True)
    sources = get_sources(include_circulars=include_circulars)

    items, failed_sources = fetch_all_items(session, sources, special_only=special_only)
    if failed_sources == len(sources) or not items:
        print("Failed to fetch any BPSC notices; keeping existing state unchanged.", file=sys.stderr)
        return 2

    state_file = resolve_state_path()
    current_ids_chrono = [item["id"] for item in reversed(items)]

    if send_existing:
        excluded = skip_ids or set()
        to_send = [item for item in items if item["id"] not in excluded]
        if dry_run:
            print(f"[DRY RUN] Would backfill {len(to_send)} existing BPSC notices:")
            for item in reversed(to_send):
                print(f"  - [{item['category']}] {item['title']} ({item['published']})")
            return 0

        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variable.", file=sys.stderr)
            return 1

        existing_ids: list[str] = []
        if state_file.exists():
            try:
                existing_ids = load_known_ids(state_file)
            except (OSError, json.JSONDecodeError, ValueError):
                existing_ids = []

        delay = 1.8 if len(to_send) > 5 else SEND_DELAY_SECONDS
        sent_ids: list[str] = []
        try:
            for idx, item in enumerate(reversed(to_send)):
                if idx > 0:
                    time.sleep(delay)
                mode = send_telegram_notice(session, item, token, chat_id)
                sent_ids.append(item["id"])
                print(f"[{idx + 1}/{len(to_send)}] Sent ({mode}): {item['title']}")
        finally:
            if sent_ids:
                save_known_ids(state_file, existing_ids + sent_ids)
        return 0

    if init_baseline or not state_file.exists():
        if dry_run:
            print(f"[DRY RUN] Would initialize baseline with {len(items)} existing notices.")
            return 0
        existing_ids = []
        if state_file.exists():
            try:
                existing_ids = load_known_ids(state_file)
            except (OSError, json.JSONDecodeError, ValueError):
                existing_ids = []
        save_known_ids(state_file, existing_ids + current_ids_chrono)
        print(f"Baseline initialized with {len(items)} existing BPSC notices; no alert sent.")
        return 0

    try:
        known_ids = load_known_ids(state_file)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"State file is unreadable ({exc}); refusing to treat all notices as new.", file=sys.stderr)
        return 3

    known_set = set(known_ids)
    new_items = [item for item in items if item["id"] not in known_set]

    if not new_items:
        # Refresh currently visible IDs to the tail so active page-1 items never age out.
        refreshed = [kid for kid in known_ids if kid not in set(current_ids_chrono)] + current_ids_chrono
        if not dry_run:
            save_known_ids(state_file, refreshed)
        print(f"No new BPSC notices (checked {len(items)} active items).")
        return 0

    if dry_run:
        print(f"[DRY RUN] Found {len(new_items)} new BPSC notices:")
        for item in reversed(new_items):
            print(f"  - [{item['category']}] {item['title']} ({item['published']})")
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID environment variable.", file=sys.stderr)
        return 1

    sent_ids = []
    try:
        for idx, item in enumerate(reversed(new_items)):
            if idx > 0:
                time.sleep(SEND_DELAY_SECONDS)
            mode = send_telegram_notice(session, item, token, chat_id)
            sent_ids.append(item["id"])
            print(f"Alert sent ({mode}): {item['title']}")
    finally:
        # Persist any notices already delivered so partial runs never double-send.
        if sent_ids:
            allowed = known_set | set(sent_ids)
            active_tail = [cid for cid in current_ids_chrono if cid in allowed]
            active_tail_set = set(active_tail)
            updated = [kid for kid in known_ids if kid not in active_tail_set] + active_tail
            save_known_ids(state_file, updated)

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command line flags."""
    parser = argparse.ArgumentParser(description="Monitor BPSC website notices and send Telegram alerts.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print notices without sending or saving state.")
    parser.add_argument("--init-baseline", action="store_true", help="Record current notices to state without sending alerts.")
    parser.add_argument("--send-existing", action="store_true", help="Send all currently listed BPSC notices with PDFs.")
    parser.add_argument("--skip-id", action="append", default=[], help="Notice ID to exclude when using --send-existing.")
    parser.add_argument("--test-telegram", action="store_true", help="Send a test message to verify bot token and chat ID.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    load_dotenv(BASE_DIR / ".env")
    args = parse_args(argv)
    dry_run = args.dry_run or is_truthy(os.environ.get("DRY_RUN"), default=False)
    return run_monitor(
        dry_run=dry_run,
        init_baseline=args.init_baseline,
        test_telegram=args.test_telegram,
        send_existing=args.send_existing,
        skip_ids=set(args.skip_id),
    )


if __name__ == "__main__":
    sys.exit(main())
