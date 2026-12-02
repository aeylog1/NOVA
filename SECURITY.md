# Security Policy — NOVA NPA Intelligence Dashboard

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 2.x (Current) | :white_check_mark: |
| < 2.0   | :x:                |

## Security Best Practices for Deployment

1. **Admin Authentication**:
   - Set the `NOVA_ADMIN_PASSWORD` environment variable or configure `ADMIN_PASSWORD` in `.streamlit/secrets.toml` before exposing the dashboard on a shared network.
   - Never commit `.streamlit/secrets.toml` or `.env` files to version control.
2. **Network & Reverse Proxy**:
   - The dashboard is designed for internal LAN deployment. If exposed behind a reverse proxy (e.g. Nginx, Cloudflare), ensure proxy headers (`X-Forwarded-For`) are stripped/overwritten by the trusted proxy.

## Reporting a Vulnerability

If you discover a security issue in this repository, please report it privately via GitHub Security Advisories on the repository (`https://github.com/teerayut444/NOVA/security/advisories`) or contact the repository maintainer directly instead of opening a public issue.
