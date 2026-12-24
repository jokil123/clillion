// Connects xterm.js to the game running on the server, with touch controls for phones.
const touch = matchMedia("(pointer: coarse)").matches;
if (touch) document.body.classList.add("touch");

const KEYS = {
  enter: "\r", backspace: "\x7f",
  left: "\x1b[D", right: "\x1b[C", up: "\x1b[A", down: "\x1b[B",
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
  // Typing goes through the box below the terminal, which phone keyboards handle better
  term.textarea.setAttribute("inputmode", "none");
  term.textarea.readOnly = true;
  document.getElementById("terminal").addEventListener("click", () => typing.focus());
}

let socket = null;

function send(data) {
  if (socket && socket.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({type: "input", data}));
  }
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

async function connect() {
  overlay.hidden = true;
  term.reset();
  layout();
  let config;
  try {
    config = await (await fetch("/config", {cache: "no-store"})).json();
  } catch {
    showOverlay("Can't reach the server.", "Try again");
    return;
  }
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
  let finished = false;
  ws.onopen = () => {
    if (!touch) term.focus();
  };
  ws.onmessage = event => {
    if (typeof event.data === "string") {
      if (JSON.parse(event.data).type === "exit") finished = true;
    } else {
      term.write(new Uint8Array(event.data));
    }
  };
  ws.onclose = () => {
    if (socket !== ws) return;
    socket = null;
    if (finished) showOverlay("Thanks for diving!", "Play again");
    else showOverlay("The connection was lost.", "Reconnect");
  };
}

document.getElementById("again").addEventListener("click", connect);
term.onData(send);

// Touch controls --------------------------------------------------------------------------

// Send what changed in the box as typing and backspaces. Comparing whole values copes with
// autocorrect and predictive text, which replace words instead of sending keys.
let typed = "";
typing.addEventListener("input", () => {
  const now = typing.value;
  let same = 0;
  while (same < typed.length && same < now.length && typed[same] === now[same]) same++;
  send(KEYS.backspace.repeat([...typed.slice(same)].length) + now.slice(same));
  typed = now;
});

function clearTyping() {
  typing.value = "";
  typed = "";
}

document.getElementById("compose").addEventListener("submit", event => {
  event.preventDefault();
  send(KEYS.enter);
  clearTyping();
});

for (const button of document.querySelectorAll("#keys button")) {
  // pointerdown with preventDefault keeps the keyboard open while tapping keys
  button.addEventListener("pointerdown", event => {
    event.preventDefault();
    const key = button.dataset.key;
    send(KEYS[key] || key);
    if (key === "enter") clearTyping();
    else if (key === "backspace") typed = typing.value = [...typed].slice(0, -1).join("");
    else if (KEYS[key]) clearTyping(); // after moving the cursor the box no longer matches
    else typed = typing.value += key;
  });
  button.addEventListener("click", event => event.preventDefault());
}

document.fonts?.ready.then(relayout);
connect();
