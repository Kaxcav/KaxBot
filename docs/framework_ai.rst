.. AI API

==
AI
==

The AI API gives cogs one shared, rate-limited and budgeted way to call a large
language model. The default provider is Claude through the official
``anthropic`` SDK. Install it with the ``ai`` extra:

.. code-block:: bash

    python -m pip install -U "KaxBot[ai]"

Then give the bot an Anthropic API key, either with
``[p]set api anthropic api_key,<key>`` or with the ``ANTHROPIC_API_KEY``
environment variable (handy on Railway). ``[p]aiset status`` shows whether AI
is available, and ``[p]aiset test`` sends one request to check the key.

Bot owners pick the model and effort for the ``default`` and ``fast`` tiers
(``[p]aiset model``, ``[p]aiset effort``), the per-user rate limit
(``[p]aiset ratelimit``) and each server's daily token budget
(``[p]aiset budget``). Server admins can turn AI features off for their server
with ``[p]aiset server``.

***********
Basic Usage
***********

.. code-block:: python

    from kaxbot.core import ai, commands

    class MyCog(commands.Cog):
        @commands.hybrid_command()
        async def tldr(self, ctx: commands.Context):
            history = [m async for m in ctx.channel.history(limit=100)]
            transcript = "\n".join(
                f"{m.author.display_name}: {m.content}" for m in reversed(history)
            )
            try:
                response = await ai.complete(
                    transcript,
                    system="Summarise this Discord conversation in five bullet points.",
                    guild=ctx.guild,
                    user=ctx.author,
                )
            except ai.AIError as exc:
                return await ctx.send(exc.user_message())
            await ctx.send(response.text)

Keep the ``system`` prompt identical between calls of the same feature: it is
sent as a cached prefix, and anything volatile belongs in the messages.

Pass ``json_schema`` to get validated structured output in
``AIResponse.data``, and ``tools`` to run a tool-use loop with
``AIResponse.tool_calls``. Only expose tools the calling user is allowed to
use: the model sees user text and must never be the permission check.

Output text is sanitised by default: native Unicode emoji are stripped and
``@everyone`` / ``@here`` are neutralised, following KaxBot's output rules.

*******
Testing
*******

The ``kaxbot.pytest.ai`` plugin ships an ``ai`` fixture wired to an isolated
``Config`` and a ``FakeAIProvider`` that records requests and replays queued
responses, so tests never touch the network.

*************
API Reference
*************

.. automodule:: kaxbot.core.ai
    :members: complete, is_available, sanitize_output, set_provider, get_usage,
        is_enabled, set_enabled, is_guild_enabled, set_guild_enabled, get_model,
        set_model, get_effort, set_effort, get_guild_budget, set_guild_budget,
        get_rate_limit, set_rate_limit, AIResponse, AIUsage, AIRequest, AIProvider,
        AnthropicProvider, AIError, AINotConfigured, AIDisabled, AIRateLimited,
        AIBudgetExceeded, AIRefused, AIProviderError
