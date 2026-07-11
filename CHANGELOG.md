# Changelog

## PB-001 Security Refresh

- Removed all default demo users and known default passwords.
- Added secure first-run Create First Administrator workflow.
- Added 12-character minimum password requirement for the initial administrator.
- Removed the hardcoded Flask secret fallback and Docker Compose default secret.
- Added persistent random secret generation in `instance/.secret_key` when `SECRET_KEY` is not externally supplied.
- Removed automatic demo ticket creation on clean installations.

## PB-001 - SlytherDesk 0.5 Public Beta

- Public Beta branding and build identity.
- In-product Feedback Center for bugs, feature requests, UX friction and performance feedback.
- Admin feedback review statuses: New, Reviewed, Planned and Closed.
- What's New page.
- About page.
- Public Beta banner and direct feedback navigation.
- Health endpoint now exposes Public Beta build information.

# Changelog

## 0.5.0 - Ticket Lifecycle

- Added configurable enterprise ticket statuses: New, Open, In Progress, Pending User, Pending Vendor, Resolved and Closed.
- Added mandatory resolution when closing a request.
- Added root-cause documentation and automatic closed timestamp.
- Added read-only closed archive for requesters and agents.
- Added administrator-only reopen action.
- Added persistent activity timeline and protected internal notes.
- Added automatic resolution-duration calculation.
- Improved ticket detail view and clickable workspace metrics.
- Added SQLite-safe automatic schema upgrades from v0.4.
- Added `/health` endpoint.
