"""The window in which the person chooses what a send does (spec r2 §6.3), and how its answer is waited for (§4.3).

It shows the plugin's staged copy -- its name, size and hash -- with the target, the action, on a server that files
into folders the library folder, then the plates, copies, filament and the options Orca's dialog chose. A Print
offers the queue first; a Send offers the library first, and its plates start unticked, so a queue job is always an
explicit choice. The tab's send from the export folder does one thing -- the AutoQueue (owner, 2026-12-06) -- so its
window offers no action, only what goes there, with every plate ticked.

The window is OrcaSlicer's (``orca.host.ui.create_window``, modal): created by ``CallAfter`` and returned at once,
its callbacks run on the UI thread with no audit context (rc ``WebDialog.cpp``, ``PluginHostUi.cpp``). So they only
put the answer in an :class:`Answer` and signal -- the first answer wins, a later one (Orca's ``on_close`` after a
Cancel comes after ``start_*`` returned) changes nothing, and after the load's fence none is taken. The waiting is
the plugin thread's: it polls the job's cancel and the fence, and on either closes the window and returns at once,
never waiting for its ``on_close``.
"""

from __future__ import annotations

import html
import threading

from .submit import ACTIONS, Choice, Offer

FILAMENTS = ("auto", "external_only")
_FIRST = {"print": ("queue_asap", "queue_manual", "library_only"), "manual": ("queue_asap",)}
_OTHERS = ("library_only", "queue_manual", "queue_asap")


def offered_actions(kind: str) -> tuple[str, ...]:
    """The actions the window offers a request of this kind, the first one first."""
    return _FIRST.get(kind, _OTHERS)


class Answer:
    """One window's answer: written by its callbacks, read by the waiting plugin thread."""

    def __init__(self, context):
        self._context = context
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._decided: tuple[str, object] | None = None

    def _decide(self, kind: str, data=None, *, from_host: bool = False) -> None:
        with self._lock:
            if self._decided is not None or (from_host and self._context.closed):
                return
            self._decided = (kind, data)
        self._event.set()

    def on_submit(self, data) -> None:
        self._decide("submitted", data, from_host=True)

    def on_close(self) -> None:
        self._decide("closed", from_host=True)

    def wake(self, _reason: str) -> None:
        """The Runtime's fence (§4.5): even a window the host destroyed without ``on_close`` stops being waited for."""
        self._decide("fence")

    def wait(self, cancel: threading.Event, poll: float = 0.1) -> tuple[str, object]:
        while not self._event.wait(poll):
            if self._context.closed:
                self._decide("fence")
            elif cancel.is_set():
                self._decide("cancelled")
        with self._lock:
            return self._decided


def _folder(data, folders) -> tuple[bool, int | None]:
    """The folder the page chose: ``(True, id or None)``, or ``(False, None)`` for one it did not offer."""
    chosen = data.get("folder")
    if chosen is None:
        return True, None
    offered = {number for number, _path in folders or ()}
    if isinstance(chosen, bool) or not isinstance(chosen, int) or chosen not in offered:
        return False, None
    return True, chosen


def parse(data, offer: Offer, *, folders=None) -> Choice | None:
    """The page's answer as a :class:`Choice`, or ``None`` for anything the window could not have sent.
    ``folders`` is what the window offered: ``(id, path)`` pairs, or ``None`` when it offered no folder."""
    if not isinstance(data, dict) or data.get("action") not in ACTIONS:
        return None
    if data["action"] not in offered_actions(offer.request.kind):
        return None  # an action this window did not offer
    known, folder_id = _folder(data, folders)
    if not known:
        return None
    plates, copies, filament = data.get("plates", []), data.get("copies", 1), data.get("filament", "auto")
    if not isinstance(plates, list) or any(isinstance(p, bool) or not isinstance(p, int) for p in plates):
        return None
    if any(plate not in offer.plates for plate in plates):
        return None
    if isinstance(copies, bool) or not isinstance(copies, int) or copies < 1:
        return None
    if filament == "pinned" and offer.request.pins is not None:
        pinned = {"mode": "pinned", "ams_mapping": list(offer.request.pins)}
        return Choice(data["action"], tuple(plates), copies, pinned, folder_id=folder_id)
    if filament not in FILAMENTS:
        return None
    return Choice(data["action"], tuple(plates), copies, {"mode": filament}, folder_id=folder_id)


def _size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def render(offer: Offer, say, *, target_name: str, folders=None, default_folder: int | None = None) -> str:
    """The window's page. Every text is escaped; nothing the file or the server says becomes markup.
    ``folders`` are the library folders on offer (``(id, path)``; ``None``: the server files into none), with
    ``default_folder`` chosen -- the root when it is not among them.

    The file and its target come first, then what BamDude does and the library folder (every send files the copy
    there); plates, copies and filament matter only to a queue job, so they are dimmed while "only the library" is
    chosen. OrcaSlicer adds its own element styles after the page's (rc ``WebViewHostDialog``
    ``element_defaults_user_script``), so every rule here is scoped to ``#bd`` and takes its colours from the
    host's theme variables."""
    e = html.escape
    request = offer.request
    actions = offered_actions(request.kind)
    meta = (
        f"{e(_size(offer.staged.size))} · {e(say('window.target'))} <strong>{e(target_name)}</strong>"
        f'<span class="hash">{e(say("window.hash"))} <code>{e(offer.staged.sha256[:12])}</code></span>'
    )
    rows = [
        f'<div class="file"><div class="badge">3MF</div><div><div class="name">{e(request.name)}</div>'
        f'<div class="meta">{meta}</div></div></div>',
    ]
    if len(actions) == 1:
        # One thing to do: said, not offered (the export folder's send, the AutoQueue).
        rows.append(
            f'<input type="radio" name="action" value="{actions[0]}" checked hidden>'
            f'<p class="note">{e(say("window.autoqueue_note"))}</p>'
        )
    else:
        rows.append(f'<div class="h">{e(say("window.action"))}</div><div class="tiles">')
        for action in actions:
            ticked = " checked" if action == offer.default_action else ""
            rows.append(
                f'<label class="tile"><input type="radio" name="action" value="{action}"{ticked}>'
                f"<span>{e(say('action.' + action))}</span></label>"
            )
        rows.append("</div>")
    rows.append(_folder_row(folders, default_folder, say) + '<div class="queue">')
    rows.append(f'<div class="h">{e(say("window.plates"))}</div><div class="chips">')
    for plate in offer.plates:
        ticked = " checked" if plate in offer.proposed else ""
        label = e(say("window.plate").replace("{n}", str(plate)))
        rows.append(
            f'<label class="chip"><input type="checkbox" data-plate="{plate}"{ticked}><span>{label}</span></label>'
        )
    rows.append(
        f'</div><label class="field"><span>{e(say("window.copies"))}</span>'
        f'<input type="number" id="copies" min="1" max="999" value="1"></label>'
        f'<div class="h">{e(say("window.filament"))}</div><div class="chips">'
    )
    modes = FILAMENTS + (("pinned",) if request.pins is not None else ())  # only what Orca's dialog named
    for mode in modes:
        ticked = " checked" if mode == "auto" else ""
        rows.append(
            f'<label class="chip"><input type="radio" name="filament" value="{mode}"{ticked}>'
            f"<span>{e(say('filament.' + mode))}</span></label>"
        )
    rows.append("</div>")
    if request.options:
        shown = ", ".join(f"{say('option.' + name)}: {say('value.' + str(value).lower())}" for name, value in
                          request.options.items())  # fmt: skip
        rows.append(f'<p class="note">{e(say("window.options"))}: {e(shown)}</p>')
    rows.append("</div>")
    for warning in request.warnings:
        rows.append(f'<p class="warn">{e(say("warning." + warning))}</p>')
    footer = (
        f'<button id="cancel" class="secondary">{e(say("window.cancel"))}</button>'
        f'<button id="send" class="primary">{e(say("window.send"))}</button>'
    )
    return _PAGE.replace("{BODY}", "\n".join(rows)).replace("{FOOTER}", footer)


def _folder_row(folders, default_folder, say) -> str:
    if folders is None:
        return ""
    e = html.escape
    chosen = default_folder if any(number == default_folder for number, _path in folders) else None
    root = " selected" if chosen is None else ""
    options = [f'<option value=""{root}>{e(say("window.folder_root"))}</option>']
    for number, path in folders:
        ticked = " selected" if number == chosen else ""
        options.append(f'<option value="{number}"{ticked}>{e(path)}</option>')
    return (
        f'<label class="field"><span>{e(say("window.folder"))}</span><select id="folder">'
        + "".join(options)
        + "</select></label>"
    )


_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<style>
#bd{--fg:var(--orca-fg,#262e30);--bg:var(--orca-bg,#fff);--muted:var(--orca-muted,#6b6b6b);
 --line:var(--orca-border,#d0d0d0);--accent:var(--orca-accent,#009688)}
html,body#bd{height:100%}
body#bd{margin:0;display:flex;flex-direction:column;background:var(--bg);color:var(--fg);
 font:13px/1.4 var(--orca-font,system-ui,-apple-system,"Segoe UI",sans-serif)}
#bd .main{flex:1;overflow:auto;padding:18px 22px 10px}
#bd .file{display:flex;gap:12px;align-items:center;padding:12px 14px;border:1px solid var(--line);border-radius:8px}
#bd .badge{flex:none;width:40px;height:40px;border-radius:8px;display:grid;place-items:center;font-size:11px;
 font-weight:700;letter-spacing:.04em;color:var(--fg);background:rgba(0,150,136,.30)}
#bd .name{font-size:14px;font-weight:600;word-break:break-all}
#bd .meta{color:var(--muted);margin-top:2px}
#bd .meta strong{color:var(--fg);font-weight:600}
#bd .hash{display:block;font-size:11px;margin-top:2px}
#bd code{font:11px ui-monospace,Consolas,monospace}
#bd .h{margin:16px 0 6px;font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
#bd .tiles{display:flex;flex-direction:column;gap:6px}
#bd .tile{display:flex;gap:10px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:6px;
 cursor:pointer}
#bd .tile:has(input:checked){border-color:var(--accent);background:rgba(0,150,136,.10)}
#bd .chips{display:flex;flex-wrap:wrap;gap:6px}
#bd .chip{display:inline-flex;gap:6px;align-items:center;padding:4px 12px 4px 8px;border:1px solid var(--line);
 border-radius:999px;cursor:pointer}
#bd .chip:has(input:checked){border-color:var(--accent);background:rgba(0,150,136,.10)}
#bd input[type=radio],#bd input[type=checkbox]{margin:0;accent-color:var(--accent)}
#bd .field{display:grid;grid-template-columns:150px 1fr;gap:10px;align-items:center;margin:14px 0 0}
#bd .field span{color:var(--muted)}
#bd select,#bd input[type=number]{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);
 border-radius:6px;padding:5px 8px}
#bd select{width:100%}
#bd input[type=number]{width:80px}
#bd select:focus,#bd input:focus{outline:none;border-color:var(--accent)}
#bd .queue{transition:opacity .15s}
#bd .queue.off{opacity:.4;pointer-events:none}
#bd .note{margin:14px 0 0;color:var(--muted);font-size:12px}
#bd .warn{margin:12px 0 0;padding:8px 10px;border-left:3px solid #e0a030;background:rgba(224,160,48,.12);border-radius:4px}
#bd .foot{display:flex;justify-content:flex-end;gap:8px;padding:12px 22px;border-top:1px solid var(--line)}
#bd button{font:inherit;min-width:96px;padding:6px 16px;border-radius:6px;cursor:pointer}
#bd button.primary{color:#fff;background:var(--accent);border:1px solid var(--accent);font-weight:600}
#bd button.secondary{color:var(--fg);background:transparent;border:1px solid var(--line)}
#bd button:hover{filter:brightness(1.1)}
</style>
<body id="bd"><div class="main">{BODY}</div><div class="foot">{FOOTER}</div>
<script>
var picked = function (name) { var c = document.querySelector("input[name=" + name + "]:checked"); return c ? c.value : ""; };
var queue = document.querySelector(".queue");
var sync = function () { if (queue) { queue.classList.toggle("off", picked("action") === "library_only"); } };
document.querySelectorAll("input[name=action]").forEach(function (r) { r.onchange = sync; });
sync();
document.getElementById("cancel").onclick = function () { window.orca.close(); };
document.getElementById("send").onclick = function () {
  var plates = [];
  document.querySelectorAll("input[data-plate]").forEach(function (box) {
    if (box.checked) { plates.push(parseInt(box.getAttribute("data-plate"), 10)); }
  });
  var folder = document.getElementById("folder");
  window.orca.submit({action: picked("action"), plates: plates,
    copies: parseInt(document.getElementById("copies").value, 10) || 1, filament: picked("filament"),
    folder: folder && folder.value ? parseInt(folder.value, 10) : null});
};
</script>
</body></html>
"""


def ask(
    offer: Offer,
    create_window,
    modal_style,
    runtime,
    say,
    cancel: threading.Event,
    *,
    target_name: str,
    folders=None,
    default_folder: int | None = None,
):
    """Show the window and wait for the person (plugin thread). ``None`` for a close, a cancel or the fence."""
    if runtime.context.closed:
        return None
    answer = Answer(runtime.context)
    if not runtime.add_waiter(answer):
        return None
    window, kind = None, None
    try:
        window = create_window(
            render(offer, say, target_name=target_name, folders=folders, default_folder=default_folder),
            say("window.title"),
            600,
            600,
            on_close=answer.on_close,
            style=modal_style,
            on_submit=answer.on_submit,
        )
        kind, data = answer.wait(cancel)
        return parse(data, offer, folders=folders) if kind == "submitted" else None
    finally:
        runtime.remove_waiter(answer)
        if window is not None and kind != "submitted":
            try:
                window.close()  # deferred by the host (CallAfter): never waits for the UI thread
            except Exception:  # noqa: BLE001 -- a window the host already destroyed
                pass
