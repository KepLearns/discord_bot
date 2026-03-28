from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    discord_token: str
    openai_api_key: str
    openai_model: str = "gpt-4.1-mini"
    voice_model: str = "gpt-4o-mini-transcribe"
    tts_model: str = "gpt-4o-mini-tts"
    tts_voice: str = "alloy"
    data_path: Path = Path("data/personalities.json")
    command_prefix: str = "!"
    listen_channel_only: bool = False

    @staticmethod
    def from_env() -> "Settings":
        discord_token = os.getenv("DISCORD_TOKEN", "").strip()
        openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not discord_token:
            raise ValueError("DISCORD_TOKEN is required")
        if not openai_api_key:
            raise ValueError("OPENAI_API_KEY is required")

        data_path = Path(os.getenv("PERSONALITY_DATA_PATH", "data/personalities.json"))
        listen_channel_only = os.getenv("LISTEN_CHANNEL_ONLY", "false").lower() in {"1", "true", "yes"}
        return Settings(
            discord_token=discord_token,
            openai_api_key=openai_api_key,
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            voice_model=os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe"),
            tts_model=os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
            tts_voice=os.getenv("OPENAI_TTS_VOICE", "alloy"),
            data_path=data_path,
            command_prefix=os.getenv("BOT_PREFIX", "!"),
            listen_channel_only=listen_channel_only,
        )
