# This is a compatibility shim for people using Downloader internal pre-1.0.
# It will probably get removed in KaxBot 3.6.

# import everything from repo_manager module
from kaxbot.core._downloader.repo_manager import *  # noqa: F401, F403

# use Repo subclass with `convert()` method instead of Repo from repo_manager module
from .converters import Repo  # noqa: F401
