# Fluxer Gaming Bot

A lightweight Python starter bot for a Fluxer instance.

## Current commands

- `!ping` — replies with a pong message.
- `!help` or `!مساعدة` — lists the available commands.

## Configure the bot token safely

Create a GitHub Codespaces secret named `FLUXER_BOT_TOKEN` and set its value to your Fluxer bot token. Give the secret access to this repository.

Never put the token in source files, commit history, chat messages, or screenshots.

Optional: if your Fluxer instance is not the public `https://fluxer.com` instance, set `FLUXER_INSTANCE_ORIGIN` to the instance origin (for example, `https://your-fluxer-instance.example`). Do not include `/.well-known/fluxer` in the value.

## Run in Codespaces

Open a terminal in the Codespace and run:

```bash
python -m pip install -r requirements.txt
python main.py
```

If you add or change a Codespaces secret while this Codespace is already running, stop and restart the Codespace so the secret is available in its environment.

The bot must be invited to the server and have permission to view messages and send messages in the channel where you test it.
