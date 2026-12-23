"""ASCII ocean for One in a Clillion: a boat, a diver and whatever lives below."""
import curses
import random
import time

ROUNDS = 5
FRAME = 0.08  # seconds per animation frame

LOGO = r"""
  ____ _     ___ _     _     ___ ___  _   _
 / ___| |   |_ _| |   | |   |_ _/ _ \| \ | |
| |   | |    | || |   | |    | | | | |  \| |
| |___| |___ | || |___| |___ | | |_| | |\  |
 \____|_____|___|_____|_____|___\___/|_| \_|
""".strip("\n").splitlines()

# How many rows deeper an answer of each rarity takes the diver
DIVES = {
    "Plankton": 6,
    "Too Clever": 14,
    "Schooler": 24,
    "Rare": 36,
    "Deep Cut": 50,
    "One in a Clillion": 66,
}
METERS = 33  # per row, so a perfect game nearly reaches the deepest point on Earth
FLOOR = ROUNDS * max(DIVES.values()) + 4
# Real ocean zones and the depth in meters where they begin
LAYERS = {"Twilight zone": 200, "Midnight zone": 1000, "Abyss": 4000, "Trenches": 6000}
SKY = 5  # rows visible above the surface

BOAT = r"""
      |\
      | \
      |__\
 _____|______
 \__________/
""".strip("\n").splitlines()

FLOATING = [r"\O/"]
DIVING = [
    [r"\ /", " | ", "/O\\"],
    ["| |", " | ", r"\O/"],
]
JELLYFISH = [" .-. ", "(   )", " )(( ", " (() "]
TURTLE = ["   ____    ", " /\\/\\/\\ __ ", "<_______/o_>", "  \\_  \\_   "]
SHARK = [
    "        /|        ",
    "|\\_____/ |______  ",
    " \\            o `\\",
    " /  ____    ___vv/",
    "|/      \\|        ",
]
WHALE = [
    "             ______________    ",
    "|\\/|     .-''              `-. ",
    " \\ \\___.'                 o   \\",
    "  \\_________       __________.'",
    "            `-.___/ \\_\\        ",
]
SQUID = ["  /\\  ", " /  \\ ", " |oo| ", " //\\\\ ", "((  ))"]
ANGLER = ["    ____.-*", "  .'    o\\ ", "><       vv", "  '.___.^^ "]
KRILL = [
    "   ___________  //",
    " _/ ) ) ) ) o \\// ",
    "<__)_)_)_)____/   ",
    "    /////////     ",
]

# (art, shallowest row, deepest row, columns moved per frame, color)
SPECIES = [
    (["><>"], 0, 60, 0.6, curses.COLOR_YELLOW),
    (["><(((*>"], 0, 100, 0.5, curses.COLOR_YELLOW),
    ([". : ' . ,  . '"], 0, 40, 0.1, curses.COLOR_GREEN),
    (TURTLE, 6, 50, 0.3, curses.COLOR_GREEN),
    (["  ><>  ><>", "><>  ><>  ><>", "  ><>  ><>"], 8, 130, 0.7, curses.COLOR_CYAN),
    (SHARK, 25, 140, 0.5, curses.COLOR_WHITE),
    (WHALE, 35, 160, 0.3, curses.COLOR_BLUE),
    (JELLYFISH, 20, FLOOR, 0.1, curses.COLOR_MAGENTA),
    (SQUID, 90, FLOOR, 0.1, curses.COLOR_RED),
    (ANGLER, 110, FLOOR, 0.3, curses.COLOR_YELLOW),
    (KRILL, 200, FLOOR, 0.2, curses.COLOR_MAGENTA),
]


def populate(rng):
    """Fill the ocean with (row, art, speed, starting column, color) from top to bottom."""
    creatures = []
    row = 3
    while row < FLOOR - 6:
        art, _, _, speed, tint = rng.choice([s for s in SPECIES if s[1] <= row <= s[2]])
        creatures.append((row, art, speed, rng.randrange(100), tint))
        row += len(art) + rng.randint(1, 4)
    return creatures


_rng = random.Random(7)
CREATURES = populate(_rng)
BUBBLES = [(_rng.random(), _rng.randrange(FLOOR), _rng.choice(".oO")) for _ in range(FLOOR)]


def meters(row):
    return row * METERS


def draw_scene(screen, top, row, reserved=1):
    """Draw the ocean from screen row `top` down, following a diver `row` rows deep.

    The last `reserved` screen rows are left free.
    """
    frame = int(time.monotonic() / FRAME)
    height, width = screen.getmaxyx()
    rows = height - reserved - top
    if rows < 3:
        return
    camera = max(-SKY, min(row - rows // 2, FLOOR + 2 - rows))

    def sprite(y, x, lines, attr):
        for i, line in enumerate(lines):
            text = line.rstrip()
            indent = len(text) - len(text.lstrip())
            left, text = x + indent, text.lstrip()
            if left < 0:
                left, text = 0, text[-left:]
            line_y = y + i - camera
            text = text[:max(width - 1 - left, 0)]
            if text and 0 <= line_y < rows:
                try:
                    screen.addstr(top + line_y, left, text, attr)
                except curses.error:
                    pass  # window is being resized

    def color(number):
        return curses.color_pair(number)

    for fraction, start, char in BUBBLES:
        y = 1 + (start - frame // 2) % (FLOOR - 1)
        sprite(y, int(fraction * width), [char], color(curses.COLOR_BLUE))

    for y, art, speed, start, tint in CREATURES:
        length = max(map(len, art))
        x = int(start + frame * speed) % (width + length) - length
        sprite(y, x, art, color(tint))

    waves = "~^~-~^~~-" * (width // 9 + 2)
    sprite(0, 0, [waves[frame // 3 % 9:]], color(curses.COLOR_CYAN) | curses.A_BOLD)
    middle = width // 2
    sprite(-5 + frame // 6 % 2, middle - 18, BOAT, color(curses.COLOR_YELLOW))
    sprite(FLOOR, 0, ["_.-^-._,__" * (width // 10 + 1), "." * width], color(curses.COLOR_YELLOW))

    for name, depth in LAYERS.items():
        label = f"{name} --"
        sprite(depth // METERS, width - 1 - len(label), [label], curses.A_DIM)

    if row == 0:
        sprite(0, middle, FLOATING, curses.A_BOLD)
    else:
        sprite(row - 1, middle, DIVING[frame // 2 % 2], curses.A_BOLD)
        sprite(row, middle + 5, [f"{meters(row):,} m"], curses.A_BOLD)
