# Configuration and secrets

PraxisGuard reads configuration from the environment and, for local development,
from `.env` files. Never commit `.env`; use the root `.env.example` as the
placeholder-only template.

## Database and security

`DATABASE_URL` selects PostgreSQL/NeonDB. PostgreSQL URLs are configured with
`sslmode=require`. If it is absent, Django logs a visible warning and uses
`hackathon_core/db.sqlite3` as a local SQLite fallback. `DJANGO_DEBUG` defaults
to `false`; `DJANGO_SECRET_KEY` is mandatory when debug is disabled.
`ALLOWED_HOSTS` and `PRAXIS_CORS_ORIGINS` are comma-separated lists. CORS and
CSRF trusted origins use the same origin list.

Authentication is enabled by default. `PRAXIS_AUTH_SECRET` signs short-lived
Bearer tokens (the Django secret is used only as a local fallback), and
`PRAXIS_AUTH_TOKEN_TTL_SECONDS` controls their lifetime. Setting
`PRAXIS_AUTH_DISABLED=true` is allowed only with `DJANGO_DEBUG=true` and logs a
loud startup warning. Device telemetry uses `X-Ingest-Key` with
`PRAXIS_INGEST_KEY`; it does not use a user token. Run
`python hackathon_core/manage.py create_demo_users` to create the three
idempotent demo users. Passwords come from `PRAXIS_VIEWER_PASSWORD`,
`PRAXIS_OPERATOR_PASSWORD`, and `PRAXIS_APPROVER_PASSWORD`, or are generated
and printed once.

All browser origins must be explicitly listed in `PRAXIS_CORS_ORIGINS`;
wildcards are not accepted and credentials are disabled because the API uses
Bearer headers rather than cookies.

## Application variables

The supported variables and their purpose are documented in `.env.example`.
Optional integrations (`GEMINI_API_KEY` and `N8N_WEBHOOK_URL`) remain empty when
unused. `PRAXIS_THRESHOLDS`, when set, must be a JSON object.

Run the configuration check with:

```powershell
.\venv\Scripts\python.exe hackathon_core\manage.py praxis_doctor
```

The command reports only variable names and status; it never prints secret
values.
