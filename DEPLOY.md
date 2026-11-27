# Putting Arbiter online (free, no credit card)

**What you'll set up:**

- **The website and the worker** run together in one box on **Northflank**. The worker is the part that reads, tests and ranks teams.
- **The database** is on **Neon**.
- **Email** goes through Brevo, which Agent Daemon already uses.

**What it costs:** nothing to host. Only the AI calls cost money, the same as on your laptop.

**What you need:**

- Your GitHub account (Samuel777822), which has the `arbiter` and `arbiter-runner` repositories.
- The Google account Agent Daemon uses for Google Cloud.
- Your Brevo login.
- Your OpenRouter key. It's in `arbiter\.env` on the laptop, on the `OPENROUTER_API_KEY=` line.

**It takes:** about 40 minutes.

**Never paste a key or password into a chat**, mine included. Keys only go into the settings pages named below.

> **If Northflank asks for a credit card at any point, stop and go to "Plan B: Render" at the bottom.**
> Northflank's pricing page says "No card needed", but its help pages say every account must add one. The same code runs on
> Render, which is free with no card.

---

## Part 1: the database (Neon), about 5 minutes

1. Go to **https://neon.com** and click **Sign up**. Choose **Continue with GitHub** or **Continue with Google**.
2. It asks you to create a project:
   - **Project name:** `arbiter`
   - **Postgres version:** leave the default.
   - **Region:** **AWS Asia Pacific (Singapore)**, the closest to India.
   - Click **Create project**.
3. On the project page, click **Connect**, near the top right. A box opens with a connection string.
4. In that box, **turn Connection pooling OFF**. The address must **not** contain `-pooler`.
5. Click **Copy snippet**. You get one line that looks like
   `postgresql://neondb_owner:xxxxx@ep-something.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
6. Keep it in a safe note on your computer for a few minutes. This is your **`DATABASE_URL`**.

You don't need to create any tables. Arbiter creates them the first time it starts.

---

## Part 2: the website and worker (Northflank), about 15 minutes

### 2a. Sign up and connect GitHub

1. Go to **https://northflank.com** and click **Start free** (or **Sign up**). Sign up with **GitHub**, the easiest option.
2. If it asks for a plan, choose the free one, **Developer Sandbox**. If it asks for a card, go to Plan B.
3. Connect GitHub so Northflank can read the code:
   - Open **https://app.northflank.com/s/account/integrations/vcs** (account settings, then Git).
   - Click **Link GitHub**.
   - GitHub opens. Choose **Only select repositories**, pick **`arbiter`**, then click **Install & Authorize**.
   - You come back to Northflank and see your GitHub name next to GitHub.

### 2b. Make a project

1. Click **Create project** (or open **https://app.northflank.com/s/account/projects/new**).
2. **Name:** `arbiter`
3. **Region:** **Asia Southeast** (Singapore), so it sits next to the database. You can't change the region later.
4. Click **Create project**.

### 2c. Make the service

1. Inside the project, click **Create new** (top right), then **Service**.
2. Choose **Combined service**. This means it builds the code and runs it.
3. **Service name:** `arbiter`. You can't change the name later.
4. **Repository:** choose `Samuel777822/arbiter`. **Branch:** `main`.
5. **Build options:** choose **Dockerfile**.
   - **Dockerfile location:** `/Dockerfile`
   - **Build context:** `/`
6. **Networking:** it should find **port 8080** by itself. Check that it shows **HTTP** and **Public**. If it doesn't, click
   **Add port** and set port `8080`, protocol **HTTP**, set it to **Public**, and name it `web`.
7. **Resources:** leave what the free plan offers.
8. **Environment variables:** skip for now. You'll add them in 2d.
9. Click **Create service**. It starts building, which takes 2–4 minutes.

The first start will **fail**, because it has no database setting yet. That's expected.

### 2d. Add the settings

1. Open the `arbiter` service, then **Environment** (it may be called **Runtime variables**). Northflank may ask for your password.
2. Switch the editor to **ENV** mode. That's a plain text box.
3. Paste the block below, then replace each `<...>` with the real value:

```
APP_ENV=production
ARBITER_ROLE=all
SECRET_KEY=<64 random characters, see below>
DATABASE_URL=<the Neon line from Part 1>
FOUNDER_EMAILS=pranavvrao@agentdaemon.xyz,abhaysamuel@agentdaemon.xyz
ARBITER_BASE_URL=<your Northflank address, see below>
GOOGLE_CLIENT_ID=<from Part 3>
GOOGLE_CLIENT_SECRET=<from Part 3>
GOOGLE_REDIRECT_URI=<your Northflank address>/auth/google/callback
OPENROUTER_API_KEY=<from arbiter\.env on the laptop>
ARBITER_GITHUB_TOKEN=<from Part 4>
ARBITER_RUNNER_REPO=Samuel777822/arbiter-runner
BREVO_API_KEY=<from Part 5>
EMAIL_FROM=arbiter@agentdaemon.xyz
ARBITER_WORKERS=10
```

- **`SECRET_KEY`:** on the laptop, open PowerShell in the `arbiter` folder and run
  `.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"`
  Copy the 64 characters it prints. Make a new one for the server; don't reuse the laptop's.
- **Your Northflank address:** open the service and look under **Networking** or **Ports**. It looks like
  `https://web--arbiter--abcd1234.code.run`. Use it **without** a slash at the end.
- You can save now with the Google, GitHub and Brevo values still empty, and fill them in after Parts 3–5.
  The site starts as soon as `DATABASE_URL` and `SECRET_KEY` are there.

4. Click **Save** (or **Update & restart**). The service restarts.

### 2e. Tell Northflank how to check it's alive

1. Open the service, then **Health checks**, and click **Add health check**.
2. **Type:** Readiness. **Protocol:** HTTP. **Path:** `/healthz`. **Port:** 8080.
3. Click **Save changes**.

### 2f. Check it

Open `<your Northflank address>/healthz` in a browser. It should say `{"ok": true}`.
If it doesn't, open the service's **Logs** and look at the last red lines. They usually name the setting that's missing.

---

## Part 3: Google sign-in, about 5 minutes

In production, people sign in with Google. The laptop's test sign-in is switched off there.

1. Go to **https://console.cloud.google.com** and sign in with the Google account Agent Daemon uses.
2. At the top left, pick **Agent Daemon's project**.
3. Open the menu, then **APIs & Services**, then **Credentials**.
4. Click **+ Create credentials**, then **OAuth client ID**.
5. **Application type:** **Web application**. **Name:** `Arbiter`.
6. Under **Authorized redirect URIs**, click **+ Add URI** and paste
   `<your Northflank address>/auth/google/callback`
7. Click **Create**. A box shows **Client ID** and **Client secret**. Copy each into Northflank's settings (Part 2d):
   `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Save.

If Google says the app is "in testing" when you sign in, go to **APIs & Services**, then **OAuth consent screen** (or
**Google Auth Platform**, then **Audience**), and click **Publish app**. Agent Daemon has probably done this already.

---

## Part 4: the GitHub key, about 3 minutes

On the laptop, Arbiter borrows git's sign-in. The server needs its own key.

1. Go to **https://github.com/settings/tokens** (GitHub, your photo, Settings, Developer settings, Personal access tokens,
   **Tokens (classic)**).
2. Click **Generate new token**, then **Generate new token (classic)**.
3. **Note:** `Arbiter server`. **Expiration:** 90 days. GitHub will email you before it runs out.
4. Tick **repo** and **workflow**. Nothing else.
5. Click **Generate token**. Copy it at once, because GitHub shows it only once. Put it in Northflank as
   `ARBITER_GITHUB_TOKEN` and save.

---

## Part 5: email (Brevo, copied from Agent Daemon), about 3 minutes

1. Go to **https://app.brevo.com** and sign in with the account Agent Daemon uses.
2. Click your name at the top right, then **SMTP & API**, then the **API Keys** tab.
3. Click **Generate a new API key**. Name it `Arbiter` and copy it. Put it in Northflank as `BREVO_API_KEY`.
   A separate key means you can switch Arbiter's email off without touching Agent Daemon.
4. `EMAIL_FROM=arbiter@agentdaemon.xyz` works if agentdaemon.xyz is already a verified domain in Brevo. Check it under
   **Senders, Domains & Dedicated IPs**, then **Domains**. It should show a green "Authenticated".
5. Save in Northflank. The service restarts.

If emails don't arrive: in Brevo, open **Security**, then **Authorised IPs**. If it's switched on, it blocks Northflank's
address, so switch it off.

---

## Part 6: first sign-in, about 2 minutes

1. Open `<your Northflank address>` and click **Sign in with Google**. Use `pranavvrao@agentdaemon.xyz`.
2. You should land in the founders' console.
3. Create a test organization and hackathon, as on the laptop.

**Your laptop's data doesn't move over.** The server starts empty. That's on purpose: the laptop has test data only.

---

## Later: your own address (arbiter.agentdaemon.xyz)

1. In Northflank, go to **Account**, then **Domains** (https://app.northflank.com/s/account/domains), and click **Add domain**.
   Type `agentdaemon.xyz` and click **Add domain grouping**.
2. Northflank shows a **TXT record**. Add it where agentdaemon.xyz's DNS is managed, then click **Verify**.
3. Add the subdomain `arbiter`. Northflank shows a **CNAME record**. Add that too, then click **Verify**.
4. Open the service, then **Networking**, then the `web` port, then **Custom domains**, then **Choose a domain**. Pick
   `arbiter.agentdaemon.xyz` and click **Save**.
5. Change two settings to the new address: `ARBITER_BASE_URL=https://arbiter.agentdaemon.xyz` and
   `GOOGLE_REDIRECT_URI=https://arbiter.agentdaemon.xyz/auth/google/callback`.
6. In Google Cloud (Part 3), open the Arbiter client and add the new redirect address too.

---

## Plan B: Render (if Northflank asks for a card)

Render's free plan runs the same code. The catch: it **sleeps after 15 minutes without visitors**, and a sleeping server
can't judge. Step 7 fixes that with a free "pinger".

1. Do **Part 1 (Neon)** if you haven't yet. Don't use Render's own free database: it's deleted after 30 days.
2. Go to **https://render.com**, click **Get Started**, and sign up with **GitHub**.
3. Click **+ New** (top right), then **Web Service**. Connect GitHub and pick **`Samuel777822/arbiter`**.
4. Fill in:
   - **Name:** `arbiter`
   - **Language:** **Docker**
   - **Branch:** `main`
   - **Region:** **Singapore**
   - **Instance type:** **Free**
5. Under **Environment Variables**, click **Add from .env** and paste the same block as in Part 2d. For the addresses, use
   your Render address, which looks like `https://arbiter-xxxx.onrender.com`.
6. Under **Advanced**, set **Health Check Path** to `/healthz`. Then click **Deploy Web Service**.
7. Keep it awake: go to **https://cron-job.org**, sign up (free, no card), and click **Create cronjob**.
   - **URL:** `<your Render address>/alive`
   - **Schedule:** every **10 minutes**.
   - Save.

   `/alive` never touches the database, so Neon can still sleep while nobody is using Arbiter.
8. Then do Parts 3–6 with the Render address.

Ignore `render.yaml` in the code. It describes a paid Render setup for later.

---

## Settings, explained

| Setting | What it is |
| --- | --- |
| `APP_ENV` | `production` on the server: real sign-in only, secure cookies |
| `ARBITER_ROLE` | `all`: the website and the worker in one box. Later, with two services: `web` on one, `worker` on the other |
| `SECRET_KEY` | 64 random characters that keep sign-ins safe. Changing it signs everyone out |
| `DATABASE_URL` | the Neon address (direct, not `-pooler`) |
| `FOUNDER_EMAILS` | who gets the founders' console |
| `ARBITER_BASE_URL` | the address used in links inside emails |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Google sign-in |
| `OPENROUTER_API_KEY` | the AI models (costs money per call) |
| `ARBITER_GITHUB_TOKEN`, `ARBITER_RUNNER_REPO` | reading teams' code, and the private repository where teams' apps are built and screenshotted |
| `BREVO_API_KEY`, `EMAIL_FROM` | sending email |
| `ARBITER_WORKERS` | how many teams are worked on at once (10) |
| `ARBITER_REST_MIN` | optional: when there's nothing to do, the worker checks once every this many minutes (default 30), so the free database can sleep |

## What changed in the code for free hosting

- **Files are kept in the database.** Teams' uploads and live-site screenshots now live in a `stored_files` table, because
  free hosts wipe their disk on every restart.
- **The worker rests when there's nothing to do.** Neon's free plan gives about 100 database-hours a month. If the worker
  asked the database every 2 seconds, the database would never sleep and that allowance would run out in about 17 days. Now
  it rests when no jobs are waiting and no hackathon is running or starting within 35 minutes. It wakes at once when someone
  sends a form, and otherwise every 30 minutes.
- **`/alive`** is a page that never opens the database, for keep-awake pingers.
- **`Dockerfile` and `start.sh`** build and start everything. The test suite also passes on a real PostgreSQL:
  `ARBITER_TEST_DATABASE_URL=postgresql://... pytest`.
