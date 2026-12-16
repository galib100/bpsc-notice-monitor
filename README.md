# BPSC Website Notice Telegram Monitor

Automatically monitors the official Bangladesh Public Service Commission ([bpsc.gov.bd](https://bpsc.gov.bd/)) notice boards every 15 minutes via GitHub Actions and sends instant Telegram alerts when any new notice, exam schedule, or result is published.

## Monitored BPSC Sections

- **All Exam Notices & Results** (`/pages/psc-exams`) plus individual feeds for:
  - BCS Exam (`বিসিএস পরীক্ষা`)
  - Non-Cadre Exam (`নন-ক্যাডার পরীক্ষা`)
  - Departmental Exam (`বিভাগীয় পরীক্ষা`)
  - Senior Scale Exam (`সিনিয়র স্কেল পরীক্ষা`)
- **General Notices** (`/pages/notices` — includes final results & key announcements)
- **Notifications & Circulars** (`/pages/notification-circulars` — toggleable via repository variable `BPSC_INCLUDE_CIRCULARS=false`)

Every alert includes the notice category, full Bengali title, publication date, direct detail page link, and PDF download link(s).

---

## 1. Create a Telegram Bot & Get Your Chat ID

1. Open Telegram and message **[@BotFather](https://t.me/BotFather)**.
2. Send `/newbot`, choose a display name (e.g. `BPSC Notice Alert`), and a username ending in `bot` (e.g. `bpsc_notice_alert_bot`).
3. Copy the **Bot Token** that BotFather gives you. Keep it private.
4. Choose where you want alerts delivered:
   - **Personal DM:** Open your new bot in Telegram, press **Start**, and send any message (e.g. `hi`).
   - **Telegram Channel (recommended for sharing):** Create a channel, add your bot as an **Administrator** with **Post Messages** permission, and send one test post. (If it's a public channel, you can directly use `@your_channel_username` as `TELEGRAM_CHAT_ID`!)
   - **Telegram Group:** Add the bot to your group and send a message in the group.
5. Get your numeric `TELEGRAM_CHAT_ID` automatically with the included helper:
   ```bash
   cd /Users/mgalib/projects/bpsc-notice-monitor
   TELEGRAM_BOT_TOKEN="YOUR_BOT_TOKEN" python3 get_chat_id.py
   ```
   Copy the `Chat ID` printed by the script (for channels/supergroups it usually starts with `-100...`).

6. *(Optional)* Verify Telegram delivery from your Mac before pushing to GitHub:
   ```bash
   TELEGRAM_BOT_TOKEN="YOUR_BOT_TOKEN" TELEGRAM_CHAT_ID="YOUR_CHAT_ID" python3 monitor.py --test-telegram
   ```

---

## 2. Create a Dedicated GitHub Repository & Push

1. Create a new repository on GitHub (e.g. `bpsc-notice-monitor`). Do **not** initialize it with a README or `.gitignore`.
2. Push this local repository to GitHub:
   ```bash
   cd /Users/mgalib/projects/bpsc-notice-monitor
   git remote add origin https://github.com/<YOUR_USERNAME>/bpsc-notice-monitor.git
   git push -u origin main
   ```

---

## 3. Add GitHub Actions Secrets

In your GitHub repository: **Settings → Secrets and variables → Actions → New repository secret**:

- `TELEGRAM_BOT_TOKEN` = your token from `@BotFather`
- `TELEGRAM_CHAT_ID` = your chat ID (or `@public_channel_username`)

*(Optional)* Under **Settings → Secrets and variables → Actions → Variables**:
- `BPSC_INCLUDE_CIRCULARS` = `false` (if you want to exclude `/pages/notification-circulars` staff/leave orders)
- `BPSC_SPECIAL_ONLY` = `true` (if you ever want Special BCS notices only)

---

## 4. Initialize Baseline & Enable

1. Open the repository's **Actions** tab on GitHub.
2. Select **BPSC Website Notice Monitor**.
3. Click **Run workflow** (leave `dry_run` unchecked).
4. The first run records all current BPSC notices in `bpsc_state.json` without spamming old notices.
5. Every 15 minutes thereafter, any newly published BPSC notice will trigger a Telegram alert automatically.

---

## Local Commands

```bash
# Dry run (fetches live BPSC notices and shows what would happen without sending or saving)
python3 monitor.py --dry-run

# Initialize/refresh baseline locally
python3 monitor.py --init-baseline

# Run unit tests
pytest
```
