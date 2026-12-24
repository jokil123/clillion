# One in a Clillion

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
- An API key for [KI:connect NRW](https://chat.kiconnect.nrw), either exported as
  `KICONNECT_API_KEY` or put in a `.env` file next to `clillion.py` (it is gitignored):
  ```sh
  KICONNECT_API_KEY=your-key
  KICONNECT_MODEL=mistralai-mistral-small-4-119b  # optional, this is the default
  KICONNECT_BASE_URL=https://chat.kiconnect.nrw/api/v1  # optional, this is the default
  ```
  Answers are judged through its OpenAI-compatible chat completions API.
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

### Controls

| Key                    | Action                   |
|------------------------|--------------------------|
| Enter                  | Start, submit, continue  |
| Left / Right, Home / End | Move the cursor        |
| Any key                | Skip the dive animation  |
| `s`                    | Skip a round (0 points)  |
| Up / Down              | Scroll the final breakdown |
| `r`                    | Retry if judging failed  |
| `q` / Ctrl+C           | Quit                     |

## Files

- `clillion.py`: the game loop, the curses interface and the AI judge
- `ocean.py`: the animated ASCII ocean, the diver and the depth zones
- `questions/clillion.txt`: 1,000 built-in questions
- `questions/krillion.txt`: 1,013 prompts from past Krillion Daily Dives (Aug 1 to Dec 23, 2026)
