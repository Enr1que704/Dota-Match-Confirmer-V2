# Dota AFK Draft Assistant

Accepts the ready check with Enter, sends alerts and hero advice to your phone, and locks in the hero you choose.
Draft chat isn't read yet.

**Account risk:** automated key presses and clicks may break Section 4.C of the Steam Subscriber Agreement.
Dry run is on by default and never presses or clicks anything.

Run these commands from this folder.

## Setup

1. Add `-gamestateintegration` to Dota 2's launch options in Steam, then restart Dota.
2. In Dota's settings, turn on "Bring Dota 2 to front when match found".
3. Keep the hero grid sorted by Attributes, and keep Dota's window at a 16:10 shape. The tool was measured at
   1920x1200 and refuses to read or click any other shape of window.
4. For phone alerts: create a bot with @BotFather in Telegram, send it any message, then run:
   `.venv\Scripts\python -m dota_afk telegram-setup`

## Use

Queue for a match, then run `.venv\Scripts\python -m dota_afk`. Choose your position and heroes, then press Start.
Leave the PC unlocked and Dota in front. Tick Turbo if you're playing Turbo.

Try a match with dry run on first. Once the alerts match what happens in the draft, untick dry run.

If you don't reply, the top hero locks in with 4 seconds left in your round. If none of your 3 heroes are available,
the tool suggests replacements for your position.

Each run saves what Dota sends to `recordings\gsi_*.jsonl`. To save screenshots too, run the `record` command instead.

## Check against a recording

`.venv\Scripts\python tests\replay.py <recording folder> <start seconds> <end seconds> <position>` (set `PYTHONPATH=.` first)
replays a recorded match through the draft logic without touching the game.

## Remove the Dota config

Delete `gamestate_integration_dota_afk.cfg` from `dota 2 beta\game\dota\cfg\gamestate_integration\`.
