#!/usr/bin/env python3
"""Read-only diagnostic for Bale bot access to recent updates."""
import json, os, sys, urllib.parse, urllib.request

TOKEN = os.environ.get('BALE_BOT_TOKEN', '').strip()
if not TOKEN:
    raise SystemExit('ERROR: GitHub Secret BALE_BOT_TOKEN is missing.')
BASE = f'https://tapi.bale.ai/bot{TOKEN}'

def api(method, params=None):
    url = f'{BASE}/{method}'
    if params:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent':'NKUMS-Bale-Diagnostic/1.0'})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.loads(res.read().decode('utf-8'))
    if not data.get('ok'):
        raise RuntimeError(f'{method} failed: {data.get("description", "unknown API error")}')
    return data.get('result')

me = api('getMe')
print('BOT_AUTH_OK=true')
print('BOT_USERNAME=@' + str(me.get('username', 'unknown')))
webhook = api('getWebhookInfo') or {}
webhook_url = webhook.get('url') or ''
print('WEBHOOK_CONFIGURED=' + ('yes' if webhook_url else 'no'))
if webhook_url:
    print('UPDATE_CHECK=skipped_due_to_webhook')
    print('ACTION=Webhook is configured. Do not call getUpdates until webhook handling is deliberately changed.')
    sys.exit(0)

updates = api('getUpdates', {'limit': 100, 'timeout': 0}) or []
print(f'UPDATES_RETURNED={len(updates)}')
found = 0
for update in updates:
    msg = update.get('channel_post') or update.get('message') or update.get('edited_channel_post') or update.get('edited_message')
    if not msg:
        print('UPDATE', update.get('update_id'), 'keys=' + ','.join(sorted(update.keys())))
        continue
    chat = msg.get('chat') or {}
    username = str(chat.get('username') or '').lstrip('@')
    if username.lower() == 'src_nkums' or chat.get('type') == 'channel':
        found += 1
        text = msg.get('text') or msg.get('caption') or ''
        photos = msg.get('photo') or []
        print('CHANNEL_UPDATE_FOUND=true')
        print('UPDATE_ID=' + str(update.get('update_id')))
        print('CHAT_TYPE=' + str(chat.get('type', 'unknown')))
        print('CHAT_USERNAME=@' + username if username else 'CHAT_USERNAME=not_returned')
        print('CHAT_TITLE=' + str(chat.get('title', 'not_returned')))
        print('MESSAGE_ID=' + str(msg.get('message_id', 'unknown')))
        print('TEXT_OR_CAPTION=' + (text[:350].replace('\n', ' | ') if text else '[no text/caption]'))
        print('PHOTO_SIZES=' + str(len(photos)))
        print('HAS_VIDEO=' + str(bool(msg.get('video'))).lower())
        print('HAS_DOCUMENT=' + str(bool(msg.get('document'))).lower())
if not found:
    print('CHANNEL_UPDATE_FOUND=false')
    print('ACTION=No update for @SRC_NKUMS was visible. Confirm the test post was published after the bot became admin, then publish one new text+photo post and rerun.')
else:
    print(f'CHANNEL_UPDATES_FOUND={found}')
    print('NOTE=This diagnostic does not advance the update offset; it does not intentionally consume updates.')
