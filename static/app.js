// Connects xterm.js to the game running on the server, with touch controls for phones.
const touch = matchMedia("(pointer: coarse)").matches;
if (touch) document.body.classList.add("touch");

const KEYS = {
  enter: "\r", backspace: "\x7f",
  // Application mode codes, which curses switches the terminal to
  left: "\x1bOD", right: "\x1bOC", up: "\x1bOA", down: "\x1bOB",
};
const MIN_COLUMNS = 56; // the game looks best at 60 or more

const app = document.getElementById("app");
const overlay = document.getElementById("overlay");
const typing = document.getElementById("typing");

const term = new Terminal({
  // Only plain font names: xterm measures cells on a canvas, which rejects ui-monospace
  fontFamily: 'Menlo, Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace',
  fontSize: 15,
  cursorBlink: true,
  allowProposedApi: true, // for the Unicode 11 emoji widths
  scrollback: 0,
  theme: {background: "#04121f", foreground: "#d8ecf7", cursor: "#46c6e8",
          blue: "#3b8eea", brightBlue: "#5ea8ff"},
});
const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
term.loadAddon(new Unicode11Addon.Unicode11Addon());
term.unicode.activeVersion = "11";
term.open(document.getElementById("terminal"));

if (touch) {
  // Typing goes through a text box on top of the game, which phone keyboards handle better
  term.textarea.setAttribute("inputmode", "none");
  term.textarea.readOnly = true;
  document.getElementById("terminal").addEventListener("click", () => typing.focus());
}

let socket = null;

// Returns whether the data could be sent
function send(data) {
  if (!socket || socket.readyState !== WebSocket.OPEN) return false;
  socket.send(JSON.stringify({type: "input", data}));
  return true;
}

// Size ------------------------------------------------------------------------------------

function layout() {
  // Follow the visible area, so the game stays above an open phone keyboard
  const view = window.visualViewport;
  app.style.height = (view ? view.height : innerHeight) + "px";
  app.style.top = (view ? view.offsetTop : 0) + "px";
  // Shrink the font on narrow screens until the game gets enough columns
  const width = document.getElementById("terminal").clientWidth;
  const size = Math.max(8, Math.min(15, Math.floor(width / (MIN_COLUMNS * 0.6))));
  if (term.options.fontSize !== size) term.options.fontSize = size;
  fit.fit();
  if (touch) placeTyping(); // the rows can move without changing
}

term.onResize(({cols, rows}) => {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({type: "resize", cols, rows}));
  }
});
let pending = 0;
function relayout() {
  cancelAnimationFrame(pending);
  pending = requestAnimationFrame(layout);
}
addEventListener("resize", relayout);
window.visualViewport?.addEventListener("resize", relayout);
window.visualViewport?.addEventListener("scroll", relayout);

// Connection ------------------------------------------------------------------------------

function showOverlay(message, button) {
  document.getElementById("message").textContent = message;
  document.getElementById("again").textContent = button;
  overlay.hidden = false;
}

let attempt = 0; // the newest call to connect(), older ones give up
let retries = 0;
let lost = false; // disconnected in the middle of a game, which waits on the server

function connectionLost() {
  socket = null;
  lost = true;
  if (document.hidden) return; // reconnects when the player comes back
  if (retries < 4) {
    setTimeout(() => { if (lost && !document.hidden) connect(); }, 500 * 2 ** retries++);
  } else {
    showOverlay("The connection was lost.", "Reconnect");
  }
}

async function connect() {
  const mine = ++attempt;
  const old = socket;
  socket = null;
  lost = false;
  old?.close();
  overlay.hidden = true;
  layout();
  let config;
  try {
    config = await (await fetch("/config", {cache: "no-store"})).json();
  } catch {
    if (mine === attempt) connectionLost();
    return;
  }
  if (mine !== attempt) return;
  if (!config.user) {
    location.replace("/login");
    return;
  }
  document.getElementById("user").textContent = config.user;

  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const url = `${scheme}://${location.host}/game?cols=${term.cols}&rows=${term.rows}`;
  const ws = new WebSocket(url);
  ws.binaryType = "arraybuffer";
  socket = ws;
  let ended = null; // why the server ended the connection
  ws.onopen = () => {
    if (socket !== ws) return;
    term.reset(); // the server repaints the running game
    ws.send(JSON.stringify({type: "resize", cols: term.cols, rows: term.rows}));
    if (!touch) term.focus();
  };
  ws.onmessage = event => {
    if (socket !== ws) return;
    lastMessage = Date.now();
    if (typeof event.data === "string") {
      const {type} = JSON.parse(event.data);
      if (type === "exit" || type === "replaced") ended = type;
    } else {
      retries = 0;
      term.write(new Uint8Array(event.data));
    }
  };
  ws.onclose = () => {
    if (socket !== ws) return;
    if (!ended) return connectionLost();
    socket = null;
    if (ended === "exit") {
      clearTyping();
      showOverlay("Thanks for diving!", "Play again");
    } else {
      showOverlay("Your game is open in another tab or device.", "Continue here");
    }
  };
}

document.getElementById("again").addEventListener("click", () => {
  retries = 0;
  connect();
});

// Phones cut the connection of pages in the background, sometimes without telling the page.
// So when the player returns, reconnect if it is gone or doesn't answer.
let lastMessage = 0;
function comeBack() {
  if (document.hidden) return;
  if (lost) {
    retries = 0;
    connect();
  } else if (socket && socket.readyState === WebSocket.OPEN) {
    const ws = socket;
    const asked = Date.now();
    ws.send(JSON.stringify({type: "ping"}));
    setTimeout(() => {
      if (socket === ws && lastMessage < asked && !document.hidden) connect();
    }, 2500);
  }
}
document.addEventListener("visibilitychange", comeBack);
addEventListener("pageshow", event => { if (event.persisted) comeBack(); });
addEventListener("online", comeBack);

term.onData(send);

// Touch controls --------------------------------------------------------------------------

const compose = document.getElementById("compose");
let boxed = false; // the text box lies on top of the game's answer box

// Send what changed in the box as typing and backspaces. Comparing whole values copes with
// autocorrect and predictive text, which replace words instead of sending keys.
let typed = "";
typing.addEventListener("input", () => {
  const now = typing.value;
  let same = 0;
  while (same < typed.length && same < now.length && typed[same] === now[same]) same++;
  // While disconnected keep `typed` as it is, so the next input sends what was missed
  if (!send(KEYS.backspace.repeat([...typed.slice(same)].length) + now.slice(same))) return;
  typed = now;
  if (!boxed) clearTyping(); // a key for the game, like r or q, not an answer
});

function clearTyping() {
  typing.value = "";
  typed = "";
}

// The open keyboard covers the home bar, so the page drops the room it keeps for it
typing.addEventListener("focus", () => { document.body.classList.add("keyboard"); relayout(); });
typing.addEventListener("blur", () => { document.body.classList.remove("keyboard"); relayout(); });

compose.addEventListener("submit", event => {
  event.preventDefault();
  // While boxed the answer stays until the game moves on, as it does in the game's own box
  if (send(KEYS.enter) && !boxed) clearTyping();
});

// The game's answer box: a +---+ border, a |   | row and another border at the bottom
function findBox() {
  const buffer = term.buffer.active;
  const line = y => buffer.getLine(buffer.viewportY + y)?.translateToString(true) ?? "";
  const top = term.rows - 4;
  if (top < 1) return null;
  const border = /\+-{3,}\+/.exec(line(top));
  if (!border || line(top + 2).indexOf(border[0]) !== border.index) return null;
  if (line(top + 1)[border.index] !== "|") return null;
  return {row: top, col: border.index, width: border[0].length};
}

function placeTyping() {
  const box = findBox();
  if (!!box !== boxed) clearTyping(); // a new question, or the game moved on
  boxed = !!box;
  compose.classList.toggle("boxed", boxed);
  if (!box) {
    compose.removeAttribute("style");
    return;
  }
  const cells = term.element.querySelector(".xterm-screen").getBoundingClientRect();
  const screen = document.getElementById("screen").getBoundingClientRect();
  const width = cells.width / term.cols;
  const height = cells.height / term.rows;
  Object.assign(compose.style, {
    left: cells.left - screen.left + box.col * width + "px",
    top: cells.top - screen.top + box.row * height + "px",
    width: box.width * width + "px",
    height: 3 * height + "px",
    right: "auto",
    bottom: "auto",
  });
}

if (touch) {
  let placing = 0;
  term.onRender(() => {
    cancelAnimationFrame(placing);
    placing = requestAnimationFrame(placeTyping);
  });
}

document.fonts?.ready.then(relayout);
connect();
