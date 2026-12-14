# Deploying the Knowledge Assistant

How to put the app on a server so other people can use it over HTTPS. To run
it on your own computer instead, see [RUNNING.md](RUNNING.md).

The app is one Docker container: the FastAPI backend serving the built web
app on port 8000. Everything it stores (uploaded files, the search index,
tables, conversations, activity) is in `/app/data`, which must be on a
persistent disk.

## Contents

1. [Before you start](#1-before-you-start)
2. [Option A: your own Linux server (recommended)](#2-option-a-your-own-linux-server-recommended)
3. [Option B: Render](#3-option-b-render)
4. [Settings](#4-settings)
5. [Check the deployment](#5-check-the-deployment)
6. [Updates, backups and logs](#6-updates-backups-and-logs)
7. [Limits to know](#7-limits-to-know)
8. [Troubleshooting](#8-troubleshooting)

## 1. Before you start

You need:

| | |
|---|---|
| The code | The `main` branch of this repository, after the pull requests are merged. Until then, use the `saas-workspaces` branch (multi-company) or `agency-transformation` (single company, shared passwords). |
| An AI model key | Groq, Claude, OpenAI or Gemini. See *AI model* in [section 4](#4-settings). |
| A server | 2 GB of memory at least (the embedding model and PyTorch use about 1 GB), 1 CPU, 10 GB of disk. |
| A domain name | Optional, but HTTPS needs one, e.g. `assistant.example.com`. |

Sign up your own company as soon as the app starts. The first sign-up on a
new server is always allowed and becomes the first company's owner; after
that, new companies can sign up only if you set `ASSISTANT_SIGNUP=open`. See
*Accounts* in [section 4](#4-settings).

## 2. Option A: your own Linux server (recommended)

Any Ubuntu 24.04 server works, for example from DigitalOcean, Hetzner, AWS
Lightsail, Azure or Google Cloud. Caddy in front of the app handles HTTPS and
renews certificates by itself.

### 2.1 Install Docker

On the server:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

Log out and back in, then check with `docker --version`.

### 2.2 Get the code and build the image

```bash
git clone https://github.com/githubvishal1234/agentic-rag-enterprise-knowledge-assistant.git
cd agentic-rag-enterprise-knowledge-assistant
docker build -t knowledge-assistant .
```

The first build takes 5 to 10 minutes: it downloads PyTorch (CPU-only) and
the embedding model, so the container starts without internet access to
model sites.

### 2.3 Create the settings file

```bash
cp .env.example .env
nano .env
```

Fill in an AI model (one option) and a secret, and turn on HTTPS-only
cookies. Example with Groq:

```ini
LLM_PROVIDER=openai
LLM_MODEL=openai/gpt-oss-120b
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=gsk_your_key

ASSISTANT_SECRET=paste-the-output-of-openssl-rand-hex-32
ASSISTANT_HTTPS_ONLY=1
```

Make a secret with `openssl rand -hex 32`. Then keep the file private:

```bash
chmod 600 .env
```

### 2.4 Start the app

```bash
docker run -d --name knowledge-assistant --restart unless-stopped \
  --env-file .env \
  -e FORWARDED_ALLOW_IPS='*' \
  -p 127.0.0.1:8000:8000 \
  -v knowledge-assistant-data:/app/data \
  knowledge-assistant
```

- `-p 127.0.0.1:8000:8000` makes the app reachable only from the server
  itself; Caddy is the only way in from outside.
- `FORWARDED_ALLOW_IPS='*'` lets the app read each visitor's real address from
  Caddy, so the sign-in lockout and the question limit apply per person
  rather than to everyone at once. This is safe only because the port is not
  open to the internet.
- `knowledge-assistant-data` is a Docker volume that keeps your data when the
  container is replaced.

Check it's up: `curl http://127.0.0.1:8000/health`.

### 2.5 Add HTTPS with Caddy

Point your domain's DNS **A record** at the server's IP address, and open
ports 80 and 443 in the server's firewall (and the cloud provider's firewall
if it has one). Then:

```bash
sudo apt install -y caddy
echo 'assistant.example.com {
    reverse_proxy 127.0.0.1:8000
}' | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Use your own domain name in place of `assistant.example.com`. Open
`https://assistant.example.com` and create your company's account straight
away (see [section 1](#1-before-you-start)). Caddy
gets the certificate the first time the site is opened, which can take a
minute.

Answers stream to the browser as they are written; Caddy passes this through
without extra settings. With nginx instead, add `proxy_buffering off;` and
`proxy_read_timeout 300s;` to the location block.

### 2.6 Without a domain

To try it out without a domain, skip Caddy, run the container with
`-p 8000:8000` instead of `-p 127.0.0.1:8000:8000`, leave out
`FORWARDED_ALLOW_IPS` and `ASSISTANT_HTTPS_ONLY`, and open
`http://<server-ip>:8000`. Passwords then travel unencrypted, so use this
only for testing.

## 3. Option B: Render

[Render](https://render.com) builds the Dockerfile from GitHub and provides
HTTPS. It needs a paid plan, because only paid web services can have a
persistent disk; without one, every upload is lost at each restart or deploy.

1. Sign in to Render with GitHub and choose **New > Web Service**.
2. Pick this repository and the `main` branch. Render detects the Dockerfile.
3. Choose an instance with **2 GB of memory** (Standard).
4. Under **Environment**, add the settings from [section 4](#4-settings),
   plus `ASSISTANT_HTTPS_ONLY=1` and `FORWARDED_ALLOW_IPS=*`.
5. Under **Disks**, add a disk with mount path `/app/data` and 10 GB.
6. Set **Health Check Path** to `/health`.
7. Create the service. The first build takes about 10 minutes.

Render redeploys when you push to `main`. Uploads still queued during a
deploy are picked up again when the app starts.

Other hosts that run a Dockerfile with a persistent volume (Railway, Fly.io,
Azure Container Apps with Azure Files) work the same way: port 8000, a
volume at `/app/data`, the settings below, and one instance only.

## 4. Settings

All settings are environment variables (the `.env` file in Option A).

**AI model** (one option; [.env.example](.env.example) lists them all):

| Model | Settings |
|---|---|
| Claude | `ANTHROPIC_API_KEY` |
| Groq | `LLM_PROVIDER=openai`, `LLM_MODEL=openai/gpt-oss-120b`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_API_KEY` |
| OpenAI | `LLM_PROVIDER=openai`, `LLM_MODEL`, `LLM_API_KEY` |
| Gemini | `LLM_PROVIDER=openai`, `LLM_MODEL=gemini-2.5-flash`, `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `LLM_API_KEY` |

Groq's free tier allows a limited number of tokens per minute and per day,
and one question uses 2,000 to 15,000 tokens. For more than a few people,
use a paid plan with any of these providers. Only Groq has been tested with
this app; the Claude setup has not been run.

**Accounts:**

People sign in with their own email and password. Owners and admins invite
colleagues from the *Team* page; see [RUNNING.md, section 6](RUNNING.md#6-accounts-companies-and-access).

| Setting | What it does |
|---|---|
| `ASSISTANT_SIGNUP=open` | Lets new companies sign up on the site. Without it, only the first company can sign up; everyone else joins by invitation. Open it only when you're ready to serve (and pay the AI costs of) new companies. |
| `ASSISTANT_PRODUCT_NAME` | Your product's name on the sign-in page and browser tab. |
| `ASSISTANT_OPERATOR_EMAILS` | Your email (comma-separated for several): the Operator page with every company's usage, plans, suspension and deletion. |
| `ASSISTANT_DEFAULT_MAX_USERS`, `_MAX_DOCUMENTS`, `_MAX_QUESTIONS_MONTH` | Limits for companies that sign up themselves, e.g. a trial. Change any company's limits on the Operator page. |
| `ASSISTANT_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | Optional email provider for invitations and reset links. |
| `ASSISTANT_PUBLIC_URL` | The site's address, e.g. `https://assistant.example.com`; needed for email links. |
| `ASSISTANT_SECRET` | Long random text that signs session cookies. Without it, everyone is signed out on every restart. |
| `ASSISTANT_HTTPS_ONLY=1` | Cookies are only sent over HTTPS. Set it whenever the site uses HTTPS. |
| `ASSISTANT_QUESTIONS_PER_MINUTE` | Questions per person per minute. Default 20. |
| `FORWARDED_ALLOW_IPS` | Addresses of the proxy whose visitor addresses are trusted. `*` only when the app port isn't public. |

Never commit `.env` or put keys in the Dockerfile. `.env` is already in
`.gitignore` and `.dockerignore`.

## 5. Check the deployment

1. `https://your-domain/health` shows `"status": "healthy"` and
   `"llm_configured": true`.
2. The site shows a sign-in page. Create your company's account, then on
   *Team* invite a member and open the link in a private window: the member
   can ask questions but not add or remove documents.
3. As admin, add a file from `data/sample`, ask a question about it, and
   check the answer has a source you can open.
4. Restart the container (`docker restart knowledge-assistant`) and check the
   document is still there and you are still signed in.

For a larger test, add the folder `data/payroll_test/payroll_documents`
and ask the questions in
[payroll_test_questions.md](data/payroll_test/payroll_test_questions.md),
which also has the answers.

## 6. Updates, backups and logs

**Update to a new version** (Option A):

```bash
cd agentic-rag-enterprise-knowledge-assistant
git pull
docker build -t knowledge-assistant .
docker stop knowledge-assistant && docker rm knowledge-assistant
```

Then run the `docker run` command from [2.4](#24-start-the-app) again. The
volume keeps all data. Uploads still waiting in the queue are picked up again
when the app starts.

**Back up** the data volume, for example daily with cron:

```bash
docker run --rm -v knowledge-assistant-data:/data -v "$PWD":/backup alpine \
  tar czf /backup/assistant-data-$(date +%F).tar.gz -C /data .
```

Copy the archive off the server. To restore one, stop the container, then:

```bash
docker run --rm -v knowledge-assistant-data:/data -v "$PWD":/backup alpine \
  tar xzf /backup/assistant-data-2026-12-14.tar.gz -C /data
docker start knowledge-assistant
```

**Logs** are one JSON line per request (route, status, time; no question
text or passwords):

```bash
docker logs --tail 100 -f knowledge-assistant
```

The Dashboard and Admin pages in the app show questions, answer times, token
use, failed uploads and ratings.

## 7. Limits to know

- **Run one instance.** Rate limits, the sign-in lockout and the upload
  queues are kept in the memory of one process, and each company's data is in
  SQLite files. That suits dozens of small companies on one server; hundreds
  would need PostgreSQL and a shared vector database.
- **New uploads are open to the whole company.** Limit sensitive files, such
  as payslips, to a group on the *Documents* page straight after adding them.
- **Email is optional.** Without SMTP settings, admins copy invitation and
  password reset links and send them. With them, the app emails links and
  offers *Forgot your password?*. Set `ASSISTANT_PUBLIC_URL` to the site's
  address: links in emails are built from it.
- **No online payments.** Set each company's plan and limits on the Operator
  page and invoice them yourself; suspend a company that doesn't pay.
- **Conversations are kept until deleted** unless a company's admin sets a
  period in *Settings*.
- **Scanned PDFs, PDF tables without ruling lines and `.xls` files** are not
  read as tables.
- **Check figures before relying on them.** The app shows how each figure was
  calculated under *How this was calculated*. In testing, an answer once
  quoted figures that its query had not returned, so look at that panel for
  anything that matters, and have an accountant check figures used for tax
  or audit.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| The container stops while starting | Usually too little memory. Use a 2 GB server. `docker logs knowledge-assistant` shows the error. |
| Red notice: answers are off | The AI model settings are missing or wrong. Check `.env`, then recreate the container (a plain restart does not re-read `--env-file`). |
| "The AI service has reached its usage limit" | The model provider's rate limit. Wait a minute, or move to a paid plan. |
| Signed out after every restart | Set `ASSISTANT_SECRET`. |
| Can't stay signed in over HTTPS | Check the site really is HTTPS; `ASSISTANT_HTTPS_ONLY=1` blocks cookies over plain HTTP. |
| One wrong password locks everyone out | The app sees every visitor as the proxy. Set `FORWARDED_ALLOW_IPS` (see [2.4](#24-start-the-app)). |
| Caddy shows a certificate error | DNS must point at the server and ports 80 and 443 must be open. `sudo journalctl -u caddy` shows why. |
| Answers appear all at once instead of streaming | A proxy is buffering. With nginx, set `proxy_buffering off;`. |
| Documents gone after a redeploy | There is no persistent disk at `/app/data`. Add a volume or disk there. |
