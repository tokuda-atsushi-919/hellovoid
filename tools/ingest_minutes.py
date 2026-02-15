#!/usr/bin/env python3
import argparse
import base64
import datetime as dt
import json
import re
import sys
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Iterable, Optional, List, Tuple
from urllib.parse import urljoin, urlparse, parse_qs

import requests

KOKKAI_ENDPOINT = "https://kokkai.ndl.go.jp/api/meeting"
GIKAI_BASE = "https://www.record.gikai.metro.tokyo.lg.jp/"
GIKAI_LIBRARY = "https://www.record.gikai.metro.tokyo.lg.jp/100000?Template=search-library"

USER_AGENT = "hellovoid-ingest/1.0"
MAX_RAW_BYTES = 1_000_000


@dataclass
class GikaiListLink:
    url: str
    term_start: dt.date
    term_end: dt.date


class AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Tuple[str, str]] = []
        self._current_href: Optional[str] = None
        self._current_text: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag.lower() != "a":
            return
        href = None
        for key, value in attrs:
            if key.lower() == "href":
                href = value
                break
        if href:
            self._current_href = href
            self._current_text = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a":
            return
        if self._current_href is not None:
            text = "".join(self._current_text).strip()
            self.links.append((self._current_href, text))
            self._current_href = None
            self._current_text = []

    def handle_data(self, data: str) -> None:
        if self._current_href is not None:
            self._current_text.append(data)


class GikaiDocParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.docname_parts: list[str] = []
        self.voice_parts: list[str] = []
        self._in_docname = False
        self._in_voice = False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if tag == "span" and _class_contains(attrs, "command__docname"):
            self._in_docname = True
        if tag == "p" and _class_contains(attrs, "voice__text"):
            self._in_voice = True
        if tag == "br" and self._in_voice:
            self.voice_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "span" and self._in_docname:
            self._in_docname = False
        if tag == "p" and self._in_voice:
            self._in_voice = False
            self.voice_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_docname:
            self.docname_parts.append(data)
        if self._in_voice:
            self.voice_parts.append(data)

    def docname(self) -> str:
        return "".join(self.docname_parts).strip()

    def voice_text(self) -> str:
        text = "".join(self.voice_parts)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def _class_contains(attrs: List[Tuple[str, Optional[str]]], needle: str) -> bool:
    for key, value in attrs:
        if key.lower() == "class" and value:
            return needle in value.split()
    return False


def _fetch(url: str, timeout: int) -> str:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def _parse_date(value: str) -> dt.date:
    return dt.datetime.strptime(value, "%Y-%m-%d").date()


def _overlaps(term_start: dt.date, term_end: dt.date, start: dt.date, end: dt.date) -> bool:
    return term_end >= start and term_start <= end


def _extract_gikai_list_links(html: str, start: dt.date, end: dt.date) -> list[GikaiListLink]:
    parser = AnchorParser()
    parser.feed(html)
    links: list[GikaiListLink] = []
    for href, _text in parser.links:
        if "Template=list" not in href:
            continue
        full = urljoin(GIKAI_BASE, href)
        parsed = urlparse(full)
        params = parse_qs(parsed.query)
        term_start = params.get("TermStart", [None])[0]
        term_end = params.get("TermEnd", [None])[0]
        if not term_start or not term_end:
            continue
        try:
            ts = _parse_date(term_start)
            te = _parse_date(term_end)
        except ValueError:
            continue
        if _overlaps(ts, te, start, end):
            links.append(GikaiListLink(url=full, term_start=ts, term_end=te))
    return links


def _extract_document_links(html: str) -> List[Tuple[str, str]]:
    parser = AnchorParser()
    parser.feed(html)
    doc_links: list[tuple[str, str]] = []
    for href, text in parser.links:
        if "Template=document" not in href:
            continue
        if "本文" not in text:
            continue
        full = urljoin(GIKAI_BASE, href)
        doc_links.append((full, text))
    return doc_links


def _extract_doc_id(url: str) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    doc_id = params.get("Id", [""])[0]
    if doc_id:
        return doc_id
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", url)


def iter_kokkai_docs(start: dt.date, end: dt.date, timeout: int, sleep_sec: float) -> Iterable[dict]:
    start_str = start.strftime("%Y-%m-%d")
    end_str = end.strftime("%Y-%m-%d")
    position = 1
    while True:
        params = {
            "from": start_str,
            "until": end_str,
            "recordPacking": "json",
            "maximumRecords": "10",
            "startRecord": str(position),
        }
        resp = requests.get(KOKKAI_ENDPOINT, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
        records = payload.get("meetingRecord", [])
        if not records:
            break
        for meeting in records:
            meeting_date = meeting.get("date")
            for speech in meeting.get("speechRecord", []) or []:
                speech_id = speech.get("speechID")
                speech_text = speech.get("speech")
                if not speech_id or not speech_text:
                    continue
                raw_bytes, truncated = _encode_raw_bytes(speech_text)
                doc = {
                    "id": f"kokkai-{speech_id}",
                    "structData": {
                        "source": "national_diet",
                        "meeting_date": meeting_date,
                        "name_of_house": meeting.get("nameOfHouse"),
                        "name_of_meeting": meeting.get("nameOfMeeting"),
                        "issue": meeting.get("issue"),
                        "speaker": speech.get("speaker"),
                        "speech_url": speech.get("speechURL"),
                        "content_truncated": truncated,
                    },
                    "content": {
                        "mimeType": "text/plain",
                        "rawBytes": raw_bytes,
                    },
                }
                yield doc
        next_pos = payload.get("nextRecordPosition")
        if not next_pos:
            break
        position = int(next_pos)
        time.sleep(sleep_sec)


def iter_gikai_docs(start: dt.date, end: dt.date, timeout: int, sleep_sec: float) -> Iterable[dict]:
    library_html = _fetch(GIKAI_LIBRARY, timeout)
    list_links = _extract_gikai_list_links(library_html, start, end)
    seen_docs: set[str] = set()
    for list_link in list_links:
        list_html = _fetch(list_link.url, timeout)
        doc_links = _extract_document_links(list_html)
        for doc_url, label in doc_links:
            doc_id = _extract_doc_id(doc_url)
            if doc_id in seen_docs:
                continue
            seen_docs.add(doc_id)
            doc_html = _fetch(doc_url, timeout)
            parser = GikaiDocParser()
            parser.feed(doc_html)
            docname = parser.docname() or label
            content = parser.voice_text()
            if not content:
                continue
            raw_bytes, truncated = _encode_raw_bytes(content)
            doc = {
                "id": f"gikai-{doc_id}",
                "structData": {
                    "source": "tokyo_metropolitan_assembly",
                    "docname": docname,
                    "term_start": list_link.term_start.isoformat(),
                    "term_end": list_link.term_end.isoformat(),
                    "source_url": doc_url,
                    "content_truncated": truncated,
                },
                "content": {
                    "mimeType": "text/plain",
                    "rawBytes": raw_bytes,
                },
            }
            yield doc
            time.sleep(sleep_sec)
        time.sleep(sleep_sec)


def write_jsonl(path: str, docs: Iterable[dict], limit: Optional[int] = None) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        for doc in docs:
            handle.write(json.dumps(doc, ensure_ascii=False))
            handle.write("\n")
            count += 1
            if limit and count >= limit:
                break
    return count


def _encode_raw_bytes(text: str) -> tuple[str, bool]:
    data = text.encode("utf-8")
    truncated = False
    if len(data) > MAX_RAW_BYTES:
        data = data[:MAX_RAW_BYTES]
        truncated = True
    return base64.b64encode(data).decode("ascii"), truncated


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args()

    out_dir = args.out_dir
    limit = args.limit or None

    end_date = dt.date.today()
    start_date = end_date - dt.timedelta(days=args.days)

    kokkai_path = f"{out_dir}/kokkai_minutes.jsonl"
    gikai_path = f"{out_dir}/gikai_minutes.jsonl"

    kokkai_docs = iter_kokkai_docs(start_date, end_date, args.timeout, args.sleep)
    kokkai_count = write_jsonl(kokkai_path, kokkai_docs, limit)
    print(f"kokkai docs: {kokkai_count}")

    gikai_docs = iter_gikai_docs(start_date, end_date, args.timeout, args.sleep)
    gikai_count = write_jsonl(gikai_path, gikai_docs, limit)
    print(f"gikai docs: {gikai_count}")

    print(f"wrote: {kokkai_path}")
    print(f"wrote: {gikai_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
