from kaxbot.core.bot import KaxBot
from .mutes import Mutes


async def setup(bot: KaxBot) -> None:
    cog = Mutes(bot)
    await bot.add_cog(cog)
    cog.create_init_task()
