"""Send messages to the owner's private Discord server.

Sending is split from transport so tests never touch Discord: the
:class:`DiscordNotifier` redacts and splits messages, and a ``Transport``
delivers them. :class:`DiscordRestTransport` is the real one; it logs in over
HTTPS, posts, and disconnects (no long-running gateway connection needed).

Mentions are disabled on every message, so the bot can never ping @everyone.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Protocol

from notify.redact import redact
from observability import runlog

DISCORD_LIMIT = 2000


class Channel(StrEnum):
    ALERTS = "alerts"
    DAILY = "daily"
    WEEKLY_MEMO = "weekly_memo"
    MONTHLY_PLAN = "monthly_plan"
    SYSTEM = "system"


class Transport(Protocol):
    async def send(self, channel_id: int, chunks: list[str]) -> None: ...


def split_message(text: str, limit: int = DISCORD_LIMIT) -> list[str]:
    """Split on line breaks into chunks Discord accepts; hard-wrap overlong lines."""
    chunks: list[str] = []
    current = ""
    for line in text.splitlines():
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current.strip():
        chunks.append(current)
    return chunks or ["(empty message)"]


class DiscordNotifier:
    def __init__(self, transport: Transport, channels: Mapping[Channel, int]) -> None:
        self._transport = transport
        self._channels = dict(channels)

    async def send(self, channel: Channel, text: str) -> list[str]:
        """Redact, split and send. Returns the chunks actually sent."""
        channel_id = self._channels.get(channel)
        if channel_id is None:
            raise RuntimeError(f"no Discord channel configured for #{channel.value}")
        chunks = split_message(redact(text))
        # Logged: channel, number of parts, characters, latency, status. Not the text.
        with runlog.current().timed(
            "discord_post", channel=channel.value, parts=len(chunks), chars=sum(map(len, chunks))
        ):
            await self._transport.send(channel_id, chunks)
        return chunks


class DiscordRestTransport:
    """Real transport using discord.py's HTTP client (no gateway, no intents)."""

    def __init__(self, token: str) -> None:
        self.__token = token

    def __repr__(self) -> str:
        return "DiscordRestTransport(token=<hidden>)"

    async def send(self, channel_id: int, chunks: list[str]) -> None:
        import discord

        client = discord.Client(intents=discord.Intents.none())
        try:
            await client.login(self.__token)
            channel = await client.fetch_channel(channel_id)
            if not isinstance(channel, discord.abc.Messageable):
                raise RuntimeError("configured Discord channel cannot receive messages")
            for chunk in chunks:
                await channel.send(chunk, allowed_mentions=discord.AllowedMentions.none())
        finally:
            await client.close()
