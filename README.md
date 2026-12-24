# DarkSoul Telegram AI

Telegram AI bot with owner-only manual persona controls and SQLite conversation memory.

## Requirements
- Python 3.10+
- Telegram bot token from @BotFather
- API key for an OpenAI-compatible chat-completions provider

## Setup
1. Clone this repository.
2. Create and activate a virtual environment: `python3 -m venv .venv && source .venv/bin/activate`
3. Install dependencies: `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and fill in all values.
5. Run: `python bot.py`

Set `OWNER_ID` to your numeric Telegram user ID. Until configured, administrative commands are denied. Never commit `.env`, tokens, API keys, or SSH private keys.

## Owner commands
- `/persona` show current persona
- `/setname Name` change AI name
- `/setstyle text` change response style
- `/setprompt text` change main instruction
- `/setrules text` change additional rules
- `/resetpersona` restore default persona
- `/memory` count stored messages in current chat
- `/clearmemory` clear memory for current chat
- `/status` show configuration status

## VPS deployment
The GitHub Actions workflow expects repository Actions secrets: `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, and `VPS_APP_DIR`. Create the app directory, virtual environment, `.env`, and systemd service on the VPS before enabling automated deployment. The workflow restarts the service after pushing to `main`.
