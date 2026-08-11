import functools
import logging
import os

if os.getenv("KAXBOT_INSPECT_DRIVER_QUERIES"):
    LOGGING_INVISIBLE = logging.DEBUG
else:
    LOGGING_INVISIBLE = 0

log = logging.getLogger("kaxbot.driver")
log.invisible = functools.partial(log.log, LOGGING_INVISIBLE)
