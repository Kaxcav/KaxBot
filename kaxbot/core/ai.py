"""Shared AI (LLM) API for KaxBot.

This module is the single entry point cogs use to talk to a large language
model. It owns provider selection, the API key, per-guild daily token budgets,
per-user rate limits and output sanitisation, so cogs never import an LLM SDK
directly and never coordinate with each other to share quota.

The default provider is Anthropic's Claude through the official ``anthropic``
SDK (``pip install "KaxBot[ai]"``). The API key is read from the shared API
tokens under service ``anthropic`` / key ``api_key``, which can be set with
``[p]set api anthropic api_key,<key>`` or hydrated from the
``ANTHROPIC_API_KEY`` / ``KAXBOT_API_ANTHROPIC__API_KEY`` environment
variables.

Examples
--------
Plain completion from a cog command::

    from kaxbot.core import ai

    try:
        response = await ai.complete(
            "Summarise this channel in three bullet points.",
            guild=ctx.guild,
            user=ctx.author,
        )
    except ai.AIError as exc:
        return await ctx.send(exc.user_message())
    await ctx.send(response.text)

Structured output::

    response = await ai.complete(
        message.content,
        guild=message.guild,
        user=message.author,
        tier="fast",
        json_schema={
            "type": "object",
            "properties": {"toxic": {"type": "boolean"}},
            "required": ["toxic"],
            "additionalProperties": False,
        },
    )
    if response.data["toxic"]:
        ...
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import (
    TYPE_CHECKING,
    Any,
    Deque,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Union,
)

import discord

from . import Config
from .i18n import Translator, get_locale
from .utils.chat_formatting import escape

if TYPE_CHECKING:
    from .bot import KaxBot

__all__ = (
    "DEFAULT_MODELS",
    "DEFAULT_EFFORT",
    "EFFORT_LEVELS",
    "TIERS",
    "AIError",
    "AINotConfigured",
    "AIDisabled",
    "AIRateLimited",
    "AIBudgetExceeded",
    "AIRefused",
    "AIProviderError",
    "AIRequest",
    "AIUsage",
    "AIResponse",
    "AIProvider",
    "AnthropicProvider",
    "complete",
    "is_available",
    "is_enabled",
    "set_enabled",
    "is_guild_enabled",
    "set_guild_enabled",
    "get_model",
    "set_model",
    "get_effort",
    "set_effort",
    "get_guild_budget",
    "set_guild_budget",
    "get_rate_limit",
    "set_rate_limit",
    "get_usage",
    "sanitize_output",
    "set_provider",
)

_ = Translator("AI API", __file__)

log = logging.getLogger("kaxbot.core.ai")

Tier = Literal["default", "fast"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]

TIERS = ("default", "fast")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

#: Models used per tier unless the owner overrides them with ``[p]aiset model``.
#: ``default`` serves assistant-style work, ``fast`` serves high-volume, latency
#: sensitive work such as message classification.
DEFAULT_MODELS: Mapping[str, str] = {"default": "claude-opus-5-5", "fast": "claude-haiku-5-5"}
DEFAULT_EFFORT: Mapping[str, str] = {"default": "medium", "fast": "low"}

#: Models that accept server-side refusal fallbacks (``fallbacks="default"``).
_FALLBACK_MODELS = frozenset(
    {
        "claude-fable-5-2",
        "claude-fable-5-1",
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
    }
)
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

_SERVICE_NAME = "anthropic"
_TOKEN_KEY = "api_key"

_DEFAULT_GLOBAL = {
    "schema_version": 1,
    "enabled": True,
    "models": dict(DEFAULT_MODELS),
    "effort": dict(DEFAULT_EFFORT),
    # Budget applied to requests made outside a guild (DMs). 0 disables the cap.
    "dm_daily_token_budget": 50_000,
    "dm_usage": {"day": "", "input": 0, "output": 0, "requests": 0},
    "rate_limit": {"calls": 6, "per": 60},
}

_DEFAULT_GUILD = {
    "enabled": True,
    # 0 disables the cap.
    "daily_token_budget": 200_000,
    "usage": {"day": "", "input": 0, "output": 0, "requests": 0},
}

_config: Optional[Config] = None
_bot_ref: Optional[KaxBot] = None
_provider: Optional["AIProvider"] = None
_provider_key: Optional[str] = None
_provider_override: Optional["AIProvider"] = None
_user_calls: Dict[int, Deque[float]] = defaultdict(deque)
_rate_lock = asyncio.Lock()


# --------------------------------------------------------------------------- errors


class AIError(Exception):
    """Base class for every error raised by :mod:`kaxbot.core.ai`."""

    def user_message(self) -> str:
        """A translated, user-facing explanation safe to send to Discord."""
        return _("The AI request failed. Try again later.")


class AINotConfigured(AIError):
    """No API key is configured, or the optional ``ai`` extra is not installed."""

    def user_message(self) -> str:
        return _("AI features are not configured on this bot yet.")


class AIDisabled(AIError):
    """AI features were turned off globally or for this guild."""

    def user_message(self) -> str:
        return _("AI features are disabled here.")


class AIRateLimited(AIError):
    """The calling user exceeded the per-user rate limit."""

    def __init__(self, retry_after: float):
        super().__init__(f"Rate limited, retry after {retry_after:.0f}s")
        self.retry_after = retry_after

    def user_message(self) -> str:
        return _("You are sending AI requests too fast. Try again in {seconds} seconds.").format(
            seconds=max(1, round(self.retry_after))
        )


class AIBudgetExceeded(AIError):
    """The guild (or DM bucket) used up its daily token budget."""

    def __init__(self, used: int, budget: int):
        super().__init__(f"Daily AI token budget exhausted ({used}/{budget})")
        self.used = used
        self.budget = budget

    def user_message(self) -> str:
        return _("This server used its AI budget for today. It resets at 00:00 UTC.")


class AIRefused(AIError):
    """The model declined the request (``stop_reason == "refusal"``)."""

    def __init__(self, category: Optional[str] = None):
        super().__init__(f"Model refused the request (category={category})")
        self.category = category

    def user_message(self) -> str:
        return _("The AI declined to answer that request.")


class AIProviderError(AIError):
    """The provider failed after its own retries (network, 5xx, 429, bad request)."""

    def __init__(self, message: str, *, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- data types


@dataclass(frozen=True)
class AIRequest:
    """A provider-agnostic request. Built by :func:`complete`."""

    model: str
    messages: List[Dict[str, Any]]
    max_tokens: int
    effort: str
    system: Optional[str] = None
    system_suffix: Optional[str] = None
    json_schema: Optional[Dict[str, Any]] = None
    tools: Optional[List[Dict[str, Any]]] = None


@dataclass(frozen=True)
class AIUsage:
    """Token usage reported by the provider for a single request."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    @property
    def total_input_tokens(self) -> int:
        return self.input_tokens + self.cache_creation_input_tokens + self.cache_read_input_tokens

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.output_tokens


@dataclass
class AIResponse:
    """The result of :func:`complete`.

    Attributes
    ----------
    text : str
        Concatenated text output, sanitised unless ``sanitize=False`` was passed.
    model : str
        Model that produced the final answer (may differ from the requested one
        when a server-side refusal fallback ran).
    stop_reason : str
        Provider stop reason, e.g. ``end_turn``, ``max_tokens`` or ``tool_use``.
    usage : AIUsage
        Token usage for budget accounting.
    content : list of dict
        Raw content blocks, needed to continue a tool-use loop.
    data : Any
        Parsed JSON when ``json_schema`` was supplied, otherwise ``None``.
    """

    text: str
    model: str
    stop_reason: Optional[str]
    usage: AIUsage
    content: List[Dict[str, Any]] = field(default_factory=list)
    data: Any = None

    @property
    def tool_calls(self) -> List[Dict[str, Any]]:
        """``tool_use`` blocks the model asked the caller to execute."""
        return [block for block in self.content if block.get("type") == "tool_use"]


# --------------------------------------------------------------------------- providers


class AIProvider:
    """Interface every LLM provider implements."""

    async def create(self, request: AIRequest) -> AIResponse:
        raise NotImplementedError

    async def close(self) -> None:
        return None


class AnthropicProvider(AIProvider):
    """Claude through the official ``anthropic`` SDK."""

    def __init__(self, api_key: str, *, max_retries: int = 3, timeout: float = 120.0):
        try:
            import anthropic
        except ImportError as exc:
            raise AINotConfigured(
                'The "anthropic" package is not installed. Install KaxBot with the "ai" extra.'
            ) from exc
        self._anthropic = anthropic
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, max_retries=max_retries, timeout=timeout
        )

    def _build_kwargs(self, request: AIRequest) -> Dict[str, Any]:
        output_config: Dict[str, Any] = {"effort": request.effort}
        if request.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": request.json_schema}
        kwargs: Dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": request.messages,
            "output_config": output_config,
        }
        system_blocks: List[Dict[str, Any]] = []
        if request.system:
            # Stable prefix: cached across requests from the same feature.
            system_blocks.append(
                {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
            )
        if request.system_suffix:
            # Volatile per-request context stays after the cache breakpoint.
            system_blocks.append({"type": "text", "text": request.system_suffix})
        if system_blocks:
            kwargs["system"] = system_blocks
        if request.tools:
            kwargs["tools"] = request.tools
        return kwargs

    async def create(self, request: AIRequest) -> AIResponse:
        anthropic = self._anthropic
        kwargs = self._build_kwargs(request)
        try:
            if request.model in _FALLBACK_MODELS:
                message = await self._client.beta.messages.create(
                    betas=[_FALLBACK_BETA], fallbacks="default", **kwargs
                )
            else:
                message = await self._client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise AINotConfigured("The Anthropic API key was rejected.") from exc
        except anthropic.PermissionDeniedError as exc:
            raise AINotConfigured("The Anthropic API key lacks permission.") from exc
        except anthropic.RateLimitError as exc:
            raise AIProviderError("Anthropic rate limit reached.", status=429) from exc
        except anthropic.APIStatusError as exc:
            log.warning(
                "Anthropic API error %s (request id %s): %s",
                exc.status_code,
                getattr(exc, "request_id", None),
                exc.message,
            )
            raise AIProviderError(exc.message, status=exc.status_code) from exc
        except anthropic.APIConnectionError as exc:
            raise AIProviderError("Could not reach the Anthropic API.") from exc

        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise AIRefused(getattr(details, "category", None))

        content = [block.to_dict() for block in message.content]
        text = "".join(block.get("text", "") for block in content if block.get("type") == "text")
        usage = message.usage
        return AIResponse(
            text=text,
            model=message.model,
            stop_reason=message.stop_reason,
            usage=AIUsage(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
                cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            ),
            content=content,
        )

    async def close(self) -> None:
        await self._client.close()


# --------------------------------------------------------------------------- lifecycle


async def _init(bot: KaxBot) -> None:
    global _config, _bot_ref
    _bot_ref = bot
    _config = Config.get_conf(None, 2026120101, cog_name="AI", force_registration=True)
    _config.register_global(**_DEFAULT_GLOBAL)
    _config.register_guild(**_DEFAULT_GUILD)


async def _close() -> None:
    global _provider, _provider_key
    if _provider is not None:
        try:
            await _provider.close()
        except Exception:
            log.exception("Failed to close the AI provider")
    _provider = None
    _provider_key = None


def set_provider(provider: Optional[AIProvider]) -> None:
    """Force a provider instead of the key-based Anthropic one.

    Meant for tests and for third-party cogs that ship another backend. Pass
    ``None`` to restore the default behaviour.
    """
    global _provider_override
    _provider_override = provider


async def _get_api_key() -> Optional[str]:
    if _bot_ref is None:
        return None
    tokens = await _bot_ref.get_shared_api_tokens(_SERVICE_NAME)
    key = (tokens.get(_TOKEN_KEY) or "").strip()
    return key or None


async def _get_provider() -> AIProvider:
    global _provider, _provider_key
    if _provider_override is not None:
        return _provider_override
    key = await _get_api_key()
    if not key:
        raise AINotConfigured("No Anthropic API key configured.")
    if _provider is None or key != _provider_key:
        await _close()
        _provider = AnthropicProvider(key)
        _provider_key = key
    return _provider


# --------------------------------------------------------------------------- settings


def _ensure_init() -> Config:
    if _config is None:
        raise RuntimeError("kaxbot.core.ai has not been initialised")
    return _config


async def is_enabled() -> bool:
    """Whether AI features are enabled bot-wide."""
    return await _ensure_init().enabled()


async def set_enabled(enabled: bool) -> None:
    await _ensure_init().enabled.set(enabled)


async def is_guild_enabled(guild: discord.abc.Snowflake) -> bool:
    return await _ensure_init().guild_from_id(guild.id).enabled()


async def set_guild_enabled(guild: discord.abc.Snowflake, enabled: bool) -> None:
    await _ensure_init().guild_from_id(guild.id).enabled.set(enabled)


def _check_tier(tier: str) -> None:
    if tier not in TIERS:
        raise ValueError(f"Unknown tier {tier!r}; expected one of {TIERS}")


async def get_model(tier: Tier = "default") -> str:
    _check_tier(tier)
    models = await _ensure_init().models()
    return models.get(tier) or DEFAULT_MODELS[tier]


async def set_model(tier: Tier, model: Optional[str]) -> None:
    """Set the model for ``tier``. ``None`` restores the default."""
    _check_tier(tier)
    async with _ensure_init().models() as models:
        models[tier] = model or DEFAULT_MODELS[tier]


async def get_effort(tier: Tier = "default") -> str:
    _check_tier(tier)
    efforts = await _ensure_init().effort()
    return efforts.get(tier) or DEFAULT_EFFORT[tier]


async def set_effort(tier: Tier, effort: Optional[str]) -> None:
    _check_tier(tier)
    if effort is not None and effort not in EFFORT_LEVELS:
        raise ValueError(f"Unknown effort {effort!r}; expected one of {EFFORT_LEVELS}")
    async with _ensure_init().effort() as efforts:
        efforts[tier] = effort or DEFAULT_EFFORT[tier]


async def get_guild_budget(guild: Optional[discord.abc.Snowflake]) -> int:
    """Daily token budget for ``guild`` (``None`` = DMs). ``0`` means unlimited."""
    conf = _ensure_init()
    if guild is None:
        return await conf.dm_daily_token_budget()
    return await conf.guild_from_id(guild.id).daily_token_budget()


async def set_guild_budget(guild: Optional[discord.abc.Snowflake], tokens: int) -> None:
    if tokens < 0:
        raise ValueError("Budget cannot be negative")
    conf = _ensure_init()
    if guild is None:
        await conf.dm_daily_token_budget.set(tokens)
    else:
        await conf.guild_from_id(guild.id).daily_token_budget.set(tokens)


async def get_rate_limit() -> Dict[str, int]:
    """Per-user limit as ``{"calls": n, "per": seconds}``. ``calls == 0`` disables it."""
    return dict(await _ensure_init().rate_limit())


async def set_rate_limit(calls: int, per: int) -> None:
    if calls < 0 or per <= 0:
        raise ValueError("calls must be >= 0 and per must be > 0")
    await _ensure_init().rate_limit.set({"calls": calls, "per": per})


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _usage_group(guild: Optional[discord.abc.Snowflake]):
    conf = _ensure_init()
    if guild is None:
        return conf.dm_usage
    return conf.guild_from_id(guild.id).usage


async def get_usage(guild: Optional[discord.abc.Snowflake]) -> Dict[str, int]:
    """Today's usage for ``guild`` (``None`` = DMs): input, output, requests, total."""
    raw = await _usage_group(guild)()
    if raw.get("day") != _today():
        raw = {"input": 0, "output": 0, "requests": 0}
    return {
        "input": raw.get("input", 0),
        "output": raw.get("output", 0),
        "requests": raw.get("requests", 0),
        "total": raw.get("input", 0) + raw.get("output", 0),
    }


async def _record_usage(guild: Optional[discord.abc.Snowflake], usage: AIUsage) -> None:
    async with _usage_group(guild)() as raw:
        today = _today()
        if raw.get("day") != today:
            raw.clear()
            raw.update({"day": today, "input": 0, "output": 0, "requests": 0})
        raw["input"] = raw.get("input", 0) + usage.total_input_tokens
        raw["output"] = raw.get("output", 0) + usage.output_tokens
        raw["requests"] = raw.get("requests", 0) + 1


async def is_available(guild: Optional[discord.abc.Snowflake] = None) -> bool:
    """Cheap pre-check: key (or override) present, enabled globally and for ``guild``.

    Use it to hide AI-only UI. :func:`complete` still enforces budgets and limits.
    """
    if _config is None:
        return False
    if not await is_enabled():
        return False
    if guild is not None and not await is_guild_enabled(guild):
        return False
    return _provider_override is not None or bool(await _get_api_key())


# --------------------------------------------------------------------------- limits


async def _check_rate_limit(user: discord.abc.Snowflake) -> None:
    limits = await get_rate_limit()
    calls, per = limits.get("calls", 0), limits.get("per", 60)
    if calls <= 0:
        return
    async with _rate_lock:
        now = time.monotonic()
        window = _user_calls[user.id]
        while window and now - window[0] >= per:
            window.popleft()
        if len(window) >= calls:
            raise AIRateLimited(per - (now - window[0]))
        window.append(now)


async def _check_budget(guild: Optional[discord.abc.Snowflake]) -> None:
    budget = await get_guild_budget(guild)
    if budget <= 0:
        return
    used = (await get_usage(guild))["total"]
    if used >= budget:
        raise AIBudgetExceeded(used, budget)


async def _is_privileged(user: discord.abc.Snowflake) -> bool:
    if _bot_ref is None:
        return False
    return user.id in getattr(_bot_ref, "owner_ids", ()) or await _bot_ref.is_owner(user)


# --------------------------------------------------------------------------- output

# Pictographic emoji, symbols, flags, keycaps, skin tones and joiners. Custom
# Discord emoji (<:name:id>) are plain ASCII and are left untouched.
_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),  # pictographs, emoticons, flags (regional indicators), skin tones
    (0x2600, 0x27BF),  # misc symbols and dingbats
    (0x2B00, 0x2BFF),  # arrows and stars used as emoji
    (0xFE0E, 0xFE0F),  # variation selectors
    (0x200D, 0x200D),  # zero-width joiner
    (0x20E3, 0x20E3),  # combining keycap
    (0xE0020, 0xE007F),  # tag characters (subdivision flags)
)
_EMOJI_RE = re.compile(
    "["
    + "".join(
        re.escape(chr(lo)) if lo == hi else f"{re.escape(chr(lo))}-{re.escape(chr(hi))}"
        for lo, hi in _EMOJI_RANGES
    )
    + "]+"
)
_EXTRA_SPACES_RE = re.compile(r"[ \t]{2,}")


def sanitize_output(text: str) -> str:
    """Make model output safe for Discord under KaxBot's output rules.

    Strips native Unicode emoji (bot output must only use custom emoji tokens)
    and neutralises ``@everyone`` / ``@here``.
    """
    text = _EMOJI_RE.sub("", text)
    text = _EXTRA_SPACES_RE.sub(" ", text)
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    return escape(text, mass_mentions=True)


# --------------------------------------------------------------------------- main API


async def complete(
    prompt: Optional[str] = None,
    *,
    messages: Optional[Sequence[Mapping[str, Any]]] = None,
    system: Optional[str] = None,
    guild: Optional[discord.abc.Snowflake] = None,
    user: Optional[Union[discord.abc.User, discord.abc.Snowflake]] = None,
    tier: Tier = "default",
    max_tokens: int = 4096,
    effort: Optional[Effort] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    tools: Optional[List[Dict[str, Any]]] = None,
    sanitize: bool = True,
    respect_locale: bool = True,
    enforce_limits: bool = True,
) -> AIResponse:
    """Run one model request with KaxBot's quota and safety rules applied.

    Parameters
    ----------
    prompt : str, optional
        A single user message. Mutually exclusive with ``messages``.
    messages : sequence of dict, optional
        Full Messages API history, for multi-turn and tool-use loops.
    system : str, optional
        Stable system prompt for the feature. It is cached, so keep volatile
        data (timestamps, usernames) in the messages instead.
    guild : discord.abc.Snowflake, optional
        Guild billed for the tokens. ``None`` bills the DM bucket.
    user : discord.abc.User, optional
        Caller, used for the per-user rate limit. Bot owners bypass it.
    tier : {"default", "fast"}
        Which configured model to use.
    max_tokens : int
        Hard cap on generated tokens.
    effort : str, optional
        Overrides the configured effort for this tier.
    json_schema : dict, optional
        JSON Schema the answer must follow; parsed into ``AIResponse.data``.
    tools : list of dict, optional
        Client tool definitions. The caller runs the tool loop with
        ``AIResponse.tool_calls`` and must only expose tools the user may use.
    sanitize : bool
        Strip Unicode emoji and mass mentions from ``AIResponse.text``.
    respect_locale : bool
        Ask the model to answer in the bot's contextual locale.
    enforce_limits : bool
        Set to ``False`` only for owner-initiated maintenance calls.

    Raises
    ------
    AIError
        Any subclass; call :meth:`AIError.user_message` for a reply text.
    """
    conf = _ensure_init()
    if (prompt is None) == (messages is None):
        raise TypeError("Pass exactly one of prompt or messages")
    _check_tier(tier)
    if effort is not None and effort not in EFFORT_LEVELS:
        raise ValueError(f"Unknown effort {effort!r}")

    if not await conf.enabled():
        raise AIDisabled("AI is disabled bot-wide")
    if guild is not None and not await conf.guild_from_id(guild.id).enabled():
        raise AIDisabled("AI is disabled in this guild")

    provider = await _get_provider()

    if enforce_limits:
        if user is not None and not await _is_privileged(user):
            await _check_rate_limit(user)
        await _check_budget(guild)

    if prompt is not None:
        history: List[Dict[str, Any]] = [{"role": "user", "content": prompt}]
    else:
        history = [dict(m) for m in messages]  # type: ignore[union-attr]

    suffix = None
    if respect_locale:
        suffix = (
            f"Reply in the language of locale {get_locale()} unless the user clearly writes "
            "in another language. Do not use emoji."
        )

    request = AIRequest(
        model=await get_model(tier),
        messages=history,
        max_tokens=max_tokens,
        effort=effort or await get_effort(tier),
        system=system,
        system_suffix=suffix,
        json_schema=json_schema,
        tools=tools,
    )
    response = await provider.create(request)
    await _record_usage(guild, response.usage)

    if json_schema is not None:
        try:
            response.data = json.loads(response.text)
        except ValueError as exc:
            raise AIProviderError("Model returned invalid JSON for the requested schema") from exc
    elif sanitize:
        response.text = sanitize_output(response.text)

    log.debug(
        "AI request model=%s guild=%s in=%s out=%s cache_read=%s",
        response.model,
        getattr(guild, "id", None),
        response.usage.total_input_tokens,
        response.usage.output_tokens,
        response.usage.cache_read_input_tokens,
    )
    return response
