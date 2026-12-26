#!/usr/bin/env python3
"""Fetch public Telegram channel posts through RSSHub and write a static JSON feed."""
import datetime as dt
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEED_URL = "https://rsshub.app/telegram/channel/SRC_NKUMS"
OUT = Path("telegram-feed.json")
NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
}

def text_of(node, path):
    el = node.find(path, NS)
    return (el.text or "").strip() if el is not None else ""

def clean_html(value):
    value = html.unescape(value or "")
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s*\n+", "\n", value)
    return value.strip()

def main():
    req = urllib.request.Request(FEED_URL, headers={"User-Agent": "NKUMS-Student-Research-Site/1.0"})
    with urllib.request.urlopen(req, timeout=45) as response:
        raw = response.read()
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise RuntimeError("RSS response has no channel element")
    items = []
    for item in channel.findall("item")[:30]:
        title = clean_html(text_of(item, "title"))
        link = text_of(item, "link")
        description_html = text_of(item, "content:encoded") or text_of(item, "description")
        description = clean_html(description_html)
        image = ""
        enclosure = item.find("enclosure")
        if enclosure is not None and enclosure.attrib.get("type", "").startswith("image/"):
            image = enclosure.attrib.get("url", "")
        if not image:
            media = item.find("media:content", NS)
            if media is not None:
                image = media.attrib.get("url", "")
        if not image:
            match = re.search(r"<img[^>]+src=[\"\']([^\"\']+)", description_html, re.I)
            if match:
                image = html.unescape(match.group(1))
        date = text_of(item, "pubDate")
        if not date:
            date = text_of(item, "dc:date")
        if title or description:
            items.append({"title": title or "پست کانال کمیته", "description": description, "link": link, "image": image, "date": date})
    payload = {"channel": "SRC_NKUMS", "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "items": items}
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(items)} Telegram posts")

if __name__ == "__main__":
    main()
