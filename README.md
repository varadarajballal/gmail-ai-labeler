# Gmail AI Auto-Labeler

Reads new emails in a Gmail inbox, asks a free AI model (Groq, `openai/gpt-oss-20b`) which of 16
fixed categories each one belongs to, and applies a Gmail label `AI/<Category>` to it. It runs
continuously, survives failures, logs everything, and can be hosted for free.

**Cost: zero.** Gmail API, Groq free tier, SQLite and Render's free web service are all free, and
no payment card is needed anywhere.

The 16 categories: Urgent, Work, Finance, Bills, Orders, Travel, Meetings, Personal, Social,
Newsletters, Promotions, Security, Education, Jobs, Notifications, Other. When the AI is not sure
(confidence below a threshold) the email gets `AI/Review` instead, so a person can decide.

## What it does and does not do

- Adds one label per email. Labels are created once and reused, never duplicated.
- Never deletes anything. **Starring and archiving are OFF by default.** If you switch archiving on,
  Urgent, Finance, Meetings, Bills and Security emails are *never* archived (this is fixed in the
  code, not in a setting).
- Treats the email text as untrusted data: an email that says "ignore your instructions" is just
  classified by its content.
- If the AI service fails, the email is retried later with growing waits; it is never labelled by guess.
- Everything it does is written to a SQLite log and a log file.

## Requirements

- Windows, macOS or Linux. The commands below are for **Windows PowerShell**; on macOS/Linux use
  `source .venv/bin/activate` instead of `.venv\Scripts\Activate.ps1`.
- Python 3.12 or 3.13 and Git.
- A Gmail account to label (use a test account first).
- A free Groq account for the API key.

## Setup (about 30 minutes the first time)

### 1. Get the code and install the libraries

```powershell
git clone https://github.com/varadarajballal/gmail-ai-labeler.git
cd gmail-ai-labeler
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell refuses to run the activation script, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. When the environment is active the
prompt starts with `(.venv)`.

### 2. Create the Google credentials (`credentials.json`)

Do this at <https://console.cloud.google.com>, signed in to the Google account that will own the app.
Skip the "free trial" offer: everything below is free.

1. Create a project (for example `gmail-ai-labeler`).
2. **APIs & Services → Library → Gmail API → Enable.**
3. **Google Auth Platform** (or "OAuth consent screen"):
   - **Branding:** app name, your email as support email and developer contact. Save.
   - **Audience:** user type **External**; under **Test users** add the Gmail address you want to label.
4. **Clients → Create client → Application type: Desktop app.** Download the JSON file.
5. Move it into the project folder and name it exactly `credentials.json`.

`credentials.json` is private. It is already listed in `.gitignore`.

### 3. Get a Groq key and create your settings file

1. Go to <https://console.groq.com>, create an account and make an API key (**API Keys → Create**).
2. Create your settings file and the two local secrets:

```powershell
copy .env.example .env
python generate_keys.py
```

3. Open `.env` in Notepad. Paste the Groq key after `GROQ_API_KEY=`, and the two lines printed by
   `generate_keys.py` (`API_KEY=...` and `TOKEN_ENCRYPTION_KEY=...`) over the empty ones. Save.

### 4. Log in to Gmail once

```powershell
python login.py
```

A browser opens (or a link is printed: open it yourself). Choose the account, allow access, and wait
for "The authentication flow has completed". The saved login goes to `token.enc`, encrypted with your
`TOKEN_ENCRYPTION_KEY`. If Google says the app is not verified, click **Advanced → Go to ... (unsafe)**:
the app is your own.

**Important:** while the Google app is in *Testing* mode, Google expires this login after **7 days**
(see "Known limitations"). Repeat this step when the log says the login expired.

### 5. Try it safely, then for real

```powershell
python run_once.py --dry-run     # shows what WOULD be labelled; changes nothing
python run_once.py               # labels the inbox once
python show_log.py               # summary of what has been done
```

Open Gmail: the emails now carry `AI/...` labels.

## Running it continuously

| Goal | Command |
|---|---|
| Check Gmail every 2 minutes, in this window | `python run_scheduler.py` (stop with Ctrl+C) |
| Same, plus an HTTP API on this computer | `python run_api.py` (then open <http://127.0.0.1:8000/health>) |
| Retry emails that were given up on | `python requeue_dead.py` |

Run **only one** of these at a time, and never a second copy on another computer: two copies would
label the same inbox twice. Logs are written to the screen and to `logs/labeler.log`.

### HTTP API

| Endpoint | Needs key | Purpose |
|---|---|---|
| `GET /health` | no | Is it alive? (scheduler and database status only) |
| `GET /stats` | yes | Counts by status and category, retry queue, last activity |
| `GET /logs` | yes | Recent processed emails (`?limit=`, `?status=`, `?category=`) |
| `POST /sync` | yes | Run one labelling pass now (`?dry_run=true` to preview) |

Send the key as a header: `X-API-Key: <your API_KEY>`. Example:

```powershell
$k = (Get-Content .env | Select-String '^API_KEY=').Line.Split('=',2)[1]
Invoke-RestMethod -Uri "http://127.0.0.1:8000/stats" -Headers @{"X-API-Key"=$k}
```

A wrong or missing key gives 401; if no API key is configured the protected endpoints refuse
everyone (503). Requests are rate limited (429 with `Retry-After`). Interactive docs: `/docs`.

## Configuration

Everything is in `.env` (see `.env.example`, which lists every setting with a comment). The ones you
are most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `POLL_INTERVAL_MINUTES` | 2 | How often Gmail is checked |
| `CONFIDENCE_THRESHOLD` | 0.70 | Below this the email gets `AI/Review` only |
| `ENABLE_STAR` / `STAR_CATEGORIES` | off / Urgent | Star emails of these categories |
| `ENABLE_ARCHIVE` / `ARCHIVE_CATEGORIES` | off / Promotions,Newsletters | Remove from the inbox (never deletes) |
| `ARCHIVE_MIN_CONFIDENCE` | 0.90 | Archiving needs at least this confidence |
| `BATCH_SIZE`, `LLM_DELAY_SECONDS` | 30, 2.5 | Emails per check, pause per AI call |

## Deploy for free (Render)

The repository contains a `Dockerfile`. Render builds it for you, so Docker is not needed on your PC.

1. Push the project to GitHub (make the repository public, or give Render access to the private one).
   Check first that `.env`, `token.enc` and `credentials.json` are **not** committed (`git status`,
   `git ls-files`).
2. On <https://render.com> sign up with GitHub, then **New + → Web Service**, choose the repository,
   language **Docker**, instance type **Free**. Under **Advanced** set **Health Check Path** to `/health`.
3. Add these environment variables (Render keeps them secret):

   | Name | Value |
   |---|---|
   | `GROQ_API_KEY` | from `.env` |
   | `API_KEY` | from `.env` |
   | `TOKEN_ENCRYPTION_KEY` | from `.env` |
   | `TOKEN_ENC_B64` | your `token.enc`, encoded; copy it with the command below |

   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path token.enc).Path)) | Set-Clipboard
   ```
   The service restores `token.enc` from this value each time it starts, because the free disk is erased on restart.
4. Create the service. When it is Live, open `https://<your-service>.onrender.com/health`.
5. To stop the free service sleeping after 15 minutes without visitors, add a free monitor
   (for example UptimeRobot, HTTP(s), your `/health` address, every 5 minutes).

To renew the 7-day Gmail login on Render: run `python login.py` on your PC, run the clipboard command
again, and replace the `TOKEN_ENC_B64` value on Render.

## Tests and accuracy evaluation

```powershell
pip install -r requirements-dev.txt
pytest                      # 234 tests, needs 70% coverage (currently 99.9%)
```

The tests use fake Gmail and AI services and a temporary database, so they never touch your real
mailbox or keys and need no internet.

Accuracy is measured on `eval/dataset.csv` (128 synthetic labelled emails, 64 dev and 64 test):

```powershell
python evaluate.py                    # dev split: use while improving the prompt
python evaluate.py --split test       # test split: run once per prompt, do not tune on it
python real_eval.py export            # write eval/real_labels.csv from your real emails
python real_eval.py score             # compare YOUR labels (my_label column) with the AI's
```

Edit `eval/real_labels.csv` in Notepad, not Excel (Excel can change the separators). It contains your
private subjects and is git-ignored.

## Project layout

```
app/            the program: gmail_client, cleaner, classifier, labeler, actions, pipeline,
                retry, scheduler, repository/models/db, token_store, security, ratelimit, api
eval/           labelled dataset and evaluation results
tests/          pytest suite
run_once.py  run_scheduler.py  run_api.py  login.py  show_log.py  requeue_dead.py
generate_keys.py  encrypt_token.py  evaluate.py  real_eval.py
Dockerfile  .dockerignore  requirements.txt  requirements-dev.txt  .env.example
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `GMAIL LOGIN EXPIRED` in the log, or 503 on `/sync` | Run `python login.py` (and update `TOKEN_ENC_B64` if hosted) |
| Google page says access denied / app not verified | Add your Gmail address under **Audience → Test users**; then **Advanced → Go to ... (unsafe)** |
| `FileNotFoundError: credentials.json` | The file must be in the project folder with exactly that name |
| Login link opens in the wrong browser or account | Copy the link into the browser where the right account is signed in, or set the default browser, then run `python login.py` again |
| `ModuleNotFoundError` | Activate the environment (`(.venv)` in the prompt) and run `pip install -r requirements.txt`; run scripts from the project folder |
| 401 from the API | The `X-API-Key` header does not match `API_KEY` |
| 503 "API_KEY is not configured" | `API_KEY` is empty or shorter than 16 characters; run `python generate_keys.py` |
| 429 from the API | Too many requests; wait for `Retry-After` seconds |
| Emails keep failing | `python show_log.py`; check `logs/labeler.log`; wrong `GROQ_API_KEY` gives permanent errors; after fixing run `python requeue_dead.py` |
| `token.enc` cannot be decrypted | `TOKEN_ENCRYPTION_KEY` changed; delete `token.enc` and run `python login.py` |

## Known limitations

- **Gmail login lasts 7 days** while the Google app is in Testing mode. Publishing the app to
  production removes the limit, but in this project Google's console kept the **Publish app**
  button disabled, so the login is renewed by hand about weekly.
- **Free hosting sleeps** after 15 minutes without visitors (the monitor above prevents it) and its
  **disk is not kept**: after a restart the log and retry queue start empty. Emails that already have
  an `AI/` label in Gmail are recognised and are not labelled twice.
- **Accuracy:** 93.8% on the synthetic sample and 79.6% on 49 real emails (author-assigned labels, wide
  uncertainty). Confidence scores are a weak safety net: some wrong answers score 0.95 or more.
  That is why archiving is off by default.
- **Privacy:** the cleaned subject and body of each email are sent to Groq to be classified.
  Do not run this on a mailbox whose content may not leave your control.
- **Free AI limits and models can change.** If Groq changes or retires `openai/gpt-oss-20b`, change
  `GROQ_MODEL` and re-run `python evaluate.py` before trusting the labels.
- The AI is not perfectly repeatable: the same email may occasionally get a different label.

## Security notes

- `.env`, `credentials.json`, `token.json`, `token.enc`, the database and `logs/` are git-ignored and
  excluded from the Docker image.
- The saved Gmail login is encrypted (Fernet). The API key is compared in constant time and the API
  fails closed when no key is set.
- If a key ever appears in a chat, screenshot or commit: revoke it (Groq console) and make a new one.
