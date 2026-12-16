import os
import sys
from pathlib import Path

import requests

from monitor import BASE_DIR, load_dotenv


def discover_chats(token: str) -> list[dict]:
    """Fetch recent updates from Telegram getUpdates and extract unique chats."""
    response = requests.get(
        f"https://api.telegram.org/bot{token}/getUpdates",
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API error: {data}")

    chats: dict[int | str, dict] = {}
    for update in data.get("result", []):
        for key in ("message", "edited_message", "channel_post", "edited_channel_post", "my_chat_member"):
            payload = update.get(key)
            if isinstance(payload, dict) and isinstance(payload.get("chat"), dict):
                chat = payload["chat"]
                chat_id = chat.get("id")
                if chat_id is not None:
                    chats[chat_id] = chat
    return list(chats.values())


def main() -> int:
    """Read bot token and print discovered Telegram chat IDs."""
    load_dotenv(BASE_DIR / ".env")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        token = input("Paste your TELEGRAM_BOT_TOKEN from @BotFather: ").strip()
    if not token:
        print("No token provided.", file=sys.stderr)
        return 1

    chats = discover_chats(token)
    if not chats:
        print(
            "No recent chats found.\n"
            "1) Open your bot in Telegram and press Start (send any message like 'hi'), OR\n"
            "2) Add your bot as Administrator to a channel/group and post a message there,\n"
            "then run this script again."
        )
        return 0

    print("\nDiscovered Telegram chats:")
    for chat in chats:
        chat_id = chat.get("id")
        chat_type = chat.get("type", "unknown")
        label = chat.get("title") or chat.get("username") or " ".join(
            part for part in (chat.get("first_name"), chat.get("last_name")) if part
        )
        username = f" (@{chat['username']})" if chat.get("username") else ""
        print(f"  - Chat ID: {chat_id} | Type: {chat_type} | Name: {label}{username}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
