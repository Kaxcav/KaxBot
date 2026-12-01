async def test_close_before_login(kaxbot):
    # discord.py only builds its shard event queue during login(), so closing a bot
    # that exits earlier (--dry-run, missing token or prefix) must not touch it.
    await kaxbot.close()

    assert not kaxbot._login_attempted
