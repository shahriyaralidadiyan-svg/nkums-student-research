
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

    # Media RSS content, including content nested in media:group.
    for element in item.findall(".//media:content", NS):
        url = element.attrib.get("url", "")
        mime = element.attrib.get("type", "").lower()
        medium = element.attrib.get("medium", "").lower()
        if medium == "video" or mime.startswith("video/"):
            add_media(media, "video", url)
        elif medium == "image" or mime.startswith("image/") or not mime:
            add_media(media, "image", url)

    # RSS image thumbnails are useful when the full image is not exposed.
    for element in item.findall(".//media:thumbnail", NS):
        add_media(media, "image", element.attrib.get("url", ""))

    # Images embedded in HTML. Telegram/RSS feeds may use src, data-src,
    # data-original, or CSS background-image depending on the feed version.
    for match in re.findall(
        r'<(?:img|source)[^>]+(?:src|data-src|data-original)=["\']([^"\']+)',
        description_html,
        re.I
    ):
        add_media(media, "image", match)
    for match in re.findall(
        r'background-image\s*:\s*url\(["\']?([^"\')]+)',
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



def enrich_from_public_channel(items):
    """Use Telegram's public web preview as a second source for post media."""
    page_url = "https://t.me/s/SRC_NKUMS"
    request = urllib.request.Request(
        page_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; NKUMS-Site/1.0)"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            page = html.unescape(response.read().decode("utf-8", "replace"))
    except Exception as exc:
        print(f"Telegram public preview unavailable: {exc}")
        return

    # Telegram marks each public post with data-post="channel/post_id".
    markers = list(re.finditer(r'data-post=["\']SRC_NKUMS/(\d+)["\']', page))
    by_id = {}
    for index, marker in enumerate(markers):
        post_id = marker.group(1)
        chunk_end = markers[index + 1].start() if index + 1 < len(markers) else len(page)
        chunk = page[marker.start():chunk_end]
        found = []
        for match in re.findall(
            r'(?:background-image\s*:\s*url\(["\']?|<img[^>]+(?:src|srcset)=["\'])(https://[^"\')\s,]+)',
            chunk,
            re.I
        ):
            found.append(match)
        for match in re.findall(r'<video[^>]+src=["\'](https://[^"\']+)', chunk, re.I):
            found.append("VIDEO:" + match)
        by_id[post_id] = found

    added = 0
    for post in items:
        match = re.search(r'/([0-9]+)(?:$|[?#])', post.get("link", ""))
        if not match:
            continue
        for url in by_id.get(match.group(1), []):
            if url.startswith("VIDEO:"):
                before = len(post["media"])
                add_media(post["media"], "video", url[6:])
            else:
                before = len(post["media"])
                add_media(post["media"], "image", url)
            if len(post["media"]) > before:
                added += 1
    if added:
        print(f"Additional media found in Telegram public preview: {added}")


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

    enrich_from_public_channel(items)

    # Keep convenient arrays in sync with the unified ordered media list.
    for post in items:
        post["images"] = [m["url"] for m in post["media"] if m["type"] == "image"]
        post["videos"] = [m["url"] for m in post["media"] if m["type"] == "video"]
        post["image"] = post["images"][0] if post["images"] else ""

    payload = {
        "channel": "SRC_NKUMS",
        "archive_from": "2026-08-23",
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
