# Deployment on Render

```text
git push origin main ──> GitHub Actions CI ──(green)──> Render builds Dockerfile ──> live
                          ruff · bandit · pytest
                          admin eval · docker smoke
```

## First deploy

1. Open <https://render.com/deploy?repo=https://github.com/PriyojitComputerVision/ResumeCall>
   (or Render → **New → Blueprint** → pick the repo). Render reads `render.yaml`.
2. Enter the secrets Render asks for (marked `sync: false`). Copy them from your
   local `.env`:

   | Secret | Source |
   | --- | --- |
   | `DATABASE_URL` | Neon connection string |
   | `OPENROUTER_LLM_API_KEY`, `OPENROUTER_EMBEDDING_API_KEY` | OpenRouter |
   | `AWS_ENDPOINT_URL_S3`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Neon storage |
   | `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` | `scripts.set_admin_password` output in `.env` |
   | `PUBLIC_BASE_URL` | The service URL, e.g. `https://resume-call.onrender.com` |
   | `SMTP_*`, `CONTACT_NOTIFY_TO` | Optional |

3. Click **Apply**. The health check is `/api/health`.

## Later deploys

Push to `main`. Render waits for CI (`autoDeployTrigger: checksPass`), so a
failing build never ships.

## How the app fits Render's free plan

| Constraint | Handling |
| --- | --- |
| 512 MB RAM | HTTP 429 + `Retry-After` above 420 MB; 2 concurrent chats; 200 conversations kept in memory; bounded caches |
| Ephemeral disk | An admin-uploaded PDF is kept in Neon storage and restored on start |
| TLS proxy | `proxy_headers` with `FORWARDED_ALLOW_IPS=*`, so the app sees https/wss |
| `$PORT` | The app binds to it |
| Sleeps after 15 min idle | `keep-awake.yml` pings `/api/health` every 10 min (set the repo variable `RENDER_URL`); ~744 of 750 free hours a month |

Region is Ohio, matching Neon's `us-east-2`.
