.. _digest:

======
Digest
======

This is the cog guide for the digest cog. You will
find detailed docs about usage and commands.

``[p]`` is considered as your prefix.

.. note:: To use this cog, load it by typing this::

        [p]load digest

    To expose ``/tldr`` as a slash command, enable and sync it::

        [p]slash enable tldr
        [p]slash sync

.. _digest-usage:

-----
Usage
-----

AI summaries of server conversations, built on the shared AI layer
(:doc:`/framework_ai`). Both features follow ``[p]aiset``: the active provider
and model, the per-server daily token budget and the per-user rate limit.

- ``/tldr`` summarises the recent conversation of a channel or thread on demand.
- The weekly digest posts an automatic summary of the server's week, with
  activity statistics, to a channel of your choice.

Transcripts are read from Discord when a summary runs and are never stored.
The weekly digest only reads channels that ``@everyone`` can read and skips
NSFW channels, private threads, bots and webhooks, because it is posted where
many members can see it. Admins can opt specific private channels in with
``[p]digestset include``.

.. _digest-commands:

--------
Commands
--------

.. _digest-command-tldr:

^^^^
tldr
^^^^

**Syntax**

.. code-block:: none

    [p]tldr [channel] [window]

**Description**

Summarise the recent conversation in a channel with AI.

The slash command answer is only visible to you. With the prefix command,
a summary of another channel is sent to you by DM, so it is never posted where
people who can't read that channel would see it.

You must be able to read the channel's message history.

**Arguments**

* ``[channel]``: The text channel, voice channel chat or thread to summarise.
  Defaults to the current one.
* ``[window]``: A message count from 5 to 500 (default 100), or a duration of
  up to 7 days such as ``3h`` or ``2d``.

**Examples**

* ``[p]tldr``
* ``[p]tldr 300``
* ``[p]tldr #general 6h``

.. _digest-command-digestset:

^^^^^^^^^
digestset
^^^^^^^^^

.. note:: |admin-lock| Also usable by members with the Manage Server permission.

**Syntax**

.. code-block:: none

    [p]digestset

**Description**

Configure the automatic weekly server digest. The digest covers the 7 days
before it runs and is skipped when those days had fewer than 20 messages.

.. _digest-command-digestset-channel:

"""""""""""""""""
digestset channel
"""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset channel [channel]

**Description**

Set the channel the weekly digest is posted in. Leave it empty to clear it,
which also turns the digest off.

.. _digest-command-digestset-toggle:

""""""""""""""""
digestset toggle
""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset toggle [enabled]

**Description**

Turn the weekly digest on or off. Turning it on never posts immediately: the
first digest is posted at the next scheduled time.

.. _digest-command-digestset-schedule:

""""""""""""""""""
digestset schedule
""""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset schedule <weekday> <hour>

**Description**

Set when the digest is posted. Defaults to Monday at 18:00 UTC.

**Arguments**

* ``<weekday>``: A weekday name in English or Portuguese (``friday``,
  ``sexta``) or a number from 0 (Monday) to 6 (Sunday).
* ``<hour>``: The hour in UTC, from 0 to 23.

.. _digest-command-digestset-exclude:

"""""""""""""""""
digestset exclude
"""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset exclude <channel>

**Description**

Toggle whether a channel and its threads are left out of the digest.

.. _digest-command-digestset-include:

"""""""""""""""""
digestset include
"""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset include <channel>

**Description**

Toggle whether a private or NSFW channel is read for the digest. Only include
a channel whose content may be shared with everyone who can read the digest
channel.

.. _digest-command-digestset-preview:

"""""""""""""""""
digestset preview
"""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset preview

**Description**

Generate the digest for the last 7 days and post it in the current channel,
without changing the schedule. Usable once every 5 minutes per server.

.. _digest-command-digestset-settings:

""""""""""""""""""
digestset settings
""""""""""""""""""

**Syntax**

.. code-block:: none

    [p]digestset settings

**Description**

Show the digest settings and when the next digest is due, in your local time.
