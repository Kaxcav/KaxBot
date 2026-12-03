# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=1.9,<2", "httpx>=0.27,<1"]
# ///
"""MCP server that administers Discord guilds through the KaxBot bot account.

It talks to the Discord REST API only (no gateway connection), so it runs next to
a live KaxBot instance using the same token without kicking it offline.

Token lookup order: ``DISCORD_BOT_TOKEN`` / ``KAXBOT_TOKEN`` environment variables,
then the ``KEY=VALUE`` file at ``$KAXBOT_MCP_ENV`` (default
``~/.config/kaxbot-mcp/env``). ``KAXBOT_GUILD_ID`` sets the default guild.

Run with ``uv run --script tools/discord_mcp.py`` (stdio transport).
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx
from mcp.server.fastmcp import FastMCP

API = "https://discord.com/api/v10"
MAX_RETRIES = 4

PERMISSIONS: dict[str, int] = {
    name: 1 << bit
    for name, bit in {
        "CREATE_INSTANT_INVITE": 0,
        "KICK_MEMBERS": 1,
        "BAN_MEMBERS": 2,
        "ADMINISTRATOR": 3,
        "MANAGE_CHANNELS": 4,
        "MANAGE_GUILD": 5,
        "ADD_REACTIONS": 6,
        "VIEW_AUDIT_LOG": 7,
        "PRIORITY_SPEAKER": 8,
        "STREAM": 9,
        "VIEW_CHANNEL": 10,
        "SEND_MESSAGES": 11,
        "SEND_TTS_MESSAGES": 12,
        "MANAGE_MESSAGES": 13,
        "EMBED_LINKS": 14,
        "ATTACH_FILES": 15,
        "READ_MESSAGE_HISTORY": 16,
        "MENTION_EVERYONE": 17,
        "USE_EXTERNAL_EMOJIS": 18,
        "VIEW_GUILD_INSIGHTS": 19,
        "CONNECT": 20,
        "SPEAK": 21,
        "MUTE_MEMBERS": 22,
        "DEAFEN_MEMBERS": 23,
        "MOVE_MEMBERS": 24,
        "USE_VAD": 25,
        "CHANGE_NICKNAME": 26,
        "MANAGE_NICKNAMES": 27,
        "MANAGE_ROLES": 28,
        "MANAGE_WEBHOOKS": 29,
        "MANAGE_GUILD_EXPRESSIONS": 30,
        "USE_APPLICATION_COMMANDS": 31,
        "REQUEST_TO_SPEAK": 32,
        "MANAGE_EVENTS": 33,
        "MANAGE_THREADS": 34,
        "CREATE_PUBLIC_THREADS": 35,
        "CREATE_PRIVATE_THREADS": 36,
        "USE_EXTERNAL_STICKERS": 37,
        "SEND_MESSAGES_IN_THREADS": 38,
        "USE_EMBEDDED_ACTIVITIES": 39,
        "MODERATE_MEMBERS": 40,
        "VIEW_CREATOR_MONETIZATION_ANALYTICS": 41,
        "USE_SOUNDBOARD": 42,
        "CREATE_GUILD_EXPRESSIONS": 43,
        "CREATE_EVENTS": 44,
        "USE_EXTERNAL_SOUNDS": 45,
        "SEND_VOICE_MESSAGES": 46,
        "SEND_POLLS": 49,
        "USE_EXTERNAL_APPS": 50,
        "PIN_MESSAGES": 51,
    }.items()
}

CHANNEL_TYPES: dict[str, int] = {
    "text": 0,
    "voice": 2,
    "category": 4,
    "announcement": 5,
    "stage": 13,
    "forum": 15,
    "media": 16,
}
CHANNEL_TYPE_NAMES = {v: k for k, v in CHANNEL_TYPES.items()}
ChannelType = Literal["text", "voice", "category", "announcement", "stage", "forum", "media"]


class DiscordError(RuntimeError):
    pass


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def _load_settings() -> tuple[str, str | None]:
    env_path = Path(
        os.environ.get("KAXBOT_MCP_ENV", Path.home() / ".config" / "kaxbot-mcp" / "env")
    ).expanduser()
    file_env = _read_env_file(env_path)
    lookup = {**file_env, **{k: v for k, v in os.environ.items() if v}}
    token = lookup.get("DISCORD_BOT_TOKEN") or lookup.get("KAXBOT_TOKEN")
    if not token:
        raise SystemExit(
            f"No bot token: set DISCORD_BOT_TOKEN or KAXBOT_TOKEN, or write it to {env_path}"
        )
    return token.removeprefix("Bot ").strip(), lookup.get("KAXBOT_GUILD_ID") or None


def permission_bits(names: list[str] | None) -> int:
    bits = 0
    for name in names or ():
        key = name.strip().upper().replace(" ", "_")
        if key not in PERMISSIONS:
            raise ValueError(f"Unknown permission {name!r}; valid: {', '.join(PERMISSIONS)}")
        bits |= PERMISSIONS[key]
    return bits


def permission_names(bits: int | str) -> list[str]:
    value = int(bits)
    return [name for name, bit in PERMISSIONS.items() if value & bit]


def parse_color(color: str | None) -> int | None:
    if color is None:
        return None
    text = color.strip().lstrip("#")
    if text.lower().startswith("0x"):
        text = text[2:]
    value = int(text, 16)
    if not 0 <= value <= 0xFFFFFF:
        raise ValueError("Color must be between 000000 and FFFFFF")
    return value


def _compact(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in payload.items() if v is not None}


class Discord:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(
            base_url=API,
            timeout=httpx.Timeout(20.0),
            headers={
                "Authorization": f"Bot {token}",
                "User-Agent": "DiscordBot (https://github.com/Kaxcav/KaxBot, 1.0) kaxbot-mcp",
            },
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> Any:
        headers = {"X-Audit-Log-Reason": quote(reason[:512], safe=" ")} if reason else None
        for _ in range(MAX_RETRIES):
            response = await self._client.request(
                method, path, json=json, params=params, headers=headers
            )
            if response.status_code == 429:
                retry_after = float(response.json().get("retry_after", 1.0))
                await asyncio.sleep(min(retry_after, 30.0))
                continue
            if response.status_code >= 400:
                try:
                    detail = response.json()
                except ValueError:
                    detail = response.text
                raise DiscordError(f"{method} {path} -> HTTP {response.status_code}: {detail}")
            return None if response.status_code == 204 or not response.content else response.json()
        raise DiscordError(f"{method} {path} still rate limited after {MAX_RETRIES} attempts")


def _channel_view(c: dict[str, Any]) -> dict[str, Any]:
    return _compact(
        {
            "id": c["id"],
            "name": c.get("name"),
            "type": CHANNEL_TYPE_NAMES.get(c.get("type"), c.get("type")),
            "position": c.get("position"),
            "parent_id": c.get("parent_id"),
            "topic": c.get("topic"),
            "nsfw": c.get("nsfw") or None,
            "slowmode": c.get("rate_limit_per_user") or None,
            "overwrites": [
                {
                    "id": o["id"],
                    "kind": "role" if o["type"] == 0 else "member",
                    "allow": permission_names(o["allow"]),
                    "deny": permission_names(o["deny"]),
                }
                for o in c.get("permission_overwrites", [])
            ]
            or None,
        }
    )


def _role_view(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "position": r["position"],
        "color": f"#{r.get('color', 0):06x}",
        "hoist": r.get("hoist", False),
        "mentionable": r.get("mentionable", False),
        "managed": r.get("managed", False),
        "permissions": permission_names(r["permissions"]),
    }


def _message_view(m: dict[str, Any]) -> dict[str, Any]:
    return _compact(
        {
            "id": m["id"],
            "author": m.get("author", {}).get("username"),
            "content": m.get("content") or None,
            "embeds": len(m.get("embeds", [])) or None,
            "pinned": m.get("pinned") or None,
            "timestamp": m.get("timestamp"),
        }
    )


def build_server(discord: Discord, default_guild: str | None) -> FastMCP:
    mcp = FastMCP("kaxbot-discord")

    def guild(guild_id: str | None) -> str:
        resolved = guild_id or default_guild
        if not resolved:
            raise ValueError("guild_id is required (no KAXBOT_GUILD_ID default configured)")
        return resolved

    def require_confirm(confirm: bool, what: str) -> None:
        if not confirm:
            raise ValueError(f"Refusing to {what} without confirm=true")

    @mcp.tool()
    async def list_guilds() -> list[dict[str, Any]]:
        """List the guilds the bot is in."""
        data = await discord.request("GET", "/users/@me/guilds")
        return [{"id": g["id"], "name": g["name"], "owner": g.get("owner", False)} for g in data]

    @mcp.tool()
    async def get_guild(guild_id: str | None = None) -> dict[str, Any]:
        """Show guild settings and counts (name, description, system/rules channels, levels)."""
        g = await discord.request("GET", f"/guilds/{guild(guild_id)}", params={"with_counts": 1})
        keys = (
            "id",
            "name",
            "description",
            "owner_id",
            "verification_level",
            "explicit_content_filter",
            "default_message_notifications",
            "system_channel_id",
            "rules_channel_id",
            "public_updates_channel_id",
            "preferred_locale",
            "features",
            "approximate_member_count",
            "approximate_presence_count",
            "premium_tier",
        )
        return {k: g.get(k) for k in keys}

    @mcp.tool()
    async def edit_guild(
        guild_id: str | None = None,
        name: str | None = None,
        description: str | None = None,
        system_channel_id: str | None = None,
        rules_channel_id: str | None = None,
        public_updates_channel_id: str | None = None,
        verification_level: int | None = None,
        default_message_notifications: int | None = None,
        preferred_locale: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Edit guild settings.

        verification_level 0-4; default_message_notifications 0=all, 1=only mentions.
        """
        payload = _compact(
            {
                "name": name,
                "description": description,
                "system_channel_id": system_channel_id,
                "rules_channel_id": rules_channel_id,
                "public_updates_channel_id": public_updates_channel_id,
                "verification_level": verification_level,
                "default_message_notifications": default_message_notifications,
                "preferred_locale": preferred_locale,
            }
        )
        if not payload:
            raise ValueError("Nothing to change")
        g = await discord.request(
            "PATCH", f"/guilds/{guild(guild_id)}", json=payload, reason=reason
        )
        return {"id": g["id"], "name": g["name"], "description": g.get("description")}

    @mcp.tool()
    async def list_channels(guild_id: str | None = None) -> list[dict[str, Any]]:
        """List every channel grouped under its category, in display order, with overwrites."""
        data = await discord.request("GET", f"/guilds/{guild(guild_id)}/channels")
        categories = sorted(
            (c for c in data if c["type"] == CHANNEL_TYPES["category"]),
            key=lambda c: (c["position"], int(c["id"])),
        )
        children: dict[str | None, list[dict[str, Any]]] = {}
        for c in data:
            if c["type"] != CHANNEL_TYPES["category"]:
                children.setdefault(c.get("parent_id"), []).append(c)
        order = lambda c: (c["type"] in (2, 13), c["position"], int(c["id"]))  # noqa: E731
        tree = [_channel_view(c) for c in sorted(children.get(None, []), key=order)]
        for cat in categories:
            view = _channel_view(cat)
            view["channels"] = [
                _channel_view(c) for c in sorted(children.get(cat["id"], []), key=order)
            ]
            tree.append(view)
        return tree

    @mcp.tool()
    async def create_channel(
        name: str,
        type: ChannelType = "text",
        guild_id: str | None = None,
        parent_id: str | None = None,
        topic: str | None = None,
        position: int | None = None,
        nsfw: bool | None = None,
        slowmode_seconds: int | None = None,
        private: bool = False,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create a channel or category. private=true hides it from @everyone."""
        gid = guild(guild_id)
        overwrites = (
            [{"id": gid, "type": 0, "allow": "0", "deny": str(PERMISSIONS["VIEW_CHANNEL"])}]
            if private
            else None
        )
        payload = _compact(
            {
                "name": name,
                "type": CHANNEL_TYPES[type],
                "parent_id": parent_id,
                "topic": topic,
                "position": position,
                "nsfw": nsfw,
                "rate_limit_per_user": slowmode_seconds,
                "permission_overwrites": overwrites,
            }
        )
        c = await discord.request("POST", f"/guilds/{gid}/channels", json=payload, reason=reason)
        return _channel_view(c)

    @mcp.tool()
    async def edit_channel(
        channel_id: str,
        name: str | None = None,
        topic: str | None = None,
        parent_id: str | None = None,
        position: int | None = None,
        nsfw: bool | None = None,
        slowmode_seconds: int | None = None,
        sync_permissions_with_category: bool | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Rename, move, or retopic a channel. parent_id="none" removes it from its category."""
        payload = _compact(
            {
                "name": name,
                "topic": topic,
                "position": position,
                "nsfw": nsfw,
                "rate_limit_per_user": slowmode_seconds,
            }
        )
        if parent_id is not None:
            payload["parent_id"] = None if parent_id.lower() == "none" else parent_id
        if sync_permissions_with_category:
            payload["lock_permissions"] = True
        if not payload:
            raise ValueError("Nothing to change")
        c = await discord.request("PATCH", f"/channels/{channel_id}", json=payload, reason=reason)
        return _channel_view(c)

    @mcp.tool()
    async def reorder_channels(
        positions: list[dict[str, Any]], guild_id: str | None = None
    ) -> str:
        """Bulk reorder: [{"id": "...", "position": 0, "parent_id": "..."?}, ...]."""
        payload = [
            _compact(
                {
                    "id": str(p["id"]),
                    "position": p.get("position"),
                    "parent_id": p.get("parent_id"),
                    "lock_permissions": p.get("lock_permissions"),
                }
            )
            for p in positions
        ]
        await discord.request("PATCH", f"/guilds/{guild(guild_id)}/channels", json=payload)
        return f"Reordered {len(payload)} channel(s)"

    @mcp.tool()
    async def delete_channel(
        channel_id: str, confirm: bool = False, reason: str | None = None
    ) -> str:
        """Delete a channel or category (irreversible). Requires confirm=true."""
        require_confirm(confirm, "delete a channel")
        c = await discord.request("DELETE", f"/channels/{channel_id}", reason=reason)
        return f"Deleted channel #{c.get('name')} ({channel_id})"

    @mcp.tool()
    async def set_channel_permissions(
        channel_id: str,
        target_id: str,
        target: Literal["role", "member"] = "role",
        allow: list[str] | None = None,
        deny: list[str] | None = None,
        reason: str | None = None,
    ) -> str:
        """Replace one permission overwrite on a channel. Use the guild id as target_id for @everyone.

        Permission names: VIEW_CHANNEL, SEND_MESSAGES, READ_MESSAGE_HISTORY, ADD_REACTIONS,
        ATTACH_FILES, EMBED_LINKS, MANAGE_MESSAGES, CONNECT, SPEAK, CREATE_PUBLIC_THREADS, etc.
        """
        allow_bits, deny_bits = permission_bits(allow), permission_bits(deny)
        if allow_bits & deny_bits:
            raise ValueError("A permission cannot be both allowed and denied")
        await discord.request(
            "PUT",
            f"/channels/{channel_id}/permissions/{target_id}",
            json={
                "type": 0 if target == "role" else 1,
                "allow": str(allow_bits),
                "deny": str(deny_bits),
            },
            reason=reason,
        )
        return f"Overwrite for {target} {target_id} on {channel_id} set"

    @mcp.tool()
    async def clear_channel_permissions(
        channel_id: str, target_id: str, reason: str | None = None
    ) -> str:
        """Remove a role/member permission overwrite from a channel."""
        await discord.request(
            "DELETE", f"/channels/{channel_id}/permissions/{target_id}", reason=reason
        )
        return f"Overwrite for {target_id} removed from {channel_id}"

    @mcp.tool()
    async def list_roles(guild_id: str | None = None) -> list[dict[str, Any]]:
        """List roles, highest first, with permission names."""
        data = await discord.request("GET", f"/guilds/{guild(guild_id)}/roles")
        return [_role_view(r) for r in sorted(data, key=lambda r: -r["position"])]

    @mcp.tool()
    async def create_role(
        name: str,
        guild_id: str | None = None,
        color: str | None = None,
        hoist: bool = False,
        mentionable: bool = False,
        permissions: list[str] | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Create a role. color is hex like "#5865F2"; permissions is a list of names."""
        payload = _compact(
            {
                "name": name,
                "color": parse_color(color),
                "hoist": hoist,
                "mentionable": mentionable,
                "permissions": str(permission_bits(permissions)) if permissions else "0",
            }
        )
        r = await discord.request(
            "POST", f"/guilds/{guild(guild_id)}/roles", json=payload, reason=reason
        )
        return _role_view(r)

    @mcp.tool()
    async def edit_role(
        role_id: str,
        guild_id: str | None = None,
        name: str | None = None,
        color: str | None = None,
        hoist: bool | None = None,
        mentionable: bool | None = None,
        permissions: list[str] | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Edit a role. permissions replaces the full permission set when given."""
        payload = _compact(
            {
                "name": name,
                "color": parse_color(color),
                "hoist": hoist,
                "mentionable": mentionable,
                "permissions": (
                    str(permission_bits(permissions)) if permissions is not None else None
                ),
            }
        )
        if not payload:
            raise ValueError("Nothing to change")
        r = await discord.request(
            "PATCH", f"/guilds/{guild(guild_id)}/roles/{role_id}", json=payload, reason=reason
        )
        return _role_view(r)

    @mcp.tool()
    async def reorder_roles(positions: list[dict[str, Any]], guild_id: str | None = None) -> str:
        """Bulk reorder roles: [{"id": "...", "position": 5}, ...] (higher = above)."""
        payload = [{"id": str(p["id"]), "position": int(p["position"])} for p in positions]
        await discord.request("PATCH", f"/guilds/{guild(guild_id)}/roles", json=payload)
        return f"Reordered {len(payload)} role(s)"

    @mcp.tool()
    async def delete_role(
        role_id: str, guild_id: str | None = None, confirm: bool = False, reason: str | None = None
    ) -> str:
        """Delete a role (irreversible). Requires confirm=true."""
        require_confirm(confirm, "delete a role")
        await discord.request(
            "DELETE", f"/guilds/{guild(guild_id)}/roles/{role_id}", reason=reason
        )
        return f"Deleted role {role_id}"

    @mcp.tool()
    async def list_members(
        guild_id: str | None = None, limit: int = 100, after: str | None = None
    ) -> list[dict[str, Any]]:
        """List members (needs the Server Members privileged intent enabled on the app)."""
        data = await discord.request(
            "GET",
            f"/guilds/{guild(guild_id)}/members",
            params=_compact({"limit": max(1, min(limit, 1000)), "after": after}),
        )
        return [
            {
                "id": m["user"]["id"],
                "username": m["user"]["username"],
                "nick": m.get("nick"),
                "bot": m["user"].get("bot", False),
                "roles": m.get("roles", []),
            }
            for m in data
        ]

    @mcp.tool()
    async def set_member_role(
        user_id: str,
        role_id: str,
        add: bool = True,
        guild_id: str | None = None,
        reason: str | None = None,
    ) -> str:
        """Add (add=true) or remove (add=false) a role from a member."""
        await discord.request(
            "PUT" if add else "DELETE",
            f"/guilds/{guild(guild_id)}/members/{user_id}/roles/{role_id}",
            reason=reason,
        )
        return f"Role {role_id} {'added to' if add else 'removed from'} {user_id}"

    @mcp.tool()
    async def send_message(
        channel_id: str,
        content: str | None = None,
        embed_title: str | None = None,
        embed_description: str | None = None,
        embed_color: str | None = None,
        embed_fields: list[dict[str, Any]] | None = None,
        embed_footer: str | None = None,
        embed_image_url: str | None = None,
        allow_mentions: bool = False,
    ) -> dict[str, Any]:
        """Post a message, optionally with one embed. embed_fields: [{"name","value","inline"?}].

        Mentions are suppressed unless allow_mentions=true.
        """
        embed = _compact(
            {
                "title": embed_title,
                "description": embed_description,
                "color": parse_color(embed_color),
                "fields": embed_fields,
                "footer": {"text": embed_footer} if embed_footer else None,
                "image": {"url": embed_image_url} if embed_image_url else None,
            }
        )
        if not content and not embed:
            raise ValueError("Provide content or an embed")
        payload = _compact(
            {
                "content": content,
                "embeds": [embed] if embed else None,
                "allowed_mentions": None if allow_mentions else {"parse": []},
            }
        )
        m = await discord.request("POST", f"/channels/{channel_id}/messages", json=payload)
        return _message_view(m)

    @mcp.tool()
    async def edit_message(channel_id: str, message_id: str, content: str) -> dict[str, Any]:
        """Replace the text of a message the bot sent."""
        m = await discord.request(
            "PATCH", f"/channels/{channel_id}/messages/{message_id}", json={"content": content}
        )
        return _message_view(m)

    @mcp.tool()
    async def delete_message(
        channel_id: str, message_id: str, confirm: bool = False, reason: str | None = None
    ) -> str:
        """Delete a message (irreversible). Requires confirm=true."""
        require_confirm(confirm, "delete a message")
        await discord.request(
            "DELETE", f"/channels/{channel_id}/messages/{message_id}", reason=reason
        )
        return f"Deleted message {message_id}"

    @mcp.tool()
    async def read_messages(
        channel_id: str, limit: int = 20, before: str | None = None
    ) -> list[dict[str, Any]]:
        """Read recent messages (needs the Message Content intent for other users' text)."""
        data = await discord.request(
            "GET",
            f"/channels/{channel_id}/messages",
            params=_compact({"limit": max(1, min(limit, 100)), "before": before}),
        )
        return [_message_view(m) for m in data]

    @mcp.tool()
    async def pin_message(channel_id: str, message_id: str, pin: bool = True) -> str:
        """Pin (pin=true) or unpin a message."""
        await discord.request(
            "PUT" if pin else "DELETE", f"/channels/{channel_id}/pins/{message_id}"
        )
        return f"Message {message_id} {'pinned' if pin else 'unpinned'}"

    return mcp


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    token, default_guild = _load_settings()
    build_server(Discord(token), default_guild).run()


if __name__ == "__main__":
    main()
