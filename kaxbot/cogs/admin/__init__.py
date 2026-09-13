from kaxbot.core.bot import KaxBot

from .admin import Admin


async def setup(bot: KaxBot) -> None:
    await bot.add_cog(Admin(bot))
