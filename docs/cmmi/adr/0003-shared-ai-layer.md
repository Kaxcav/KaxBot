---
adr_id: ADR-0003
id: ADR-0003
title: "Shared AI layer in core (kaxbot.core.ai)"
status: Accepted
date: 2026-12-02
requirements:
  - "@REQ-AI-001"
forbidden_edges: []
---

# ADR-0003 — Shared AI layer in core

## Context
Planned features (channel summaries, AI-triaged moderation, an assistant with
tool use, natural-language automations) all need an LLM. If each cog brought
its own SDK client, key handling, quota and output filtering, guild owners
could not control cost and cogs would duplicate security-sensitive code.

## Decision
1. `kaxbot/core/ai.py` is a core API shaped like `bank` and `modlog`: module
   state initialised in `KaxBot._pre_connect`, settings in `Config`
   (`cog_name="AI"`), consumed by cogs without cross-cog imports.
2. Claude is the default provider through the official `anthropic` SDK, shipped
   as the optional `[ai]` extra and imported lazily. The key lives in shared API
   tokens (`anthropic` / `api_key`) and hydrates from `ANTHROPIC_API_KEY`.
3. Two tiers: `default` (`claude-opus-5-5`, effort `medium`) and `fast`
   (`claude-haiku-5-5`, effort `low`), both owner-configurable.
   Opus/Sonnet requests opt into server-side refusal fallbacks.
4. Every call goes through `ai.complete()`, which enforces the global and
   per-guild switches, a per-user sliding-window rate limit (owners exempt) and
   a per-guild daily token budget (separate bucket for DMs), and sanitises output
   (no native Unicode emoji, no mass mentions).
5. The feature system prompt is sent as a cached prefix; per-request context
   (locale hint) goes after the cache breakpoint.
6. Only per-guild daily token totals are persisted; no prompt or message content
   is stored by the layer.

7. Gemini is a second provider through the official `google-genai` SDK in the
   same extra. `[p]aiset provider` selects `anthropic`, `gemini` or `auto`
   (Anthropic when its key exists, else Gemini). Models are stored per provider.
   Gemini defaults: `default` = `gemini-3.8-flash`, `fast` = `gemini-3.1-flash-lite`.
   Effort maps to Gemini `thinking_level` (`max` maps to `XHIGH`). Requests and
   responses keep the Anthropic content-block shape; the Gemini provider
   translates tool calls, tool results and thought signatures.

## Consequences
- New AI features are cog-level work only and inherit quota and safety rules.
- `typing-extensions` is pinned to 4.15.0 in `requirements/base.txt` because the
  `anthropic` SDK requires `>=4.14`.
- Tests stay offline through `kaxbot.pytest.ai.FakeAIProvider`.
