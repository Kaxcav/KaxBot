"""Package for Trivia cog."""
from kaxbot.core.bot import KaxBot

from .log import LOG
from .session import TriviaSession
from .trivia import (
    InvalidListError,
    Trivia,
    UNIQUE_ID,
    get_core_lists,
    get_list,
)

__all__ = (
    "InvalidListError",
    "LOG",
    "Trivia",
    "TriviaSession",
    "UNIQUE_ID",
    "get_core_lists",
    "get_list",
    "setup",
)


async def setup(bot: KaxBot) -> None:
    """Load Trivia."""
    await bot.add_cog(Trivia(bot))
