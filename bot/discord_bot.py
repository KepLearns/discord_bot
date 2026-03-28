from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import discord
from discord.ext import commands

from .config import Settings
from .openai_client import OpenAIService
from .personality_store import MemberProfile, PersonalityStore


def _split_message(text: str, limit: int = 1900) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = []
    current_len = 0
    for word in text.split():
        if current_len + len(word) + 1 > limit and current:
            chunks.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += len(word) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


@dataclass
class VoiceSession:
    guild_id: int
    text_channel_id: int
    chunk_seconds: int = 10
    active: bool = True
    task: asyncio.Task[None] | None = None


class PersonalityDiscordBot(commands.Bot):
    def __init__(self, settings: Settings):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.voice_states = True
        super().__init__(command_prefix=settings.command_prefix, intents=intents)

        self.settings = settings
        self.store = PersonalityStore(settings.data_path)
        self.ai = OpenAIService(
            api_key=settings.openai_api_key,
            chat_model=settings.openai_model,
            transcribe_model=settings.voice_model,
            tts_model=settings.tts_model,
            tts_voice=settings.tts_voice,
        )
        self._message_counter: dict[tuple[int, int], int] = {}
        self._voice_sessions: dict[int, VoiceSession] = {}

        self._register_slash_commands()

    async def on_ready(self) -> None:
        print(f"Logged in as {self.user} (id={self.user.id if self.user else 'unknown'})")

    async def on_message(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return

        self.store.remember_message(message.guild.id, message.author.id, message.author.display_name, message.content)
        await self._maybe_refresh_profile(message.guild.id, message.author.id, message.author.display_name)

        should_reply = self._should_reply_to_message(message)
        if should_reply:
            prompt = self._extract_prompt(message)
            image_urls = self._extract_image_urls(message.attachments)
            if prompt or image_urls:
                await message.channel.typing()
                profiles = self.store.all_profiles(message.guild.id)
                reply = await asyncio.to_thread(
                    self.ai.generate_chat_reply,
                    prompt or "Please describe this image.",
                    message.author.display_name,
                    profiles,
                    image_urls,
                )
                for chunk in _split_message(reply):
                    await message.channel.send(chunk)

        await self.process_commands(message)

    def _register_slash_commands(self) -> None:
        @self.slash_command(name="chat", description="Chat with the bot (text + optional image)")
        async def chat(
            ctx: discord.ApplicationContext,
            prompt: str,
            image: discord.Option(discord.Attachment, required=False, description="Optional image attachment") = None,
        ) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server channel.", ephemeral=True)
                return
            await ctx.defer()
            self.store.remember_message(ctx.guild.id, ctx.author.id, ctx.author.display_name, prompt)
            await self._maybe_refresh_profile(ctx.guild.id, ctx.author.id, ctx.author.display_name)
            image_urls = [image.url] if image and (image.content_type or "").startswith("image/") else []
            profiles = self.store.all_profiles(ctx.guild.id)
            reply = await asyncio.to_thread(
                self.ai.generate_chat_reply,
                prompt,
                ctx.author.display_name,
                profiles,
                image_urls,
            )
            chunks = _split_message(reply)
            if not chunks:
                await ctx.followup.send("No response produced.")
                return
            await ctx.followup.send(chunks[0])
            for chunk in chunks[1:]:
                await ctx.channel.send(chunk)

        @self.slash_command(name="profile", description="Show learned personality profile for a server member")
        async def profile(
            ctx: discord.ApplicationContext,
            member: discord.Option(discord.Member, required=False, description="Member to inspect") = None,
        ) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            target = member or ctx.author
            profile_obj = self.store.get_profile(ctx.guild.id, target.id)
            if not profile_obj:
                await ctx.respond(f"No learned profile yet for **{target.display_name}**.", ephemeral=True)
                return
            await ctx.respond(f"```{profile_obj.to_prompt_block()}```", ephemeral=True)

        @self.slash_command(name="learnnow", description="Force-refresh a personality profile from saved messages")
        async def learnnow(
            ctx: discord.ApplicationContext,
            member: discord.Option(discord.Member, required=False, description="Member to learn") = None,
        ) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            target = member or ctx.author
            await ctx.defer(ephemeral=True)
            changed = await self._refresh_profile(ctx.guild.id, target.id, target.display_name)
            if changed:
                await ctx.followup.send(f"Updated profile for **{target.display_name}**.")
            else:
                await ctx.followup.send(f"Not enough data yet to update **{target.display_name}**.")

        @self.slash_command(name="joinvoice", description="Join your current voice channel")
        async def joinvoice(ctx: discord.ApplicationContext) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            member = ctx.author
            if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
                await ctx.respond("Join a voice channel first.", ephemeral=True)
                return

            channel = member.voice.channel
            voice_client = ctx.guild.voice_client
            if voice_client and voice_client.is_connected():
                await voice_client.move_to(channel)
            else:
                await channel.connect()
            await ctx.respond(f"Joined **{channel.name}**.")

        @self.slash_command(name="leavevoice", description="Leave voice channel and stop voice chat mode")
        async def leavevoice(ctx: discord.ApplicationContext) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            await self._stop_voice_session(ctx.guild.id)
            voice_client = ctx.guild.voice_client
            if voice_client and voice_client.is_connected():
                await voice_client.disconnect(force=True)
                await ctx.respond("Left the voice channel.")
            else:
                await ctx.respond("I am not in voice right now.", ephemeral=True)

        @self.slash_command(name="voicesay", description="Speak a text response in connected voice channel")
        async def voicesay(ctx: discord.ApplicationContext, text: str) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            voice_client = ctx.guild.voice_client
            if not voice_client or not voice_client.is_connected():
                await ctx.respond("Join me to voice first with /joinvoice.", ephemeral=True)
                return
            await ctx.defer()
            await self._speak_text(voice_client, text)
            await ctx.followup.send("Spoken.")

        @self.slash_command(name="voicechatstart", description="Start voice listen/reply loop in current voice channel")
        async def voicechatstart(
            ctx: discord.ApplicationContext,
            chunk_seconds: discord.Option(int, required=False, description="Recording window in seconds") = 10,
        ) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            if chunk_seconds < 5:
                chunk_seconds = 5
            if chunk_seconds > 20:
                chunk_seconds = 20

            member = ctx.author
            if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
                await ctx.respond("Join a voice channel first.", ephemeral=True)
                return

            channel = member.voice.channel
            voice_client = ctx.guild.voice_client
            if voice_client and voice_client.is_connected():
                await voice_client.move_to(channel)
            else:
                await channel.connect()

            existing = self._voice_sessions.get(ctx.guild.id)
            if existing and existing.active:
                await ctx.respond("Voice chat loop is already running.", ephemeral=True)
                return

            session = VoiceSession(guild_id=ctx.guild.id, text_channel_id=ctx.channel_id, chunk_seconds=chunk_seconds)
            session.task = asyncio.create_task(self._voice_loop(session))
            self._voice_sessions[ctx.guild.id] = session
            await ctx.respond(
                f"Voice chat mode started in **{channel.name}**. "
                f"I'll listen every {chunk_seconds}s and reply by voice + text."
            )

        @self.slash_command(name="voicechatstop", description="Stop voice listen/reply loop")
        async def voicechatstop(ctx: discord.ApplicationContext) -> None:
            if not ctx.guild:
                await ctx.respond("Use this command in a server.", ephemeral=True)
                return
            stopped = await self._stop_voice_session(ctx.guild.id)
            if stopped:
                await ctx.respond("Voice chat loop stopped.")
            else:
                await ctx.respond("Voice chat loop is not running.", ephemeral=True)

    async def _maybe_refresh_profile(self, guild_id: int, user_id: int, display_name: str) -> None:
        key = (guild_id, user_id)
        current = self._message_counter.get(key, 0) + 1
        self._message_counter[key] = current
        if current % 5 == 0:
            await self._refresh_profile(guild_id, user_id, display_name)

    async def _refresh_profile(self, guild_id: int, user_id: int, display_name: str) -> bool:
        profile = self.store.get_profile(guild_id, user_id)
        if not profile or len(profile.sample_messages) < 3:
            return False
        learned = await asyncio.to_thread(
            self.ai.infer_profile_update,
            display_name,
            profile.sample_messages,
        )
        if not learned:
            return False
        profile.inferred_traits = learned["inferred_traits"]
        profile.communication_style = learned["communication_style"]
        profile.likes = learned["likes"]
        profile.dislikes = learned["dislikes"]
        self.store.upsert_profile(guild_id, profile)
        return True

    def _extract_image_urls(self, attachments: Iterable[discord.Attachment]) -> list[str]:
        image_urls: list[str] = []
        for attachment in attachments:
            if (attachment.content_type or "").startswith("image/"):
                image_urls.append(attachment.url)
        return image_urls

    def _should_reply_to_message(self, message: discord.Message) -> bool:
        if self.settings.listen_channel_only:
            return True
        if self.user and self.user.mentioned_in(message):
            return True
        return message.content.strip().startswith(f"{self.settings.command_prefix}chat")

    def _extract_prompt(self, message: discord.Message) -> str:
        text = message.content or ""
        if self.user:
            text = text.replace(self.user.mention, "").replace(f"<@!{self.user.id}>", "")
        prefix = f"{self.settings.command_prefix}chat"
        if text.strip().startswith(prefix):
            text = text.strip()[len(prefix) :]
        return text.strip()

    async def _stop_voice_session(self, guild_id: int) -> bool:
        session = self._voice_sessions.get(guild_id)
        if not session or not session.active:
            return False
        session.active = False
        guild = self.get_guild(guild_id)
        if guild and guild.voice_client and guild.voice_client.recording:
            guild.voice_client.stop_recording()
        if session.task:
            session.task.cancel()
            try:
                await session.task
            except asyncio.CancelledError:
                pass
        self._voice_sessions.pop(guild_id, None)
        return True

    async def _voice_loop(self, session: VoiceSession) -> None:
        try:
            while session.active:
                guild = self.get_guild(session.guild_id)
                if not guild:
                    return
                voice_client = guild.voice_client
                if not voice_client or not voice_client.is_connected():
                    return

                sink = discord.sinks.WaveSink()
                done_event = asyncio.Event()
                wav_files: list[tuple[int, Path]] = []
                loop = asyncio.get_running_loop()

                try:
                    voice_client.start_recording(
                        sink,
                        self._on_recording_finished,
                        wav_files,
                        done_event,
                        loop,
                    )
                except Exception:
                    await asyncio.sleep(1.0)
                    continue

                await asyncio.sleep(session.chunk_seconds)
                if voice_client.recording:
                    voice_client.stop_recording()
                await done_event.wait()

                transcript_bucket: list[tuple[int, str]] = []
                for user_id, wav_path in wav_files:
                    try:
                        text = await asyncio.to_thread(self.ai.transcribe_audio_file, wav_path)
                    finally:
                        wav_path.unlink(missing_ok=True)
                    if text:
                        transcript_bucket.append((user_id, text))

                if not transcript_bucket:
                    await asyncio.sleep(0.25)
                    continue

                speaker_id, spoken_text = max(transcript_bucket, key=lambda item: len(item[1]))
                member = guild.get_member(speaker_id)
                speaker_name = member.display_name if member else f"User {speaker_id}"
                self.store.remember_message(guild.id, speaker_id, speaker_name, spoken_text)
                await self._maybe_refresh_profile(guild.id, speaker_id, speaker_name)

                profiles = self.store.all_profiles(guild.id)
                reply = await asyncio.to_thread(
                    self.ai.generate_chat_reply,
                    spoken_text,
                    speaker_name,
                    profiles,
                    [],
                )

                channel = self.get_channel(session.text_channel_id)
                if channel is not None and hasattr(channel, "send"):
                    for chunk in _split_message(f"🎙️ **{speaker_name}**: {spoken_text}\n🤖 {reply}"):
                        await channel.send(chunk)
                await self._speak_text(voice_client, reply)
                await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            pass

    def _on_recording_finished(
        self,
        sink: discord.sinks.WaveSink,
        wav_files: list[tuple[int, Path]],
        done_event: asyncio.Event,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        try:
            for user_id, audio_data in sink.audio_data.items():
                if not audio_data.file:
                    continue
                audio_data.file.seek(0)
                tmp_path = Path(f"/tmp/discord_recording_{user_id}_{id(audio_data)}.wav")
                tmp_path.write_bytes(audio_data.file.read())
                wav_files.append((int(user_id), tmp_path))
        finally:
            loop.call_soon_threadsafe(done_event.set)

    async def _speak_text(self, voice_client: discord.VoiceClient, text: str) -> None:
        safe_text = text.strip()
        if not safe_text:
            return
        audio_path = await asyncio.to_thread(self.ai.synthesize_speech_to_mp3, safe_text[:1200])
        try:
            while voice_client.is_playing():
                await asyncio.sleep(0.15)

            loop = asyncio.get_running_loop()
            done_event = asyncio.Event()

            def _after_playback(_: Exception | None) -> None:
                loop.call_soon_threadsafe(done_event.set)

            voice_client.play(discord.FFmpegPCMAudio(str(audio_path)), after=_after_playback)
            await done_event.wait()
        finally:
            audio_path.unlink(missing_ok=True)


def create_bot(settings: Settings) -> PersonalityDiscordBot:
    return PersonalityDiscordBot(settings=settings)
