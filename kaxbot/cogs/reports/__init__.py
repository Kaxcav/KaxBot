from kaxbot.core.bot import KaxBot
from .reports import Reports


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Reports(bot))
