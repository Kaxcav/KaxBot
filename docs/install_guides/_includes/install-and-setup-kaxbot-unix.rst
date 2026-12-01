-----------------
Installing KaxBot
-----------------

Choose one of the following commands to install KaxBot.

To install without additional config backend support:

.. prompt:: bash
    :prompts: (kaxenv) $
    :modifiers: kaxbot-install-guide-install-normal

    python -m pip install -U pip wheel
    python -m pip install -U KaxBot

Or, to install with PostgreSQL support:

.. prompt:: bash
    :prompts: (kaxenv) $
    :modifiers: kaxbot-install-guide-install-postgres

    python -m pip install -U pip wheel
    python -m pip install -U "KaxBot[postgres]"


-----------------------------
Setting Up and Running KaxBot
-----------------------------

After installation, set up your instance with the following command:

.. prompt:: bash
    :prompts: (kaxenv) $
    :modifiers: kaxbot-install-guide-setup

    kaxbot-setup

This will set the location where data will be stored, as well as your
storage backend and the name of the instance (which will be used for
running the bot).

Once done setting up the instance, run the following command to run KaxBot:

.. prompt:: bash
    :prompts: (kaxenv) $
    :modifiers: kaxbot-install-guide-run

    kaxbot <your instance name>

It will walk through the initial setup, asking for your token and a prefix.
You can find out how to obtain a token with
`this guide <../bot_application_guide>`.

.. tip::
   If it's the first time you're using KaxBot, you should check our `getting-started` guide
   that will walk you through all essential information on how to interact with KaxBot.
