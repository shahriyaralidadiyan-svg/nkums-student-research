
#!/usr/bin/env python3
"""Fetch public Telegram channel posts and write a JSON feed."""

import datetime as dt
import html
import json
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

CHANNEL = "SRC_NKUMS"
PAGE_URL = f"https://t.me/s/{CHANNEL}"
OUT = Path("telegram-feed.json")


class MessageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.post = {
            "title": "",
            "description": "",
            "link": "",
            "image": "",
            "date": ""
        }
        self.text_depth = 0
        self.text_parts = []
        self.found_text = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "")

        if tag == "div" and "tgme_widget_message" in classes.split():
            post_id = attrs.get("data-post", "")
            if post_id:
                self.post["link"] = "https://t.me/" + post_id

        if tag == "time":
            self.post["date"] = attrs.get("datetime", "")

        if tag == "div" and "tgme_widget_message_text" in classes.split():
            self.text_depth = 1
            self.found_text = True
        elif self.text_depth and tag == "div":
            self.text_depth += 1

        if tag == "div" and (
            "tgme_widget_message_photo_wrap" in classes.split()
            or "tgme_widget_message_video_thumb" in classes.split()
        ):
            style = attrs.get("style", "")
            match = re.search(
                r"background-image\s*:\s*url\(['\"]?(.*?)['\"]?\)",
                style,
                re.I
            )
            if match and not self.post["image"]:
                self.post["image"] = html.unescape(match.group(1))

        if tag == "img" and not self.post["image"]:
            src = attrs.get("src", "")
            if src.startswith("https://"):
                self.post["image"] = src

    def handle_endtag(self, tag):
        if tag == "div" and self.text_depth:
            self.text_depth -= 1

    def handle_data(self, data):
        if self.text_depth:
            value = data.strip()
            if value:
                self.text_parts.append(value)

    def result(self):
        description = " ".join(self.text_parts)
        description = re.sub(r"\s+", " ", description).strip()

        self.post["description"] = description
        self.post["title"] = (
            description[:110] if description else "پست کانال کمیته"
        )

        return self.post


def main():
    request = urllib.request.Request(
        PAGE_URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9"
        }
    )

    with urllib.request.urlopen(request, timeout=45) as response:
        page = response.read().decode("utf-8", errors="replace")

    starts = [
        match.start()
        for match in re.finditer(
            r'<div[^>]+class="[^"]*tgme_widget_message_wrap',
            page
        )
    ]

    items = []

    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(page)
        chunk = page[start:end]

        parser = MessageParser()
        parser.feed(chunk)
        item = parser.result()

        if item["link"] and (
            item["description"] or item["image"]
        ):
            items.append(item)

    unique = {}
    for item in items:
        unique[item["link"]] = item

    items = list(unique.values())[-30:][::-1]

    payload = {
        "channel": CHANNEL,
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

    if not items:
        raise RuntimeError(
            "No Telegram posts were found. Check the public channel page."
        )


if __name__ == "__main__":
    main()
