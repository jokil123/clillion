#!/usr/bin/env python3
"""Play One in a Clillion in a browser: every logged in player gets the terminal game in a
pseudo-terminal, streamed to xterm.js over a WebSocket.

    python3 web.py adduser NAME     create a player or change their password
    python3 web.py deluser NAME     remove a player
    python3 web.py [--host H] [--port P] [--signup] [questions]
"""
import argparse
import asyncio
import fcntl
import getpass
import hashlib
import hmac
import json
import os
import pty
import re
import secrets
import signal
import struct
import sys
import termios
import time
from pathlib import Path

from aiohttp import WSMsgType, web

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CLILLION_DATA") or HERE / "data")
USERS = DATA / "users.json"
SECRET = DATA / "secret"
STATIC = HERE / "static"
COOKIE = "clillion_session"
SESSION_DAYS = 30
MAX_GAMES = 20
KEEP_MINUTES = 60  # how long a game waits for its player to come back
NAME = re.compile(r"^[a-z0-9_.-]{1,32}$")
ITERATIONS = 200_000


# Players and passwords ------------------------------------------------------------------

def load_users():
    try:
        return json.loads(USERS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save_users(users):
    DATA.mkdir(exist_ok=True)
    temporary = USERS.with_suffix(".tmp")
    temporary.write_text(json.dumps(users, indent=2), encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(USERS)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()


def set_password(name, password):
    users = load_users()
    salt = secrets.token_hex(16)
    users[name] = {"salt": salt, "hash": hash_password(password, salt)}
    save_users(users)


def check_password(name, password):
    user = load_users().get(name)
    # Hash even for unknown players so the response time doesn't reveal who exists
    salt = user["salt"] if user else "00" * 16
    digest = hash_password(password, salt)
    return bool(user) and hmac.compare_digest(digest, user["hash"])


def valid_name(name):
    return name.strip().lower() if NAME.match(name.strip().lower()) else None


# Sessions: a signed cookie "name.expiry.signature", so they survive restarts ---------------

def secret_key():
    try:
        return SECRET.read_bytes()
    except FileNotFoundError:
        DATA.mkdir(exist_ok=True)
        key = secrets.token_bytes(32)
        SECRET.write_bytes(key)
        os.chmod(SECRET, 0o600)
        return key


def sign(text):
    return hmac.new(secret_key(), text.encode(), hashlib.sha256).hexdigest()


def make_session(name):
    payload = f"{name}.{int(time.time()) + SESSION_DAYS * 86400}"
    return f"{payload}.{sign(payload)}"


def session_user(request):
    """The logged in player's name, or None."""
    try:
        name, expiry, signature = request.cookies.get(COOKIE, "").rsplit(".", 2)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, sign(f"{name}.{expiry}")):
        return None
    if not expiry.isdigit() or int(expiry) < time.time() or name not in load_users():
        return None
    return name


def is_https(request):
    return request.secure or request.headers.get("X-Forwarded-Proto", "") == "https"


def client_address(request):
    """The player's address, trusting X-Forwarded-For only from a proxy on this machine."""
    if request.remote in ("127.0.0.1", "::1"):
        forwarded = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.remote or "?"


# Pages ------------------------------------------------------------------------------------

async def index(request):
    if not session_user(request):
        raise web.HTTPFound("/login")
    return web.FileResponse(STATIC / "index.html")


async def login_page(request):
    if session_user(request):
        raise web.HTTPFound("/")
    return web.FileResponse(STATIC / "login.html")


async def config(request):
    return web.json_response({"signup": request.app["signup"], "user": session_user(request)})


FAILURES = {}  # address -> (count, time of the last failure)


async def login(request):
    """Log in, or sign up when the form says so and sign-ups are on. Answers with JSON."""
    address = client_address(request)
    count, last = FAILURES.get(address, (0, 0))
    if count >= 5 and time.time() - last < 60:
        return web.json_response({"error": "Too many tries, wait a minute."}, status=429)
    form = await request.post()
    name = valid_name(str(form.get("name", "")))
    password = str(form.get("password", ""))
    if form.get("signup"):
        if not request.app["signup"]:
            return web.json_response({"error": "Sign-ups are closed."}, status=403)
        if not name:
            return web.json_response(
                {"error": "Names are 1 to 32 letters, digits, dots, dashes or underscores."},
                status=400)
        if len(password) < 6:
            return web.json_response({"error": "Use at least 6 characters."}, status=400)
        if name in load_users():
            return web.json_response({"error": "That name is taken."}, status=409)
        set_password(name, password)
    elif not (name and check_password(name, password)):
        FAILURES[address] = (count + 1 if time.time() - last < 60 else 1, time.time())
        return web.json_response({"error": "Wrong name or password."}, status=401)
    FAILURES.pop(address, None)
    response = web.json_response({"ok": True})
    response.set_cookie(COOKIE, make_session(name), max_age=SESSION_DAYS * 86400,
                        httponly=True, samesite="Lax", secure=is_https(request), path="/")
    return response


async def logout(request):
    response = web.HTTPFound("/login")
    response.del_cookie(COOKIE, path="/")
    raise response


# The game in a pseudo-terminal -------------------------------------------------------------

def set_size(fd, rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def clamp(value, low, high, default):
    try:
        return max(low, min(int(value), high))
    except (TypeError, ValueError):
        return default


def spawn(name, rows, cols, questions):
    """Start the game for a player. Returns (pid, fd of the terminal)."""
    asked = DATA / "asked" / f"{name}.txt"
    asked.parent.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor",
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "CLILLION_ASKED": str(asked),
    }
    argv = [sys.executable, str(HERE / "clillion.py"), *([questions] if questions else [])]
    # Inherited by the game, so a repaint request can't kill it before it handles them
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)
    pid, fd = pty.fork()
    if pid == 0:  # the child becomes the game
        try:
            set_size(sys.stdin.fileno(), rows, cols)
            os.chdir(HERE)
            os.execve(argv[0], argv, environment)
        finally:
            os._exit(1)
    os.set_blocking(fd, False)
    os.set_inheritable(fd, False)  # keep it out of the other games
    return pid, fd


class Game:
    """A player's running game. It outlives its connection, so a browser that went away (or
    another one of the same player) can pick it up again."""

    def __init__(self, games, name, rows, cols, questions):
        self.games = games
        self.name = name
        self.viewer = None  # queue of the connected browser: output (bytes) or events (str)
        self.left = 0  # when the last browser disconnected
        self.timer = None
        self.ending = None
        self.loop = asyncio.get_running_loop()
        self.pid, self.fd = spawn(name, rows, cols, questions)
        self.loop.add_reader(self.fd, self.read)
        games[name] = self

    def read(self):
        try:
            data = os.read(self.fd, 65536)
        except OSError:  # the game has exited
            data = b""
        if not data:
            self.stop()
        elif self.viewer:  # else nobody is watching, and attaching repaints everything
            self.viewer.put_nowait(data)

    def attach(self, rows, cols):
        """Show the game to a new browser, replacing the previous one. Returns its queue."""
        if self.viewer:
            self.viewer.put_nowait("replaced")
        if self.timer:
            self.timer.cancel()
            self.timer = None
        self.viewer = asyncio.Queue()
        self.resize(rows, cols)
        os.kill(self.pid, signal.SIGUSR1)  # repaint
        return self.viewer

    def detach(self, viewer):
        if self.viewer is viewer and not self.ending:
            self.viewer = None
            self.left = time.monotonic()
            self.timer = self.loop.call_later(KEEP_MINUTES * 60, self.stop)

    def write(self, text):
        if not self.ending:
            try:
                os.write(self.fd, text.encode()[:4096])
            except OSError:
                pass

    def resize(self, rows, cols):
        if not self.ending:
            set_size(self.fd, rows, cols)

    def stop(self, event="exit"):
        """End the game, if it hasn't ended by itself, and tell the browser."""
        if self.ending:
            return
        if self.games.get(self.name) is self:
            del self.games[self.name]
        if self.timer:
            self.timer.cancel()
        self.loop.remove_reader(self.fd)
        if self.viewer:
            self.viewer.put_nowait(event)
        os.kill(self.pid, signal.SIGHUP)  # not reaped yet, so the pid is still ours
        self.ending = asyncio.create_task(self.clean_up())
        ENDING.add(self.ending)
        self.ending.add_done_callback(ENDING.discard)

    async def clean_up(self):
        await self.loop.run_in_executor(None, reap, self.pid)
        os.close(self.fd)


ENDING = set()  # clean-ups still running


def make_room(games):
    """End the game that was left the longest ago. Returns False if all are being played."""
    left = [game for game in games.values() if not game.viewer]
    if not left:
        return False
    min(left, key=lambda game: game.left).stop()
    return True


async def forward(viewer, ws):
    """Send a game's output and events to the browser until the game or its turn ends."""
    try:
        while True:
            item = await viewer.get()
            if isinstance(item, bytes):
                await ws.send_bytes(item)
                continue
            await ws.send_json({"type": item})
            if item != "pong":
                await ws.close()
                return
    except ConnectionError:
        pass  # the browser is gone


async def game(request):
    name = session_user(request)
    if not name:
        raise web.HTTPUnauthorized()
    # Only accept connections from this site's own pages
    origin = request.headers.get("Origin", "")
    if origin.split("://", 1)[-1] != request.host:
        raise web.HTTPForbidden()
    games = request.app["games"]
    if name not in games and len(games) >= MAX_GAMES and not make_room(games):
        raise web.HTTPServiceUnavailable(text="Too many games right now, try again later.")

    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1 << 16)
    await ws.prepare(request)
    rows = clamp(request.query.get("rows"), 5, 300, 24)
    cols = clamp(request.query.get("cols"), 10, 500, 80)
    current = games.get(name) or Game(games, name, rows, cols, request.app["questions"])
    viewer = current.attach(rows, cols)
    sender = asyncio.create_task(forward(viewer, ws))
    try:
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                continue
            try:
                event = json.loads(message.data)
            except ValueError:
                continue
            if current.viewer is not viewer:
                continue  # another browser has taken over
            if event.get("type") == "input" and isinstance(event.get("data"), str):
                current.write(event["data"])
            elif event.get("type") == "resize":
                current.resize(clamp(event.get("rows"), 5, 300, rows),
                               clamp(event.get("cols"), 10, 500, cols))
            elif event.get("type") == "ping":
                viewer.put_nowait("pong")
    finally:
        sender.cancel()
        current.detach(viewer)
    return ws


async def stop_games(app):
    for current in list(app["games"].values()):
        current.stop("restart")
    await asyncio.gather(*ENDING)


def reap(pid):
    """Wait for a game to end, killing it if it ignores the hangup."""
    for _ in range(20):
        try:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
        except ChildProcessError:
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except (ProcessLookupError, ChildProcessError):
        pass


@web.middleware
async def security_headers(request, handler):
    response = await handler(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Files in the Nix store all date from 1970, so Last-Modified never changes and browsers
    # would keep old pages and scripts for years. They are small, so skip caching altogether.
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def make_app(signup=False, questions=None):
    app = web.Application(middlewares=[security_headers])
    app["signup"] = signup
    app["questions"] = questions
    app["games"] = {}  # player name -> Game
    app.on_shutdown.append(stop_games)
    app.add_routes([
        web.get("/", index),
        web.get("/login", login_page),
        web.post("/login", login),
        web.post("/logout", logout),
        web.get("/config", config),
        web.get("/game", game),
        web.static("/static", STATIC),
    ])
    return app


def main():
    parser = argparse.ArgumentParser(description="Serve One in a Clillion in the browser.")
    parser.add_argument("command", nargs="?", help="adduser NAME, deluser NAME, or a "
                        "question file or directory to play with")
    parser.add_argument("user", nargs="?")
    parser.add_argument("--host", help="address to listen on (default: all, IPv4 and IPv6)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--signup", action="store_true",
                        help="let anyone create an account on the login page")
    args = parser.parse_args()

    if args.command in ("adduser", "deluser"):
        name = valid_name(args.user or "")
        if not name:
            sys.exit("Give a name of 1 to 32 letters, digits, dots, dashes or underscores.")
        if args.command == "deluser":
            users = load_users()
            if users.pop(name, None) is None:
                sys.exit(f"No player called {name}.")
            save_users(users)
            print(f"Removed {name}.")
            return
        password = getpass.getpass(f"Password for {name}: ")
        if len(password) < 6:
            sys.exit("Use at least 6 characters.")
        if getpass.getpass("Again: ") != password:
            sys.exit("The passwords don't match.")
        set_password(name, password)
        print(f"Saved {name}.")
        return

    # Fail here rather than in every game; importing the game also reads its .env file
    import clillion
    if error := clillion.config_error():
        sys.exit(error)
    questions = str(Path(args.command).resolve()) if args.command else None
    if not load_users() and not args.signup:
        print("No players yet: add one with `python3 web.py adduser NAME`, "
              "or start with --signup.", file=sys.stderr)
    web.run_app(make_app(args.signup, questions), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
