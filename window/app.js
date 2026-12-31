// The panel's page. Lines of JSON come in through sky.event(…); what you do goes out through send(…).
// Everything shown is put in as text, never as HTML: names on the screen and replies are not to be trusted with more.
import * as shape from "./glow.js";
const $ = id => document.getElementById(id), body = document.body;
const send = message => window.webkit?.messageHandlers?.sky?.postMessage(message);
const python = (what, more = {}) => send({ do: what, ...more });
const app = (what, more = {}) => send({ app: what, ...more });

function el(tag, props = {}, ...inside) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name in node && name !== "list") node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...inside.filter(part => part != null));
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}
const upper = words => words.slice(0, 1).toUpperCase() + words.slice(1);
const small = () => body.classList.contains("small");
const seconds = s => s < 10 ? `${s.toFixed(1)} s` : s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;

// ---------------------------------------------------------------- what there is to know

const now = { listening: false, busy: false, speaking: false, waiting: 0, voice: false, up: false, ready: false, engine: "" };
let settings = { saved: [], autohide: true, voice: true }, past = [], permissions = null, turns = new Map(), current = null, view = "chat";
let there = true, opened = 0;  // is the window on the screen, and how often has it been
let saidSince = false, hideTimer = 0, alerts = new Map();

// ---------------------------------------------------------------- one request

function begin({ id, text }) {
  const list = $("turns");
  const steps = el("ol", { className: "steps" }), node = el("li", { className: "turn" }, el("p", { className: "asked", textContent: text }), steps);
  list.lastElementChild?.classList.add("before");  // (":not(:last-child)" in the style sheet: Safari's engine left 1 in 20 of them visible on a busy Mac)
  list.append(node);
  while (list.children.length > 60) list.firstChild.remove();
  current = { id, text, node, steps, t0: performance.now(), over: false, says: null };
  turns.set(id, current);
  saidSince = true;
  clearTimeout(hideTimer);
  body.classList.remove("fresh");
  drawExample();
  tick();
  follow(true);
}

// An answer is shown in a few words; a click shows all of it, another one the few words again.
function unfolds(answer, few, all) {
  const turnOver = () => { answer.textContent = answer.textContent === few ? all : few; };
  Object.assign(answer, { title: "Show all", tabIndex: 0, onclick: turnOver, onkeydown: event => { if (event.key === "Enter") turnOver(); } });
  answer.setAttribute("role", "button");
  answer.classList.add("cut");
}

function step(turn, kind, { at, who = "", text = "", tool = "" }) {
  const time = at ?? (performance.now() - turn.t0) / 1000;
  const what = el("p", { textContent: kind === "step" && who !== "instant" ? inWords(tool, text) : kind === "screen" ? "Read the screen" : upper(text) });
  const row = el("li", { className: `${kind === "step" ? who || "note" : kind}` }, el("time", { textContent: time.toFixed(time < 10 ? 2 : 1) }), what);
  turn.steps.lastElementChild?.classList.add("before");
  turn.steps.append(row);
  turn.last = row;
  follow();
  return row;
}

function inWords(tool, text) {
  if (tool === "look") return "Looks at the window";
  if (tool === "screenshot") return "Takes a picture of the screen";
  if (tool === "blender") return `Builds in Blender (${text})`;
  if (tool === "watch") return `Keeps watch: ${text}`;
  if (tool === "recall") return "Looks through your history";
  if (tool === "remember") return "Notes it down";
  return text === "that was all" ? "Done" : upper(text);
}

function end({ id, t, reply, short, seconds: took, ok, stopped }) {
  const turn = turns.get(id);
  if (!turn) return;
  turn.over = true;
  turn.node.classList.add("over");
  if (turn.says && (turn.says.textContent === reply || !reply)) turn.says.closest("li").remove();
  const said = reply || (stopped ? "Stopped." : turn.says?.textContent) || "";
  if (said) {
    const shown = short || said;
    const answer = el("p", { className: "reply" + (ok ? "" : " bad") + (shown.length > 170 || shown.includes("\n") ? " long" : ""), textContent: shown });
    if (shown !== said) unfolds(answer, shown, said);
    turn.node.append(answer);
  }
  const asks = ok && !stopped && /\?[\s"”')*]*(?!\s*(?:yes|no|yeah|it (?:is|was)|they)\b)(?:\s[^?]{1,140})?$/i.test(said.trim());  // (as asks_you in blackbird.py)
  if (asks) turn.node.append(el("div", { className: "answers" },
    el("button", { className: "main", textContent: "Yes", onclick: () => answer("Yes") }),
    el("button", { textContent: "No", onclick: () => answer("No") })));
  const took_ = turn.steps.children.length ? el("button", { className: "took", title: "Show the steps", "aria-expanded": "false", textContent: seconds(took), onclick: () => {
    took_.setAttribute("aria-expanded", turn.node.classList.toggle("open"));
  } }) : el("span", { className: "took", textContent: seconds(took) });
  turn.node.append(el("p", { className: "acts" }, el("button", { onclick: () => ask(turn.text, true) }, "Again"), took_,
    el("span", {}, el("button", { onclick: () => editSaved({ name: "", text: turn.text }) }, "Save"), said ? el("button", { onclick: () => app("copy", { text: said }) }, "Copy") : null, wrongButton(turn.t = t, turn.text))));
  if (current === turn) current = null;
  past.push({ t: t ?? Date.now() / 1000, text: turn.text, reply: said, short, seconds: took, ok, stopped });
  if (view === "history") drawPast();
  follow();
  if (ok && !asks) hideSoon();
}
function answer(text) { document.querySelectorAll(".answers").forEach(node => node.remove()); ask(text); }
function ask(text, again = false) { show("chat"); document.querySelectorAll(".answers").forEach(node => node.remove()); python("ask", { text, again }); }

// what went wrong: blackbird notices some of it (blackbird-notice.py), the rest you can say with this button
const SIGNS = { wrong: "You marked it wrong", again: "You said it again", corrected: "You corrected it", failed: "It could not do it", slow: "Slow each time" };
const signOf = t => { const sign = past.findLast(entry => entry.t === t)?.sign; return SIGNS[sign] ? sign : ""; };
function wrongButton(t, about) {
  const button = el("button", { className: "wrong", "aria-pressed": String(!!signOf(t)), title: "Blackbird got this wrong", onclick: () => python("wrong", { t, on: !signOf(t) }) },
    "Wrong", el("span", { className: "off", textContent: `: ${about}` }));
  button.dataset.t = t;
  return button;
}
function noticed({ t, sign }) {
  const entry = past.findLast(entry => entry.t === t);
  if (entry) entry.sign = sign;
  document.querySelectorAll("#turns .wrong").forEach(button => { if (+button.dataset.t === t) button.setAttribute("aria-pressed", String(!!signOf(t))); });
  if (view === "history") drawPast();
}

let stuck = true;
$("chat").addEventListener("scroll", () => { const c = $("chat"); stuck = c.scrollHeight - c.scrollTop - c.clientHeight < 40; });
function follow(force) {
  if (force) stuck = true;
  if (stuck) requestAnimationFrame(() => {
    const chat = $("chat"), last = $("turns").lastElementChild, read = last?.matches(".over:not(:has(.answers))");  // an answer is read from its beginning
    chat.scrollTop = read ? chat.scrollTop + last.getBoundingClientRect().top - chat.getBoundingClientRect().top - (small() ? 0 : 20) : chat.scrollHeight;
  });
}

function tick() {
  if (!current) return;
  const took = (performance.now() - current.t0) / 1000;
  drawStatus();
  setTimeout(tick, 100);
}

/** The small window goes away by itself a while after the work, unless you are at it. */
function hideSoon() {
  clearTimeout(hideTimer);
  if (!small() || !settings.autohide) return;
  hideTimer = setTimeout(() => {
    if (small() && !now.busy && !now.listening && !now.speaking && !body.matches(":hover") && !$("text").value && !alerts.has("permission")) app("hide");
    else if (!now.busy) hideSoon();
  }, 8000);
}

// ---------------------------------------------------------------- the top line, the text field, the microphone

function drawStatus() {
  const took = current ? (performance.now() - current.t0) / 1000 : 0, works = took < 2 ? "" : ` ${took < 60 ? `${Math.floor(took)} s` : seconds(took)}`;  // (short things need no clock)
  $("status").textContent = !now.up ? "Not running" : !now.ready ? "Starting" : now.listening && !now.voice ? "The microphone is starting" : now.listening ? (now.busy ? `Listening and working${works}` : "Listening")
    : now.busy ? `Working${works}${now.waiting ? `, ${now.waiting} waiting` : ""}` : now.speaking ? "Speaking" : body.classList.contains("fresh") ? (now.voice ? "Tap fn twice and talk" : "Type what to do") : "";
  body.classList.toggle("listening", now.listening);
  body.classList.toggle("busy", now.busy);
  $("mic").setAttribute("aria-pressed", now.listening);
  $("mic").setAttribute("aria-label", now.listening ? "Stop listening" : "Listen");
  $("mic").disabled = !now.voice;
  $("mic").title = now.voice ? (now.listening ? "Stop listening (fn twice)" : "Listen (fn twice)") : settings.voice ? "The microphone is not ready" : "The microphone is off in Settings";
  $("stop").hidden = !(now.busy || now.speaking);
  shape.be({ listening: now.listening && now.voice && !now.speaking, busy: now.busy || now.speaking });
}

const text = $("text");
let asked = 0, recall = -1;
text.addEventListener("input", () => {
  $("send").disabled = !text.value.trim();
  recall = -1;
  clearTimeout(hideTimer);
  asked += 1;
  if (text.value.trim()) python("preview", { n: asked, text: text.value }); else $("preview").hidden = true;
});
text.addEventListener("keydown", event => {
  const composing = event.isComposing || event.keyCode === 229;  // (Safari reports the end of an input method's word late)
  if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); if (!composing) $("composer").requestSubmit(); }
  else if ((event.key === "ArrowUp" || event.key === "ArrowDown") && !composing && (recall >= 0 || !text.value)) {
    const said = [...new Set(past.map(entry => entry.text).reverse())];
    recall = Math.max(-1, Math.min(said.length - 1, recall + (event.key === "ArrowUp" ? 1 : -1)));
    text.value = said[recall] ?? "";
    $("send").disabled = !text.value;
    event.preventDefault();
  }
});
$("composer").addEventListener("submit", event => {
  event.preventDefault();
  if (!text.value.trim()) return;
  ask(text.value);
  text.value = "";
  $("preview").hidden = true;
  $("send").disabled = true;
  recall = -1;
  asked += 1;
});
$("mic").onclick = () => python("listen", { on: !now.listening });
$("stop").onclick = () => python("stop");
$("new").onclick = () => python("new");
$("hide").onclick = () => app("hide");
$("size").onclick = () => app("full", { on: small() });
// where nothing is, you can take hold of the window
document.querySelector("main").addEventListener("mousedown", event => { if (event.target.matches("main, main > :not(button), nav, #tools, #turns")) app("drag"); });
$("bar").addEventListener("dblclick", event => { if (!event.target.closest("button")) app("full", { on: small() }); });
for (const kind of ["pointermove", "keydown"]) addEventListener(kind, shape.wake, { passive: true });
addEventListener("keydown", event => {
  if (event.key !== "Escape" || event.isComposing || event.keyCode === 229) return;
  if (now.busy) python("stop");
  else if (text.value) { text.value = ""; text.dispatchEvent(new Event("input")); }
  else if (!small() && view !== "chat") show("chat");
  else app("hide");
});

function preview({ n, steps, rest, who, saved }) {
  if (n !== asked || !text.value.trim()) return;
  const line = $("preview"), then = rest.length ? `${who} works out the rest` : "";
  line.className = steps.length && !saved ? "instant" : "";
  line.textContent = saved ? `Saved: ${steps.join(", then ")}` : steps.length ? `At once: ${steps.join(", then ")}${then ? `. ${then}` : ""}` : `${who} works this out`;
  line.hidden = false;
}

// ---------------------------------------------------------------- alerts: what needs you

function alertWith(key, message, button, action, once = false) {
  if (message) alerts.set(key, { message, button, action, once }); else alerts.delete(key);
  $("alerts").replaceChildren(...[...alerts].map(([name, entry]) => el("div", { className: "alert" }, el("p", { textContent: entry.message }),
    el("p", { className: "words" }, entry.button ? el("button", { className: "main", textContent: entry.button, onclick: () => { entry.action(); if (entry.once) alertWith(name); } }) : null,
    el("button", { textContent: "Dismiss", onclick: () => alertWith(name) })))));
}

/** macOS keeps an answer given to an older build of the app, and that switch looks on without working. So Python takes the old
    entry out first (ask_again), then the app asks. */
let askingAgain = 0;
function allow(what) {
  clearTimeout(askingAgain);
  if (what === "microphone") return app("allow", { what });
  python("ask_again", { what });
  askingAgain = setTimeout(() => app("allow", { what }), 2500);  // blackbird is not running
}

const NEEDED = [["accessibility", "Accessibility", "To click, type and read what is in a window. Since macOS 27.3 it is called System & App Protection Override."],
  ["screen", "Screen & System Audio Recording", "To see pictures and changes on the screen."],
  ["microphone", "Microphone", "To hear you. What you say is turned into text on this Mac."]];
function drawPermissions() {
  if (!permissions) return;
  const missing = NEEDED.filter(([key]) => !permissions[key]);
  $("permissions").replaceChildren(...missing.map(([key, name, why]) => el("li", {}, el("strong", { textContent: name }), el("small", { textContent: why }),  // (what is allowed needs no word)
    el("p", { className: "words" }, el("button", { className: "main", textContent: "Allow", "aria-label": `Allow ${name}`, onclick: () => allow(key) })))));
  $("setup-count").textContent = missing.length;
  $("setup-count").hidden = !missing.length;
  $("login").checked = !!permissions.login;
  const first = missing.find(([key]) => key === "accessibility") ?? missing.find(([key]) => key === "screen");
  alertWith("permission", !first ? "" : `${first[0] === "accessibility" ? "Blackbird can’t click or type yet" : "Blackbird can’t see the screen yet"}, because macOS has not allowed it. Press Fix, then switch on Blackbird in the list that opens, even if you did that before.`,
    "Fix", () => allow(first[0]));
}

// ---------------------------------------------------------------- a newer version

let updating = false;
function drawUpdate({ version, new: news, doing, note }) {
  const works = !!doing && doing !== "looking", update = () => python("update");
  $("update").hidden = !works && !news.length;
  $("update").disabled = works;
  $("update").textContent = works ? "Updating" : "Update";
  const good = /^Up/.test(note);  // "Up to date", "Updated"; anything else is why it did not work
  if (doing === "repairing") { updating = true; return; }  // a repair is put in or taken back: said only when that does not work
  $("version").replaceChildren(el("li", {}, el("strong", { textContent: "Version" }),
    el("small", { textContent: note && !good ? note : news.length ? `New: ${news.join(", ")}` : [version, note.toLowerCase()].filter(Boolean).join(", ") }),
    el("p", { className: "words" }, el("button", { disabled: !!doing, className: news.length ? "main" : "", textContent: works ? "Updating" : doing ? "Looking" : news.length ? "Update" : "Check",
      onclick: news.length ? update : () => python("look_for_update") }))));
  if (updating && !works) alertWith("update", good ? "" : note);
  updating = works;
  if (doing === "restarting") { app("restart"); setTimeout(() => location.reload(), 60); }  // Python and this page, both new
  if (doing === "reopening") app("quit");  // the app itself is new, too: Python opens it again
}
$("update").onclick = () => python("update");

// ---------------------------------------------------------------- repairing itself (blackbird-repair.py)

let repair = { doing: "", note: "", ready: null, faults: 0, done: [], week: "", worse: "" };
const mend = (what, id) => python(what ? `repair_${what}` : "repair", { id });
/** Among what went wrong: the repair that waits for you, the round under way, what is in place, and how the week went. */
function drawRepair() {
  const { doing, note, ready, faults, done, week } = repair, rows = [];
  const row = (what, more, ...buttons) => rows.push(el("li", {}, el("strong", { textContent: what }), more ? el("small", { textContent: more }) : null, buttons.length ? el("p", { className: "words" }, ...buttons) : null));
  const button = (text, what, id, main = false) => el("button", { textContent: text, className: main ? "main" : "", onclick: event => { event.target.disabled = true; mend(what, id); } });
  if (ready) row(ready.what, `Passed ${ready.tests.toLocaleString()} tests and your last ${ready.requests.toLocaleString()} requests`, button("Install", "install", ready.id, true), button("Not now", "drop"));
  if (doing) row("Repairing", doing, button("Stop", "stop"));
  if (onlyWrong() && !doing && !ready && (faults || note)) row("Repair what went wrong", note || "Opus looks for the cause. Takes some minutes and some of your Claude plan.", ...(faults ? [button("Repair", "")] : []));
  if (onlyWrong()) {
    for (const { id, what, t } of [...done].reverse()) row(what, `Repaired on ${new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "long" })}`, button("Take back", "back", id));
    if (week) rows.push(el("li", {}, el("small", { textContent: week })));
  }
  $("repairs").replaceChildren(...rows);
  alertWith("repair");  // (it stands here)
  $("repairs").hidden = !rows.length;
}
function repairs(event) {
  repair = event;
  if (view === "history") drawPast();
  alertWith("repair", event.ready && view !== "history" ? `Repaired: ${event.ready.what}` : "", "Install", () => mend("install", event.ready.id), true);
  const last = event.done.find(({ id }) => id === event.worse);
  alertWith("worse", last ? `More goes wrong since this repair: ${last.what}` : "", "Take back", () => mend("back", last.id), true);
}

/** What holds Blackbird back on this Mac: one line, and below it only what is wrong. */
function drawCheck({ line, wrong, getting, got }) {
  $("check").replaceChildren(el("li", {}, el("strong", { textContent: "This Mac" }), el("small", { textContent: upper(line) })),
    ...wrong.map(({ id, name, text, button }) => el("li", {}, el("strong", { textContent: name }), el("small", { textContent: id === "hearing" && got && got !== "done" ? got : text }),
      button ? el("p", { className: "words" }, el("button", { className: "main", disabled: id === "hearing" && !!getting, textContent: id === "hearing" && getting || button, "aria-label": `${button}: ${name}`,
        onclick: () => python("fix", { what: id }) })) : null)));
  if (got === "done") alertWith("restart", "Restart blackbird to hear better.", "Restart", () => app("restart"), true);
}

// ---------------------------------------------------------------- the other views

function show(name) {
  view = body.dataset.view = name;
  for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== name;
  for (const button of document.querySelectorAll("nav button")) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  }
  if (name === "history") drawPast();
  if (name === "settings") python("check");
  if (name === "chat") follow(true);
  drawWatching();
  shape.wake();
}

/** The one color in the window is that of the shape. */
function drawColor() {
  const color = settings.glow_color ?? "mist", [bright, middle] = shape.tone(color, true), [deep] = shape.tone(color, false);
  document.documentElement.style.setProperty("--tone", `light-dark(${deep}, ${bright})`);
  document.documentElement.style.setProperty("--fill", `light-dark(${deep}, ${middle})`);
}
document.querySelectorAll(".dyes input").forEach(choice => { choice.nextElementSibling.style.background = shape.dye(choice.value); });
document.querySelectorAll("#glow [type=radio]").forEach(choice => choice.addEventListener("change", () => {
  python("set", { name: choice.name, value: choice.value });
  if (choice.name === "glow_motion") shape.pretend();
}));
document.querySelector("nav").addEventListener("click", event => { const button = event.target.closest("button"); if (button) show(button.dataset.view); });

const EXAMPLES = ["play lofi music on YouTube", "tell me when the download finishes", "Safari on the left, Notes on the right", "draw a snowman in Blender"];
function drawExample() { text.placeholder = small() || !body.classList.contains("fresh") ? "Or type here" : `Or type: ${EXAMPLES[opened % EXAMPLES.length]}`; }  // another one each time

let editing = -1;
function editSaved(entry, at = -1) {
  if (small()) app("full", { on: true });
  show("saved");
  editing = at;
  const form = $("saved-form");
  form.hidden = false;
  form.elements.name.value = entry.name;
  form.elements.text.value = entry.text;
  form.elements.name.focus();
}
$("add-saved").onclick = () => editSaved({ name: "", text: "" });
$("cancel-saved").onclick = () => { $("saved-form").hidden = true; };
$("saved-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.target, entry = { name: form.elements.name.value.trim(), text: form.elements.text.value.trim() };
  if (!entry.text) return form.elements.text.focus();
  const list = [...settings.saved];
  if (editing >= 0) list[editing] = entry; else list.push(entry);
  python("saved", { list });
  form.hidden = true;
});
function drawSaved() {
  $("saved-list").replaceChildren(...settings.saved.map((entry, at) => el("li", {},
    el("strong", { textContent: entry.name }), entry.text !== entry.name ? el("small", { textContent: entry.text.split("\n").join(", ") }) : null,
    el("p", { className: "acts" }, el("button", { textContent: "Run", "aria-label": `Run ${entry.name}`, onclick: () => ask(entry.name) }),
      el("button", { textContent: "Edit", "aria-label": `Edit ${entry.name}`, onclick: () => editSaved(entry, at) }),
      el("button", { textContent: "Delete", "aria-label": `Delete ${entry.name}`, onclick: () => python("saved", { list: settings.saved.filter((_, i) => i !== at) }) })))));
  if (!settings.saved.length) $("saved-list").append(el("li", { className: "none", textContent: "Give a request a name. Then say the name to run it." }));
}

/** What you told it to remember and what it learned by itself, the newest first. The second line says where it is from. */
function drawNotes(list) {
  const rows = [...document.querySelectorAll("#notes button")], had = rows.indexOf(document.activeElement);
  $("notes").replaceChildren(...list.toReversed().map(note => el("li", {},
    el("strong", { textContent: note.text }), note.place ? el("small", { textContent: note.place }) : null,
    el("p", { className: "acts" }, el("button", { textContent: "Forget", "aria-label": `Forget: ${note.text}`, onclick: () => python("unnote", { t: note.t }) })))));
  if (!list.length) $("notes").append(el("li", { className: "none", textContent: "Say “remember that …” and I keep it here. What I learn by myself comes here, too." }));
  if (had >= 0) (document.querySelectorAll("#notes button")[Math.min(had, list.length - 1)] ?? $("l-notes")).focus();  // (the row you were on is gone)
}

let watches = 0;
/** The word is there only while something is watched. */
function drawWatching() { document.querySelector("[data-view=watching]:not(body)").hidden = !watches && view !== "watching"; }
function drawWatches(list) {
  $("watch-count").textContent = list.length || "";
  watches = list.length;
  drawWatching();
  $("watch-list").replaceChildren(...list.map(watch => el("li", {},
    el("strong", { textContent: upper(watch.text) }), el("small", { textContent: `until ${new Date(watch.until * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` }),
    el("p", { className: "words" }, el("button", { textContent: watch.timer ? "Cancel" : "Stop", onclick: () => python("unwatch", { id: watch.id }) })))));
  if (!list.length) $("watch-list").append(el("li", { className: "none", textContent: "Not watching anything now." }));
}

let sums = {}, found = { text: "", list: [] };  // each day in a sentence; what the whole history has for a search (the list here is only its end)
let looking = 0;
$("find").addEventListener("input", () => {
  drawPast();
  clearTimeout(looking);
  const text = $("find").value.trim();
  if (text.length > 1) looking = setTimeout(() => python("find", { text }), 120);
});
const dayName = time => { const d = new Date(time), two = n => String(n).padStart(2, "0"); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`; };
$("only").onclick = () => { $("only").setAttribute("aria-pressed", String(!onlyWrong())); drawPast(); };
const onlyWrong = () => $("only").getAttribute("aria-pressed") === "true";
function drawPast() {
  const went = past.filter(entry => SIGNS[entry.sign]).length, focus = document.activeElement?.dataset?.t;
  const mended = repair.done.length || repair.doing || repair.ready;
  if (!went && !mended) $("only").setAttribute("aria-pressed", "false");
  $("only-label").hidden = !went && !mended;
  drawRepair();
  $("only").textContent = `What went wrong ${went}`;
  const wanted = $("find").value.trim().toLowerCase(), days = new Map();
  const here = new Set(past.map(entry => entry.t)), older = wanted && found.text.toLowerCase() === wanted ? found.list.filter(entry => !here.has(entry.t)) : [];
  for (const entry of [...older, ...past].reverse()) {
    if (onlyWrong() && !SIGNS[entry.sign]) continue;
    if (wanted && !`${entry.text} ${entry.reply}`.toLowerCase().includes(wanted)) continue;
    const day = new Date(entry.t * 1000).toDateString();
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(entry);
  }
  const today = new Date().toDateString(), yesterday = new Date(Date.now() - 864e5).toDateString();
  $("past").replaceChildren(...[...days].flatMap(([day, entries]) => [
    el("h2", { textContent: day === today ? "Today" : day === yesterday ? "Yesterday" : new Date(day).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }) }),
    sums[dayName(entries[0].t * 1000)] ? el("p", { className: "sum", textContent: sums[dayName(entries[0].t * 1000)] }) : null,
    el("ul", { className: "rows", role: "list" }, ...entries.map(entry => el("li", {},
      el("strong", { textContent: entry.text }), entry.reply ? el("small", { textContent: entry.short || entry.reply }) : null,
      SIGNS[entry.sign] ? el("small", { className: "sign", textContent: SIGNS[entry.sign] }) : null,
      el("time", { textContent: entry.stopped ? "stopped" : new Date(entry.t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) }),
      el("p", { className: "acts" }, entry.hidden ? null : el("button", { textContent: "Again", "aria-label": `Run again: ${entry.text}`, onclick: () => ask(entry.text, true) }),  // (hidden: a password in it was not written down)
        entry.hidden ? null : el("button", { textContent: "Save", "aria-label": `Save: ${entry.text}`, onclick: () => editSaved({ name: "", text: entry.text }) }), wrongButton(entry.t, entry.text)))))]).filter(Boolean));
  if (focus) document.querySelector(`#past .wrong[data-t="${CSS.escape(focus)}"]`)?.focus();
  $("find-label").hidden = past.length < 8 && !wanted;
  $("forget").hidden = !past.length;
  if (!days.size) $("past").replaceChildren(el("p", { className: "none", textContent: wanted ? "Nothing found." : "What you ask for is kept here, only on this Mac." }));
}
let sure = 0;
$("forget").onclick = event => {  // asks once more, in the button itself
  if (Date.now() - sure < 4000) { python("forget"); event.target.textContent = "Clear history"; sure = 0; return; }
  sure = Date.now();
  event.target.textContent = "Clear all of it?";
  setTimeout(() => { event.target.textContent = "Clear history"; }, 4000);
};

document.querySelectorAll("[data-set]").forEach(box => box.addEventListener("change", () => {
  python("set", { name: box.dataset.set, value: box.checked });
  if ("restart" in box.dataset) alertWith("restart", "Restart blackbird to use this change.", "Restart", () => app("restart"), true);
}));
$("login").addEventListener("change", event => app("login", { on: event.target.checked }));
$("words").addEventListener("change", () => {
  python("words", { text: $("words").value });
  alertWith("restart", "Restart blackbird to use the new names.", "Restart", () => app("restart"), true);
});
$("restart").onclick = () => app("restart");
$("quit").onclick = () => app("quit");

// ---------------------------------------------------------------- what comes in

const on = {
  begin, end, preview,
  step: event => turnOf(event, turn => { step(turn, "step", event); }),
  screen: event => turnOf(event, turn => step(turn, "screen", event)),
  says: event => turnOf(event, turn => { turn.says = step(turn, "says", event).querySelector("p"); }),
  note: event => turnOf(event, turn => step(turn, "note", event), () => alertWith("note", event.text)),
  answer: () => {},
  stopped: event => turnOf(event, turn => step(turn, "note", { text: "Stopped" })),
  error: event => turnOf(event, turn => { step(turn, "note", event).querySelector("p").className = "why"; }, () => alertWith("note", event.text)),
  result: event => turnOf(event, turn => {
    const place = turn.last?.querySelector("p");
    if (!place) return;
    if (event.front) place.append(el("small", { textContent: event.front }));
    if (event.why) place.append(el("small", { className: event.ask ? "ask" : "why", textContent: upper(event.why) }));
    follow();
  }),
  signed_out: () => alertWith("claude", "Claude is signed out, so only instant commands work.", "Sign in", () => app("claude"), true),
  state: event => {
    const listened = now.listening;
    Object.assign(now, event);
    if (event.listening && !listened) { saidSince = false; clearTimeout(hideTimer); }
    if (!event.listening && listened) {
      $("hearing").hidden = true;
      if (now.quiet) { /* the window is there because you opened it, not because you talked */ }
      else if (small() && !saidSince && !now.busy) app("hide");  // on and off again without a word: you were only looking
      else if (!now.busy) hideSoon();
    }
    drawStatus();
  },
  level: event => shape.hear(event.voice ?? 0),
  hearing: event => { $("hearing").textContent = event.text; $("hearing").hidden = !event.text; if (event.text) saidSince = true; },
  settings: event => {
    settings = event;
    document.querySelectorAll("[data-set]").forEach(box => { box.checked = !!settings[box.dataset.set]; });
    document.querySelectorAll("#glow [type=radio]").forEach(choice => { choice.checked = settings[choice.name] === choice.value; });
    $("place").disabled = !settings.glow;
    shape.be({ shape: settings.glow_shape ?? "veil", color: settings.glow_color ?? "mist", motion: settings.glow_motion ?? "lively" });
    drawColor();
    drawSaved();
    drawStatus();
  },
  noticed,
  days: event => { sums = event.days; if (view === "history") drawPast(); },
  notes: event => drawNotes(event.list),
  found: event => { found = event; if (view === "history") drawPast(); },
  history: event => { past = event.list; if (view === "history") drawPast(); },
  update: drawUpdate,
  repair: repairs,
  check: drawCheck,
  words: event => { $("words").value = event.text.trimEnd(); },
  watches: event => drawWatches(event.list),
  permissions: event => { permissions = event; drawPermissions(); },
  blocked: () => { clearTimeout(hideTimer); drawPermissions(); },  // also when you had dismissed the alert
  ask_again: event => { clearTimeout(askingAgain); app("allow", { what: event.what }); },
  ready: () => { now.ready = now.up = true; alertWith("backend"); drawStatus(); },
  backend: event => {
    now.up = event.up;
    now.ready = false;
    Object.assign(now, { busy: false, listening: false, speaking: false, waiting: 0 });
    if (current) { current.over = true; current = null; }
    alertWith("backend", event.up ? "" : `Blackbird stopped: ${event.why}`, "Restart", () => app("restart"), true);
    drawStatus();
  },
  renewed: () => { $("turns").replaceChildren(); turns.clear(); body.classList.add("fresh"); drawExample(); drawStatus(); shape.wake(); },
  no_voice: event => alertWith("voice", `No voice: ${event.text}. Typing still works.`),
  problem: event => alertWith("problem", event.text),
  mode: event => {
    body.classList.toggle("small", !event.full);
    const name = event.full ? "Smaller window" : "Larger window";
    $("size").title = name;
    $("size").setAttribute("aria-label", name);
    $("size").firstElementChild.replaceWith(icon(event.full ? "shrink" : "grow"));
    if (!event.full) show("chat");
    drawExample();
    drawStatus();
    shape.wake();
    follow(true);
  },
  shown: event => {
    if (event.on && !there) { opened += 1; drawExample(); }
    there = event.on;
    shape.be({ on: there });
    clearTimeout(hideTimer);
    if (event.on && event.keys) text.focus();
  },
  keys: () => {},
  view: event => show(event.name),
};
function turnOf(event, then, otherwise) {
  const turn = turns.get(event.turn);
  if (turn && !turn.over) then(turn); else otherwise?.();
}
window.sky = { event: message => { try { on[message.kind]?.(message); } catch (error) { console.error(message.kind, error); } } };

new ResizeObserver(() => { if (small()) app("height", { value: document.querySelector("main").getBoundingClientRect().height }); }).observe(document.querySelector("main"));
drawNotes([]);
shape.begin($("shape"), $("mic"));
drawColor();
drawExample();
drawStatus();
drawSaved();
drawWatches([]);
app("ready");
python("hello");
