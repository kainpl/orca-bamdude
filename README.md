# OrcaBamDude

[![CI](https://github.com/kainpl/orca-bamdude/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/kainpl/orca-bamdude/actions/workflows/ci.yml)

An OrcaSlicer plugin that sends sliced plates to a [BamDude](https://github.com/kainpl/bamdude) print farm over
its HTTP API.

[Українською](README.uk.md)

**The full guide — installing, creating the API key, connecting and everyday use — is on the documentation site:
[docs.bamdude.top/addons/orca-bamdude](https://docs.bamdude.top/addons/orca-bamdude/).**

## What it does

- **Your farm's printers in OrcaSlicer's device list.** With the BamDude printer agent chosen, the printers your key
  may see appear under their BamDude names, with their state, temperatures, progress, AMS and camera on the Device
  tab. A printer with two extruders (H2D, X2D, H2C) shows both, with each AMS on the side it feeds, so OrcaSlicer
  also matches filament to the AMS on the left extruder.
- **The Device tab's controls work through BamDude.** Light, pause, resume and stop, temperatures, fans, speed,
  axes, AMS loading and unloading, drying, RFID, slot filament and K-profiles, the printer's options and its
  calibrations go to the farm as BamDude's own commands, under the key's rights and BamDude's own rules.
- **Print and Send go to the farm.** OrcaSlicer's own Print and Send buttons open a window over the plugin's copy of
  the sliced file: print as soon as the queue allows, queue it and start it by hand, or only put the file in BamDude's
  library, and in which library folder; how many copies; filament chosen by BamDude, from the external spool, or
  from the AMS slots you chose in OrcaSlicer. Send can also put the file in the library without the window.
- **What you sent is followed.** For a day, while OrcaSlicer is open: in the queue, printer chosen, printing, first
  layer started, finished, failed or cancelled — each said once.
- **The BamDude tab.** Connection settings with a step-by-step check, the farm with live monitoring and a camera
  picture, sending sliced files from an export folder to the AutoQueue, the history of what was sent, and Open
  BamDude.

### How it differs from BamDude's Virtual Printer

BamDude also takes prints through its Virtual Printer, which pretends to be a Bambu printer on the network. This
plugin is the other way in: it talks to BamDude's HTTP API with an API key, so it works across a reverse proxy or
from outside the farm's LAN, and a plate lands in a printer's queue or the AutoQueue exactly as if it had been queued
in BamDude's web interface.

## Requirements

- **OrcaSlicer 2.5.0-rc or newer**, with *Preferences → Developer → Use printer agents instead of print hosts*
  enabled. On an older 2.5 build, or one whose version cannot be read, the plugin still monitors and shows the
  camera but does not send, and the tab says why. Earlier OrcaSlicer releases have no plugins at all; use the Virtual Printer there.
  The plugin has been tried in OrcaSlicer on Windows 11; on Linux and macOS only its tests have run, not OrcaSlicer.
- **A BamDude server with the slicer connector** (`/api/v1/connector/`), which is on by default. A server that
  cannot file the plugin's uploads into library folders puts them in the library's root, and the tab says so.
- **A BamDude API key** for the plugin. What the plugin can do follows the key's rights: `printers:read` for the
  device list, `camera:view` for the camera, `library:upload` + `library:read_all` to put files in the library,
  `queue:create` + `library:read_all` to queue them, the key's **Control Printer** right for the Device tab's
  controls (reading K-profiles needs only **Read Status**). The tab's connection check names any right that is
  missing, and says apart what only the Device tab's controls lack. A key can read every library file its owner can.

## Installing and updating

**From OrcaSlicer's Plugin Hub.** Signed in to Orca Cloud in OrcaSlicer, open
[OrcaBamDude in the Plugin Hub](https://cloud.orcaslicer.com/p/3f28a583359d) and
subscribe. *Plugins → Install plugin* in OrcaSlicer opens the Plugin Hub too; find OrcaBamDude there. Back in
*Plugins*, click *Refresh* if it is not listed yet and tick *Activate*. New versions come through the Plugin Hub.

**From a file.** Download `orca_bamdude_any.whl` from [Releases](https://github.com/kainpl/orca-bamdude/releases),
check it against the release's `SHA256SUMS`, and install it in OrcaSlicer: *Plugins → Install local plugin*. An
update is the same file name: install it over the old one, then activate the plugin again.

Either way, OrcaSlicer asks for the plugin's permissions again for every new version. The settings stay.

**Switching between the two.** To OrcaSlicer a file and the Plugin Hub are two installations, each with its own
settings. Remove one, then install the other: the new one offers the other's settings — the connection, the export
and library folders — in the BamDude tab, and nothing of them applies until you press **Use these settings**. The
address set for a printer preset carries over as it is. The history of sends stays with the installation that made
them.

### Permissions

OrcaSlicer asks once, when the plugin starts, for what it needs:

- **its own threads** — to talk to the farm without holding up OrcaSlicer's window;
- **reading OrcaSlicer's temporary model files** — the sliced file Print and Send hand over;
- **a local camera relay on 127.0.0.1** — OrcaSlicer's video player cannot send an API key, so the plugin passes the
  farm's stream to it from your own computer;
- **the farm address you configured**, and nothing else;
- **reading the export folder**, if you set one;
- **opening the BamDude dashboard** in your browser — your server's address only.

If you answer **No**, OrcaSlicer turns the plugin off; turn it on again with *Plugins → Activate*. The addresses that
refusal was about are then not asked for again until you ask for them in the tab ("Ask at the next start") or change
them, so one refusal does not come back at every start. A new address saved in the tab is asked for at the next start
of OrcaSlicer.

## Setting up

1. Create a key in BamDude: *Settings → API Keys → Create Key*, with **Read Status**, **Manage Queue** and **Manage
   Library**, and **Control Printer** if the Device tab's buttons should work.
2. Open the **BamDude** tab, enter the server address as you open BamDude in a browser, port included, paste the key
   into the key field, and save. A saved key is never shown: a key pasted into the field replaces it, an empty field
   keeps it, and *Remove the saved key* removes it. **Advanced** is only for an `https://` server with a self-signed
   certificate — paste its CA certificate as **PEM text**, never a file path; certificate checks are never switched
   off — or a proxy that needs headers of its own. A plain `http://` address needs neither. After a new address,
   restart OrcaSlicer and allow it.
3. **Check the connection** in the tab: it goes step by step and says what is missing.
4. In your printer preset choose *Printer Agent → BamDude* and **save the preset**: the agent belongs to the saved
   preset, and until it is saved the farm's printers do not come into the Device list. Then pick a farm printer on the
   Device tab. The first time, OrcaSlicer asks for an access code: any code will do — the farm's API key is what
   counts. OrcaSlicer remembers every printer it has seen, so after a new key or a server restore old entries stay in
   the list; the guide says how to clear them.

**The API key is stored in plain text** in OrcaSlicer's plugin configuration file (`orca_plugins/config.json` in
OrcaSlicer's data folder), as OrcaSlicer stores every plugin's settings. Once saved it is never shown in the tab, and
it is sent nowhere but to your server. The file is OrcaSlicer's, not the plugin's: clearing the plugin's data or
reinstalling it keeps the address, the key and the certificate.

### Another address for one printer preset

A printer preset can point the plugin at another address of the farm — say, the LAN address at the farm and a public
one elsewhere — with its own CA. Edit it under *Printer settings → Printer Agent → choose BamDude again →
Capabilities: Configure… → BamDudePrinter*; "Restore to global" removes it. Only the address and the CA come from a
preset: the API key and the proxy headers always come from the tab, because preset files are exported and synced.

### After a server restore, a new address or a new key

The plugin's printers belong to one server, its data and one key. After you restore BamDude from a backup, change its
address or change the key, OrcaSlicer shows "Connect … failed" at every start until you choose the printer again on
the Device tab; the old entries stay under *My Device*, which is OrcaSlicer's own list. To move a farm to another
machine, use BamDude's backup and restore: a byte-for-byte copy at the same address cannot be told apart from the
original.

### The plugin's log

OrcaSlicer's own log says only that a send failed. The plugin keeps its own, `logs/orca-bamdude.log` in its folder
under OrcaSlicer's data folder (`%APPDATA%\OrcaSlicer` on Windows): `orca_plugins/plugin_data/orca_bamdude_any` for a
wheel file, `orca_plugins/plugin_data/_subscribed/<account>/<plugin id>` for the Plugin Hub. It holds OrcaSlicer's
version and whether sending is on, every notification, every send's outcome with its reason — and, when the plugin
itself could not write its history or copy the file, the error's kind and number — a connection to the server lost
and found again, a refused printer. It never holds the server's address, the API key, an access code, a proxy header
or a file path. It is kept to about 1.5 MB: three files of 512 KB.

## Using it

- **Print** offers the queue first; **Send** offers the library first and queues nothing unless you choose to. A
  notification says where the file went. After Send, OrcaSlicer's own message speaks of "the printer's storage" —
  that is OrcaSlicer's text; the file is in BamDude's library.
- **The library folder** the window starts with is the one chosen on the BamDude tab, for each server; with
  **Send puts the file in the library without the window** ticked there, Send and Send all put the file in it
  without asking. Both are saved the moment they change, without Save. A folder that cannot take the file
  leaves it in the library's root, and the notification says so.
- **The file's name** is the one in OrcaSlicer's dialog. OrcaSlicer's Linux AppImage can lose a name with Cyrillic or
  other non-Latin letters, and its dialog then shows an empty one: the plugin names the file after the objects on the
  plate instead. To choose the name yourself, type it in OrcaSlicer's dialog before sending.
- **A printer BamDude cannot reach** (switched off, say). OrcaSlicer's Print waits for the printer's firmware version,
  which the plugin passes on only when BamDude has read it from the printer; without it, Print's Send button stays
  grey after "Synchronizing device information timed out". Use Send: after the same wait of about half a minute it
  opens the plugin's window, where the plate can still go to the queue. With **Send puts the file in the library
  without the window** ticked, Send puts the file in the library instead; untick it to queue the plate this way.
- **A printer that is printing or paused.** OrcaSlicer's own Print dialog keeps its Send button grey with "The
  printer is busy with another print job" while the printer prints, is paused, prepares a print or changes
  filament: OrcaSlicer checks this itself, and the plugin passes on the printer's real state, which the Device tab
  needs. BamDude would take the plate: its queue waits for the printer. Use Send: its window offers **Print when the
  queue allows**, and the plate waits in the printer's queue. With **Send puts the file in the library without the
  window** ticked, untick it first. A paused queue in BamDude stops nothing here: the plate is queued and waits.
- **The slots you chose in OrcaSlicer** — AMS slots or an external spool, on a printer with two extruders the left
  or the right one — can be kept for a single plate when the printer's current state still shows them; otherwise
  the window says so and BamDude chooses.
- **Cancel** in OrcaSlicer's dialog returns at once; if the farm already had the request, the plugin asks it to stop
  what has not started. Cancel in the plugin's window sends nothing; OrcaSlicer's dialog then shows its general
  "Failed to send the print job", and the plugin's notification says the send was cancelled.
- **An answer the farm did not give in time** is shown as *not confirmed yet*, never as a failure, and is checked
  again when OrcaSlicer starts. Check it in the tab's history rather than sending the same plate twice.
- **The export folder** (optional) is for sliced files already on disk — plates sliced and exported earlier, or
  files from someone else — not the plate open now, which goes with Print and Send. Its path is set and saved in
  its own block on the tab; OrcaSlicer asks to read a new folder at its next start. The tab lists the sliced 3MF
  files in it, and **Send to the AutoQueue** puts one in the library and its plates in the AutoQueue: BamDude
  picks a free printer of the model the file was sliced for, which it reads from the file. The window asks only
  the plates (all ticked), copies, filament and library folder. The AutoQueue needs a key that may queue and is
  not limited to some printers, and a BamDude that takes the model from the file; otherwise a notification says
  so before anything is sent. The tab also deletes one or all of the listed files; OrcaSlicer asks before each
  delete, unless the plugin has Full access in its plugin settings.
- **The Device tab's buttons** act through BamDude, on the printer you connected, while BamDude reaches it. Without
  the key's Control Printer right OrcaSlicer says "This printer is not configured with the hardware this control needs." and nothing is sent;
  a command BamDude refuses — a print running, say — is shown in a notification with BamDude's reason. Some of
  OrcaSlicer's controls have no BamDude counterpart, and OrcaSlicer says "This control is not supported on this printer.": the flashing light,
  the buzzer, the air filter, camera recording, timelapse and resolution, drying by humidity, raw G-code, firmware
  updates, the H2C nozzle rack, the calibrations OrcaSlicer runs as a file, and the buttons of its printer-error
  window that resume, stop or ignore. On a printer with two extruders the speed button shows no level, and loading or
  unloading the external spool from the Device tab is refused: BamDude cannot tell which holder OrcaSlicer meant.
- **Live monitoring** in the tab reads the whole farm while it is on, and stays on until you switch it off, after a
  restart of OrcaSlicer too. While OrcaSlicer is minimised it reads nothing. "Refresh" reads once.
- **Notifications** appear on OrcaSlicer's Prepare and Preview tabs; the BamDude tab's history shows each send's last
  step.

## Development

Python 3.12 (the version OrcaSlicer embeds) and the standard library only; the tests need `pytest` (and Node.js for
the pages' own script — those tests are skipped without it).

```bash
pip install -r requirements-dev.txt
python -m pytest
ruff check . && ruff format --check .
python tools/build_wheel.py      # dist/orca_bamdude_any.whl
```

The tests never reach a network beyond `127.0.0.1` and never need OrcaSlicer or a BamDude server. Work lands on `dev`;
`main` holds released code. How to contribute and how releases are cut: [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[GNU Affero General Public License v3.0](LICENSE), the same licence as BamDude.
