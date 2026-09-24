from kaxbot.core.bot import KaxBot

from .general import General


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(General(bot))
