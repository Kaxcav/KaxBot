"""Package for Trivia cog."""
from kaxbot.core.bot import KaxBot

from .trivia import *
from .session import *
from .log import *


async def setup(bot: KaxBot) -> None:
    """Load Trivia."""
    await bot.add_cog(Trivia(bot))
