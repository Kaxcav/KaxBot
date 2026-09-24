from kaxbot.core.bot import KaxBot

from .customcom import CustomCommands


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(CustomCommands(bot))
