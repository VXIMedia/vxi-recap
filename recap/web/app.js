// VXI Recap: Producer screen
const $ = (s) => document.querySelector(s);
const video = $("#video");
let state = null;
let selected = null;      // moment key
let stopAt = null;        // stop playback at the end of the clip
let pollTimer = null;

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function fmt(t) {
  if (t == null) return "–";
  t = Math.max(0, t);
  const h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = Math.floor(t % 60);
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0");
}

function visible() {
  if (!state) return [];
  const all = $("#showAll").checked;
  return state.moments.filter((m) => all || m.keep || m.score >= state.keep_threshold);
}

function current() {
  return state && state.moments.find((m) => m.key === selected);
}

function render() {
  const g = state.game;
  $("#scoreline").textContent = g
    ? `${g.away} ${g.away_score}  –  ${g.home} ${g.home_score}${g.final ? "  ·  Final" : state.live ? "  ·  Live" : ""}`
    : "No game loaded";
  $("#syncBanner").classList.toggle("hidden", state.synced);

  const kept = state.moments.filter((m) => m.keep);
  const secs = kept.reduce((a, m) => a + (m.video_out != null ? m.video_out - m.video_in - (m.skip ? m.skip[1] - m.skip[0] : 0) : 0), 0);
  $("#styleSel").value = state.style;
  $("#lengthSel").value = String(Math.round(state.target_seconds));
  $("#lengthSel").classList.toggle("hidden", state.style !== "highlights");
  const over = state.style === "highlights" && state.target_seconds > 0 && secs > state.target_seconds + 5;
  $("#counts").textContent = `${kept.length} clips kept · ${fmt(secs)} of video` +
    (state.style === "highlights" && state.target_seconds > 0 ? ` (target ${fmt(state.target_seconds)}${over ? ", over" : ""})` : "") +
    (state.style === "highlights" && !(state.target_seconds > 0) ? " (auto length)" : "") +
    (state.start_from_file ? " · lined up from the recording's time stamp (use Sync to fine-tune)" : "") +
    (state.refresh_error ? ` · ⚠ couldn't update plays: ${state.refresh_error}` : "");

  const list = $("#list");
  list.innerHTML = "";
  let lastInning = null;
  for (const m of visible()) {
    if (m.play.inning !== lastInning) {
      lastInning = m.play.inning;
      const h = document.createElement("div");
      h.className = "inning";
      h.textContent = m.inning_label;
      list.appendChild(h);
    }
    const el = document.createElement("div");
    el.className = "play" + (m.keep ? " kept" : "") + (m.key === selected ? " selected" : "");
    el.dataset.key = m.key;
    const pct = Math.round(Math.abs(m.swing) * 100);
    const why = [...m.reasons.filter((r) => r !== m.play.event), pct >= 3 ? `${pct}% swing` : ""].filter(Boolean).join(" · ");
    el.innerHTML = `
      <div class="title"><span class="half">${m.play.half === "top" ? "▲" : "▼"}</span></div>
      <div class="badge">${m.star ? "★ " : ""}${m.replay_on ? "⟲ " : ""}${m.keep ? (m.must ? "MUST" : "KEEP") : "drop"}</div>
      <div class="sub"></div>`;
    el.querySelector(".title").append(`${m.play.event} · ${m.play.batter}`);
    el.querySelector(".sub").textContent =
      `${state.game.away} ${m.play.away_score}–${m.play.home_score} ${state.game.home}` +
      (why ? ` · ${why}` : "") + ` · ${fmt(m.video_in)}`;
    el.onclick = () => select(m.key, true);
    list.appendChild(el);
  }
  renderSelected();
}

function renderSelected() {
  const m = current();
  $("#nowPlaying").textContent = m
    ? `${m.inning_label} · ${m.play.description}  (${fmt(m.video_in)} → ${fmt(m.video_out)}, ${Math.round((m.video_out ?? 0) - (m.video_in ?? 0))}s)`
    : "Pick a play on the left.";
  for (const b of document.querySelectorAll(".controls button")) b.disabled = !m;
  $("#replayBtn").textContent = m && m.replay_on ? "✓ Replay" : "+ Replay";
  $("#starBtn").textContent = m && m.star ? "★ Starred" : "☆ Star";
}

function select(key, play) {
  selected = key;
  document.querySelectorAll(".play").forEach((el) => el.classList.toggle("selected", el.dataset.key === key));
  const el = document.querySelector(`.play[data-key="${key}"]`);
  if (el) el.scrollIntoView({ block: "nearest" });
  renderSelected();
  if (play) playClip();
}

function playClip() {
  const m = current();
  if (!m || m.video_in == null) return;
  video.currentTime = m.video_in;
  stopAt = m.video_out;
  video.play().catch(() => {});
}

video.addEventListener("timeupdate", () => {
  if (stopAt != null && video.currentTime >= stopAt) { video.pause(); stopAt = null; }
});
video.addEventListener("seeking", () => {
  const m = current();
  if (m && (video.currentTime < m.video_in - 1 || video.currentTime > m.video_out + 1)) stopAt = null;
});

async function decide(changes) {
  const m = current();
  if (!m) return;
  apply(await api("/api/decide", { key: m.key, ...changes }));
}

function move(dir) {
  const v = visible();
  if (!v.length) return;
  let i = v.findIndex((m) => m.key === selected);
  i = i < 0 ? 0 : Math.min(v.length - 1, Math.max(0, i + dir));
  select(v[i].key, true);
}

document.querySelectorAll("[data-trim]").forEach((b) => {
  b.onclick = async () => {
    const m = current();
    const field = b.dataset.trim === "in" ? "trim_in" : "trim_out";
    await decide({ [field]: (m[field] || 0) + Number(b.dataset.d) });
    const n = current();
    if (field === "trim_in") playClip();
    else { video.currentTime = Math.max(n.video_in, n.video_out - 4); stopAt = n.video_out; video.play().catch(() => {}); }
  };
});
$("#keepBtn").onclick = () => decide({ keep: true });
$("#replayBtn").onclick = () => { const m = current(); if (m) decide({ replay_on: !m.replay_on }); };
$("#starBtn").onclick = () => { const m = current(); if (m) decide({ star: !m.star }); };
$("#dropBtn").onclick = () => decide({ keep: false });
$("#playClip").onclick = playClip;
$("#showAll").onchange = render;
$("#syncBtn").onclick = async () => {
  const m = current();
  if (!m) return;
  apply(await api("/api/sync", { key: m.key, video_time: video.currentTime }));
};
$("#refreshBtn").onclick = async () => {
  try { apply(await api("/api/refresh", {})); } catch (e) { alertBox(e.message); }
};

document.addEventListener("keydown", (e) => {
  if (!state || state.mode !== "game") return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
  if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
  else if (e.key === "k" || e.key === "K") decide({ keep: true });
  else if (e.key === "d" || e.key === "D") decide({ keep: false });
  else if (e.key === "s" || e.key === "S") { const m = current(); if (m) decide({ star: !m.star }); }
  else if (e.key === " " && e.target === document.body) { e.preventDefault(); video.paused ? playClip() : video.pause(); }
});

function alertBox(msg) {
  $("#exportStatus").textContent = "⚠ " + msg;
}

// ----- commentator sheet -----
$("#rundownBtn").onclick = async () => {
  let j;
  try { j = await api("/api/rundown", {}); } catch (err) { $("#exportStatus").textContent = "⚠ " + err.message; return; }
  if (j && j.url) window.open(j.url + "?t=" + Date.now(), "_blank");
};

// ----- export -----
$("#exportBtn").onclick = async () => {
  await api("/api/export", {});
  watchExport();
};

async function watchExport() {
  const j = await api("/api/export");
  if (!state || state.mode !== "game") return;
  $("#exportBtn").disabled = j.running;
  $("#exportLog").textContent = j.log.join("\n");
  if (j.running) {
    $("#exportStatus").textContent = `Building… ${Math.round(j.elapsed)}s`;
    setTimeout(watchExport, 1000);
    return;
  }
  if (j.error) { $("#exportStatus").textContent = "⚠ " + j.error; return; }
  if (j.result) {
    $("#exportStatus").innerHTML = `Done in ${Math.round(j.elapsed)}s. <a href="#" id="openOut">Open the output folder</a>` +
      (j.result.rundown ? ` · <a href="/output/rundown.html" target="_blank">Commentator sheet</a>` : "");
    $("#openOut").onclick = (e) => { e.preventDefault(); api("/api/reveal", { path: j.result.full }); };
    const files = [j.result.full, ...j.result.innings];
    $("#outputs").innerHTML = "";
    for (const f of files) {
      const name = f.split(/[\\/]/).pop();
      const a = document.createElement("a");
      a.href = "/output/" + encodeURIComponent(name);
      a.target = "_blank";
      a.textContent = name === files[0].split(/[\\/]/).pop() ? "▶ " + name : name;
      $("#outputs").appendChild(a);
    }
  }
}

// ----- screens -----
let currentFolder = null;

function show(mode) {
  $("#home").classList.toggle("hidden", mode !== "home");
  $("#workspace").classList.toggle("hidden", mode !== "game");
  $("#backBtn").classList.toggle("hidden", mode !== "game");
  document.querySelectorAll(".game-only").forEach((el) => el.classList.toggle("hidden", mode !== "game"));
}

function apply(newState) {
  state = newState;
  if (state.mode === "home") {
    show("home");
    currentFolder = null;
    video.removeAttribute("src");
    video.load();
    $("#scoreline").textContent = "";
    renderHome();
    return;
  }
  show("game");
  if (currentFolder !== state.folder) {
    currentFolder = state.folder;
    selected = null;
    video.src = "/video?f=" + encodeURIComponent(state.folder);
    $("#outputs").innerHTML = "";
    $("#exportLog").textContent = "";
    $("#exportStatus").textContent = "";
  }
  render();
}

function renderHome() {
  const r = $("#recent");
  r.innerHTML = "";
  if (!state.games.length) r.innerHTML = '<div class="empty">No games yet. Start one on the left.</div>';
  for (const g of state.games) {
    const el = document.createElement("div");
    el.className = "recent";
    el.innerHTML = "<div></div><small></small>";
    el.firstChild.textContent = g.title;
    el.lastChild.textContent = `Last worked on ${g.modified.replace("T", " ")}` + (g.has_output ? " · recap built" : "");
    el.onclick = async () => {
      try { apply(await api("/api/open", { folder: g.folder })); } catch (e) { $("#newError").textContent = e.message; }
    };
    r.appendChild(el);
  }
  $("#libraryPath").textContent = "Games are saved in " + state.library;
}

let source = "list";
let pickedGame = null;
document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    source = t.dataset.src;
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    $("#srcList").classList.toggle("hidden", source !== "list");
    $("#srcFile").classList.toggle("hidden", source !== "file");
  };
});
document.querySelectorAll("[data-pick]").forEach((b) => {
  b.onclick = async () => {
    const kind = b.dataset.pick;
    b.disabled = true;
    try {
      const { path } = await api("/api/pick", { kind });
      if (path) {
        (kind === "json" ? $("#nFeed") : $("#nVideo")).value = path;
        if (kind === "video" && !$("#nTitle").value) $("#nTitle").placeholder = path.split(/[\\/]/).pop();
      }
    } catch (e) { $("#newError").textContent = "Couldn't open the file picker. Paste the file path instead."; }
    b.disabled = false;
  };
});

$("#nDate").value = new Date(Date.now() - 864e5).toISOString().slice(0, 10);
$("#loadGames").onclick = async () => {
  const list = $("#gameList");
  list.innerHTML = '<div class="empty">Loading…</div>';
  try {
    const r = await fetch(`/api/schedule?date=${$("#nDate").value}&sports=${$("#nLevel").value}`);
    const j = await r.json();
    if (!r.ok) throw new Error(j.error);
    list.innerHTML = j.games.length ? "" : '<div class="empty">No games that day.</div>';
    for (const g of j.games) {
      const el = document.createElement("div");
      el.className = "game";
      const when = g.time ? new Date(g.time).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
      el.innerHTML = "<span></span><small></small>";
      el.firstChild.textContent = `${g.away} @ ${g.home}`;
      el.lastChild.textContent = `${when} · ${g.status}`;
      el.onclick = () => {
        pickedGame = g;
        list.querySelectorAll(".game").forEach((x) => x.classList.toggle("selected", x === el));
        const d = new Date($("#nDate").value + "T12:00:00");
        $("#nTitle").value = `${g.away} @ ${g.home}, ${d.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}`;
      };
      list.appendChild(el);
    }
  } catch (e) { list.innerHTML = ""; $("#newError").textContent = e.message; }
};

$("#createBtn").onclick = async () => {
  $("#newError").textContent = "";
  const body = {
    video: $("#nVideo").value,
    title: $("#nTitle").value || $("#nTitle").placeholder.replace(/^Filled in.*/, ""),
    recording_start: $("#nStart").value.trim(),
    container: $("#nContainer").value,
  };
  if (source === "list") {
    if (!pickedGame) { $("#newError").textContent = "Pick the game from the list (press Show games)."; return; }
    body.game_pk = pickedGame.game_pk;
  } else body.feed_file = $("#nFeed").value;
  $("#createBtn").disabled = true;
  $("#createBtn").textContent = "Reading the game…";
  try { apply(await api("/api/new", body)); }
  catch (e) { $("#newError").textContent = e.message; }
  $("#createBtn").disabled = false;
  $("#createBtn").textContent = "Start recap";
};

$("#backBtn").onclick = async () => { video.pause(); apply(await api("/api/close", {})); };
// A new length or style re-picks the plays from scratch.
async function changeSettings(body) {
  apply(await api("/api/settings", { ...body, reset_choices: true }));
}
$("#styleSel").onchange = () => changeSettings({ style: $("#styleSel").value });
$("#lengthSel").onchange = () => changeSettings({ target_seconds: Number($("#lengthSel").value) });
$("#folderBtn").onclick = () => api("/api/reveal", {});

async function load() {
  apply(await api("/api/state"));
  watchExport();
}
setInterval(async () => {
  try { await api("/api/ping"); } catch (e) {}
  if (state && state.mode === "game" && state.live) {
    try { const s2 = await api("/api/state"); if (s2.mode === "game") apply(s2); } catch (e) {}
  }
}, 10000);
load();
