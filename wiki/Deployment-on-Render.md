# Deployment on Render

```text
branch ──> pull request ──(CI green)──> merge into main ──> CI ──(green)──> CD ──(deploy hook)──> Render ──> live
                           ruff · bandit · pytest                       calls hook for the tested commit,
                           admin eval · docker smoke                    waits until /api/health reports it
```

Both CI and CD are GitHub Actions workflows
([`ci.yml`](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/blob/main/.github/workflows/ci.yml),
[`cd.yml`](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/blob/main/.github/workflows/cd.yml)),
so every deploy is visible in the **Actions** tab. A red CI run never deploys.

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
   | `OPENROUTER_API_KEY_1`, `_2`, `_3` | From `.env` (key pool; each key 50 free requests per UTC day) |
   | `LANGSMITH_API_KEY` | Optional; tracing is already set in the Blueprint (`LANGSMITH_TRACING=true`, `LANGSMITH_ENDPOINT`, `LANGSMITH_AGENT_ID=resume`, `LANGSMITH_AGENT_ENVIRONMENT=production`), so traces go to the project `resume-production`. Don't set `LANGSMITH_PROJECT` unless you want another project |
   | `AWS_ENDPOINT_URL_S3` | Neon storage endpoint |
   | `S3_BUCKET` | `resume` |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Neon storage keys |
   | `ADMIN_USERNAME` | Your admin login email |
   | `ADMIN_PASSWORD_HASH` | The whole `pbkdf2_sha256$...` value from `.env` |
   | `PUBLIC_BASE_URL` | `https://priyojit-chakraborty-ai-engineer.onrender.com` for now; confirm it in step 3 |
   | `CONTACT_NOTIFY_TO`, `SMTP_*` | Optional; leave empty to skip email notifications |
   | `GOOGLE_SITE_VERIFICATION` | Optional: Google Search Console's HTML-tag token (only the `content="..."` value), to verify the site and see its Google rankings. Then submit `sitemap.xml` in Search Console. Empty: no tag. Can stay empty when `GOOGLE_SITE_VERIFICATION_FILE` is used |
   | `GOOGLE_SITE_VERIFICATION_FILE` | Google Search Console's HTML-file method: the exact file name it gives (e.g. `google0123456789abcdef.html`, nothing else); the site serves `/<that name>`. Set it here: it is not in `render.yaml` |

   Paste values without surrounding quotes. `SESSION_SECRET` is generated
   automatically. The Blueprint also sets `DB_REFRESH_AT_BYTES=400000000`
   (prune old logs when the database reaches 0.4 GB) and
   `DB_REFRESH_KEEP_DAYS=30` and `DB_REFRESH_CHECK_HOURS=6`, and the visitor
   location settings: `GEOIP_DOWNLOAD_URL` (https, with `{month}`),
   `GEOIP_REFRESH_AFTER_DAYS=35`, `GEOIP_CHECK_HOURS=24`,
   `VISITOR_TOP_LOCATIONS=10` and `VISITOR_PLACE_RETRIES=3`, and
   `STOP_PAGE_REDIRECT_SECONDS=10` (how long the Page not found / Not allowed
   pages wait before going to the home page). None is secret; the app imports
   the DB-IP data into Neon by itself after start-up.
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
   New repository variable**: `RENDER_URL` = the same URL. CD uses it to
   confirm each deploy went live, and it turns on the keep-awake ping.

## 4. Check the deployment

| Check | Expected |
| --- | --- |
| `https://<url>/api/health` | `{"status":"ok","commit":"<first 12 chars of the deployed sha>"}` |
| Home page | Loads; the chat widget shows "0/10 calls used this session" and the refill time (the daily count is admin-only) |
| Ask "What does Priyojit work on?" | Streams an answer with `[S1]` citations |
| **Download resume** | PDF downloads (served from Neon storage) |
| `https://<url>/admin` | Login works with your admin credentials |
| `https://<url>/robots.txt` and `/sitemap.xml` | Show your URL, not `localhost` |
| GitHub → Actions → **Keep Render awake** → Run workflow | Green, `HTTP 200` |

## 5. Set up continuous deployment (CD)

Deploys run from GitHub Actions through Render's **deploy hook**, a private URL
that starts a deploy when called. This works however the Render service was
created (Blueprint, connected GitHub or a public Git URL).

### One-time setup

1. **Copy the deploy hook:** Render → your service → **Settings → Deploy Hook**
   → copy the URL (`https://api.render.com/deploy/srv-…?key=…`). Anyone with it
   can trigger deploys, so treat it like a password. If it leaks, click
   **Regenerate** in Render and update the secret.
2. **Add it to GitHub:** repo **Settings → Secrets and variables → Actions**:

   | Tab | Name | Value |
   | --- | --- | --- |
   | Secrets | `RENDER_DEPLOY_HOOK` | The deploy hook URL |
   | Variables | `RENDER_URL` | `https://priyojit-chakraborty-ai-engineer.onrender.com` (no trailing slash) |

3. **Turn off Render's auto-deploy:** Render → **Settings → Auto-Deploy** →
   **Off** (`render.yaml` already says `autoDeployTrigger: "off"`), so a push
   is not deployed twice.
4. **Test it:** GitHub → **Actions → CD → Run workflow** (branch `main`). The
   run is green when the live `/api/health` reports the latest commit.

### What happens on every push to `main`

| Step | Where | Detail |
| --- | --- | --- |
| 1. CI | Actions → **CI** | Lint (79-character lines, complexity ≤ 10 per function), security scan, tests (3.12 and 3.13), admin eval, Docker build + health check |
| 2. Trigger | Actions → **CD** → *Trigger Render deploy* | Runs only if CI passed on a push to `main`; calls the hook with `ref=<sha>`, so Render builds exactly the tested commit |
| 3. Build | Render → **Events / Logs** | Docker build and start, usually 3–6 minutes |
| 4. Verify | Actions → **CD** → *Wait for the new commit to go live* | Polls `/api/health` every 15 s, up to 15 min, until `commit` matches; the run summary shows the deployed sha |
| 5. Record | Repo home → **Deployments** | Each run is listed under the `production` environment |

How the check works: Render sets `RENDER_GIT_COMMIT` in every deploy, and
`/api/health` returns its first 12 characters. Old instances keep serving until
the new one is healthy, so the site stays up during a deploy.

### Everyday use

- **Deploy:** merge a pull request into `main` (see section 6). Nothing else to do.
- **Redeploy without a code change** (for example after editing an environment
  variable): **Actions → CD → Run workflow**, or Render → **Manual Deploy**.
- **Retry a failed deploy:** open the CD run → **Re-run all jobs**.
- **Roll back:** `git revert` the bad commit on a branch and merge it as a pull
  request; CD deploys the revert.
  For an instant fix, Render → **Events** → an earlier deploy → **Rollback**.
- **Change a setting:** edit it under **Service → Environment** and save;
  Render redeploys on its own.

## 6. Protect `main`: pull requests only

Nobody, including the repository owner, can push to `main` directly. Every
change arrives through a pull request that has passed CI. The rule lives in
[`.github/rulesets/protect-main.json`](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/blob/main/.github/rulesets/protect-main.json).

| Rule | Effect |
| --- | --- |
| Require a pull request | `git push origin main` is rejected; changes merge through a PR |
| Required status checks (strict) | All six CI checks must pass, on a branch up to date with `main` |
| Resolve conversations | Open review comments block the merge |
| Block force pushes | `main` history can't be rewritten |
| Restrict deletions | `main` can't be deleted |
| Approvals: 0 | A single maintainer can merge their own PR once checks pass |
| Bypass list: empty | No exceptions, admins included |

### Turn it on (once)

1. Download [`protect-main.json`](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/.github/rulesets/protect-main.json).
2. Repo **Settings → Rules → Rulesets → New ruleset → Import a ruleset** →
   choose the file.
3. Check that **Enforcement status** is **Active**, then click **Create**.
4. Test it: `git push origin main` from a local commit should fail with
   `GH013: Repository rule violations found`.

### Day-to-day workflow

```powershell
git switch main; git pull
git switch -c fix-header-spacing          # one branch per change
# ...edit, then:
git commit -am "Fix header spacing on mobile"
git push -u origin fix-header-spacing
```

1. GitHub shows **Compare & pull request**. Open the PR.
2. CI runs on the PR. Its checks appear at the bottom of the PR.
3. When all are green, click **Squash and merge**, then delete the branch.
4. The merge is a push to `main`: CI runs again, then CD deploys it.

If the PR says **"This branch is out-of-date"**, click **Update branch** and
wait for the checks to pass again.

## Updating an existing service (key pool, LangSmith, 10-question sessions)

A Blueprint **sync** applies the non-secret values in `render.yaml`
(`OPENROUTER_DAILY_MAX_CALLS=150`, `SESSION_QUESTION_LIMIT=10`, `AGENT_MAX_ITERATIONS=2`,
`OPENROUTER_REQUESTS_PER_QUESTION=2`, the idle, nudge, input and WebSocket
settings, `LANGSMITH_*`). Secrets are not synced, so on the service's
**Environment** page:

1. Add `OPENROUTER_API_KEY_1`, `OPENROUTER_API_KEY_2`, `OPENROUTER_API_KEY_3`
   (one key per OpenRouter account or key, 50 free requests each per UTC day).
2. Add `LANGSMITH_API_KEY` (optional; tracing turns itself off without it), and
   delete any old `LANGSMITH_PROJECT` (such as `priyojit-resume`, which never
   existed in LangSmith), so traces go to `resume-production`. After deploying,
   `/api/health` shows `"tracing": "on"` and `"tracing_project": "resume-production"`;
   `"off"` means the key was rejected (see the logs).
3. Delete the old `OPENROUTER_LLM_API_KEY` and `OPENROUTER_EMBEDDING_API_KEY`.
4. Check `PUBLIC_BASE_URL` is exactly the live origin (`https://…onrender.com`, no
   trailing slash): the chat WebSocket only accepts that origin.
5. If the service was not created from the Blueprint, set the values above by hand.
6. **Save, rebuild and deploy**, then check `/api/health`.

## How the app fits Render's free plan

| Constraint | Handling |
| --- | --- |
| 512 MB RAM | HTTP 429 + `Retry-After` above 420 MB; 2 concurrent chats; 200 conversations kept in memory; bounded caches; worker threads capped at 12 (`WORKER_THREADS`); glibc `MALLOC_ARENA_MAX=2` and `MALLOC_TRIM_THRESHOLD_=131072` in the Dockerfile (see [Memory](#memory)) |
| Ephemeral disk | An admin-uploaded PDF is kept in Neon storage and restored on start |
| TLS proxy | `proxy_headers` with `FORWARDED_ALLOW_IPS=*`, so the app sees https/wss |
| `$PORT` | The app binds to it |
| Sleeps after 15 min idle (the next visit then waits ~50 s) | The app pings its own public URL (`RENDER_EXTERNAL_URL`) at `/api/health` every 10 min (`KEEP_AWAKE_INTERVAL_SECONDS`, `app/keep_awake.py`), so it never sits idle while running; `keep-awake.yml` pings every 5 min as a backup (repo variable `RENDER_URL`; GitHub often delays or drops scheduled runs). Pings add no memory: measured flat at 204.5 MB over 10,000 pings (~70 days of self-pings). ~744 of 750 free hours a month |

## Memory

The app uses about 145–170 MB in a local Docker run (idle and after a burst of
page, API and stored-answer chat requests); most of it is LangChain and
LangGraph, which every chat needs. Three settings limit how it grows over a long
uptime with real chats:

| Setting | Where | Why |
| --- | --- | --- |
| `WORKER_THREADS=12` | `app/settings.py` (env var) | Thread pool for blocking work (DB, agent runs, PDF parsing). The default is 40, but only 2 chats run at once |
| `MALLOC_ARENA_MAX=2` | `Dockerfile` | glibc gives each thread its own memory arena (up to 8 per CPU), which fragments badly in threaded Python servers |
| `MALLOC_TRIM_THRESHOLD_=131072` | `Dockerfile` | Returns freed memory to the OS sooner after a burst (re-index, agent runs) |

Measured locally (without the database or the model): the thread cap cut the
server's threads from 43 to 17. A short burst showed no difference in memory
between the two images (both 160–170 MB); the allocator settings matter over
hours of real chats, which a short local test doesn't reproduce. To check on
Render, watch **Metrics → Memory** over a few days.

## Restarts in the Render dashboard

| What you see | Cause | Action |
| --- | --- | --- |
| "Deploy started" / "Deploy live" after a merge | Each deploy replaces the instance | Expected |
| Server starts again with no deploy before it | Free tier slept after 15 min idle and a visit woke it | Keep-awake pings every 5 min; check **Actions → Keep Render awake** for skipped runs |
| "Instance failed: Out of memory" | Over 512 MB | See [Memory](#memory); lower `MEMORY_SOFT_LIMIT_MB` (e.g. 380) |

## Troubleshooting the first deploy

| Symptom | Fix |
| --- | --- |
| Build fails | Open **Logs**. CI runs the same Docker build, so check the GitHub Actions run too |
| Push did not deploy | Check **Actions → CD**. No CD run means CI failed or is still running; CD runs only after a green CI on `main` |
| CD: "Secret RENDER_DEPLOY_HOOK is not set" | Add the secret (step 5), then **Re-run all jobs** |
| CD: "Deploy hook call failed (HTTP 4xx)" | The hook was regenerated or mistyped; copy it again from Render into the secret |
| CD: "was not live after 15 minutes" | Render build or health check failed; open Render **Events / Logs**. The site keeps serving the previous version |
| CD warns "Set the RENDER_URL repository variable" | The deploy was triggered but not verified; add the variable |
| Two deploys per push | Render's own auto-deploy is still on; set **Settings → Auto-Deploy → Off** |
| "Health check failed" | Logs usually show a bad `DATABASE_URL`; use the direct Neon URL |
| Chat says not configured | No `OPENROUTER_API_KEY_1..3` in **Environment** |
| Chat never connects ("reconnecting") | `PUBLIC_BASE_URL` differs from the address in the browser; the WebSocket origin check refuses it |
| PDF served by the app, not storage | Check the four storage variables; `auto` falls back to local serving |
| Admin login fails | `ADMIN_PASSWORD_HASH` must be the full value, without quotes |
| Canonical or sitemap shows `localhost` | `PUBLIC_BASE_URL` not set (step 3) |
