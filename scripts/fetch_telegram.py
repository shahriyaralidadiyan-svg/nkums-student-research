
#!/usr/bin/env python3
"""Fetch Telegram channel posts and save text, images and videos to JSON."""

import datetime as dt
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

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


def safe_url(url):
    url = html.unescape((url or "").strip())
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    return url if urlparse(url).scheme == "https" else ""


def clean_html(value):
    value = html.unescape(value or "")
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s*\n+", "\n", value)
    return value.strip()


def add_media(media, media_type, url):
    url = safe_url(url)
    if not url:
        return

    if not any(item["url"] == url for item in media):
        media.append({
            "type": media_type,
            "url": url
        })


def extract_media(item, description_html):
    media = []

    # Images and videos in RSS enclosures
    for enclosure in item.findall("enclosure"):
        url = enclosure.attrib.get("url", "")
        mime = enclosure.attrib.get("type", "").lower()

        if mime.startswith("video/"):
            add_media(media, "video", url)
        elif mime.startswith("image/"):
            add_media(media, "image", url)

    # Media RSS content
    for element in item.findall("media:content", NS):
        url = element.attrib.get("url", "")
        mime = element.attrib.get("type", "").lower()
        medium = element.attrib.get("medium", "").lower()

        if medium == "video" or mime.startswith("video/"):
            add_media(media, "video", url)
        elif medium == "image" or mime.startswith("image/") or not mime:
            add_media(media, "image", url)

    # Images and videos embedded in HTML
    for match in re.findall(
        r'<img[^>]+src=["\']([^"\']+)',
        description_html,
        re.I
    ):
        add_media(media, "image", match)

    for match in re.findall(
        r'<video[^>]+src=["\']([^"\']+)',
        description_html,
        re.I
    ):
        add_media(media, "video", match)

    for match in re.findall(
        r'<source[^>]+src=["\']([^"\']+)',
        description_html,
        re.I
    ):
        url = match
        if re.search(r"\.(mp4|webm|mov)(\?|$)", url, re.I):
            add_media(media, "video", url)

    # Direct video links
    for match in re.findall(
        r'https?://[^\s"\'<>]+\.(?:mp4|webm|mov)(?:\?[^\s"\'<>]*)?',
        description_html,
        re.I
    ):
        add_media(media, "video", match)

    return media


def main():
    request = urllib.request.Request(
        FEED_URL,
        headers={
            "User-Agent": "NKUMS-Student-Research-Site/1.0"
        }
    )

    with urllib.request.urlopen(request, timeout=45) as response:
        raw = response.read()

    root = ET.fromstring(raw)
    channel = root.find("channel")

    if channel is None:
        raise RuntimeError("RSS response has no channel element")

    items = []

    for item in channel.findall("item")[:30]:
        title = clean_html(text_of(item, "title"))
        link = safe_url(text_of(item, "link"))

        description_html = (
            text_of(item, "content:encoded")
            or text_of(item, "description")
        )

        description = clean_html(description_html)
        media = extract_media(item, description_html)

        date = text_of(item, "pubDate")
        if not date:
            date = text_of(item, "dc:date")

        if title or description or media:
            images = [
                m["url"] for m in media
                if m["type"] == "image"
            ]

            videos = [
                m["url"] for m in media
                if m["type"] == "video"
            ]

            items.append({
                "title": title or "پست کانال کمیته",
                "description": description,
                "link": link,
                "image": images[0] if images else "",
                "images": images,
                "videos": videos,
                "media": media,
                "date": date
            })

    payload = {
        "channel": "SRC_NKUMS",
        "updated_at": dt.datetime.now(
            dt.timezone.utc
        ).strftime("%Y-%m-%d %H:%M UTC"),
        "items": items
    }

    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"Successfully saved {len(items)} Telegram posts.")

    image_count = sum(len(post["images"]) for post in items)
    video_count = sum(len(post["videos"]) for post in items)

    print(f"Images found: {image_count}")
    print(f"Videos found: {video_count}")


if __name__ == "__main__":
    main()
