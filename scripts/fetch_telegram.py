#!/usr/bin/env python3
"""Archive Telegram posts and mirror their media into this GitHub Pages repo."""

import datetime as dt
import email.utils
import hashlib
import html
import json
import mimetypes
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

FEED_URL = "https://rsshub.rssforever.com/telegram/channel/SRC_NKUMS"
CHANNEL_URL = "https://t.me/s/SRC_NKUMS"
OUT = Path("telegram-feed.json")
MEDIA_DIR = Path("media/telegram")
ARCHIVE_FROM = dt.date(2026, 8, 23)
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_VIDEO_BYTES = 25 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; NKUMS-Student-Research/1.0)"
NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def text_of(node, path):
    el = node.find(path, NS)
    return (el.text or "").strip() if el is not None else ""


def safe_url(value):
    value = html.unescape((value or "").strip())
    if value.startswith("//"):
        value = "https:" + value
    if value.startswith("media/telegram/") or value.startswith("./media/telegram/"):
        return value
    return value if urlparse(value).scheme == "https" else ""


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
    if url and not any(x.get("url") == url for x in media):
        media.append({"type": media_type, "url": url})


def extract_media(item, description_html):
    media = []
    for enclosure in item.findall("enclosure"):
        url, mime = enclosure.attrib.get("url", ""), enclosure.attrib.get("type", "").lower()
        if mime.startswith("video/"):
            add_media(media, "video", url)
        elif mime.startswith("image/"):
            add_media(media, "image", url)
    for element in item.findall(".//media:content", NS):
        url = element.attrib.get("url", "")
        mime = element.attrib.get("type", "").lower()
        medium = element.attrib.get("medium", "").lower()
        if medium == "video" or mime.startswith("video/"):
            add_media(media, "video", url)
        elif medium == "image" or mime.startswith("image/") or not mime:
            add_media(media, "image", url)
    for element in item.findall(".//media:thumbnail", NS):
        add_media(media, "image", element.attrib.get("url", ""))
    for match in re.findall(r'<(?:img|source)[^>]+(?:src|data-src|data-original)=(["\'])(.*?)\1', description_html, re.I):
        add_media(media, "image", match[1])
    for match in re.findall(r'background-image\s*:\s*url\(["\']?([^"\')]+)', description_html, re.I):
        add_media(media, "image", match)
    for match in re.findall(r'<video[^>]+src=["\']([^"\']+)', description_html, re.I):
        add_media(media, "video", match)
    for match in re.findall(r'<source[^>]+src=["\']([^"\']+)', description_html, re.I):
        if re.search(r"\.(mp4|webm|mov)(\?|$)", match, re.I):
            add_media(media, "video", match)
    for match in re.findall(r'https?://[^\s"\'<>]+\.(?:mp4|webm|mov)(?:\?[^\s"\'<>]*)?', description_html, re.I):
        add_media(media, "video", match)
    return media


def parse_public_channel_posts(page):
    """Build full post records from Telegram's public preview."""
    page = html.unescape(page or "")
    markers = list(re.finditer(r"""data-post=["']SRC_NKUMS/(\d+)["']""", page))
    posts = []
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(page)
        chunk = page[marker.start():end]
        post_id = marker.group(1)
        text_match = re.search(
            r"""<div[^>]+class=["'][^"']*tgme_widget_message_text[^"']*["'][^>]*>(.*?)</div>""",
            chunk, re.I | re.S
        )
        body = clean_html(text_match.group(1)) if text_match else ""
        if not body:
            continue
        time_match = re.search(r"""<time[^>]+datetime=["']([^"']+)["']""", chunk, re.I)
        date = time_match.group(1) if time_match else ""
        media = []
        for value in re.findall(r"""background-image\s*:\s*url\(["']?(https://[^"')\s]+)""", chunk, re.I):
            add_media(media, "image", value)
        for value in re.findall(r"""<img[^>]+(?:src|data-src)=["'](https://[^"']+)["']""", chunk, re.I):
            add_media(media, "image", value)
        for value in re.findall(r"""<(?:video|source)[^>]+src=["'](https://[^"']+)["']""", chunk, re.I):
            if re.search(r"\.(mp4|webm|mov)(?:\?|$)", value, re.I):
                add_media(media, "video", value)
        first_line = next((line.strip() for line in body.splitlines() if line.strip()), "پست کانال کمیته")
        posts.append({
            "id": post_id,
            "title": first_line[:150],
            "description": body,
            "link": f"https://t.me/SRC_NKUMS/{post_id}",
            "date": date,
            "media": media,
        })
    return posts


def enrich_from_public_channel(items):
    """Read post text and media from Telegram public channel preview."""
    req = urllib.request.Request(CHANNEL_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=55) as response:
            page = response.read().decode("utf-8", "replace")
    except Exception as exc:
        print(f"Telegram public preview unavailable: {exc}")
        return items

    preview_posts = parse_public_channel_posts(page)
    if preview_posts:
        print(f"Telegram public preview posts found: {len(preview_posts)}")
        items.extend(preview_posts)

    markers = list(re.finditer(r"""data-post=["']SRC_NKUMS/(\d+)["']""", page))
    by_id = {}
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(page)
        chunk = page[marker.start():end]
        found = []
        for value in re.findall(r"""background-image\s*:\s*url\(["']?(https://[^"')\s]+)""", chunk, re.I):
            found.append(("image", value))
        for value in re.findall(r"""<img[^>]+(?:src|data-src)=["'](https://[^"']+)["']""", chunk, re.I):
            found.append(("image", value))
        for value in re.findall(r"""<(?:video|source)[^>]+src=["'](https://[^"']+)["']""", chunk, re.I):
            if re.search(r"\.(mp4|webm|mov)(?:\?|$)", value, re.I):
                found.append(("video", value))
        by_id[marker.group(1)] = found

    added = 0
    for post in items:
        match = re.search(r"/([0-9]+)(?:$|[?#])", post.get("link", ""))
        if not match:
            continue
        post.setdefault("media", [])
        for kind, url in by_id.get(match.group(1), []):
            before = len(post["media"])
            add_media(post["media"], kind, url)
            added += len(post["media"]) - before
    print(f"Additional media found in Telegram public preview: {added}")
    return items


def parse_date(value):
    if not value:
        return None
    value = str(value).strip()
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        return parsed.date()
    except Exception:
        return None


def media_from_post(post):
    media = []
    existing = post.get("media") if isinstance(post.get("media"), list) else []
    for entry in existing:
        if isinstance(entry, dict):
            kind = entry.get("type")
            url = entry.get("url") or entry.get("local_url") or ""
            if kind in ("image", "video"):
                add_media(media, kind, url)
    for url in post.get("images", []) if isinstance(post.get("images"), list) else []:
        add_media(media, "image", url)
    for url in post.get("videos", []) if isinstance(post.get("videos"), list) else []:
        add_media(media, "video", url)
    add_media(media, "image", post.get("image", ""))
    return media


def download_media(entry):
    """Return a repository-relative URL; leave the remote URL if download fails."""
    url = safe_url(entry.get("url", ""))
    if not url:
        return entry.get("url", "")
    if url.startswith("./") or url.startswith("media/telegram/"):
        return url
    kind = entry.get("type", "image")
    limit = MAX_VIDEO_BYTES if kind == "video" else MAX_IMAGE_BYTES
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            content_type = response.headers.get_content_type().lower()
            length = response.headers.get("Content-Length")
            if length and int(length) > limit:
                print(f"Skipped oversized {kind}: {url[:90]}")
                return url
            data = response.read(limit + 1)
            if len(data) > limit:
                print(f"Skipped oversized {kind}: {url[:90]}")
                return url
            if kind == "image" and not content_type.startswith("image/"):
                print(f"Skipped non-image response ({content_type}): {url[:90]}")
                return url
            if kind == "video" and not (content_type.startswith("video/") or content_type == "application/octet-stream"):
                print(f"Skipped non-video response ({content_type}): {url[:90]}")
                return url
            ext = mimetypes.guess_extension(content_type) or Path(urlparse(url).path).suffix
            if ext == ".jpe":
                ext = ".jpg"
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".webm", ".mov"):
                ext = ".jpg" if kind == "image" else ".mp4"
            digest = hashlib.sha256(data).hexdigest()[:24]
            MEDIA_DIR.mkdir(parents=True, exist_ok=True)
            target = MEDIA_DIR / f"{digest}{ext}"
            if not target.exists():
                target.write_bytes(data)
            return target.as_posix()
    except Exception as exc:
        print(f"Media mirror failed; keeping source URL ({exc}): {url[:90]}")
        return url


def normalize_post(post):
    post = dict(post)
    post.setdefault("title", "پست کانال کمیته")
    post.setdefault("description", post.get("content", ""))
    post.setdefault("link", "")
    post.setdefault("date", "")
    post["media"] = media_from_post(post)
    return post


def merge_posts(old_items, new_items):
    merged = {}
    order = []
    for raw in old_items + new_items:
        post = normalize_post(raw)
        day = parse_date(post.get("date"))
        if day and day < ARCHIVE_FROM:
            continue
        key = str(post.get("link") or post.get("id") or (post.get("title", "") + post.get("date", "")))
        if key not in merged:
            merged[key] = post
            order.append(key)
            continue
        old = merged[key]
        # New text/date fields refresh the record; media is merged without losing old attachments.
        for field in ("title", "description", "link", "date"):
            if post.get(field):
                old[field] = post[field]
        combined = old.get("media", [])[:]
        for entry in post.get("media", []):
            add_media(combined, entry.get("type", "image"), entry.get("url", ""))
        old["media"] = combined
    result = [merged[k] for k in order]
    result.sort(key=lambda p: parse_date(p.get("date")) or dt.date.min, reverse=True)
    return result


def main():
    old_payload = {"items": []}
    if OUT.exists():
        try:
            old_payload = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"Could not read old archive; refusing to overwrite it: {exc}")
            return
    old_items = old_payload.get("items", []) if isinstance(old_payload, dict) else []

    request = urllib.request.Request(FEED_URL, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    })
    new_items = []
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            raw = response.read()
        root = ET.fromstring(raw)
        channel = root.find("channel")
        if channel is None:
            raise ValueError("RSS response has no channel element")
        for item in channel.findall("item")[:50]:
            title = clean_html(text_of(item, "title"))
            link = safe_url(text_of(item, "link"))
            description_html = text_of(item, "content:encoded") or text_of(item, "description")
            description = clean_html(description_html)
            media = extract_media(item, description_html)
            date = text_of(item, "pubDate") or text_of(item, "dc:date")
            if title or description or media:
                new_items.append({
                    "title": title or "پست کانال کمیته",
                    "description": description,
                    "link": link,
                    "date": date,
                    "media": media,
                })
    except Exception as exc:
        print(f"RSS source unavailable; keeping previous archive and checking Telegram preview: {exc}")

    preview_items = enrich_from_public_channel(new_items)
    if isinstance(preview_items, list):
        new_items = preview_items
    posts = merge_posts(old_items, new_items)

    # Mirror every retained attachment, including older archive entries, to this repository.
    for post in posts:
        local_media = []
        for entry in media_from_post(post):
            local_url = download_media(entry)
            local_media.append({"type": entry["type"], "url": local_url})
        post["media"] = local_media
        post["images"] = [m["url"] for m in local_media if m["type"] == "image"]
        post["videos"] = [m["url"] for m in local_media if m["type"] == "video"]
        post["image"] = post["images"][0] if post["images"] else ""

    payload = {
        "channel": "SRC_NKUMS",
        "archive_from": ARCHIVE_FROM.isoformat(),
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "items": posts,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    image_count = sum(len(p["images"]) for p in posts)
    video_count = sum(len(p["videos"]) for p in posts)
    local_count = sum(1 for p in posts for m in p["media"] if m["url"].startswith("media/telegram/"))
    print(f"Successfully saved {len(posts)} Telegram posts (archive preserved from {ARCHIVE_FROM}).")
    print(f"Images: {image_count} | Videos: {video_count} | Mirrored media files: {local_count}")


if __name__ == "__main__":
    main()
