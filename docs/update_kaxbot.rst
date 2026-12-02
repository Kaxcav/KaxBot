===============
Updating KaxBot
===============

Updating to the latest version of KaxBot has several benefits:

- New features and improvements are added.
- Bugs are fixed.
- Your bot is safe from security vulnerabilities that have been found.

Here are some things to consider to help make your upgrade as smooth as possible.

.. note::

    If you're developing for KaxBot, check the release notes of every release
    that was published since you last updated your instance for "Breaking
    changes" sections before upgrading.

.. important::

    Make sure to read the **Read before updating** sections of the changelog
    for all releases that were published since you last updated your instance.
    They contain important information and if you don't read them, you might
    run into some issues later.

Updating differs depending on the version you currently have. The sections
below explain how to upgrade to the latest version of KaxBot (|version|) from
the version in the section header.

.. contents:: Choose the version you're currently on from the list below:
    :local:
    :depth: 1


KaxBot 0.5.0 or newer
*********************

.. note::

    If you installed any package into KaxBot's virtual environment other than
    KaxBot, please note that they will not be kept after the update.

Windows
-------

If you have KaxBot 0.5.0 or newer, you can upgrade by following these steps:

#. Shut your bot down.
#. Activate your venv with the following command:

    .. prompt:: batch

        "%userprofile%\kaxenv\Scripts\activate.bat"
#. Update KaxBot with this command:

    .. prompt:: batch
        :prompts: (kaxenv) C:\\>

        python -m pip install -U KaxBot

    .. attention::

        If you're using the PostgreSQL data backend, replace ``KaxBot`` in the
        second command with ``KaxBot[postgres]``
#. Start your bot.
#. If you have any 3rd-party cogs installed, we highly recommend you update
   them with this command in Discord: ``[p]cog update`` (``[p]`` is
   considered as your prefix)

Linux & Mac
-----------

If you have KaxBot 0.5.0 or newer, you can upgrade by following these steps:

#. Shut your bot down.
#. Activate your virtual environment.

    If you used ``venv`` for your virtual environment, use:

    .. prompt:: bash

        source ~/kaxenv/bin/activate

#. Update KaxBot with this command:

    .. prompt:: bash
        :prompts: (kaxenv) $

        python -m pip install -U KaxBot

    .. attention::

        If you're using the PostgreSQL data backend, replace ``KaxBot`` in the
        second command with ``KaxBot[postgres]``
#. Start your bot.
#. If you have any 3rd-party cogs installed, we highly recommend you update
   them with this command in Discord: ``[p]cog update`` (``[p]`` is
   considered as your prefix)

KaxBot 0.1.0 - 0.4.x
********************

Windows
-------

If you have a pre-0.5 KaxBot, upgrade in two steps so that audio and economy
data are migrated cleanly:

#. Shut your bot down.
#. Activate your venv with the following command:

    .. prompt:: batch

        "%userprofile%\kaxenv\Scripts\activate.bat"
#. Install the last pre-audio-release first, start the bot once, then stop it:

    .. prompt:: batch
        :prompts: (kaxenv) C:\\>

        python -m pip install -U "KaxBot==0.4.9"
        kaxbot <your instance name>
#. Now update to the latest version and start your bot as usual.

Linux & Mac
-----------

If you have a pre-0.5 KaxBot, upgrade in two steps so that audio and economy
data are migrated cleanly:

#. Shut your bot down.
#. Activate your virtual environment.

    If you used ``venv`` for your virtual environment, use:

    .. prompt:: bash

        source ~/kaxenv/bin/activate

#. Install the last pre-audio-release first, start the bot once, then stop it:

    .. prompt:: bash
        :prompts: (kaxenv) $

        python -m pip install -U "KaxBot==0.4.9"
        kaxbot <your instance name>

#. Now update to the latest version and start your bot as usual.

Before 0.1.0
************

Early development builds were not versioned consistently. If you are running
one of them, follow the current installation guide from scratch and point the
new instance at your old data folder — the storage format has been stable
since the 0.1.0 core framework release.
