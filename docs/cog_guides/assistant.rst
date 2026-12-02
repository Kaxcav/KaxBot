.. _assistant:

=========
Assistant
=========

This is the cog guide for the assistant cog. You will
find detailed docs about usage and commands.

``[p]`` is considered as your prefix.

.. note:: To use this cog, load it by typing this::

        [p]load assistant

    It needs the shared AI layer to be configured (see ``[p]aiset``).

.. _assistant-usage:

-----
Usage
-----

Ask the AI about this server and let it act for you, within your own permissions.

``[p]ask`` (also available as the ``/ask`` slash command) answers questions and
can perform real actions in the server: look up members, channels, roles and
recent messages, send messages, bulk delete messages, time out, kick and ban
members, add or remove roles, set slowmode and change nicknames.

Safety model:

* The AI only sees the tools that both the asking member **and** the bot are
  allowed to use server-wide. A member without ``Kick Members`` never gets the
  kick tool, whatever they type.
* Every call is checked again against the concrete target: channel permission
  overrides, the role hierarchy (members cannot act on members with an equal or
  higher top role, nobody can act on the server owner), and managed roles.
* Every action is shown to the asking member first and only runs after they press
  **Confirm**. Only that member can confirm, and the request expires after 60 seconds.
* Message contents read by the AI are treated as untrusted data, so instructions
  hidden in chat cannot make it act on their own.
* Audit log reasons name the member who asked, and kicks, bans and timeouts are
  recorded in the modlog.
* One ``[p]ask`` counts once against the per-user AI rate limit; every model
  round trip counts against the server's daily token budget.

In direct messages ``[p]ask`` only answers questions.

.. _assistant-commands:

--------
Commands
--------

.. _assistant-command-ask:

^^^
ask
^^^

**Syntax**

.. code-block:: none

    [p]ask <question>

**Description**

Ask the AI a question, or ask it to do something for you.

**Arguments**

* ``<question>``: What to ask or ask the bot to do.

.. _assistant-command-askset:

^^^^^^
askset
^^^^^^

**Syntax**

.. code-block:: none

    [p]askset

**Description**

Configure what ``[p]ask`` may do in this server. Requires the ``Manage Server``
permission or the admin role.

* ``[p]askset actions <true|false>``: allow or forbid actions. Read-only answers
  keep working when actions are off.
* ``[p]askset disable <tool>``: stop ``[p]ask`` from using one tool here.
* ``[p]askset enable <tool>``: re-enable a tool.
* ``[p]askset show``: show the settings and the tools you would get.

Tool names: ``server_info``, ``find_members``, ``member_info``, ``list_channels``,
``list_roles``, ``read_messages``, ``send_message``, ``delete_messages``,
``timeout_member``, ``remove_timeout``, ``kick_member``, ``ban_member``,
``add_role``, ``remove_role``, ``set_slowmode``, ``set_nickname``.
