# 🐍 SlytherDesk Public Beta

**Enterprise Operations Platform — Build PB-001**

SlytherDesk is being tested in real environments and shaped by community feedback. If something is confusing, slow, missing or simply annoying, use the built-in Feedback Center.

## Start

```bash
docker compose up -d --build
```

Open `http://SERVER-IP:8085`. On a clean installation, SlytherDesk redirects to **Create First Administrator**. No default users or passwords are created.

## Security

- No default administrator, technician or requester credentials.
- The first administrator is created through the first-run setup page.
- Administrator passwords require at least 12 characters.
- If `SECRET_KEY` is not supplied as an environment variable, SlytherDesk generates a random 128-character key and persists it in `instance/.secret_key`.
- Keep `instance/` private and backed up.
- Do not expose the beta directly to the public Internet without HTTPS and appropriate access controls.

## Existing installations

Existing databases with users are not sent through first-run setup. Keep the existing `instance/` and `uploads/` directories when upgrading. Schema upgrades run automatically at startup.

## Public Beta PB-001

- Public Beta branding
- Integrated Feedback Center
- What's New and About pages
- Enterprise ticket lifecycle
- Resolution and root-cause workflow
- Internal notes and activity timeline
- Closed read-only archive with admin-only reopen
