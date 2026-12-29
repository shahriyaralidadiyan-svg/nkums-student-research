
import os
import json
import hashlib
import urllib.request
import urllib.parse
from pathlib import Path
from datetime import datetime, timezone


# ==========================================
# تنظیمات اصلی
# ==========================================

TOKEN = os.environ.get("BALE_BOT_TOKEN", "").strip()

BASE = "https://tapi.bale.ai/bot" + TOKEN

ROOT = Path(__file__).resolve().parent.parent

FEED_FILE = ROOT / "bale-feed.json"
OFFSET_FILE = ROOT / "bale-offset.json"
MEDIA_DIR = ROOT / "bale-media"

CHANNEL = "SRC_NKUMS"
CHANNEL_URL = "https://ble.ir/SRC_NKUMS"


if not TOKEN:
    raise RuntimeError(
        "BALE_BOT_TOKEN is not configured"
    )

MEDIA_DIR.mkdir(parents=True, exist_ok=True)


# ==========================================
# ارتباط با API بله
# ==========================================

def api(method, params=None):

    url = f"{BASE}/{method}"

    data = None

    if params is not None:
        data = json.dumps(params).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json"
        },
        method="POST" if data else "GET"
    )

    with urllib.request.urlopen(
        request,
        timeout=60
    ) as response:

        result = json.loads(
            response.read().decode("utf-8")
        )

    if not result.get("ok", False):
        raise RuntimeError(
            f"Bale API error in {method}: {result}"
        )

    return result.get("result")


# ==========================================
# دانلود فایل‌های رسانه‌ای
# ==========================================

def download_media(file_id, post_id):

    info = api(
        "getFile",
        {"file_id": file_id}
    )

    if not info or not info.get("file_path"):
        return None

    file_path = info["file_path"]

    extension = Path(file_path).suffix

    if not extension:
        extension = ".bin"

    safe_name = hashlib.sha256(
        f"{post_id}-{file_id}".encode("utf-8")
    ).hexdigest()[:20] + extension

    destination = MEDIA_DIR / safe_name

    if not destination.exists():

        encoded_path = urllib.parse.quote(
            file_path,
            safe="/"
        )

        url = (
            f"https://tapi.bale.ai/file/"
            f"bot{TOKEN}/{encoded_path}"
        )

        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "NKUMS-Bale-Archive/1.0"
            }
        )

        with urllib.request.urlopen(
            request,
            timeout=90
        ) as response:

            content = response.read()

        destination.write_bytes(content)

    return "bale-media/" + safe_name


# ==========================================
# خواندن و ذخیره اطلاعات JSON
# ==========================================

def load_json(path, default):

    try:

        return json.loads(
            path.read_text(encoding="utf-8")
        )

    except (OSError, ValueError):

        return default


def save_json(path, data):

    temporary = path.with_suffix(
        path.suffix + ".tmp"
    )

    temporary.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    temporary.replace(path)


# ==========================================
# شناسایی و دریافت تصاویر و ویدئوها
# ==========================================

def extract_media(message, post_id):

    media = []

    photo_sizes = message.get("photo") or []

    if photo_sizes:

        largest = max(
            photo_sizes,
            key=lambda item: item.get("file_size", 0)
        )

        file_id = largest.get("file_id")

        if file_id:

            local_path = download_media(
                file_id,
                post_id
            )

            if local_path:

                media.append({
                    "type": "photo",
                    "file": local_path
                })

    for kind in (
        "video",
        "document",
        "animation"
    ):

        item = message.get(kind)

        if item and item.get("file_id"):

            local_path = download_media(
                item["file_id"],
                f"{post_id}-{kind}"
            )

            if local_path:

                media.append({
                    "type": kind,
                    "file": local_path
                })

    return media


# ==========================================
# تابع اصلی دریافت پست‌های کانال
# ==========================================

def main():

    print("Starting Bale channel synchronization...")

    # خواندن آرشیو قبلی

    feed = load_json(
        FEED_FILE,
        {
            "channel": CHANNEL,
            "channel_url": CHANNEL_URL,
            "updated_at": None,
            "posts": []
        }
    )

    posts = feed.get("posts", [])

    if not isinstance(posts, list):
        posts = []

    # ساخت فهرست پست‌های قبلی برای جلوگیری از تکرار

    existing = {
        str(post.get("id")): post
        for post in posts
        if post.get("id") is not None
    }

    # خواندن آخرین شناسه دریافت‌شده

    offset_data = load_json(
        OFFSET_FILE,
        {"offset": 0}
    )

    offset = int(
        offset_data.get("offset", 0)
    )

    print(f"Current offset: {offset}")

    # دریافت پیام‌های جدید

    updates = api(
        "getUpdates",
        {
            "offset": offset,
            "timeout": 0,
            "limit": 100,
            "allowed_updates": [
                "message",
                "edited_message",
                "channel_post",
                "edited_channel_post"
            ]
        }
    ) or []

    newest_offset = offset

    imported = 0
    skipped = 0

    print(f"Received updates: {len(updates)}")

    # پردازش پیام‌های دریافتی

    for update in updates:

        update_id = int(
            update.get("update_id", 0)
        )

        newest_offset = max(
            newest_offset,
            update_id + 1
        )

        message = (
            update.get("channel_post")
            or update.get("edited_channel_post")
            or update.get("message")
            or update.get("edited_message")
        )

        if not message:
            skipped += 1
            continue

        chat = message.get("chat", {})

        username = str(
            chat.get("username", "")
        ).lstrip("@").lower()

        chat_type = str(
            chat.get("type", "")
        ).lower()

        # فقط پیام‌های کانال موردنظر ذخیره شوند

        if username and username != CHANNEL.lower():
            skipped += 1
            continue

        if chat_type and chat_type != "channel":
            skipped += 1
            continue

        if not username and chat_type != "channel":
            skipped += 1
            continue

        message_id = message.get("message_id")

        if message_id is None:
            skipped += 1
            continue

        post_id = str(message_id)

        old = existing.get(post_id, {})

        # دریافت متن پیام

        post_text = (
            message.get("text")
            or message.get("caption")
            or ""
        )

        # دریافت فایل‌های رسانه‌ای

        media = extract_media(
            message,
            post_id
        )

        # حفظ رسانه‌های قبلی هنگام ویرایش پیام

        if not media and old.get("media"):
            media = old["media"]

        images = [
            item["file"]
            for item in media
            if item.get("type") == "photo"
        ]

        # تبدیل تاریخ پیام

        timestamp = message.get("date")

        if timestamp:

            date_iso = datetime.fromtimestamp(
                int(timestamp),
                timezone.utc
            ).isoformat()

        else:

            date_iso = (
                old.get("date")
                or datetime.now(
                    timezone.utc
                ).isoformat()
            )

        # ساخت اطلاعات پست

        post = {
            "id": post_id,
            "message_id": message_id,
            "title": (
                post_text[:120]
                or "پست کانال کمیته"
            ),
            "text": post_text,
            "description": post_text,
            "date": date_iso,
            "link": CHANNEL_URL,
            "image": (
                images[0]
                if images
                else old.get("image")
            ),
            "images": (
                images
                or old.get("images", [])
            ),
            "media": media,
            "source": "bale"
        }

        if post_id not in existing:
            imported += 1

        existing[post_id] = post

        print(f"Processed post: {post_id}")

    # مرتب‌سازی پست‌ها بر اساس تاریخ

    feed["posts"] = sorted(
        existing.values(),
        key=lambda item: item.get("date", "")
    )

    feed["channel"] = CHANNEL
    feed["channel_url"] = CHANNEL_URL

    feed["updated_at"] = datetime.now(
        timezone.utc
    ).isoformat()

    # ذخیره آرشیو

    save_json(
        FEED_FILE,
        feed
    )

    # ذخیره آخرین offset

    save_json(
        OFFSET_FILE,
        {"offset": newest_offset}
    )

    # نمایش گزارش اجرا

    print("--------------------------------")

    print(
        f"Received updates: {len(updates)}"
    )

    print(
        f"New posts: {imported}"
    )

    print(
        f"Skipped updates: {skipped}"
    )

    print(
        f"Total archived posts: {len(feed['posts'])}"
    )

    print(
        f"Next offset: {newest_offset}"
    )

    print("--------------------------------")

    print("Bale synchronization finished.")


# ==========================================
# اجرای برنامه
# ==========================================

if __name__ == "__main__":
    main()
