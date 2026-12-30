
#!/usr/bin/env python3
"""Publish new Telegram archive posts to the Bale channel."""

import json
import mimetypes
import os
import re
import hashlib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FEED_FILE = ROOT / "telegram-feed.json"
STATE_FILE = ROOT / "telegram-bale-published.json"

TOKEN = os.environ.get("BALE_BOT_TOKEN", "").strip()
CHANNEL = "@SRC_NKUMS"
API = f"https://tapi.bale.ai/bot{TOKEN}/"


def api_json(method, payload):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        API + method,
        data=data,
        headers={"Content-Type": "application/json"},
    )

    with urllib.request.urlopen(req, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok", False):
        raise RuntimeError(f"Bale {method} failed: {result}")

    return result


def api_file(method, field, file_path, caption=""):
    file_path = Path(file_path)
    mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    boundary = "----NKUMSBALEUPLOADBOUNDARY"

    fields = {"chat_id": CHANNEL}

    if caption:
        fields["caption"] = caption

    chunks = []

    for key, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),
            str(value).encode("utf-8"),
            b"\r\n",
        ])

    chunks.extend([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="{field}"; filename="{file_path.name}"\r\n'.encode(),
        f"Content-Type: {mime}\r\n\r\n".encode(),
        file_path.read_bytes(),
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])

    req = urllib.request.Request(
        API + method,
        data=b"".join(chunks),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}"
        },
    )

    with urllib.request.urlopen(req, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok", False):
        raise RuntimeError(f"Bale {method} failed: {result}")


def post_id(post):
    link = post.get("link", "")
    match = re.search(r"/(\d+)(?:$|[?#])", link)

    if match:
        return match.group(1)

    raw = (
        post.get("title", "") +
        post.get("date", "") +
        post.get("description", "")
    )

    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def post_text(post):
    parts = []

    title = (post.get("title") or "").strip()
    description = (post.get("description") or "").strip()
    link = (post.get("link") or "").strip()

    if title:
        parts.append(title)

    if description and description != title:
        parts.append(description)

    if link:
        parts.append("مشاهده پست اصلی در تلگرام:\n" + link)

    return "\n\n".join(parts).strip() or "پست جدید کمیته تحقیقات و فناوری"


def media_path(url):
    if not url:
        return None

    if url.startswith("./"):
        url = url[2:]

    if url.startswith("media/telegram/"):
        path = (ROOT / url).resolve()

        if path.is_file() and ROOT.resolve() in path.parents:
            return path

    return None


def send_text(text):
    text = (text or "").strip()

    if not text:
        return

    # Split long messages into safe-sized chunks.
    while text:
        chunk = text[:4000]
        text = text[4000:]

        api_json("sendMessage", {
            "chat_id": CHANNEL,
            "text": chunk,
        })


def send_media(entry, caption=""):
    kind = entry.get("type", "image")
    path = media_path(entry.get("url", ""))

    if not path:
        raise RuntimeError(
            "Media file is not available locally: " +
            str(entry.get("url", ""))
        )

    if kind == "video":
        api_file("sendVideo", "video", path, caption)
    else:
        api_file("sendPhoto", "photo", path, caption)


def publish_post(post):
    text = post_text(post)

    media = post.get("media", [])

    if not isinstance(media, list):
        media = []

    valid_media = [
        entry for entry in media
        if isinstance(entry, dict)
    ]

    # No media: publish the text as a normal message.
    if not valid_media:
        send_text(text)
        return

    # Put the text under the first photo/video.
    # Bale captions are limited, so keep the remainder separately.
    caption = text[:1000]
    remaining_text = text[1000:]

    for index, entry in enumerate(valid_media):
        send_media(
            entry,
            caption if index == 0 else ""
        )

    # Publish any text exceeding the caption limit.
    if remaining_text.strip():
        send_text(remaining_text)


def main():
    if not TOKEN:
        raise RuntimeError("BALE_BOT_TOKEN is not configured.")

    if not FEED_FILE.exists():
        raise RuntimeError("telegram-feed.json was not found.")

    feed = json.loads(FEED_FILE.read_text(encoding="utf-8"))
    posts = feed.get("items", [])

    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        published = set(state.get("published_ids", []))

    else:
        # First run: register existing posts without sending old content.
        published = {post_id(p) for p in posts}

        STATE_FILE.write_text(
            json.dumps(
                {"published_ids": sorted(published)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        print("Initial setup complete. Existing posts will not be sent.")
        print("New Telegram posts will be published on the next run.")
        return

    new_posts = []

    for post in posts:
        pid = post_id(post)

        if pid not in published:
            new_posts.append((pid, post))

    # Send older unseen posts first.
    new_posts.reverse()

    sent_count = 0

    for pid, post in new_posts:
        print(f"Publishing Telegram post {pid} to Bale...")

        publish_post(post)

        published.add(pid)

        STATE_FILE.write_text(
            json.dumps(
                {"published_ids": sorted(published)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        sent_count += 1
        print(f"Successfully published post {pid}.")

    print(f"Finished. Newly published posts: {sent_count}")


if __name__ == "__main__":
    main()
