from kaxbot.core.bot import KaxBot

from .assistant import Assistant


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Assistant(bot))
