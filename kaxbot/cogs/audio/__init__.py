from kaxbot.core.bot import KaxBot

from .core import Audio


async def setup(bot: KaxBot) -> None:
    cog = Audio(bot)
    await bot.add_cog(cog)
    cog.start_up_task()
