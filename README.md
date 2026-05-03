# Poker Table - Quick Local Web App

This is a minimal poker table app you can run locally on your laptop and have friends join over the same Wi‑Fi network. No accounts, no persistence, just a quick session app.

Features
- Create a table session with a table name.
- Players join from their phone (same network) with a display name and starting cash.
- Basic poker actions per hand: Check, Call, Bet/Raise (enter amount), Fold.
- Pot tracking per hand with per-player stacks and current bet.
- Simple showdown: mark winners and split pot equally or by custom split.
- Real-time syncing via WebSockets.

Limitations
- No card dealing/rules enforcement. This is a chip replacement app; you manage cards in real life.
- No auth; anyone with the link can interact.
- No persistence; restarting the server clears the table.

Quick start
1) Create and activate a virtual environment (recommended)
   python3 -m venv .venv
   source .venv/bin/activate

2) Install dependencies
   pip install -r requirements.txt

3) Run the server
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

4) Find your local IP and share it
   On macOS:
   ipconfig getifaddr en0   # Wi‑Fi interface; if empty try en1 or use `ifconfig`
   Example address to share: http://192.168.1.23:8000

5) Use
- One person opens Admin on laptop: http://<IP>:8000/admin
- Everyone else joins: http://<IP>:8000

Tips
- Use a single table session. If someone refreshes, they can re-join by name.
- Admin can start a new hand to reset bets/pot.


