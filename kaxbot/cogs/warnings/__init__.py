from kaxbot.core.bot import KaxBot

from .warnings import Warnings


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Warnings(bot))
