# 🐍 SlytherDesk Public Beta

**Enterprise Operations Platform — Build PB-001**

SlytherDesk is being tested in real environments and shaped by community feedback. If something is confusing, slow, missing or simply annoying, use the built-in Feedback Center.

# 🐍 SlytherDesk

SlytherDesk is a self-hosted enterprise operations and service-request platform built with Flask, SQLite and Docker.

## v0.5 highlights

- Complete request lifecycle
- Closed read-only archive
- Admin-only reopen
- Resolution and root-cause records
- Public replies and protected internal notes
- Activity timeline
- Professional request numbers
- User management and audit log

## Start

```bash
docker compose up -d --build
```

Open `http://SERVER-IP:8085`.

## Upgrade from v0.4

Keep the existing `instance/` and `uploads/` folders, replace the application files, and rebuild. v0.5 performs SQLite-safe schema upgrades automatically on startup.

## Security

Change `SECRET_KEY` in `docker-compose.yml` and change the default administrator password immediately before any external or beta deployment.
