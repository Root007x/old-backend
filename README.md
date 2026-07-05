# Spark API — Backend

OpenAI-compatible inference gateway with JWT auth, API key management, per-user rate limiting, and usage tracking.
Runs fully standalone — no frontend required.

---

## Quick Start

### 1. Prerequisites
- Docker 24+ with Compose v2

### 2. Set up environment

```bash
cp .env.example .env
# Edit .env and generate random secrets using `openssl rand -hex 32`
```

### 3. Start the stack

| Command | What starts |
|---|---|
| `docker compose up -d` | postgres + redis + api |
| `docker compose --profile monitoring up -d` | + Prometheus + Grafana |
| `docker compose --profile nginx up -d` | + nginx reverse proxy |
| `docker compose --profile nginx --profile monitoring up -d` | everything including nginx |

```bash
docker compose up -d
```

API is available at **http://localhost:8000**

- Swagger UI: http://localhost:8000/docs
- Health check: http://localhost:8000/health/ready

---

## Directory Layout

```
backend/
├── app/                    # FastAPI application
│   ├── api/                # Routes and dependencies
│   ├── core/               # Config, middleware, security, metrics
│   ├── models/             # SQLAlchemy ORM models
│   ├── schemas/            # Pydantic schemas
│   ├── services/           # Business logic (gateway, rate limit, usage)
│   └── main.py             # App factory + lifespan
├── alembic/                # Database migrations
├── tests/                  # pytest test suite
├── nginx/                  # Nginx config templates
│   ├── bootstrap.conf.template   # HTTP (dev / Let's Encrypt bootstrap)
│   ├── https.conf.template       # HTTPS (production)
│   └── proxy_params              # Shared proxy headers
├── monitoring/             # Prometheus + Grafana
│   ├── prometheus.yml
│   └── grafana/provisioning/
├── docs/
│   └── DGX_DEPLOYMENT_BN.md
├── compose.yaml            # Full Docker Compose stack
├── Dockerfile
├── .env.example
├── requirements.txt
└── pyproject.toml
```

---

## Compose Profiles

| Profile | Services added |
|---|---|
| *(default)* | postgres, redis, api |
| `nginx` | + nginx reverse proxy |
| `monitoring` | + Prometheus + Grafana |
| `tools` | certbot (run-once for HTTPS) |

```bash
# Examples
docker compose up -d
docker compose --profile monitoring up -d
```

---

## Common Tasks

### Run migrations
```bash
docker compose exec api alembic upgrade head
```

### Run tests
```bash
pytest
```

### Lint
```bash
ruff check .
ruff format --check .
```

### Backup database
```bash
docker compose exec -T postgres pg_dump -U sparkapi -d sparkapi --clean --if-exists | gzip > "postgres-backup.sql.gz"
```

---

## Authentication

Two independent auth schemes:

- **Dashboard** (`/auth`, `/keys`, `/usage`, `/admin`): JWT session via `POST /auth/login`.  
  Send as `Authorization: Bearer <token>` or `session` cookie.
- **Gateway** (`/v1/*`): API key created via `POST /keys`.  
  Send as `Authorization: Bearer sk_live_...`

---

## Environment Variables

See [`.env.example`](.env.example) for the full list with descriptions.

Key variables:

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | postgres in compose | PostgreSQL connection string |
| `REDIS_URL` | redis in compose | Redis connection string |
| `JWT_SECRET` | *(must set in prod)* | Signs session tokens |
| `API_KEY_PEPPER` | *(must set in prod)* | HMAC pepper for API key hashes |
| `ADMIN_PASSWORD` | *(must set in prod)* | Seeded admin account password |
| `DEFAULT_MODEL_ENDPOINT` | `http://vllm:8000` | Upstream inference server URL |
| `METRICS_TOKEN` | *(empty = open)* | Bearer token for `/metrics` |
| `FORWARDED_ALLOW_IPS` | `172.16.0.0/12` | IPs allowed to set `X-Forwarded-For` |

---

## HTTPS / Production

```bash
# 1. Set DOMAIN and CERTBOT_EMAIL in .env
# 2. Bootstrap certificate
docker compose --profile nginx up -d nginx
docker compose --profile tools run --rm certbot certonly --webroot --webroot-path /var/www/certbot --email "your@email.com" --agree-tos --no-eff-email -d "yourdomain.com"
# 3. Update .env to use NGINX_TEMPLATE=nginx/https.conf.template and restart nginx
docker compose --profile nginx up -d --force-recreate nginx
# 4. Add to crontab for renewal
# 0 3 * * * cd /path/to/backend && docker compose --profile tools run --rm certbot renew --webroot --webroot-path /var/www/certbot --quiet && docker compose --profile nginx exec nginx nginx -s reload
```

---

## Monitoring (optional)

```bash
docker compose --profile monitoring up -d
```

- Prometheus: http://localhost:9090
- Grafana: http://localhost:3001 (admin / `GRAFANA_ADMIN_PASSWORD`)
