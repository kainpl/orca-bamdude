"""The BamDude tab's page (spec r2 §8): one HTML document, every text a text node.

The sentences come in the page as one JSON object in OrcaSlicer's language (``say``), escaped so no text can close the
script. The page talks to the plugin only through ``window.orca.postMessage`` / ``window.orca.onMessage``
(rc ``PLUGIN_PAGE_BRIDGE_JS``); it renders what the plugin posts with ``textContent`` and DOM nodes, never
``innerHTML`` -- a printer's name, a file name or a server's sentence never becomes markup. It sends the window's
visibility, which pauses live monitoring while OrcaSlicer is minimised.
"""

from __future__ import annotations

import json

STEPS = ("permission", "reach", "protocol", "key", "printers", "features")
PHASES = ("prepared", "uploading", "uploaded", "submitting", "accepted", "unknown", "finished", "upload_only")
ACTIONS = ("reconcile", "resume", "cancel", "send_as_new")
MILESTONES = ("queued", "assigned", "started", "first_layer", "completed", "failed", "cancelled", "unavailable")
BLOCKED = ("problem", "missing", "state_unreadable", "held", "needs_restart")
# A failed check step's code with a sentence of its own (spec r2 §8.1: a separate answer per case); any other code is
# still named, as "Not done: <code>". The permission step's codes are BLOCKED, whose sentences the tab already has.
CHECK_CODES = (
    "tls",
    "timeout",
    "connect",
    "redirect",
    "html_answer",
    "incomplete",
    "too_large",
    "cancelled",
    "not_bamdude",
    "protocol_version",
    "capabilities_shape",
    "connector_disabled",
    "unauthorized",
    "forbidden",
)
RIGHTS = {  # spec r2 §9.1: the right each feature needs, shown by name
    "monitor": "printers:read",
    "library_upload": "library:upload + library:read_all",
    "submissions": "queue:create + library:read_all",
    "camera_stream": "camera:view",
    "printer_control": "printers:control",
    "ams_rfid": "printers:ams_rfid",
    "printer_options": "printers:options",
    "kprofiles_read": "kprofiles:read",
    "kprofiles_write": "kprofiles:update + kprofiles:delete",
}
KEYS = (
    "tab.title",
    "tab.settings",
    "tab.server_url",
    "tab.api_key",
    "tab.url_hint",
    "tab.api_key_set",
    "tab.api_key_unset",
    "tab.api_key_removing",
    "tab.api_key_placeholder_set",
    "tab.api_key_placeholder_unset",
    "tab.key_remove",
    "tab.key_keep",
    "tab.advanced",
    "tab.ca_pem",
    "tab.ca_hint",
    "tab.ca_http",
    "tab.headers",
    "tab.headers_hint",
    "tab.header_name",
    "tab.header_value",
    "tab.header_kept",
    "tab.add_header",
    "tab.remove",
    "tab.export_dir",
    "tab.export_dir_hint",
    "tab.export_save",
    "tab.export_saved",
    "tab.library_folder",
    "tab.library_folder_hint",
    "tab.folder_root",
    "tab.folder_unsupported",
    "tab.folder_offline",
    "tab.send_direct",
    "tab.send_direct_hint",
    "tab.preference_saved",
    "tab.preference_failed",
    "tab.save",
    "tab.saved",
    "tab.not_recorded",
    "tab.source_base",
    "tab.source_preset",
    "tab.override_note",
    "tab.ignored_note",
    "tab.previous_load",
    "tab.state_repaired",
    "tab.held",
    "tab.ask_again",
    "tab.offer",
    "tab.offer_use",
    "tab.offer_decline",
    "tab.check",
    "tab.step_ok",
    "tab.missing_rights",
    "tab.no_missing",
    "tab.no_missing_send",
    "tab.controls_missing",
    "tab.controls_no_server",
    "tab.printers_seen",
    "tab.fleet",
    "tab.live",
    "tab.refresh",
    "tab.read_at",
    "tab.read_old",
    "tab.tracking_paused",
    "tab.track_again",
    *(f"tab.milestone.{m}" for m in MILESTONES),
    "tab.writer_blocked",
    "tab.unknown",
    "tab.minutes",
    "tab.col_name",
    "tab.col_model",
    "tab.col_state",
    "tab.col_progress",
    "tab.col_remaining",
    "tab.snapshot",
    "tab.exports",
    "tab.exports_hint",
    "tab.list_files",
    "tab.no_files",
    "tab.send",
    "tab.delete",
    "tab.delete_yes",
    "tab.delete_no",
    "tab.delete_hint",
    "tab.clear_files",
    "tab.clear_confirm",
    "tab.deleted",
    "tab.delete_skipped",
    "tab.delete_refused",
    "tab.history",
    "tab.reload_history",
    "tab.no_history",
    "tab.history_offline",
    "tab.foreign",
    "tab.confirm_new",
    "tab.open_bamdude",
    "tab.error",
    *(f"tab.check_code.{code}" for code in CHECK_CODES),
    *(f"tab.step.{step}" for step in STEPS),
    *(f"tab.phase.{phase}" for phase in PHASES),
    *(f"tab.action.{action}" for action in ACTIONS),
    "tab.notice.dashboard_needs_restart",
    "tab.notice.dashboard_refused",
    *(f"tab.blocked.{code}" for code in BLOCKED),
)


def sentences(say) -> dict:
    """Every text the page shows, in the plugin's language, plus the codes' own sentences it reuses."""
    texts = {key: say(key) for key in KEYS}
    return texts


def _script_json(value) -> str:
    """JSON that cannot close or open markup inside a ``<script>``."""
    text = json.dumps(value, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render(say) -> str:
    return _PAGE.replace("/*T*/", _script_json(sentences(say))).replace("/*RIGHTS*/", _script_json(RIGHTS))


_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>BamDude</title>
<style>
:root{--fg:#1f2328;--muted:#59636e;--bg:#fff;--card:#f6f8fa;--line:#d1d9e0;--accent:#0969da;--warn:#9a6700;--bad:#cf222e;--ok:#1a7f37}
@media (prefers-color-scheme:dark){:root{--fg:#e6edf3;--muted:#9198a1;--bg:#212121;--card:#2b2b2b;--line:#3d444d;--accent:#4493f8;--warn:#d29922;--bad:#f85149;--ok:#3fb950}}
body{font:13px system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--fg);background:var(--bg);margin:0 auto;padding:16px;max-width:960px}
h1{font-size:18px;margin:0 0 4px} h2{font-size:14px;margin:0 0 8px}
section{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:12px;margin:0 0 12px}
label{display:block;margin:6px 0 2px;color:var(--muted)} input,textarea,select{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:4px 6px}
input[type=text],input[type=password],textarea{width:100%;box-sizing:border-box} textarea{min-height:70px;font-family:ui-monospace,monospace}
button{font:inherit;padding:4px 12px;margin:4px 6px 0 0;border:1px solid var(--line);border-radius:4px;background:var(--bg);color:var(--fg);cursor:pointer}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
table{border-collapse:collapse;width:100%} th,td{text-align:left;padding:4px 6px;border-bottom:1px solid var(--line)} th{color:var(--muted);font-weight:600}
.muted{color:var(--muted)} .warn{color:var(--warn)} .bad{color:var(--bad)} .ok{color:var(--ok)} .row{display:flex;gap:8px;align-items:center;flex-wrap:wrap} .row input[type=text],.row input[type=password]{flex:1;width:auto;min-width:120px}
img.shot{max-width:100%;border-radius:4px;margin-top:8px}
details{margin:10px 0 6px} summary{cursor:pointer;color:var(--muted)} p.hint{margin:2px 0 4px;font-size:12px}
</style></head>
<body>
<h1 id="title"></h1><p id="source" class="muted"></p><div id="notices"></div>
<section id="held-box" hidden><p id="held" class="warn"></p><button id="ask-again"></button></section>
<section id="offer-box" hidden><p id="offer" class="warn"></p><button id="offer-use" class="primary"></button><button id="offer-decline"></button></section>
<section><h2 id="h-settings"></h2>
<label id="l-url" for="url"></label><input id="url" type="text" autocomplete="off"><p id="url-hint" class="muted hint"></p>
<label id="l-key" for="key"></label><p id="key-state" class="muted hint"></p>
<div class="row"><input id="key" type="password" autocomplete="off"><button id="key-remove" hidden></button></div>
<label id="l-library-folder" for="library-folder"></label><p id="library-folder-hint" class="muted hint"></p>
<select id="library-folder" hidden></select><p id="folder-note" class="muted hint" hidden></p>
<label class="row"><input id="send-direct" type="checkbox"> <span id="l-send-direct"></span></label><p id="send-direct-hint" class="muted hint"></p>
<p id="preference-note" class="muted hint" hidden></p>
<details id="advanced"><summary id="advanced-summary"></summary>
<label id="l-ca" for="ca"></label><p id="ca-hint" class="muted hint"></p><textarea id="ca" spellcheck="false"></textarea>
<p id="ca-http" class="warn hint" hidden></p>
<label id="l-headers"></label><p id="headers-hint" class="muted hint"></p><div id="headers"></div><button id="add-header"></button>
</details>
<p id="override" class="muted" hidden></p><p id="ignored" class="warn" hidden></p>
<button id="save" class="primary"></button> <span id="saved" class="muted"></span>
</section>
<section><h2 id="h-check"></h2><button id="check"></button><ul id="steps"></ul></section>
<section><h2 id="h-fleet"></h2>
<div class="row"><label class="row"><input id="live" type="checkbox"> <span id="l-live"></span></label><button id="refresh"></button><span id="read-at" class="muted"></span></div>
<table><thead><tr id="fleet-head"></tr></thead><tbody id="fleet"></tbody></table><img id="shot" class="shot" hidden alt="">
</section>
<section><h2 id="h-exports"></h2><p id="exports-hint" class="muted hint"></p>
<label id="l-export" for="export"></label><p id="export-hint" class="muted hint"></p>
<div class="row"><input id="export" type="text" autocomplete="off"><button id="export-save"></button></div>
<p id="export-saved" class="muted hint" hidden></p>
<div class="row"><button id="list-files"></button><button id="clear-files" hidden></button>
<span id="clear-ask" hidden><span id="clear-q"></span> <button id="clear-yes"></button><button id="clear-no"></button></span></div>
<p id="delete-hint" class="muted hint" hidden></p>
<p id="files-note" class="muted" hidden></p>
<table><tbody id="files"></tbody></table></section>
<section><h2 id="h-history"></h2><button id="reload-history"></button><table><tbody id="history"></tbody></table></section>
<button id="open-bamdude"></button>
<script>
"use strict";
var T = /*T*/, RIGHTS = /*RIGHTS*/;
var state = {settings: null, headers: [], printers: [], keyRemove: false, folders: null, files: [], savedFrom: null};
function t(key) { return Object.prototype.hasOwnProperty.call(T, key) ? T[key] : key; }
function send(message) { if (window.orca && window.orca.postMessage) { window.orca.postMessage(message); } }
function el(id) { return document.getElementById(id); }
function text(id, value) { el(id).textContent = value; }
function node(tag, value, cls) { var n = document.createElement(tag); if (value !== undefined) { n.textContent = value; } if (cls) { n.className = cls; } return n; }
function clear(n) { while (n.firstChild) { n.removeChild(n.firstChild); } }
function button(label, onclick) { var b = node("button", label); b.onclick = onclick; return b; }

function labels() {
  text("title", t("tab.title")); text("h-settings", t("tab.settings")); text("l-url", t("tab.server_url"));
  text("l-key", t("tab.api_key")); text("l-ca", t("tab.ca_pem")); text("l-headers", t("tab.headers"));
  text("url-hint", t("tab.url_hint")); text("advanced-summary", t("tab.advanced")); text("ca-hint", t("tab.ca_hint"));
  text("ca-http", t("tab.ca_http")); text("headers-hint", t("tab.headers_hint"));
  text("add-header", t("tab.add_header")); text("save", t("tab.save"));
  text("exports-hint", t("tab.exports_hint")); text("l-export", t("tab.export_dir")); text("export-hint", t("tab.export_dir_hint"));
  text("export-save", t("tab.export_save"));
  text("l-library-folder", t("tab.library_folder")); text("library-folder-hint", t("tab.library_folder_hint"));
  text("l-send-direct", t("tab.send_direct")); text("send-direct-hint", t("tab.send_direct_hint"));
  text("h-check", t("tab.check")); text("check", t("tab.check")); text("h-fleet", t("tab.fleet"));
  text("l-live", t("tab.live")); text("refresh", t("tab.refresh")); text("h-exports", t("tab.exports"));
  text("list-files", t("tab.list_files")); text("h-history", t("tab.history"));
  text("clear-files", t("tab.clear_files")); text("clear-yes", t("tab.delete_yes")); text("clear-no", t("tab.delete_no"));
  text("delete-hint", t("tab.delete_hint"));
  text("reload-history", t("tab.reload_history")); text("open-bamdude", t("tab.open_bamdude")); text("ask-again", t("tab.ask_again"));
  text("offer-use", t("tab.offer_use")); text("offer-decline", t("tab.offer_decline"));
  var head = el("fleet-head");
  ["name", "model", "state", "progress", "remaining"].forEach(function (c) { head.appendChild(node("th", t("tab.col_" + c))); });
  head.appendChild(node("th", ""));
}

function hasSentence(key) { return Object.prototype.hasOwnProperty.call(T, key); }

// A failed step's reason as a sentence where the code has one (spec r2 §8.1); otherwise the code itself.
function stepReason(s) {
  var code = s.code || "";
  var key = (s.step === "permission" ? "tab.blocked." : "tab.check_code.") + code;
  return hasSentence(key) ? t(key) : t("tab.error").replace("{code}", code);
}

function showState(s) {
  var v = s.settings || {};
  state.settings = v;
  text("source", v.source === "preset" ? t("tab.source_preset").replace("{name}", v.preset_name || "") : t("tab.source_base"));
  el("url").value = v.server_url || ""; el("ca").value = v.ca_pem || ""; el("export").value = v.export_dir || "";
  var readOnly = v.read_only || [];
  el("url").disabled = readOnly.indexOf("server_url") >= 0; el("ca").disabled = readOnly.indexOf("ca_pem") >= 0;
  el("override").hidden = readOnly.length === 0; text("override", t("tab.override_note").replace("{name}", v.preset_name || ""));
  el("ignored").hidden = !(v.ignored && v.ignored.length); text("ignored", t("tab.ignored_note").replace("{fields}", (v.ignored || []).join(", ")));
  el("key").placeholder = t(v.api_key_set ? "tab.api_key_placeholder_set" : "tab.api_key_placeholder_unset");
  keyState();
  // Open "Advanced" when something is set in it; never close it under the person's hands.
  if (v.ca_pem || (v.headers && v.headers.length)) { el("advanced").open = true; }
  caNote();
  state.headers = (v.headers || []).map(function (h) { return {name: h.name, action: "keep"}; });
  drawHeaders();
  el("send-direct").checked = !!v.send_direct;
  drawFolders(); send({op: "folders"});  // the server may have changed with these settings
  var notices = el("notices"); clear(notices);
  if (s.blocked) { notices.appendChild(node("p", t("tab.blocked." + s.blocked), "warn")); }
  if (s.previous_load === "unfinished") { notices.appendChild(node("p", t("tab.previous_load"), "muted")); }
  if (s.state_repaired) { notices.appendChild(node("p", t("tab.state_repaired"), "warn")); }
  // Another installation's settings: its server only; they are used or declined here, never taken unasked.
  el("offer-box").hidden = !s.offer;
  text("offer", s.offer ? t("tab.offer").replace("{server}", s.offer.server_url) : "");
  el("held-box").hidden = !(s.held && s.held.length);
  text("held", t("tab.held").replace("{targets}", (s.held || []).map(function (h) { return h.replace(/^[a-z_]+:/, ""); }).join(", ")));
  if (s.saved) {
    // Said beside the Save that was pressed: the connection's, or the export folder's own.
    if (state.savedFrom === "export") {
      text("export-saved", s.recorded === false ? t("tab.not_recorded") : t("tab.export_saved")); el("export-saved").hidden = false;
    } else { text("saved", s.recorded === false ? t("tab.not_recorded") : t("tab.saved")); }
    state.savedFrom = null;
  }
}

// The key is a field: a pasted key replaces the saved one, an empty field keeps it, "Remove" marks it for the save.
function keyState() {
  var set = !!(state.settings && state.settings.api_key_set);
  if (!set) { state.keyRemove = false; }
  text("key-state", t(!set ? "tab.api_key_unset" : state.keyRemove ? "tab.api_key_removing" : "tab.api_key_set"));
  text("key-remove", t(state.keyRemove ? "tab.key_keep" : "tab.key_remove"));
  el("key-remove").hidden = !set;
}

// An http address uses no certificate; one stored beside it serves only a preset with an https address.
function caNote() { el("ca-http").hidden = !(/^http:/i.test(el("url").value.trim()) &&el("ca").value.trim()); }

// The library folder of THIS server (its folders are numbered by it): the root, then what the key may upload into.
// No list -- an older server, or no connection -- says why, and a save leaves the folders as they are.
function drawFolders() {
  var f = state.folders, select = el("library-folder");
  if (!f) { return; }
  var usable = !!(f.supported && f.connected);
  select.hidden = !usable; el("folder-note").hidden = usable;
  text("folder-note", t(f.connected ? "tab.folder_unsupported" : "tab.folder_offline"));
  if (!usable) { return; }
  clear(select);
  var root = node("option", t("tab.folder_root")); root.value = ""; select.appendChild(root);
  var saved = ((state.settings && state.settings.library_folders) || {})[f.server_id], chosen = "";
  f.rows.forEach(function (r) {
    var o = node("option", r.path); o.value = String(r.id); select.appendChild(o);
    if (r.id === saved) { chosen = String(r.id); }
  });
  select.value = chosen;
}

function drawHeaders() {
  var box = el("headers"); clear(box);
  state.headers.forEach(function (h, i) {
    var row = node("div", undefined, "row");
    var name = node("input"); name.type = "text"; name.value = h.name; name.placeholder = t("tab.header_name");
    name.oninput = function () { h.name = name.value; };
    var value = node("input"); value.type = "password"; value.placeholder = h.action === "keep" ? t("tab.header_kept") : t("tab.header_value");
    value.oninput = function () { h.action = value.value ? "replace" : "keep"; h.value = value.value; };
    row.appendChild(name); row.appendChild(value);
    row.appendChild(button(t("tab.remove"), function () { state.headers.splice(i, 1); drawHeaders(); }));
    box.appendChild(row);
  });
}

// The export folder is saved by its own button, alone: a field the edit does not name is kept as stored. It is a
// permission target (fs_read), so it goes through the settings save, which asks for it at the next start.
function saveExport() {
  state.savedFrom = "export"; el("export-saved").hidden = true;
  send({op: "save_settings", edit: {export_dir: el("export").value}});
}

function save() {
  state.savedFrom = "settings";
  var edit = {server_url: el("url").value, ca_pem: el("ca").value,
    headers: state.headers.filter(function (h) { return h.name; }).map(function (h) {
      return h.action === "keep" ? {name: h.name, action: "keep"} : {name: h.name, value: h.value || ""}; })};
  var key = el("key").value.trim();
  edit.api_key = key ? {action: "replace", value: key} : {action: state.keyRemove ? "clear" : "keep"};
  state.keyRemove = false;
  var readOnly = (state.settings && state.settings.read_only) || [];
  readOnly.forEach(function (f) { delete edit[f]; });
  el("key").value = ""; text("saved", "");
  send({op: "save_settings", edit: edit});
}

// The switch and the folder are saved the moment they change, alone (owner, 2026-12-05); Save is the connection's.
function savePreference(change) {
  el("preference-note").hidden = true;
  change.op = "preference"; send(change);
}

function showPreference(m) {
  if (state.settings) { state.settings.send_direct = !!m.send_direct; state.settings.library_folders = m.library_folders || {}; }
  el("send-direct").checked = !!m.send_direct;
  if (!m.saved) { drawFolders(); }  // back to what is stored
  text("preference-note", t(m.saved ? "tab.preference_saved" : "tab.preference_failed"));
  el("preference-note").className = m.saved ? "muted hint" : "warn hint";
  el("preference-note").hidden = false;
}

function rightsText(missing, controls) {  // controls: what the Device tab's buttons lack; null: this BamDude has none
  function lacks(key, names) {
    return t(key).replace("{rights}", names.map(function (f) { return RIGHTS[f] || f; }).join("; "));
  }
  if (!missing.length && controls && !controls.length) { return t("tab.no_missing"); }
  var said = [missing.length ? lacks("tab.missing_rights", missing) : t("tab.no_missing_send")];
  if (!controls) { said.push(t("tab.controls_no_server")); }
  else if (controls.length) { said.push(lacks("tab.controls_missing", controls)); }
  return said.join(". ");
}

function showSteps(steps) {
  var list = el("steps"); clear(list);
  steps.forEach(function (s) {
    var line = t("tab.step." + s.step) + ": " + (s.ok ? t("tab.step_ok") : stepReason(s));
    if (s.step === "printers" && s.ok) { line += " " + t("tab.printers_seen").replace("{count}", s.count).replace("{known}", s.known); }
    if (s.step === "features") { line = t("tab.step.features") + ": " + rightsText(s.missing, s.controls_missing); }
    list.appendChild(node("li", line, s.ok ? "ok" : "bad"));
  });
}

var STALE_SECONDS = 60, lastView = null;  // a view no read refreshed for a minute is not current (§8.2)
function stale(view) { return Date.now() / 1000 - view.read_at > STALE_SECONDS; }

function showFleet(view) {
  var body = el("fleet"); clear(body);
  lastView = view; state.printers = view.rows;
  var old = stale(view);
  view.rows.forEach(function (r) {
    var known = r.connected === true && !old;  // a printer BamDude cannot reach now, or an old read: unknown
    var tr = node("tr");
    tr.appendChild(node("td", r.name)); tr.appendChild(node("td", r.model || t("tab.unknown")));
    tr.appendChild(node("td", known && r.state ? r.state : t("tab.unknown")));
    tr.appendChild(node("td", !known || r.progress === null ? "" : Math.round(r.progress) + "%"));
    // remaining_time is the printer's own mc_remaining_time: minutes already (H4 review R2)
    tr.appendChild(node("td", !known || r.remaining === null ? "" : t("tab.minutes").replace("{n}", Math.round(r.remaining))));
    var cell = node("td"); cell.appendChild(button(t("tab.snapshot"), function () { send({op: "snapshot", printer_id: r.id}); }));
    tr.appendChild(cell); body.appendChild(tr);
  });
  text("read-at", t(old ? "tab.read_old" : "tab.read_at").replace("{time}", new Date(view.read_at * 1000).toLocaleTimeString()));
}

// Deleting asks here first (OrcaSlicer asks again for each file, unless the plugin has Full access there); the page
// names files only by the tokens of this list, never by a path.
function showFiles(rows) {
  var body = el("files"); clear(body);
  state.files = rows;
  el("clear-files").hidden = !rows.length; el("delete-hint").hidden = !rows.length; el("clear-ask").hidden = true;
  if (!rows.length) { var tr = node("tr"); tr.appendChild(node("td", t("tab.no_files"), "muted")); body.appendChild(tr); return; }
  rows.forEach(function (r) {
    var tr = node("tr"); tr.appendChild(node("td", r.relative)); tr.appendChild(node("td", Math.round(r.size / 1024) + " KB", "muted"));
    var cell = node("td");
    cell.appendChild(button(t("tab.send"), function () { send({op: "send", token: r.token}); }));
    var ask = node("span"), del = button(t("tab.delete"), function () { del.hidden = true; ask.hidden = false; });
    ask.hidden = true;
    ask.appendChild(button(t("tab.delete_yes"), function () { send({op: "export_delete", tokens: [r.token]}); }));
    ask.appendChild(button(t("tab.delete_no"), function () { ask.hidden = true; del.hidden = false; }));
    cell.appendChild(del); cell.appendChild(ask);
    tr.appendChild(cell); body.appendChild(tr);
  });
}

function showDeleted(m) {
  var parts = [t("tab.deleted").replace("{count}", String(m.deleted || 0))];
  if (m.skipped) { parts.push(t("tab.delete_skipped").replace("{count}", String(m.skipped))); }
  if (m.refused !== null && m.refused !== undefined) { parts.push(t("tab.delete_refused").replace("{file}", m.refused)); }
  text("files-note", parts.join(" ")); el("files-note").hidden = false;
}

function showHistory(rows, writable, paused, connected) {
  var body = el("history"); clear(body);
  // Before the server answers, the plugin cannot tell whose records to show: that is not "nothing sent".
  if (connected === false) { var wait = node("tr"); wait.appendChild(node("td", t("tab.history_offline"), "muted")); body.appendChild(wait); return; }
  if (paused) {
    var pause = node("tr"), cell = node("td", t("tab.tracking_paused").replace("{reason}", paused), "warn");
    cell.appendChild(button(t("tab.track_again"), function () { send({op: "track_again"}); }));
    pause.appendChild(cell); body.appendChild(pause);
  }
  if (writable === false) { var note = node("tr"); note.appendChild(node("td", t("tab.writer_blocked"), "warn")); body.appendChild(note); }
  if (!rows.length) { var empty = node("tr"); empty.appendChild(node("td", t("tab.no_history"), "muted")); body.appendChild(empty); return; }
  rows.forEach(function (r) {
    var tr = node("tr");
    tr.appendChild(node("td", new Date(r.created * 1000).toLocaleString(), "muted")); tr.appendChild(node("td", r.file));
    var phase = r.foreign ? t("tab.foreign") : t("tab.phase." + r.phase);
    if (!r.foreign && r.milestone) { phase += " · " + t("tab.milestone." + r.milestone); }
    tr.appendChild(node("td", phase, r.phase === "unknown" || r.foreign ? "warn" : ""));
    var cell = node("td");
    r.actions.forEach(function (a) {
      cell.appendChild(button(t("tab.action." + a), function () {
        var message = {op: "history_action", operation_id: r.operation_id, action: a};
        if (a === "send_as_new") { if (!window.confirm(t("tab.confirm_new"))) { return; } message.confirmed = true; }
        send(message);
      }));
    });
    tr.appendChild(cell); body.appendChild(tr);
  });
}

function receive(m) {
  if (!m || typeof m !== "object") { return; }
  if (m.kind === "state") { showState(m); }
  else if (m.kind === "live") { el("live").checked = !!m.on; }
  else if (m.kind === "fleet") {
    showFleet(m);
    // A list asked for before the connection came: asked again now that there is one.
    if (state.folders && !state.folders.connected) { state.folders = null; send({op: "folders"}); }
  }
  else if (m.kind === "folders") { state.folders = m; drawFolders(); }
  else if (m.kind === "preference") { showPreference(m); }
  else if (m.kind === "test") { showSteps(m.steps); }
  else if (m.kind === "exports") { showFiles(m.rows); }
  else if (m.kind === "export_deleted") { showDeleted(m); }
  else if (m.kind === "history") { showHistory(m.rows, m.writable, m.paused, m.connected); }
  else if (m.kind === "snapshot") { var img = el("shot"); img.src = m.data_url; img.hidden = false; }
  else if (m.kind === "notice") { el("notices").appendChild(node("p", t("tab.notice." + m.code), "warn")); }
  else if (m.kind === "error") { el("notices").appendChild(node("p", t("tab.error").replace("{code}", (m.op || "") + ": " + (m.code || "")), "bad")); }
}

labels();
el("save").onclick = save;
el("send-direct").onchange = function () { savePreference({send_direct: !!el("send-direct").checked}); };
el("library-folder").onchange = function () {
  var f = state.folders, chosen = el("library-folder").value;
  if (!(f && f.supported && f.connected && f.server_id)) { return; }
  savePreference({library_folder: {server_id: f.server_id, folder_id: chosen ? parseInt(chosen, 10) : null}});
};
el("key-remove").onclick = function () { state.keyRemove = !state.keyRemove; keyState(); };
el("offer-use").onclick = function () { text("saved", ""); send({op: "adopt_settings", use: true}); };
el("offer-decline").onclick = function () { send({op: "adopt_settings", use: false}); };
el("url").oninput = caNote; el("ca").oninput = caNote;
el("add-header").onclick = function () { state.headers.push({name: "", action: "replace", value: ""}); drawHeaders(); };
el("check").onclick = function () { clear(el("steps")); send({op: "test"}); };
el("live").onchange = function () { send({op: "live", on: el("live").checked}); };
el("refresh").onclick = function () { send({op: "refresh"}); };
// A send goes with the server's capabilities, which come with a farm read; with none read yet, listing the files
// reads one (H7 B6).
el("list-files").onclick = function () { send({op: "exports"}); if (!state.printers.length) { send({op: "refresh"}); } };
el("export-save").onclick = saveExport;
el("clear-files").onclick = function () {
  text("clear-q", t("tab.clear_confirm").replace("{count}", String(state.files.length)));
  el("clear-files").hidden = true; el("clear-ask").hidden = false;
};
el("clear-yes").onclick = function () {
  el("clear-ask").hidden = true;
  send({op: "export_delete", tokens: state.files.map(function (r) { return r.token; })});
};
el("clear-no").onclick = function () { el("clear-ask").hidden = true; el("clear-files").hidden = false; };
el("reload-history").onclick = function () { send({op: "history"}); };
el("open-bamdude").onclick = function () { send({op: "open_bamdude"}); };
el("ask-again").onclick = function () { send({op: "ask_again"}); };
document.addEventListener("visibilitychange", function () { send({op: "visibility", hidden: document.hidden}); });
setInterval(function () { if (lastView && stale(lastView)) { showFleet(lastView); } }, 5000);
if (window.orca && window.orca.onMessage) { window.orca.onMessage(receive); }
send({op: "ready"}); send({op: "history"});
</script>
</body></html>
"""


# -- the agent's config UI (§8.1 ⟨R23-A1⟩) --------------------------------------------------------------------------

CONFIG_KEYS = (
    "config.global_note",
    "config.preset_heading",
    "config.preset_note",
    "config.server_url",
    "config.ca_pem",
    "config.ca_hint",
    "config.from_tab",
    "config.save",
    "config.restore",
    "config.saved",
    "config.read_only",
    "config.invalid_url",
    "config.invalid_ca",
    "config.held_note",
)


def config_ui(say, *, held: bool) -> str:
    """One page for both of OrcaSlicer's dialogs (rc ``plugin-config-ui.js``: ``getContext().scope``). In the Plugins
    dialog (``global``) it only explains; in a preset's Capabilities (``preset``) it edits the override's two fields --
    the address and the CA -- with its own Save and Restore. ``getConfig()`` there is the base, key included, when no
    override exists: the page reads only the two fields from it, as a hint, and saves only those two."""
    texts = {key: say(key) for key in CONFIG_KEYS}
    return _CONFIG_PAGE.replace("/*T*/", _script_json(texts)).replace("/*STATE*/", _script_json({"held": bool(held)}))


_CONFIG_PAGE = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
body{font:13px system-ui,-apple-system,"Segoe UI",sans-serif;margin:12px;color:var(--orca-fg,#1f2328);background:var(--orca-bg,transparent)}
label{display:block;margin:8px 0 2px;opacity:.8} input,textarea{font:inherit;width:100%;box-sizing:border-box;padding:4px 6px}
textarea{min-height:90px;font-family:ui-monospace,monospace} button{font:inherit;padding:4px 12px;margin:8px 6px 0 0}
.muted{opacity:.75} .warn{color:#9a6700}
</style></head>
<body>
<p id="note"></p>
<div id="editor" hidden>
<h3 id="heading"></h3><p id="preset-note" class="muted"></p>
<label id="l-url" for="url"></label><input id="url" type="text" autocomplete="off">
<label id="l-ca" for="ca"></label><p id="ca-hint" class="muted"></p><textarea id="ca" spellcheck="false"></textarea>
<p id="from-tab" class="muted"></p><p id="problem" class="warn"></p><p id="held" class="warn" hidden></p>
<button id="save"></button><button id="restore"></button> <span id="saved" class="muted"></span>
</div>
<script>
"use strict";
var T = /*T*/, STATE = /*STATE*/;
function t(key) { return Object.prototype.hasOwnProperty.call(T, key) ? T[key] : key; }
function el(id) { return document.getElementById(id); }
/*payload*/
function overridePayload(url, ca) {
  var out = {};
  url = String(url || "").trim(); ca = String(ca || "").trim();
  if (url) { out.server_url = url; }
  if (ca) { out.ca_pem = ca; }
  return out;
}
/*payload*/
var orca = window.orca || {};
var context = orca.getContext ? orca.getContext() : {scope: "global"};
if (context.scope !== "preset") {
  el("note").textContent = t("config.global_note");
} else {
  el("editor").hidden = false;
  el("heading").textContent = t("config.preset_heading"); el("preset-note").textContent = t("config.preset_note");
  el("l-url").textContent = t("config.server_url"); el("l-ca").textContent = t("config.ca_pem");
  el("ca-hint").textContent = t("config.ca_hint");
  el("save").textContent = t("config.save"); el("restore").textContent = t("config.restore");
  el("held").hidden = !STATE.held; el("held").textContent = t("config.held_note");
  var shown = function (config) {
    // The bridge replaces its context after a Save or a Restore (rc PluginsConfigDialog ApplyCapabilityConfig): read
    // the one it holds now, never the one this page started with (H4 review R1).
    var now = orca.getContext ? orca.getContext() : context;
    var c = config && typeof config === "object" ? config : {};
    var url = typeof c.server_url === "string" ? c.server_url : "", ca = typeof c.ca_pem === "string" ? c.ca_pem : "";
    if (now.hasPresetOverride) { el("url").value = url; el("ca").value = ca; el("url").placeholder = ""; el("from-tab").textContent = ""; }
    else { el("url").value = ""; el("ca").value = ""; el("url").placeholder = url; el("from-tab").textContent = t("config.from_tab"); }
    var locked = now.readOnly === true;
    el("url").disabled = el("ca").disabled = el("save").disabled = el("restore").disabled = locked;
    el("note").textContent = locked ? t("config.read_only") : "";
  };
  if (orca.onConfig) { orca.onConfig(shown); } else { shown(orca.getConfig ? orca.getConfig() : {}); }
  el("save").onclick = function () {
    var payload = overridePayload(el("url").value, el("ca").value);
    el("problem").textContent = ""; el("saved").textContent = "";
    if (payload.server_url && !/^https?:[/][/][^ /]+/i.test(payload.server_url)) { el("problem").textContent = t("config.invalid_url"); return; }
    if (payload.ca_pem && payload.ca_pem.indexOf("-----BEGIN CERTIFICATE-----") < 0) { el("problem").textContent = t("config.invalid_ca"); return; }
    if (!payload.server_url && !payload.ca_pem) { orca.restoreDefaults(); return; }  // nothing of its own: no override
    orca.saveConfig(payload); el("saved").textContent = t("config.saved");
  };
  el("restore").onclick = function () { orca.restoreDefaults(); el("saved").textContent = ""; };
}
</script>
</body></html>
"""
