import pytest


async def test_can_init_bot(kaxbot):
    assert kaxbot is not None
