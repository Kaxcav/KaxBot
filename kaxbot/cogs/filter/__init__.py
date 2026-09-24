from .filter import Filter
from kaxbot.core.bot import KaxBot


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Filter(bot))
