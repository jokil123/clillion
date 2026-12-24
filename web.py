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
    pid, fd = pty.fork()
    if pid == 0:  # the child becomes the game
        try:
            set_size(sys.stdin.fileno(), rows, cols)
            os.chdir(HERE)
            os.execve(argv[0], argv, environment)
        finally:
            os._exit(1)
    os.set_blocking(fd, False)
    return pid, fd


async def game(request):
    name = session_user(request)
    if not name:
        raise web.HTTPUnauthorized()
    # Only accept connections from this site's own pages
    origin = request.headers.get("Origin", "")
    if origin.split("://", 1)[-1] != request.host:
        raise web.HTTPForbidden()
    if len(request.app["games"]) >= MAX_GAMES:
        raise web.HTTPServiceUnavailable(text="Too many games right now, try again later.")

    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1 << 16)
    await ws.prepare(request)
    rows = clamp(request.query.get("rows"), 5, 300, 24)
    cols = clamp(request.query.get("cols"), 10, 500, 80)
    pid, fd = spawn(name, rows, cols, request.app["questions"])
    request.app["games"].add(pid)
    loop = asyncio.get_running_loop()
    output = asyncio.Queue()

    def readable():
        try:
            data = os.read(fd, 65536)
        except OSError:  # the game has exited
            data = b""
        output.put_nowait(data)
        if not data:
            loop.remove_reader(fd)

    async def forward():
        while data := await output.get():
            await ws.send_bytes(data)
        await ws.send_json({"type": "exit"})
        await ws.close()

    loop.add_reader(fd, readable)
    sender = asyncio.create_task(forward())
    try:
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                continue
            try:
                event = json.loads(message.data)
            except ValueError:
                continue
            if event.get("type") == "input" and isinstance(event.get("data"), str):
                try:
                    os.write(fd, event["data"].encode()[:4096])
                except OSError:
                    pass
            elif event.get("type") == "resize":
                set_size(fd, clamp(event.get("rows"), 5, 300, rows),
                         clamp(event.get("cols"), 10, 500, cols))
    finally:
        loop.remove_reader(fd)
        sender.cancel()
        try:
            os.kill(pid, signal.SIGHUP)
        except ProcessLookupError:
            pass
        await loop.run_in_executor(None, reap, pid)
        os.close(fd)
        request.app["games"].discard(pid)
    return ws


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
    return response


def make_app(signup=False, questions=None):
    app = web.Application(middlewares=[security_headers])
    app["signup"] = signup
    app["questions"] = questions
    app["games"] = set()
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
    parser.add_argument("--host", default="0.0.0.0")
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
