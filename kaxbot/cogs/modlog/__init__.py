from kaxbot.core.bot import KaxBot
from .modlog import ModLog


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(ModLog(bot))
