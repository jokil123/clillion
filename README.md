# One in a Clillion

> [!WARNING]
> This project is slop: it is fully vibe coded. Every line was written by an AI and has
> barely been reviewed by a human. Expect bugs, and think twice before exposing it to the
> internet or reusing the code.

A terminal party game where the goal is to give a **valid answer that almost nobody else
would think of**. An AI judge rates every answer, and the rarer it is, the deeper your diver
sinks into an animated ASCII ocean.

```
  ____ _     ___ _     _     ___ ___  _   _
 / ___| |   |_ _| |   | |   |_ _/ _ \| \ | |
| |   | |    | || |   | |    | | | | |  \| |
| |___| |___ | || |___| |___ | | |_| | |\  |
 \____|_____|___|_____|_____|___\___/|_| \_|
```

## How to play

You get 5 random questions such as *"Name a fruit"* or *"Name a musical instrument"*.
For each one, type an answer that fits the question but that few other people would give.

The judge first checks whether your answer fits. The judge is generous: typos, synonyms, other
languages and creative interpretations you could defend all count. If it doesn't fit, you
can try again or skip the round for 0 points.

A fitting answer gets a rarity, from most common to rarest:

| Rarity               | Points | Meaning                                         |
|----------------------|-------:|-------------------------------------------------|
| 🦠 Plankton          |     10 | The obvious answer that comes to mind first     |
| 🤓 Too Clever        |     20 | Feels original, but lots of others pick it too  |
| 🐟 Schooler          |     40 | Fairly common, neither obvious nor surprising   |
| 🐠 Rare              |     60 | Few people would say it                         |
| 🦑 Deep Cut          |     80 | Very few people would think of it               |
| 🦐 One in a Clillion |    100 | Almost nobody would ever say it, yet it's valid |

Each answer takes your diver deeper, past the twilight and midnight zones down to the abyss
and the trenches. A perfect game of 500 points nearly reaches the deepest point on Earth.
At the end you see a breakdown of every round, your total score and your final depth,
plus an example One in a Clillion answer from the judge for each question.

## Requirements

- Python 3.8 or later. It uses `curses`, which ships with Python on Linux and macOS. On
  Windows, install it with `pip install windows-curses`.
- Any LLM service with an OpenAI-compatible chat completions API that supports structured
  output (`response_format` with a JSON schema), hosted or local. Configure it with
  environment variables or a `.env` file next to `clillion.py` (it is gitignored):
  ```sh
  CLILLION_API_URL=https://api.example.com/v1  # required, the part before /chat/completions
  CLILLION_MODEL=some-model                    # required, the model that judges answers
  CLILLION_API_KEY=your-key                    # optional, sent as a Bearer token if set
  ```
  The game refuses to start if the URL or the model is missing.
- A terminal with color and emoji support, ideally at least 60 columns wide.

## Running

```sh
python3 clillion.py
```

Questions don't repeat between games. Every question you get is saved to `asked.txt` next
to the game, and only unasked ones are picked. Once all of them have been asked, the list
starts over. Delete `asked.txt` to start over yourself.

On startup the game loads every `.txt` file in `questions/`, one question per line, and
merges them, dropping duplicates. To add your own, drop another `.txt` file in there. To play
with only some questions, pass a single file or a different directory (at least 5 different
questions in total):

```sh
python3 clillion.py my_questions.txt
python3 clillion.py my_question_folder/
```

## Playing in a browser

`web.py` serves the same terminal game in the browser, on desktop and on phones. Each player
logs in and gets their own game, running on the server in a pseudo-terminal that is shown
with [xterm.js](https://xtermjs.org). It needs [aiohttp](https://docs.aiohttp.org) and runs
on Linux or macOS:

```sh
pip install -r requirements.txt   # or: nix-shell -p "python3.withPackages (ps: [ps.aiohttp])"
python3 web.py adduser alice      # asks for a password; run again to change it
python3 web.py                    # then open http://<this machine>:8000
```

- `--port 8080` and `--host 127.0.0.1` change where it listens (by default port 8000 on
  every network interface, so phones on the same network can join).
- `--signup` puts a "Create account" link on the login page, so anyone who can reach the
  server can make an account. Every answer costs an API call, so it is off by default.
- `python3 web.py deluser alice` removes a player.
- Pass a question file or directory as with `clillion.py`: `python3 web.py my_questions.txt`.

Logins last 30 days in a signed, HttpOnly cookie. Players and their hashed passwords
(PBKDF2) are in `data/users.json`, the cookie signing key is in `data/secret` (delete it
to log everyone out), and every player has their own list of asked questions in
`data/asked/`. The whole `data/` directory is gitignored. Set `CLILLION_DATA` to keep
this data somewhere else, for example when the code lives in a read-only directory.

A game keeps running on the server when its page is closed, reloaded or suspended in the
background, and continues where it was when the player comes back, also from another tab or
device. Each player has one game, shown in one place at a time. A game nobody returns to ends
after an hour (`KEEP_MINUTES` in `web.py`), or earlier if the server needs room for a new one.
Restarting the server ends all games.

On phones, tap the game to open the keyboard. The page lays a real text box over the game's
answer box, which phone keyboards handle better, and sends other keys straight to the game.
The font shrinks on narrow screens to fit the game.

Passwords travel in plain text over HTTP, so put the server behind a reverse proxy with
HTTPS (Caddy, nginx, ...) before exposing it to the internet. The proxy has to pass
WebSockets through on `/game` and keep the `Host` header, which the server checks
against the page's origin.

### Controls

| Key                    | Action                   |
|------------------------|--------------------------|
| Enter                  | Start, submit, continue  |
| Left / Right, Home / End | Move the cursor        |
| Any key                | Skip the dive animation  |
| `s`                    | Skip a round (0 points)  |
| Up / Down              | Scroll the final breakdown |
| `r`                    | Play again after a game, retry if judging failed |
| `q` / Ctrl+C           | Quit                     |

## Files

- `clillion.py`: the game loop, the curses interface and the AI judge
- `ocean.py`: the animated ASCII ocean, the diver and the depth zones
- `web.py`: the web server, logins and the WebSocket bridge to the game
- `static/`: the login page and the browser terminal with its touch controls
- `questions/clillion.txt`: 1,000 built-in questions
- `questions/krillion.txt`: 1,013 prompts from past Krillion Daily Dives (Aug 1 to Dec 23, 2026)
