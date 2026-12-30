
#!/usr/bin/env python3
"""Archive public SRC_NKUMS Telegram posts and media into JSON.

Uses several public RSSHub instances because a single public instance may
occasionally reject GitHub Actions requests (for example with HTTP 403).
Existing archive entries are retained; a failed fetch never overwrites them.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

CHANNEL = "SRC_NKUMS"
ARCHIVE_FROM = dt.date(2026, 8, 23)
MAX_ITEMS = 5000
OUT = Path("telegram-feed.json")

FEED_BASES = (
    "https://rsshub.app",
    "https://rsshub.rssforever.com",
    "https://hub.slarker.me",
    "https://rsshub.pseudoyu.com",
    "https://rsshub.rss.tips",
)

NS = {
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "dc": "http://purl.org/dc/elements/1.1/",
}

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36 "
    "NKUMS-Student-Research/2.1"
)


class MediaHTMLParser(HTMLParser):
    """Extract media URLs from HTML while preserving their document order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.media = []

    def handle_starttag(self, tag, attrs):
        values = {
            key.lower(): (value or "")
            for key, value in attrs
        }

        if tag.lower() == "img":
            for key in ("src", "data-src", "data-original"):
                if values.get(key):
                    add_media(self.media, "image", values[key])

            srcset = values.get("srcset", "")
            if srcset:
                for entry in srcset.split(","):
                    candidate = entry.strip().split()
                    if candidate:
                        add_media(
                            self.media,
                            "image",
                            candidate[0]
                        )

        elif tag.lower() in ("video", "source"):
            src = values.get("src", "")
            if src:
                add_media(self.media, "video", src)


def safe_url(value):
    value = html.unescape((value or "").strip())

    if value.startswith("//"):
        value = "https:" + value

    try:
        parsed = urlparse(value)
        return (
            value
            if parsed.scheme == "https" and parsed.netloc
            else ""
        )
    except ValueError:
        return ""


def clean_html(value):
    value = html.unescape(value or "")

    value = re.sub(
        r"(?is)<(script|style).*?>.*?</\1>",
        " ",
        value
    )

    value = re.sub(
        r"(?i)<br\s*/?>|</p>|</div>|</li>",
        "\n",
        value
    )

    value = re.sub(r"(?is)<[^>]+>", " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s*\n+", "\n", value)

    return value.strip()


def parse_date(value):
    value = (value or "").strip()

    if not value:
        return ""

    try:
        parsed = dt.datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return ""

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)

    return parsed.astimezone(
        dt.timezone.utc
    ).date().isoformat()


def text_of(node, path):
    found = node.find(path, NS)

    if found is None:
        return ""

    return "".join(found.itertext()).strip()


def add_media(target, kind, value):
    url = safe_url(value)

    if url and not any(
        entry["url"] == url for entry in target
    ):
        target.append({
            "type": kind,
            "url": url
        })


def extract_media(item, source_html):
    media = []

    # RSS enclosures
    for enclosure in item.findall("enclosure"):
        mime = enclosure.attrib.get(
            "type", ""
        ).lower()

        url = enclosure.attrib.get("url", "")

        if mime.startswith("video/"):
            add_media(media, "video", url)

        elif mime.startswith("image/"):
            add_media(media, "image", url)

        elif url:
            if re.search(
                r"\.(mp4|webm|mov)(?:\?|$)",
                url,
                re.I
            ):
                add_media(media, "video", url)
            else:
                add_media(media, "image", url)

    # Media RSS content and thumbnails
    for element in (
        item.findall("media:content", NS)
        + item.findall("media:thumbnail", NS)
    ):
        mime = element.attrib.get(
            "type", ""
        ).lower()

        medium = element.attrib.get(
            "medium", ""
        ).lower()

        url = element.attrib.get("url", "")

        if (
            medium == "video"
            or mime.startswith("video/")
            or re.search(
                r"\.(mp4|webm|mov)(?:\?|$)",
                url,
                re.I
            )
        ):
            add_media(media, "video", url)

        elif (
            medium == "image"
            or mime.startswith("image/")
            or element.tag.endswith("thumbnail")
        ):
            add_media(media, "image", url)

    # Media embedded in HTML
    parser = MediaHTMLParser()

    try:
        parser.feed(source_html or "")

        for entry in parser.media:
            add_media(
                media,
                entry["type"],
                entry["url"]
            )

    except Exception as exc:
        print(
            "Warning: could not fully parse media HTML:",
            exc
        )

    # Direct video links
    for match in re.findall(
        r"https://[^\s\"'<>]+?\.(?:mp4|webm|mov)"
        r"(?:\?[^\s\"'<>]*)?",
        source_html or "",
        re.I
    ):
        add_media(
            media,
            "video",
            match.rstrip(".,);]")
        )

    return media


def fetch_feed():
    errors = []

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "application/rss+xml, application/xml, "
            "text/xml;q=0.9, */*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }

    for base in FEED_BASES:
        url = (
            f"{base}/telegram/channel/"
            f"{CHANNEL}?limit=100"
        )

        for attempt in range(1, 3):
            request = urllib.request.Request(
                url,
                headers=headers
            )

            try:
                with urllib.request.urlopen(
                    request,
                    timeout=45
                ) as response:
                    raw = response.read()

                root = ET.fromstring(raw)
                channel = root.find("channel")

                if channel is None:
                    raise RuntimeError(
                        "RSS response has no channel element"
                    )

                print("Feed source selected:", base)

                return root, base

            except urllib.error.HTTPError as exc:
                message = (
                    f"{base}: HTTP "
                    f"{exc.code} {exc.reason}"
                )

                errors.append(message)
                print(
                    f"Feed attempt {attempt}/2 failed:",
                    message
                )

                if exc.code in (403, 404, 410):
                    break

                if exc.code not in (
                    408, 425, 429,
                    500, 502, 503, 504
                ):
                    break

            except (
                urllib.error.URLError,
                TimeoutError,
                ET.ParseError,
                OSError,
                RuntimeError
            ) as exc:
                message = (
                    f"{base}: "
                    f"{type(exc).__name__}: {exc}"
                )

                errors.append(message)
                print(
                    f"Feed attempt {attempt}/2 failed:",
                    message
                )

            if attempt < 2:
                time.sleep(3 * attempt)

    details = "\n - ".join(errors[-10:])

    raise RuntimeError(
        "دریافت فید تلگرام از همه منابع عمومی ناموفق بود. "
        "آرشیو قبلی دست‌نخورده باقی ماند.\n - "
        + details
    )


def normalize_old(item):
    date = parse_date(
        str(
            item.get("date")
            or item.get("pubDate")
            or item.get("isoDate")
            or ""
        )
    )

    if (
        not date
        or dt.date.fromisoformat(date) < ARCHIVE_FROM
    ):
        return None

    link = safe_url(
        str(item.get("link") or item.get("url") or "")
    )

    if not link:
        return None

    images = []

    for value in item.get("images") or []:
        url = safe_url(str(value))

        if url and url not in images:
            images.append(url)

    first_image = safe_url(
        str(item.get("image") or "")
    )

    if first_image and first_image not in images:
        images.insert(0, first_image)

    videos = []

    for value in item.get("videos") or []:
        url = safe_url(str(value))

        if url and url not in videos:
            videos.append(url)

    old_media = (
        item.get("media")
        if isinstance(item.get("media"), list)
        else []
    )

    for entry in old_media:
        if not isinstance(entry, dict):
            continue

        url = safe_url(
            str(entry.get("url") or "")
        )

        kind = entry.get("type")

        if url and kind == "image" and url not in images:
            images.append(url)

        elif url and kind == "video" and url not in videos:
            videos.append(url)

    return {
        "id": str(
            item.get("id")
            or link.rsplit("/", 1)[-1]
        ),
        "title": clean_html(
            str(item.get("title") or "پست کانال کمیته")
        ),
        "description": clean_html(
            str(
                item.get("description")
                or item.get("content")
                or ""
            )
        ),
        "link": link,
        "image": images[0] if images else "",
        "images": images,
        "videos": videos,
        "media": (
            [{"type": "image", "url": url} for url in images]
            + [{"type": "video", "url": url} for url in videos]
        ),
        "date": date,
    }


def fetch_items():
    root, _source = fetch_feed()

    channel = root.find("channel")

    assert channel is not None

    result = []

    for item in channel.findall("item"):
        source_html = (
            text_of(item, "content:encoded")
            or text_of(item, "description")
        )

        date_raw = (
            text_of(item, "pubDate")
            or text_of(item, "dc:date")
        )

        date = parse_date(date_raw)

        if (
            not date
            or dt.date.fromisoformat(date) < ARCHIVE_FROM
        ):
            continue

        link = safe_url(text_of(item, "link"))

        if not link:
            continue

        media = extract_media(item, source_html)

        images = [
            entry["url"]
            for entry in media
            if entry["type"] == "image"
        ]

        videos = [
            entry["url"]
            for entry in media
            if entry["type"] == "video"
        ]

        result.append({
            "id": (
                text_of(item, "guid")
                or link.rsplit("/", 1)[-1]
            ),
            "title": (
                clean_html(text_of(item, "title"))
                or "پست کانال کمیته"
            ),
            "description": clean_html(source_html),
            "link": link,
            "image": images[0] if images else "",
            "images": images,
            "videos": videos,
            "media": media,
            "date": date,
        })

    return result


def main():
    existing = []

    if OUT.exists():
        try:
            old_payload = json.loads(
                OUT.read_text(encoding="utf-8")
            )

            old_items = (
                old_payload.get("items", [])
                if isinstance(old_payload, dict)
                else []
            )

            existing = [
                normalized
                for normalized in (
                    normalize_old(item)
                    for item in old_items
                    if isinstance(item, dict)
                )
                if normalized
            ]

        except (
            json.JSONDecodeError,
            OSError,
            AttributeError,
            TypeError
        ) as exc:
            raise RuntimeError(
                f"فایل فعلی {OUT} قابل‌خواندن نیست؛ "
                "برای جلوگیری از پاک‌شدن آرشیو، ادامه داده نشد: "
                f"{exc}"
            ) from exc

    # Fetch first. If every source fails, the existing JSON is untouched.
    fresh = fetch_items()

    if not fresh:
        raise RuntimeError(
            "فید دریافت شد اما هیچ پست معتبری از تاریخ "
            "2026-08-23 به بعد پیدا نشد؛ "
            "فایل آرشیو تغییر نکرد."
        )

    merged = {
        entry["link"]: entry
        for entry in existing
    }

    for item in fresh:
        previous = merged.get(item["link"], {})

        images = list(dict.fromkeys(
            (item.get("images") or [])
            + (previous.get("images") or [])
        ))

        videos = list(dict.fromkeys(
            (item.get("videos") or [])
            + (previous.get("videos") or [])
        ))

        item["images"] = images
        item["videos"] = videos
        item["image"] = images[0] if images else ""

        item["media"] = (
            [{"type": "image", "url": url} for url in images]
            + [{"type": "video", "url": url} for url in videos]
        )

        if (
            not item.get("description")
            and previous.get("description")
        ):
            item["description"] = previous["description"]

        if not item.get("title") and previous.get("title"):
            item["title"] = previous["title"]

        merged[item["link"]] = item

    archived = sorted(
        merged.values(),
        key=lambda entry: (
            entry.get("date", ""),
            entry.get("id", "")
        ),
        reverse=True
    )[:MAX_ITEMS]

    payload = {
        "channel": CHANNEL,
        "archive_from": ARCHIVE_FROM.isoformat(),
        "updated_at": dt.datetime.now(
            dt.timezone.utc
        ).strftime("%Y-%m-%d %H:%M UTC"),
        "items": archived,
    }

    temp = OUT.with_suffix(".json.tmp")

    temp.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    temp.replace(OUT)

    image_count = sum(
        len(entry["images"])
        for entry in archived
    )

    video_count = sum(
        len(entry["videos"])
        for entry in archived
    )

    print(
        f"Saved {len(archived)} archived posts; "
        f"{len(fresh)} fetched in this run."
    )

    print(
        f"Images found: {image_count}; "
        f"videos found: {video_count}"
    )


if __name__ == "__main__":
    main()
