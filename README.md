# Fluxer Gaming Bot

A lightweight Python bot for the Fluxer platform. This project connects to the **Fluxer API and Fluxer Gateway**; it is not a Discord bot.

## Configure on Silly Development

1. Open your server in the Silly Development panel.
2. Open **Startup** / **Environment Variables**.
3. Add a secret environment variable named `FLUXER_BOT_TOKEN` and paste your **Fluxer bot token** as its value.
4. Save the setting, then restart or redeploy the server.

Never put the token in source files, GitHub, commit history, chat messages, or screenshots. Do not send the token to anyone.

Optional: if your Fluxer instance is not the public `https://fluxer.com` instance, set `FLUXER_INSTANCE_ORIGIN` to the instance origin (do not include `/.well-known/fluxer`).

For the AI reply feature, optionally add `OPENAI_API_KEY` as another environment variable in the hosting panel.

## Run locally

Install dependencies with `python -m pip install -r requirements.txt`, then run `python main.py`.

The bot must be added to the Fluxer server and have permission to view and send messages in the channels where you test it.
