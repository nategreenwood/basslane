import { Practice } from "./practice.js";

const $ = (id) => document.getElementById(id);
const libraryView = $("libraryView");
const practiceView = $("practiceView");
const practice = new Practice();
let pollTimer = null;
let lastSnapshot = "";

// ---------------- routing ----------------
function route() {
  const m = location.hash.match(/^#\/song\/([A-Za-z0-9_-]+)/);
  if (m) {
    libraryView.hidden = true;
    practiceView.hidden = false;
    stopPolling();
    practice.open(m[1]).catch((err) => {
      alert(`Couldn't open this song: ${err.message}`);
      location.hash = "#/";
    });
  } else {
    practice.close();
    practiceView.hidden = true;
    libraryView.hidden = false;
    $("songHeader").hidden = true;
    refresh();
  }
}
window.addEventListener("hashchange", route);

// ---------------- library ----------------
const fmtDur = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : "");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

async function api(path, opts) {
  const res = await fetch(path, opts);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || res.statusText);
  return body;
}

// "Rick Astley - Never Gonna Give You Up (Official Video) [4K]" -> "Rick Astley Never Gonna Give You Up"
function searchTerms(song) {
  const title = String(song.title || "");
  const hasArtist = /\s[-–—|]\s/.test(title); // "Artist - Song": the uploader may not be the artist
  let t = title
    .replace(/[([{][^)\]}]*[)\]}]/g, " ")
    .replace(/\b(official|music|lyric|lyrics|video|audio|visualizer|hd|hq|4k|remaster(ed)?|live)\b/gi, " ")
    .replace(/[-–—|:]+/g, " ");
  if (!hasArtist && song.artist && !t.toLowerCase().includes(song.artist.toLowerCase())) t = `${song.artist} ${t}`;
  return t.replace(/\s+/g, " ").trim();
}
const songsterrUrl = (song) => `https://www.songsterr.com/?pattern=${encodeURIComponent(searchTerms(song))}`;
// type 500 = Guitar Pro files on Ultimate Guitar
const ultimateGuitarUrl = (song) =>
  `https://www.ultimate-guitar.com/search.php?search_type=title&type=500&value=${encodeURIComponent(searchTerms(song))}`;

function chartLine(song) {
  if (song.chartSource === "tab") {
    const match = song.tabMatch != null ? `, ${Math.round(song.tabMatch * 100)}% of notes matched to the recording` : "";
    const shift = song.tabShift ? `, recording is ${Math.abs(song.tabShift)} semitone${Math.abs(song.tabShift) > 1 ? "s" : ""} ${song.tabShift < 0 ? "lower" : "higher"} than the tab` : "";
    return `<div class="meta chart-src tab">Chart: imported tab${song.tabTrackName ? ` (${esc(song.tabTrackName)})` : ""}${match}${shift}</div>`;
  }
  return `<div class="meta chart-src">Chart: worked out from the audio</div>`;
}

function card(song) {
  const el = document.createElement("article");
  el.className = "song";
  const busy = song.status === "queued" || song.status === "processing";
  const meta = [song.artist, fmtDur(song.duration), song.tempo ? `${Math.round(song.tempo)} BPM` : "", song.noteCount ? `${song.noteCount} notes` : ""]
    .filter(Boolean).join(" · ");
  el.innerHTML = `
    <div class="thumb" ${song.thumbnail ? `style="background-image:url('${esc(song.thumbnail)}')"` : ""}></div>
    <div class="body">
      <div class="title">${esc(song.title)}</div>
      <div class="meta">${esc(meta)}</div>
      ${busy ? `<div class="meta">${esc(song.stage)}…</div><div class="bar"><div style="width:${Math.round((song.progress || 0) * 100)}%"></div></div>` : ""}
      ${song.status === "error" ? `<div class="err">${esc(song.error)}</div>` : ""}
      ${song.status === "done" ? chartLine(song) : ""}
      ${song.tabError && !busy ? `<div class="err">Tab: ${esc(song.tabError)}</div>` : ""}
      <div class="actions">
        ${song.status === "done" ? `<button class="primary" data-act="play">Practice</button>` : ""}
        ${song.status === "error" ? `<button data-act="retry">Retry</button>` : ""}
        ${busy ? "" : `<button data-act="delete">Delete</button>`}
      </div>
      ${song.status === "done" ? `
      <div class="tab-row">
        <span>Find tab:</span>
        <a href="${songsterrUrl(song)}" target="_blank" rel="noopener">Songsterr</a>
        <a href="${ultimateGuitarUrl(song)}" target="_blank" rel="noopener">Ultimate Guitar</a>
        <label class="link-btn" title="Guitar Pro file (.gp5, .gp4, .gp3)">Import tab
          <input type="file" data-act="tab" accept=".gp5,.gp4,.gp3,.gp,.gpx" hidden></label>
        ${song.chartSource === "tab" ? `<button class="link-btn" data-act="untab">Use auto chart</button>` : ""}
      </div>` : ""}
    </div>`;
  el.querySelector("[data-act=play]")?.addEventListener("click", () => (location.hash = `#/song/${song.id}`));
  el.querySelector("[data-act=tab]")?.addEventListener("change", async (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    await api(`/api/songs/${song.id}/tab`, { method: "POST", body: fd }).catch((e) => alert(e.message));
    refresh();
  });
  el.querySelector("[data-act=untab]")?.addEventListener("click", async () => {
    await api(`/api/songs/${song.id}/tab/remove`, { method: "POST" }).catch((e) => alert(e.message));
    refresh();
  });
  el.querySelector("[data-act=retry]")?.addEventListener("click", async () => {
    await api(`/api/songs/${song.id}/retry`, { method: "POST" }).catch((e) => alert(e.message));
    refresh();
  });
  el.querySelector("[data-act=delete]")?.addEventListener("click", async () => {
    if (!confirm(`Delete "${song.title}" and its audio from this PC?`)) return;
    await api(`/api/songs/${song.id}`, { method: "DELETE" }).catch((e) => alert(e.message));
    refresh();
  });
  return el;
}

async function refresh() {
  let songs = [];
  try {
    songs = await api("/api/songs");
  } catch (e) {
    showError(`Can't reach the BassLane server: ${e.message}`);
    return;
  }
  const list = $("songList");
  const snapshot = JSON.stringify(songs.map(({ updated, ...rest }) => rest));
  if (snapshot !== lastSnapshot) {
    lastSnapshot = snapshot;
    list.replaceChildren(...songs.map(card));
  }
  $("emptyList").hidden = songs.length > 0;
  if (!libraryView.hidden) startPolling();
}
function startPolling() { if (!pollTimer) pollTimer = setInterval(refresh, 2000); }
function stopPolling() { clearInterval(pollTimer); pollTimer = null; }

function showError(msg) {
  const e = $("addError");
  e.textContent = msg || "";
  e.hidden = !msg;
}

async function submit(formData) {
  showError("");
  try {
    await api("/api/songs", { method: "POST", body: formData });
    $("urlInput").value = "";
    refresh();
  } catch (e) {
    showError(e.message);
  }
}

$("addForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const url = $("urlInput").value.trim();
  if (!url) return showError("Paste a link first, or choose a file.");
  const fd = new FormData();
  fd.append("url", url);
  submit(fd);
});
$("fileInput").addEventListener("change", () => {
  const f = $("fileInput").files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  submit(fd);
  $("fileInput").value = "";
});
const dz = $("dropZone");
dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
dz.addEventListener("drop", (e) => {
  e.preventDefault();
  dz.classList.remove("drag");
  const f = e.dataTransfer.files[0];
  if (f) { const fd = new FormData(); fd.append("file", f); submit(fd); }
});

route();
