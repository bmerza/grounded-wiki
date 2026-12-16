# Security Policy

## Supported versions

The `main` branch and the latest tagged release are the supported targets for security fixes.

## Reporting a vulnerability

Please do not report sensitive vulnerabilities in a public issue.

Instead, contact the maintainer privately with:

- affected version/commit,
- reproduction steps,
- impact assessment,
- any suggested fix.

If private contact is not available, open a minimal public issue without exploit details and ask for a private channel.

## Security notes for this project

- ZIM/article HTML is untrusted input and must be sanitized before display.
- The service is local-first; exposing it publicly requires an explicit auth/reverse-proxy decision.
- Logs must not contain question text or article bodies.
- Do not weaken CSP/sanitization to "make content render".
