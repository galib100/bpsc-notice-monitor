import json
from pathlib import Path
from unittest.mock import Mock

import monitor


SAMPLE_PSC_EXAMS_HTML = """
<table>
  <tr>
    <th>নং</th>
    <th>শিরোনাম</th>
    <th>পিডিএফ সংযুক্তি</th>
    <th>পরীক্ষার ধরণ</th>
    <th>প্রকাশের তারিখ</th>
    <th>কার্যকলাপ</th>
  </tr>
  <tr><td></td><td></td><td></td><td></td><td></td><td></td></tr>
  <tr>
    <td>১</td>
    <td>৫১ তম বি.সি.এস (বিশেষ) পরীক্ষা-২০২৬ সংক্রান্ত বিজ্ঞপ্তি</td>
    <td><a href="https://objectstorage.example.com/special.pdf"></a></td>
    <td>বিসিএস পরীক্ষা</td>
    <td>০৭-১২-২০২৬</td>
    <td><a href="/pages/psc-exams/৫১-তম-বিসিএস-বিশেষ-6b16837cba9964213101ea27">দেখুন</a></td>
  </tr>
  <tr>
    <td>২</td>
    <td>নন-ক্যাডার ১০ম গ্রেড ফলাফল</td>
    <td><a href="https://objectstorage.example.com/noncadre.pdf"></a></td>
    <td>নন-ক্যাডার পরীক্ষা</td>
    <td>১৩-১২-২০২৬</td>
    <td><a href="/pages/psc-exams/নন-ক্যাডার-6b1e7e77de32d1e6ffdb9b72">দেখুন</a></td>
  </tr>
</table>
"""

SAMPLE_NOTICES_HTML = """
<table>
  <tr>
    <th>নং</th>
    <th>শিরোনাম</th>
    <th>ফাইল সমূহ</th>
    <th>ইমেজ</th>
    <th>প্রকাশের তারিখ</th>
    <th>কার্যকলাপ</th>
  </tr>
  <tr>
    <td>১</td>
    <td>৫০ তম বিসিএস পরীক্ষার চূড়ান্ত ফলাফল &lt;test&gt;</td>
    <td><a href="https://objectstorage.example.com/50bcs.pdf"></a></td>
    <td></td>
    <td>১৫-১২-২০২৬</td>
    <td><a href="/pages/notices/৫০-তম-বিসিএস-ফলাফল-wihcno-6b211d3d8f60e276fe556b36">দেখুন</a></td>
  </tr>
</table>
"""

SAMPLE_CIRCULARS_HTML = """
<table>
  <tr>
    <th>নং</th>
    <th>শিরোনাম</th>
    <th>ট্যাগ</th>
    <th>স্মারক নম্বর</th>
    <th>ফাইল সমূহ</th>
    <th>প্রকাশের তারিখ</th>
    <th>কার্যকলাপ</th>
  </tr>
  <tr>
    <td>১</td>
    <td>সহকারী পরিচালক পদে নিয়োগের প্রজ্ঞাপন</td>
    <td></td>
    <td>৮০.০০.০০০০</td>
    <td><a href="https://objectstorage.example.com/ad.pdf"></a></td>
    <td>০৫-১১-২০২৬</td>
    <td><a href="/pages/notification-circulars/সহকারী-পরিচালক-6b02b16088a6e7617a0319bc">দেখুন</a></td>
  </tr>
</table>
"""


def test_parse_all_page_variants():
    exam_items = monitor.parse_notices_html(SAMPLE_PSC_EXAMS_HTML, monitor.EXAM_SOURCES[0])
    assert len(exam_items) == 2
    assert exam_items[0]["id"] == "bpsc:6b16837cba9964213101ea27"
    assert exam_items[0]["category"] == "বিসিএস পরীক্ষা"
    assert exam_items[0]["pdf_urls"] == ["https://objectstorage.example.com/special.pdf"]
    assert "%E0%A7%AB%E0%A7%A7" in exam_items[0]["detail_url"]

    notice_items = monitor.parse_notices_html(SAMPLE_NOTICES_HTML, monitor.NOTICE_SOURCE)
    assert len(notice_items) == 1
    assert notice_items[0]["id"] == "bpsc:6b211d3d8f60e276fe556b36"
    assert notice_items[0]["category"] == "সাধারণ নোটিশ"
    assert notice_items[0]["published"] == "১৫-১২-২০২৬"

    circular_items = monitor.parse_notices_html(SAMPLE_CIRCULARS_HTML, monitor.CIRCULAR_SOURCE)
    assert len(circular_items) == 1
    assert circular_items[0]["id"] == "bpsc:6b02b16088a6e7617a0319bc"
    assert circular_items[0]["category"] == "প্রজ্ঞাপন/পরিপত্র"
    assert circular_items[0]["published"] == "০৫-১১-২০২৬"


def test_special_only_filter():
    items = monitor.parse_notices_html(SAMPLE_PSC_EXAMS_HTML, monitor.EXAM_SOURCES[0], special_only=True)
    assert len(items) == 1
    assert "বিশেষ" in items[0]["title"]


def test_format_telegram_message_escapes_html():
    item = monitor.parse_notices_html(SAMPLE_NOTICES_HTML, monitor.NOTICE_SOURCE)[0]
    msg = monitor.format_telegram_message(item)
    assert "&lt;test&gt;" in msg
    assert "<b>ধরণ:</b> সাধারণ নোটিশ" in msg
    assert "বিস্তারিত নোটিশ দেখুন" in msg
    assert "PDF ডাউনলোড করুন" in msg


def test_baseline_and_incremental_state_preserves_history(tmp_path, monkeypatch):
    state_path = tmp_path / "bpsc_state.json"
    monkeypatch.setenv("STATE_FILE", str(state_path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")

    pages = {
        monitor.EXAM_SOURCES[0].url: SAMPLE_PSC_EXAMS_HTML,
        monitor.NOTICE_SOURCE.url: SAMPLE_NOTICES_HTML,
    }
    sources = [monitor.EXAM_SOURCES[0], monitor.NOTICE_SOURCE]
    monkeypatch.setattr(monitor, "get_sources", lambda include_circulars=True: sources)

    def fake_get(url, timeout=30):
        resp = Mock()
        resp.text = pages[url]
        resp.raise_for_status = Mock()
        return resp

    sent_calls = []

    def fake_post(url, json=None, timeout=30):
        sent_calls.append((url.rsplit("/", 1)[-1], json))
        resp = Mock()
        resp.status_code = 200
        resp.ok = True
        resp.json.return_value = {"ok": True}
        return resp

    session = Mock()
    session.get.side_effect = fake_get
    session.post.side_effect = fake_post
    monkeypatch.setattr(monitor, "build_session", lambda: session)

    # First run initializes baseline without sending Telegram alerts.
    assert monitor.run_monitor() == 0
    assert sent_calls == []
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(saved["known_ids"]) == 3

    # Old notice disappears from page 1 and a brand-new notice arrives.
    new_notice_html = """
    <table>
      <tr>
        <th>নং</th><th>শিরোনাম</th><th>ফাইল সমূহ</th><th>ইমেজ</th><th>প্রকাশের তারিখ</th><th>কার্যকলাপ</th>
      </tr>
      <tr>
        <td>১</td>
        <td>নতুন বিসিএস বিজ্ঞপ্তি</td>
        <td><a href="https://objectstorage.example.com/new.pdf"></a></td>
        <td></td>
        <td>১৬-১২-২০২৬</td>
        <td><a href="/pages/notices/new-notice-aaaaaaaaaaaaaaaaaaaaaaaa">দেখুন</a></td>
      </tr>
    </table>
    """
    pages[monitor.NOTICE_SOURCE.url] = new_notice_html

    assert monitor.run_monitor() == 0
    assert len(sent_calls) == 1
    method, payload = sent_calls[0]
    assert method == "sendDocument"
    assert payload["document"] == "https://objectstorage.example.com/new.pdf"
    assert "নতুন বিসিএস বিজ্ঞপ্তি" in payload["caption"]

    # Historical 50th BCS ID must still be retained in state even though it left page 1.
    updated = json.loads(state_path.read_text(encoding="utf-8"))
    assert "bpsc:6b211d3d8f60e276fe556b36" in updated["known_ids"]
    assert "bpsc:aaaaaaaaaaaaaaaaaaaaaaaa" in updated["known_ids"]


def test_send_document_falls_back_to_text_message():
    item = monitor.parse_notices_html(SAMPLE_NOTICES_HTML, monitor.NOTICE_SOURCE)[0]
    calls = []

    def fake_post(url, json=None, timeout=30):
        method = url.rsplit("/", 1)[-1]
        calls.append((method, json))
        resp = Mock()
        if method == "sendDocument":
            resp.status_code = 400
            resp.ok = False
            resp.reason = "Bad Request"
            resp.text = "Bad Request: failed to get HTTP URL content"
        else:
            resp.status_code = 200
            resp.ok = True
            resp.json.return_value = {"ok": True}
        return resp

    session = Mock()
    session.post.side_effect = fake_post

    mode = monitor.send_telegram_notice(session, item, "tok", "12345")
    assert mode == "message"
    assert [m for m, _ in calls] == ["sendDocument", "sendMessage"]
    assert "৫০ তম বিসিএস পরীক্ষার চূড়ান্ত ফলাফল" in calls[1][1]["text"]


def test_send_existing_respects_skip_ids(tmp_path, monkeypatch):
    state_path = tmp_path / "bpsc_state.json"
    monkeypatch.setenv("STATE_FILE", str(state_path))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    monkeypatch.setattr(monitor.time, "sleep", lambda _: None)

    sources = [monitor.NOTICE_SOURCE]
    monkeypatch.setattr(monitor, "get_sources", lambda include_circulars=True: sources)

    session = Mock()
    get_resp = Mock()
    get_resp.text = SAMPLE_NOTICES_HTML
    get_resp.raise_for_status = Mock()
    session.get.return_value = get_resp

    post_resp = Mock()
    post_resp.status_code = 200
    post_resp.ok = True
    post_resp.json.return_value = {"ok": True}
    session.post.return_value = post_resp
    monkeypatch.setattr(monitor, "build_session", lambda: session)

    assert monitor.run_monitor(send_existing=True, skip_ids={"bpsc:6b211d3d8f60e276fe556b36"}) == 0
    assert session.post.call_count == 0

    assert monitor.run_monitor(send_existing=True) == 0
    assert session.post.call_count == 1

