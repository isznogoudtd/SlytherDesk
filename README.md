# 🐍 SlytherDesk Production v0.4

Enterprise ITSM / operations platform MVP.

## Run

```bash
docker compose up -d --build
```

Open:

```text
http://SERVER-IP:8085
```

## Demo Users

- admin / admin123
- agent / agent123
- requester / user123

Legacy users from previous versions may still exist if you keep the same SQLite volume.

## v0.4 highlights

- Professional request numbering: `SD-YYYY-000001`
- Business-neutral language: requests, services, locations, assets, agents
- SQLite-safe automatic migration for `ticket_number`
- No hardcoded Docker `container_name`
