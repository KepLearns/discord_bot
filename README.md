# OpenAI Discord Personality + Voice Bot

Discord bot scaffold with:

- **Text chat** in server channels
- **Image-aware chat** (attach an image to `/chat`)
- **Voice input/output** (join voice, listen, transcribe, reply, speak)
- **Per-member personality memory** learned from message history

## Features

- Learns lightweight member profiles over time:
  - inferred traits
  - communication style
  - likes/dislikes
  - recent sample messages
- Uses profile memory to adapt tone and context in responses.
- Supports both:
  - mention-based / prefix chat in channels
  - slash commands for chat and voice controls

## Stack

- Python 3.11+
- [py-cord](https://docs.pycord.dev/) (Discord API + voice support)
- OpenAI Python SDK (responses + speech APIs)
- python-dotenv

## Setup

### 1) Install OS dependencies

Voice playback requires `ffmpeg`.

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg
```

### 2) Install Python dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3) Configure environment

```bash
cp .env.example .env
```

Fill in:

- `DISCORD_TOKEN`
- `OPENAI_API_KEY`

Optional model and behavior settings are documented in `.env.example`.

### 4) Discord bot settings

In the Discord developer portal:

- Enable **MESSAGE CONTENT INTENT**
- Enable **SERVER MEMBERS INTENT**
- Invite the bot with permissions including:
  - Send Messages
  - Read Message History
  - Connect
  - Speak
  - Use Voice Activity

### 5) Run

```bash
python main.py
```

## Commands

### Text/Image

- `/chat prompt:<text> [image:<attachment>]`
  - Chat with optional image context.
- `/profile [member]`
  - Show learned personality profile.
- `/learnnow [member]`
  - Force a profile re-learn from stored messages.

Also supported:
- Mention bot in channel: `@BotName <message>`
- Prefix chat: `!chat <message>` (configurable via `BOT_PREFIX`)

### Voice

- `/joinvoice` - join your current voice channel
- `/leavevoice` - leave voice channel
- `/voicesay text:<message>` - synthesize and speak text
- `/voicechatstart [chunk_seconds]` - start listen/transcribe/reply/speak loop
- `/voicechatstop` - stop voice loop

## Personality Memory

- Stored in `data/personalities.json` by default.
- Profile updates occur periodically as members chat.
- Use `/learnnow` for manual refresh.

## Notes and constraints

- Voice loop processes fixed windows (default 10s) and chooses the most substantial transcript in each window.
- For production use, consider:
  - richer conversation memory per channel/thread
  - moderation layer and content filters
  - stronger speaker diarization + overlap handling
  - rate limiting / budget controls
  - encrypted storage for profile data

## Project layout

```
.
├── bot
│   ├── __init__.py
│   ├── config.py
│   ├── discord_bot.py
│   ├── openai_client.py
│   └── personality_store.py
├── .env.example
├── main.py
├── README.md
└── requirements.txt
```
