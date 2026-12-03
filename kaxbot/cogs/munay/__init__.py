from kaxbot.core.bot import KaxBot

from .munay import Munay


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Munay(bot))
