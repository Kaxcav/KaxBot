import pytest

from kaxbot.pytest.ai import *


async def test_complete_returns_text_and_records_usage(ai, fake_ai_provider, empty_member):
    fake_ai_provider.queue("Hello there", input_tokens=100, output_tokens=20)
    response = await ai.complete("hi", guild=empty_member.guild, user=empty_member)
    assert response.text == "Hello there"
    usage = await ai.get_usage(empty_member.guild)
    assert usage == {"input": 100, "output": 20, "requests": 1, "total": 120}


async def test_request_uses_configured_tier_model_and_effort(ai, fake_ai_provider):
    await ai.complete("x", tier="fast")
    request = fake_ai_provider.requests[-1]
    assert request.model == ai.DEFAULT_MODELS["anthropic"]["fast"]
    assert request.effort == ai.DEFAULT_EFFORT["fast"]

    await ai.set_model("fast", "claude-sonnet-5-5")
    await ai.set_effort("fast", "high")
    await ai.complete("x", tier="fast", system="stable prompt")
    request = fake_ai_provider.requests[-1]
    assert request.model == "claude-sonnet-5-5"
    assert request.effort == "high"
    assert request.system == "stable prompt"
    assert request.messages == [{"role": "user", "content": "x"}]

    await ai.set_model("fast", None)
    assert await ai.get_model("fast") == ai.DEFAULT_MODELS["anthropic"]["fast"]


async def test_locale_hint_is_kept_out_of_cached_system(ai, fake_ai_provider):
    await ai.complete("x", system="cache me")
    request = fake_ai_provider.requests[-1]
    assert request.system == "cache me"
    assert "locale" in request.system_suffix

    await ai.complete("x", respect_locale=False)
    assert fake_ai_provider.requests[-1].system_suffix is None


async def test_prompt_and_messages_are_exclusive(ai):
    with pytest.raises(TypeError):
        await ai.complete()
    with pytest.raises(TypeError):
        await ai.complete("a", messages=[{"role": "user", "content": "b"}])


async def test_disabled_globally_and_per_guild(ai, empty_guild):
    await ai.set_guild_enabled(empty_guild, False)
    with pytest.raises(ai.AIDisabled):
        await ai.complete("x", guild=empty_guild)
    assert not await ai.is_available(empty_guild)

    await ai.set_guild_enabled(empty_guild, True)
    await ai.set_enabled(False)
    with pytest.raises(ai.AIDisabled):
        await ai.complete("x", guild=empty_guild)
    assert not await ai.is_available(empty_guild)


async def test_budget_blocks_after_limit(ai, fake_ai_provider, empty_guild):
    await ai.set_guild_budget(empty_guild, 100)
    fake_ai_provider.queue(input_tokens=80, output_tokens=30)
    await ai.complete("x", guild=empty_guild)
    with pytest.raises(ai.AIBudgetExceeded) as excinfo:
        await ai.complete("x", guild=empty_guild)
    assert excinfo.value.used == 110
    assert excinfo.value.user_message()

    # Owner maintenance calls bypass the budget.
    await ai.complete("x", guild=empty_guild, enforce_limits=False)

    await ai.set_guild_budget(empty_guild, 0)
    await ai.complete("x", guild=empty_guild)


async def test_dm_budget_is_separate(ai, fake_ai_provider, empty_guild):
    await ai.set_guild_budget(None, 10)
    fake_ai_provider.queue(input_tokens=10, output_tokens=1)
    await ai.complete("x")
    with pytest.raises(ai.AIBudgetExceeded):
        await ai.complete("x")
    await ai.complete("x", guild=empty_guild)


async def test_usage_resets_on_new_day(ai, empty_guild, monkeypatch):
    await ai.complete("x", guild=empty_guild)
    assert (await ai.get_usage(empty_guild))["requests"] == 1
    monkeypatch.setattr(ai, "_today", lambda: "2999-01-01")
    assert (await ai.get_usage(empty_guild))["requests"] == 0
    await ai.complete("x", guild=empty_guild)
    assert (await ai.get_usage(empty_guild))["requests"] == 1


async def test_rate_limit_per_user(ai, user_factory):
    await ai.set_rate_limit(2, 60)
    user, other = user_factory.get(), user_factory.get()
    await ai.complete("x", user=user)
    await ai.complete("x", user=user)
    with pytest.raises(ai.AIRateLimited) as excinfo:
        await ai.complete("x", user=user)
    assert 0 < excinfo.value.retry_after <= 60
    await ai.complete("x", user=other)

    await ai.set_rate_limit(0, 60)
    await ai.complete("x", user=user)


async def test_owner_bypasses_rate_limit(ai, user_factory):
    await ai.set_rate_limit(1, 60)
    owner = user_factory.get()
    ai._bot_ref.owner_ids.add(owner.id)
    for _ in range(3):
        await ai.complete("x", user=owner)


async def test_output_is_sanitized(ai, fake_ai_provider):
    fake_ai_provider.queue("Done \U0001f389\U0001f525 ping @everyone <:kax:123>")
    response = await ai.complete("x")
    assert response.text == "Done ping @​everyone <:kax:123>"

    fake_ai_provider.queue("raw \U0001f389")
    response = await ai.complete("x", sanitize=False)
    assert response.text == "raw \U0001f389"


def test_sanitize_output_strips_flags_keycaps_and_zwj(ai):
    text = "a\U0001f1e7\U0001f1f7 b1️⃣ c\U0001f468‍\U0001f4bb d❤️ e"
    assert ai.sanitize_output(text) == "a b1 c d e"


async def test_json_schema_parses_data(ai, fake_ai_provider):
    schema = {
        "type": "object",
        "properties": {"toxic": {"type": "boolean"}},
        "required": ["toxic"],
        "additionalProperties": False,
    }
    fake_ai_provider.queue('{"toxic": true}')
    response = await ai.complete("x", json_schema=schema, tier="fast")
    assert response.data == {"toxic": True}
    assert fake_ai_provider.requests[-1].json_schema == schema

    fake_ai_provider.queue("not json")
    with pytest.raises(ai.AIProviderError):
        await ai.complete("x", json_schema=schema)


async def test_tool_calls_are_exposed(ai, fake_ai_provider):
    block = {"type": "tool_use", "id": "toolu_1", "name": "get_balance", "input": {}}
    fake_ai_provider.queue("", stop_reason="tool_use", content=[block])
    tools = [{"name": "get_balance", "description": "d", "input_schema": {"type": "object"}}]
    response = await ai.complete("x", tools=tools)
    assert response.stop_reason == "tool_use"
    assert response.tool_calls == [block]
    assert fake_ai_provider.requests[-1].tools == tools


async def test_provider_errors_propagate_without_recording(ai, fake_ai_provider, empty_guild):
    fake_ai_provider.queue_error(ai.AIRefused("cyber"))
    with pytest.raises(ai.AIRefused) as excinfo:
        await ai.complete("x", guild=empty_guild)
    assert excinfo.value.category == "cyber"
    assert (await ai.get_usage(empty_guild))["requests"] == 0


async def test_invalid_settings_rejected(ai):
    with pytest.raises(ValueError):
        await ai.set_effort("default", "extreme")
    with pytest.raises(ValueError):
        await ai.get_model("slow")
    with pytest.raises(ValueError):
        await ai.set_rate_limit(1, 0)
    with pytest.raises(ValueError):
        await ai.set_guild_budget(None, -1)


async def test_missing_key_reports_not_configured(ai, empty_guild):
    ai.set_provider(None)
    assert not await ai.is_available(empty_guild)
    with pytest.raises(ai.AINotConfigured):
        await ai.complete("x", guild=empty_guild)


def test_anthropic_request_shape():
    pytest.importorskip("anthropic")
    from kaxbot.core.ai import AIRequest, AnthropicProvider

    provider = AnthropicProvider("sk-ant-test")
    request = AIRequest(
        model="claude-opus-5-5",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=256,
        effort="medium",
        system="stable",
        system_suffix="volatile",
        json_schema={"type": "object"},
    )
    kwargs = provider._build_kwargs(request)
    assert kwargs["system"] == [
        {"type": "text", "text": "stable", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "volatile"},
    ]
    assert kwargs["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": {"type": "object"}},
    }
    assert "tools" not in kwargs
    assert "thinking" not in kwargs


def test_anthropic_key_hydrates_from_env(monkeypatch):
    from kaxbot.core.bot import _collect_env_api_tokens

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env")
    assert _collect_env_api_tokens()["anthropic"] == {"api_key": "sk-ant-env"}


# --------------------------------------------------------------------------- providers


async def test_auto_provider_prefers_anthropic_then_gemini(ai):
    ai.set_provider(None)
    tokens = ai._bot_ref.tokens
    assert await ai.get_active_provider_name() is None

    tokens["gemini"] = {"api_key": "g-key"}
    assert await ai.get_active_provider_name() == "gemini"
    assert await ai.get_model("default") == ai.DEFAULT_MODELS["gemini"]["default"]

    tokens["anthropic"] = {"api_key": "a-key"}
    assert await ai.get_active_provider_name() == "anthropic"

    await ai.set_provider_name("gemini")
    assert await ai.get_active_provider_name() == "gemini"
    assert await ai.is_available()


async def test_explicit_provider_without_key_is_not_configured(ai):
    ai.set_provider(None)
    ai._bot_ref.tokens["anthropic"] = {"api_key": "a-key"}
    await ai.set_provider_name("gemini")
    assert await ai.get_active_provider_name() is None
    assert not await ai.is_available()
    with pytest.raises(ai.AINotConfigured):
        await ai.complete("x")
    with pytest.raises(ValueError):
        await ai.set_provider_name("openai")


async def test_models_are_stored_per_provider(ai):
    await ai.set_model("fast", "gemini-custom", "gemini")
    assert await ai.get_model("fast", "gemini") == "gemini-custom"
    assert await ai.get_model("fast", "anthropic") == ai.DEFAULT_MODELS["anthropic"]["fast"]
    with pytest.raises(ValueError):
        await ai.get_model("fast", "openai")


async def test_flat_schema_1_models_migrate_to_anthropic(ai):
    await ai._config.models.set({"default": "claude-sonnet-5-5", "fast": "claude-haiku-5-5"})
    await ai._migrate_models()
    models = await ai._config.models()
    assert models["anthropic"] == {"default": "claude-sonnet-5-5", "fast": "claude-haiku-5-5"}
    assert "default" not in models
    assert await ai.get_model("default", "anthropic") == "claude-sonnet-5-5"


def test_gemini_key_hydrates_from_env(monkeypatch):
    from kaxbot.core.bot import _collect_env_api_tokens

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "g-env")
    assert _collect_env_api_tokens()["gemini"] == {"api_key": "g-env"}


def _gemini_provider():
    pytest.importorskip("google.genai")
    from kaxbot.core.ai import GeminiProvider

    return GeminiProvider("g-test")


def test_gemini_request_translation():
    from kaxbot.core.ai import AIRequest

    provider = _gemini_provider()
    tools = [
        {
            "name": "get_balance",
            "description": "Balance of a member",
            "input_schema": {"type": "object", "properties": {"user": {"type": "string"}}},
        }
    ]
    request = AIRequest(
        model="gemini-3.8-flash",
        messages=[
            {"role": "user", "content": "how much do I have?"},
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Checking."},
                    {
                        "type": "tool_use",
                        "id": "call_1",
                        "name": "get_balance",
                        "input": {"user": "kax"},
                        "gemini_thought_signature": "c2ln",
                    },
                ],
            },
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "call_1", "content": "100"}],
            },
        ],
        max_tokens=512,
        effort="max",
        system="stable",
        system_suffix="volatile",
        json_schema={"type": "object"},
        tools=tools,
    )
    config = provider._build_config(request)
    assert config.system_instruction == "stable\n\nvolatile"
    assert config.max_output_tokens == 512
    assert config.thinking_config.thinking_level.name == "XHIGH"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == {"type": "object"}
    declaration = config.tools[0].function_declarations[0]
    assert declaration.name == "get_balance"
    assert declaration.parameters_json_schema == tools[0]["input_schema"]

    contents = provider._contents(request.messages)
    assert [c.role for c in contents] == ["user", "model", "user"]
    call_part = contents[1].parts[1]
    assert call_part.function_call.name == "get_balance"
    assert call_part.function_call.args == {"user": "kax"}
    assert call_part.thought_signature == b"sig"
    response_part = contents[2].parts[0].function_response
    assert response_part.name == "get_balance"
    assert response_part.response == {"output": "100"}


def test_gemini_response_parsing():
    from types import SimpleNamespace as NS

    provider = _gemini_provider()
    response = NS(
        prompt_feedback=None,
        model_version="gemini-3.8-flash-001",
        candidates=[
            NS(
                finish_reason=NS(name="STOP"),
                content=NS(
                    parts=[
                        NS(text="thinking", thought=True, function_call=None),
                        NS(text="Hello", thought=None, function_call=None),
                        NS(
                            text=None,
                            thought=None,
                            function_call=NS(id=None, name="get_balance", args={"user": "kax"}),
                            thought_signature=b"sig",
                        ),
                    ]
                ),
            )
        ],
        usage_metadata=NS(
            prompt_token_count=100,
            cached_content_token_count=40,
            candidates_token_count=10,
            thoughts_token_count=5,
        ),
    )
    parsed = provider._parse(response, "gemini-3.8-flash")
    assert parsed.text == "Hello"
    assert parsed.model == "gemini-3.8-flash-001"
    assert parsed.stop_reason == "tool_use"
    assert parsed.tool_calls == [
        {
            "type": "tool_use",
            "id": "gemini_call_2",
            "name": "get_balance",
            "input": {"user": "kax"},
            "gemini_thought_signature": "c2ln",
        }
    ]
    assert parsed.usage.input_tokens == 60
    assert parsed.usage.cache_read_input_tokens == 40
    assert parsed.usage.output_tokens == 15
    assert parsed.usage.total_tokens == 115


def test_gemini_refusals_raise():
    from types import SimpleNamespace as NS
    from kaxbot.core.ai import AIRefused

    provider = _gemini_provider()
    blocked = NS(prompt_feedback=NS(block_reason=NS(name="SAFETY")), candidates=[])
    with pytest.raises(AIRefused) as excinfo:
        provider._parse(blocked, "m")
    assert excinfo.value.category == "safety"

    stopped = NS(
        prompt_feedback=None,
        candidates=[NS(finish_reason=NS(name="PROHIBITED_CONTENT"), content=None)],
    )
    with pytest.raises(AIRefused):
        provider._parse(stopped, "m")
