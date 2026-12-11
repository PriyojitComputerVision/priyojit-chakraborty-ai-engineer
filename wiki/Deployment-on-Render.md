# Deployment on Render

```text
git push origin main ──> GitHub Actions CI ──(green)──> Render builds Dockerfile ──> live
                          ruff · bandit · pytest
                          admin eval · docker smoke
```

The repo contains a Render **Blueprint** ([`render.yaml`](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/blob/main/render.yaml)),
which validates against Render's official schema. Render reads it and creates the
service with the right Docker build, region, plan, health check and settings. You
only enter the secrets.

## 1. Before you start

- A Render account: <https://dashboard.render.com/register>. Signing up with
  GitHub is easiest.
- Your local `.env` open, so you can copy values from it.
- The resume already indexed in Neon (done if the site works locally).

## 2. Create the service from the Blueprint

1. Open
   **<https://render.com/deploy?repo=https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer>**
   (or Dashboard → **New** → **Blueprint** → connect GitHub → pick `priyojit-chakraborty-ai-engineer`).
2. Render shows the plan: one **web service** `priyojit-chakraborty-ai-engineer`, Docker, **Free**,
   **Ohio**, branch `main`.
3. Render asks for every variable marked `sync: false`. Copy each value from
   `.env`:

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | Neon **direct** connection string (not the `-pooler` one) |
   | `OPENROUTER_LLM_API_KEY` | From `.env` |
   | `OPENROUTER_EMBEDDING_API_KEY` | From `.env` |
   | `AWS_ENDPOINT_URL_S3` | Neon storage endpoint |
   | `S3_BUCKET` | `resume` |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Neon storage keys |
   | `ADMIN_USERNAME` | Your admin login email |
   | `ADMIN_PASSWORD_HASH` | The whole `pbkdf2_sha256$...` value from `.env` |
   | `PUBLIC_BASE_URL` | `https://priyojit-chakraborty-ai-engineer.onrender.com` for now; confirm it in step 3 |
   | `CONTACT_NOTIFY_TO`, `SMTP_*` | Optional; leave empty to skip email notifications |

   Paste values without surrounding quotes. `SESSION_SECRET` is generated
   automatically.
4. Click **Apply** (or **Deploy Blueprint**). The first build takes about 3–6
   minutes. Watch it under the service's **Events** and **Logs**.

## 3. Get the public URL

Render gives every web service a free HTTPS address:

```text
https://<service-name>.onrender.com
```

- Find it at the **top of the service page**, under the service name. Click to
  copy.
- If `priyojit-chakraborty-ai-engineer` was already taken by someone else, Render adds a suffix,
  e.g. `https://priyojit-chakraborty-ai-engineer-a1b2.onrender.com`. Always use the URL shown on the
  page.

Then make the app and the uptime monitor use it:

1. **Service → Environment → `PUBLIC_BASE_URL`** → set it to the exact URL (no
   trailing slash) → **Save, rebuild and deploy**. This URL feeds the
   canonical link, sitemap, social previews and the WebSocket security policy.
2. **GitHub → repo Settings → Secrets and variables → Actions → Variables →
   New repository variable**: `RENDER_URL` = the same URL. This turns on the
   keep-awake ping.

## 4. Check the deployment

| Check | Expected |
| --- | --- |
| `https://<url>/api/health` | `{"status":"ok"}` |
| Home page | Loads; the chat shows "5 of 5 questions left" and the daily count |
| Ask "What does Priyojit work on?" | Streams an answer with `[S1]` citations |
| **Download resume** | PDF downloads (served from Neon storage) |
| `https://<url>/admin` | Login works with your admin credentials |
| `https://<url>/robots.txt` and `/sitemap.xml` | Show your URL, not `localhost` |
| GitHub → Actions → **Keep Render awake** → Run workflow | Green, `HTTP 200` |

## 5. Later deploys

Push to `main`. CI runs first; if it is green, the **CD** workflow calls the
Render deploy hook for that commit and waits until `/api/health` reports the new
commit. Both runs show in the GitHub **Actions** tab, and each deploy is listed
under the repository's **Deployments** (environment `production`). Render's own
auto-deploy is off, so nothing deploys twice.

One-time setup:

1. Render → your service → **Settings → Deploy Hook** → copy the URL.
2. GitHub → **Settings → Secrets and variables → Actions**:
   - **Secrets** tab: `RENDER_DEPLOY_HOOK` = that URL (treat it like a password).
   - **Variables** tab: `RENDER_URL` = your public URL (also used by keep-awake).
3. Render → **Settings → Auto-Deploy** → **Off**.

To redeploy without a push: **Actions → CD → Run workflow**. To change a
setting, edit it under **Service → Environment** and save; Render redeploys.

## How the app fits Render's free plan

| Constraint | Handling |
| --- | --- |
| 512 MB RAM | HTTP 429 + `Retry-After` above 420 MB; 2 concurrent chats; 200 conversations kept in memory; bounded caches |
| Ephemeral disk | An admin-uploaded PDF is kept in Neon storage and restored on start |
| TLS proxy | `proxy_headers` with `FORWARDED_ALLOW_IPS=*`, so the app sees https/wss |
| `$PORT` | The app binds to it |
| Sleeps after 15 min idle | `keep-awake.yml` pings `/api/health` every 10 min (repo variable `RENDER_URL`); ~744 of 750 free hours a month |

## Troubleshooting the first deploy

| Symptom | Fix |
| --- | --- |
| Build fails | Open **Logs**. CI runs the same Docker build, so check the GitHub Actions run too |
| Deploy waits forever | CI is red or still running (Render waits for green checks) |
| "Health check failed" | Logs usually show a bad `DATABASE_URL`; use the direct Neon URL |
| Chat says not configured | An OpenRouter key is missing in **Environment** |
| PDF served by the app, not storage | Check the four storage variables; `auto` falls back to local serving |
| Admin login fails | `ADMIN_PASSWORD_HASH` must be the full value, without quotes |
| Canonical or sitemap shows `localhost` | `PUBLIC_BASE_URL` not set (step 3) |
