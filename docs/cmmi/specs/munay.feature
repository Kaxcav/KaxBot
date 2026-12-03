Feature: MUNAY ADMIN server operations cog
  The munay cog runs the MUNAY ADMIN Discord server: support tickets, the client
  role and key delivery driven by the Munay outbox, the changelog channel and AI
  support answers through kaxbot.core.ai.

  @REQ-MUNAY-001 @node:sub-kaxbot @priority:critical
  Scenario: Members open private support tickets from the support channel
    Given the persistent "Abrir ticket" button in the support channel
    When a member without the "Bloqueado no Suporte" role and without an open ticket submits the modal
    Then a ticket-NNNN channel visible only to the member, the staff roles and the bot is created
    And opening, claiming and closing are logged to staff-logs, closing with a text transcript

  @REQ-MUNAY-002 @node:sub-kaxbot @priority:critical
  Scenario: Approved purchases grant the client role and deliver the key claim link
    Given the outbox consumer polling /internal/v1/events with the bot-scoped internal token
    When a license.issued event names a Discord member
    Then the member receives the Cliente role and a DM with the one-shot claim link
    And on the first run without a stored cursor past events grant roles without sending DMs
    And expiry, revocation or refund removes the role only when no active tier remains

  @REQ-MUNAY-003 @node:sub-kaxbot @priority:high
  Scenario: Members look up their keys without exposing them
    Given a member runs /chave
    Then the reply is ephemeral, lists only the key hint of each license and links the portal

  @REQ-MUNAY-004 @node:sub-kaxbot @priority:high
  Scenario: Staff publish changelog posts that ping opted-in members
    Given a staff member runs /changelog and fills the modal
    Then an embed is posted in the changelog channel mentioning the update ping role
    And members toggle that role with the button under the post

  @REQ-MUNAY-005 @node:sub-kaxbot @priority:high
  Scenario: AI answers support questions until a human takes over
    Given an Anthropic key in ANTHROPIC_API_KEY and AI enabled for the guild
    When a member writes in the support channel or in their ticket
    Then the bot answers with the support persona, reading only that member's licenses
    And a staff message, the claim button or the chamar_equipe tool pauses the AI in that ticket
