# AI Government Scheme Finder

A production-grade civic technology web application and REST API for finding Indian central and state welfare and scholarship schemes tailored to an individual citizen's demographic and socio-economic profile.

## Key Features
- **Deterministic Rule Engine**: Multi-criteria eligibility verification (Status, Age, Income Ceiling, Category Quota, Student Status, Gender, and Regional Domicile).
- **ML Priority Scoring**: Logistic Regression model trained on synthetic socio-economic samples providing explainable match ranking.
- **Strict Content Sanitization**: Scraped scheme data is treated as untrusted third-party input. Uses Bleach with a strict allow-list, stable multi-pass HTML entity unescaping, and full markdown table support.
- **Hardened Security**: Flask-Talisman security headers with CSP nonces (no `unsafe-inline` scripts), CSRF protection via Flask-WTF, protocol-validated hyperlinks, rate limiting with Flask-Limiter, and strict production startup enforcement.

---

## Production Deployment & Reverse Proxy Configuration

When deploying on cloud platforms like **Render**, **Hugging Face Spaces**, or behind **Nginx / Cloudflare**:

### Reverse Proxy & Client IP Detection (`TRUSTED_PROXY_COUNT`)
To ensure rate limiting and IP tracking function accurately behind reverse proxies, configure `TRUSTED_PROXY_COUNT`:
- Set `TRUSTED_PROXY_COUNT=1` for single-proxy environments (e.g., standard Render or Nginx reverse proxy).
- Set `TRUSTED_PROXY_COUNT=2` if requests pass through multiple proxies (e.g., Cloudflare $\rightarrow$ Render).

This enables `werkzeug.middleware.proxy_fix.ProxyFix` to correctly parse `X-Forwarded-For`, `X-Forwarded-Proto`, and `X-Forwarded-Host`, ensuring `get_remote_address` extracts the real client IP rather than the internal proxy IP. Without this setting, all users share one rate-limit bucket.

### Rate Limiter Storage Note
> [!NOTE]
> Flask-Limiter uses in-memory storage (`memory://`) by default. As a result, rate limits are tracked **per worker process**. In multi-worker deployments (e.g. Gunicorn with 4 workers), each worker maintains an independent rate-limit bucket for client IPs. For shared state across multiple distributed instances, a Redis storage URI can be configured via `RATELIMIT_STORAGE_URI`.

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Runtime environment (`development`, `production`, `testing`). In `production`, a non-default `SECRET_KEY` is strictly enforced. |
| `SECRET_KEY` | *(dev default)* | Cryptographic secret key for session signing and CSRF tokens. Must be securely set in production. |
| `TRUSTED_PROXY_COUNT` | `0` | Number of upstream reverse proxies to trust for `X-Forwarded-*` headers. |
| `FORCE_HTTPS` | `0` | Enforces HTTPS redirection at application level (leave `0` if proxy terminates TLS). |
| `RATE_LIMIT_DEFAULT` | `1000 per day;200 per hour` | Global rate limit across all endpoints for general browsing and NAT/Wi-Fi users. |
| `RATE_LIMIT_FORM` | `30 per minute` | Form submission limit on `POST /`. |
| `RATE_LIMIT_API` | `30 per minute` | API evaluation limit on `POST /api/recommend`. |
| `MAX_CONTENT_LENGTH` | `1048576` (1MB) | Maximum HTTP request body size limit. |

---

## Running Locally

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the development server:
   ```bash
   python run.py
   ```
3. Run tests and static analysis:
   ```bash
   ruff check .
   ruff format --check .
   mypy app scripts
   bandit -r app scripts ml
   pytest --cov=app --cov-report=term-missing --cov-fail-under=80
   ```
