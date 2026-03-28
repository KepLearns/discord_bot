from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class MemberProfile:
    user_id: int
    display_name: str
    inferred_traits: list[str] = field(default_factory=list)
    communication_style: str = ""
    likes: list[str] = field(default_factory=list)
    dislikes: list[str] = field(default_factory=list)
    sample_messages: list[str] = field(default_factory=list)
    last_updated: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_prompt_block(self) -> str:
        traits = ", ".join(self.inferred_traits) if self.inferred_traits else "unknown"
        likes = ", ".join(self.likes) if self.likes else "unknown"
        dislikes = ", ".join(self.dislikes) if self.dislikes else "unknown"
        style = self.communication_style or "unknown"
        samples = "\n".join(f"- {msg}" for msg in self.sample_messages[-5:]) or "- (none)"
        return (
            f"Member: {self.display_name} ({self.user_id})\n"
            f"Traits: {traits}\n"
            f"Communication style: {style}\n"
            f"Likes: {likes}\n"
            f"Dislikes: {dislikes}\n"
            f"Recent examples:\n{samples}"
        )

    @staticmethod
    def from_dict(payload: dict[str, Any]) -> "MemberProfile":
        return MemberProfile(
            user_id=int(payload.get("user_id", 0)),
            display_name=str(payload.get("display_name", "Unknown")),
            inferred_traits=[str(x) for x in payload.get("inferred_traits", [])],
            communication_style=str(payload.get("communication_style", "")),
            likes=[str(x) for x in payload.get("likes", [])],
            dislikes=[str(x) for x in payload.get("dislikes", [])],
            sample_messages=[str(x) for x in payload.get("sample_messages", [])],
            last_updated=str(payload.get("last_updated", datetime.now(UTC).isoformat())),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "display_name": self.display_name,
            "inferred_traits": self.inferred_traits,
            "communication_style": self.communication_style,
            "likes": self.likes,
            "dislikes": self.dislikes,
            "sample_messages": self.sample_messages[-20:],
            "last_updated": self.last_updated,
        }


class PersonalityStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db: dict[str, dict[str, Any]] = {"guilds": {}}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and "guilds" in payload:
                self._db = payload
        except json.JSONDecodeError:
            self._db = {"guilds": {}}

    def save(self) -> None:
        self.path.write_text(json.dumps(self._db, indent=2), encoding="utf-8")

    def _guild(self, guild_id: int) -> dict[str, Any]:
        guild_key = str(guild_id)
        guild = self._db["guilds"].setdefault(guild_key, {"members": {}})
        return guild

    def get_profile(self, guild_id: int, user_id: int) -> MemberProfile | None:
        guild = self._guild(guild_id)
        payload = guild["members"].get(str(user_id))
        if not payload:
            return None
        return MemberProfile.from_dict(payload)

    def upsert_profile(self, guild_id: int, profile: MemberProfile) -> None:
        guild = self._guild(guild_id)
        profile.last_updated = datetime.now(UTC).isoformat()
        guild["members"][str(profile.user_id)] = profile.to_dict()
        self.save()

    def remember_message(self, guild_id: int, user_id: int, display_name: str, message: str) -> None:
        profile = self.get_profile(guild_id, user_id) or MemberProfile(user_id=user_id, display_name=display_name)
        profile.display_name = display_name
        trimmed = message.strip()
        if trimmed:
            profile.sample_messages = (profile.sample_messages + [trimmed])[-20:]
        self.upsert_profile(guild_id, profile)

    def all_profiles(self, guild_id: int) -> list[MemberProfile]:
        guild = self._guild(guild_id)
        members = guild.get("members", {})
        return [MemberProfile.from_dict(x) for x in members.values()]
