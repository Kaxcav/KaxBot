.. kaxbot commands module documentation

================
Commands Package
================

This package acts almost identically to :doc:`discord.ext.commands <dpy:ext/commands/api>`; i.e.
all of the attributes from discord.py's are also in ours. 
Some of these attributes, however, have been slightly modified, while others have been added to
extend functionalities used throughout the bot, as outlined below.

.. autofunction:: kaxbot.core.commands.command

.. autofunction:: kaxbot.core.commands.hybrid_command

.. autofunction:: kaxbot.core.commands.group

.. autofunction:: kaxbot.core.commands.hybrid_group

.. autoclass:: kaxbot.core.commands.Cog

    .. automethod:: format_help_for_context
    
    .. automethod:: kax_get_data_for_user
    
    .. automethod:: kax_delete_data_for_user

.. autoclass:: kaxbot.core.commands.GroupCog

.. autoclass:: kaxbot.core.commands.Command
    :members:
    :inherited-members: format_help_for_context

.. autoclass:: kaxbot.core.commands.HybridCommand
    :members:

.. autoclass:: kaxbot.core.commands.Group
    :members:

.. autoclass:: kaxbot.core.commands.HybridGroup
    :members:

.. autoclass:: kaxbot.core.commands.Context
    :members:

.. autoclass:: kaxbot.core.commands.GuildContext

.. autoclass:: kaxbot.core.commands.DMContext

.. autoclass:: kaxbot.core.commands.UserFeedbackCheckFailure
    :members:

.. automodule:: kaxbot.core.commands.requires
    :members: PrivilegeLevel, PermState, Requires

.. automodule:: kaxbot.core.commands.converter
    :members:
    :exclude-members: UserInputOptional, convert
    :no-undoc-members:

    .. autodata:: UserInputOptional
        :annotation:

.. _framework-commands-help:

******************
Help Functionality
******************

.. warning::

    The content in this section is `provisional <developer-guarantees-exclusions>` and may change
    without prior notice or warning. Updates to this will be communicated
    on `this issue <https://github.com/KAXCAV/KaxBot/issues/4084>`_


.. automodule:: kaxbot.core.commands.help
    :members:
