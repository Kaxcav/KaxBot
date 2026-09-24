from .alias import Alias
from kaxbot.core.bot import KaxBot


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Alias(bot))
