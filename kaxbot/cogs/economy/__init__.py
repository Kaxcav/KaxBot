from kaxbot.core.bot import KaxBot
from .economy import Economy


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Economy(bot))
