from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from openai import OpenAI

from .personality_store import MemberProfile


class OpenAIService:
    def __init__(self, api_key: str, chat_model: str, transcribe_model: str, tts_model: str, tts_voice: str):
        self.client = OpenAI(api_key=api_key)
        self.chat_model = chat_model
        self.transcribe_model = transcribe_model
        self.tts_model = tts_model
        self.tts_voice = tts_voice

    def _base_system_prompt(self, profiles: list[MemberProfile]) -> str:
        profile_block = "\n\n".join(p.to_prompt_block() for p in profiles[:15]) or "No member profiles yet."
        return (
            "You are a Discord server AI companion.\n"
            "Rules:\n"
            "1) Be helpful, warm, concise.\n"
            "2) Adapt tone to known member personalities when available.\n"
            "3) Never impersonate a specific member.\n"
            "4) If asked harmful or disallowed content, refuse briefly and redirect safely.\n\n"
            "Known member personality memory:\n"
            f"{profile_block}\n"
        )

    def _to_input_text_item(self, text: str) -> dict[str, Any]:
        return {"type": "input_text", "text": text}

    def _to_input_image_item(self, image_url: str) -> dict[str, Any]:
        return {"type": "input_image", "image_url": image_url}

    def generate_chat_reply(
        self,
        user_text: str,
        member_name: str,
        profiles: list[MemberProfile],
        image_urls: list[str] | None = None,
    ) -> str:
        content_items: list[dict[str, Any]] = [self._to_input_text_item(f"{member_name}: {user_text}")]
        for image_url in image_urls or []:
            content_items.append(self._to_input_image_item(image_url))

        response = self.client.responses.create(
            model=self.chat_model,
            input=[
                {"role": "system", "content": [{"type": "input_text", "text": self._base_system_prompt(profiles)}]},
                {"role": "user", "content": content_items},
            ],
            temperature=0.7,
            max_output_tokens=400,
        )
        return (response.output_text or "").strip() or "I couldn't generate a response just now."

    def infer_profile_update(self, member_name: str, recent_messages: list[str]) -> dict[str, Any] | None:
        if not recent_messages:
            return None
        prompt = (
            "Extract a lightweight personality profile from the sample messages.\n"
            "Return strict JSON with keys: inferred_traits (string[]), communication_style (string), "
            "likes (string[]), dislikes (string[]).\n"
            "If unknown, return empty arrays / empty string values.\n\n"
            f"Member: {member_name}\n"
            "Messages:\n"
            + "\n".join(f"- {m}" for m in recent_messages[-12:])
        )
        response = self.client.responses.create(
            model=self.chat_model,
            input=prompt,
            temperature=0.2,
            max_output_tokens=300,
        )
        raw = (response.output_text or "").strip()
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return {
            "inferred_traits": [str(x) for x in parsed.get("inferred_traits", [])][:8],
            "communication_style": str(parsed.get("communication_style", ""))[:300],
            "likes": [str(x) for x in parsed.get("likes", [])][:8],
            "dislikes": [str(x) for x in parsed.get("dislikes", [])][:8],
        }

    def transcribe_audio_file(self, wav_path: Path) -> str:
        with wav_path.open("rb") as audio_file:
            transcript = self.client.audio.transcriptions.create(
                model=self.transcribe_model,
                file=audio_file,
            )
        return (getattr(transcript, "text", "") or "").strip()

    def synthesize_speech_to_mp3(self, text: str) -> Path:
        fd, tmp_path = tempfile.mkstemp(prefix="discord_tts_", suffix=".mp3")
        Path(tmp_path).unlink(missing_ok=True)
        out_path = Path(tmp_path)
        with self.client.audio.speech.with_streaming_response.create(
            model=self.tts_model,
            voice=self.tts_voice,
            input=text,
            response_format="mp3",
        ) as response:
            response.stream_to_file(out_path)
        return out_path
