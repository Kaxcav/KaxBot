from kaxbot.core.bot import KaxBot

from .digest import Digest


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Digest(bot))
