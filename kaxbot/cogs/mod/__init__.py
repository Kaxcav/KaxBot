from kaxbot.core.bot import KaxBot
from .mod import Mod


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Mod(bot))
