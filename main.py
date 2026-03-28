from __future__ import annotations

from dotenv import load_dotenv

from bot.config import Settings
from bot.discord_bot import create_bot


def main() -> None:
    load_dotenv()
    settings = Settings.from_env()
    bot = create_bot(settings)
    bot.run(settings.discord_token)


if __name__ == "__main__":
    main()
