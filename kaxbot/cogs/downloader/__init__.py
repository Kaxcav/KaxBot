from kaxbot.core.bot import KaxBot

from .downloader import Downloader


async def setup(bot: KaxBot) -> None:
    cog = Downloader(bot)
    await bot.add_cog(cog)
