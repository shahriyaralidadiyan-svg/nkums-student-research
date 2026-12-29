#!/usr/bin/env python3
"""Incrementally archive public SRC_NKUMS Telegram posts and media into JSON.

The RSS endpoint is a public-feed source, not the Telegram Bot API. The script
keeps the existing archive, merges each newly fetched page, and never deletes
older posts merely because they have fallen outside the RSS window.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

CHANNEL = "SRC_NKUMS"
# Jalali 1405/06/01 = Gregorian 2026-08-23.
ARCHIVE_FROM = dt.date(2026, 8, 23)
# RSSHub's Telegram route accepts an optional item limit on supported versions.
FEED_URL = f"https://rsshub.app/telegram/channel/{CHANNEL}?limit=100"
OUT = Path("telegram-feed.json")
MAX_ITEMS = 5000
NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def safe_url(value: str) -> str:
    value = html.unescape((value or "").strip())
    if value.startswith("//"):
        value = "https:" + value
    try:
        return value if urlparse(value).scheme == "https" else ""
    except ValueError:
        return ""


def clean_html(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", value)
    value = re.sub(r"(?is)<[^>]+>", " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s*\n+", "\n", value)
    return value.strip()


def parse_date(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).date().isoformat()


def text_of(node: ET.Element, path: str) -> str:
    found = node.find(path, NS)
    return (found.text or "").strip() if found is not None else ""


def add_media(media: list[dict], kind: str, url: str) -> None:
    url = safe_url(url)
    if url and not any(x["url"] == url for x in media):
        media.append({"type": kind, "url": url})


def extract_media(item: ET.Element, source_html: str) -> list[dict]:
    media: list[dict] = []
    for enclosure in item.findall("enclosure"):
        mime = enclosure.attrib.get("type", "").lower()
        url = enclosure.attrib.get("url", "")
        add_media(media, "video" if mime.startswith("video/") else "image", url)

    for node in item.findall("media:content", NS) + item.findall("media:thumbnail", NS):
        mime = node.attrib.get("type", "").lower()
        medium = node.attrib.get("medium", "").lower()
        kind = "video" if medium == "video" or mime.startswith("video/") else "image"
        add_media(media, kind, node.attrib.get("url", ""))

    # Telegram/RSSHub HTML often carries multiple photos in one post.
    for tag in re.findall(r"(?is)<img\b[^>]*>", source_html or ""):
        src = re.search(r"(?i)\b(?:src|data-src|srcset)=[\"']([^\"']+)", tag)
        if src:
            candidate = src.group(1).split(",")[0].strip().split(" ")[0]
            add_media(media, "image", candidate)
    for tag in re.findall(r"(?is)<video\b[^>]*>|<source\b[^>]*>", source_html or ""):
        src = re.search(r"(?i)\bsrc=[\"']([^\"']+)", tag)
        if src:
            add_media(media, "video", src.group(1))
    for url in re.findall(r"https?://[^\s\"'<>]+\.(?:mp4|webm|mov)(?:\?[^\s\"'<>]*)?", source_html or "", re.I):
        add_media(media, "video", url)
    return media


def normalize_old(item: dict) -> dict | None:
    date = parse_date(str(item.get("date") or item.get("pubDate") or item.get("isoDate") or ""))
    if not date or dt.date.fromisoformat(date) < ARCHIVE_FROM:
        return None
    link = safe_url(str(item.get("link") or item.get("url") or ""))
    images = [safe_url(str(x)) for x in (item.get("images") or []) if safe_url(str(x))]
    image = safe_url(str(item.get("image") or ""))
    if image and image not in images:
        images.insert(0, image)
    videos = [safe_url(str(x)) for x in (item.get("videos") or []) if safe_url(str(x))]
    media = item.get("media") if isinstance(item.get("media"), list) else []
    for entry in media:
        if isinstance(entry, dict):
            u = safe_url(str(entry.get("url") or ""))
            if u and entry.get("type") == "image" and u not in images:
                images.append(u)
            elif u and entry.get("type") == "video" and u not in videos:
                videos.append(u)
    if not link:
        return None
    return {
        "id": str(item.get("id") or link.rsplit("/", 1)[-1]),
        "title": clean_html(str(item.get("title") or "پست کانال کمیته")),
        "description": clean_html(str(item.get("description") or item.get("content") or "")),
        "link": link,
        "image": images[0] if images else "",
        "images": images,
        "videos": videos,
        "media": ([{"type": "image", "url": u} for u in images] +
                  [{"type": "video", "url": u} for u in videos]),
        "date": date,
    }


def fetch_items() -> list[dict]:
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": "NKUMS-Student-Research-Site/2.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise RuntimeError("RSS response has no channel element")
    result = []
    for item in channel.findall("item"):
        source_html = text_of(item, "content:encoded") or text_of(item, "description")
        date_raw = text_of(item, "pubDate") or text_of(item, "dc:date")
        date = parse_date(date_raw)
        if not date or dt.date.fromisoformat(date) < ARCHIVE_FROM:
            continue
        link = safe_url(text_of(item, "link"))
        if not link:
            continue
        media = extract_media(item, source_html)
        images = [x["url"] for x in media if x["type"] == "image"]
        videos = [x["url"] for x in media if x["type"] == "video"]
        result.append({
            "id": link.rsplit("/", 1)[-1],
            "title": clean_html(text_of(item, "title")) or "پست کانال کمیته",
            "description": clean_html(source_html),
            "link": link,
            "image": images[0] if images else "",
            "images": images,
            "videos": videos,
            "media": media,
            "date": date,
        })
    return result


def main() -> None:
    existing: list[dict] = []
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
            existing = [x for x in (normalize_old(i) for i in old.get("items", [])) if x]
        except (json.JSONDecodeError, OSError, AttributeError):
            raise RuntimeError("Existing telegram-feed.json is unreadable; refusing to overwrite the archive")

    fresh = fetch_items()
    merged = {x["link"]: x for x in existing}
    # Fresh feed data may enrich media for an already archived post.
    for item in fresh:
        previous = merged.get(item["link"], {})
        images = list(dict.fromkeys((item.get("images") or []) + (previous.get("images") or [])))
        videos = list(dict.fromkeys((item.get("videos") or []) + (previous.get("videos") or [])))
        item["images"] = images
        item["videos"] = videos
        item["image"] = images[0] if images else ""
        item["media"] = ([{"type": "image", "url": u} for u in images] +
                         [{"type": "video", "url": u} for u in videos])
        merged[item["link"]] = item

    items = sorted(merged.values(), key=lambda x: (x.get("date", ""), x.get("id", "")), reverse=True)[:MAX_ITEMS]
    payload = {
        "channel": CHANNEL,
        "archive_from": "2026-08-23",
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "items": items,
    }
    temp = OUT.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(OUT)
    print(f"Saved {len(items)} archived posts; {len(fresh)} fetched in this run.")
    print(f"Images: {sum(len(x['images']) for x in items)}; videos: {sum(len(x['videos']) for x in items)}")


if __name__ == "__main__":
    main()
