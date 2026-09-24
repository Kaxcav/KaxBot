from kaxbot.core.bot import KaxBot

from .image import Image


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Image(bot))
