from kaxbot.core.bot import KaxBot

from .streams import Streams


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Streams(bot))
