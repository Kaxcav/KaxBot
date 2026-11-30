# Security Policy

## Reporting a vulnerability

If you believe you have found a security issue in KaxBot, please report it by
emailing **jotapstand@gmail.com** before opening a public issue.

Include:

- KaxBot version (`[p]info` or `pip show KaxBot`)
- Affected cog(s) / command(s)
- Steps to reproduce and expected vs. observed behaviour
- Relevant logs (use `[p]debuginfo`; redact tokens and instance paths first)

We aim to acknowledge reports within 5 working days and to publish a fix as
soon as it is ready.

## Supported versions

Only the latest stable release (and its backports) receives security fixes.

## Notes

- Tokens and instance data are stored locally under `~/.kaxbot` — treat that
  directory as sensitive.
- The audio subsystem requires an external Lavalink server; keep it off your
  public network or behind authentication.
