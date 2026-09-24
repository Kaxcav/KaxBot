from .cleanup import Cleanup
from kaxbot.core.bot import KaxBot


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Cleanup(bot))
