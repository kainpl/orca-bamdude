# Changelog

## [Unreleased]

## [1.1.1] - 2027-01-01

- **The connection check names the rights the Device tab's buttons need.** With a key without **Control Printer** the
  check's last step said that everything the plugin uses is allowed, while every button of the Device tab was
  answered "This printer is not configured with the hardware this control needs.". It now says which rights the key
  lacks for the buttons, apart from those for sending, the farm's state and the camera, which work without them. With
  a BamDude that has no commands for the buttons yet, 0.7.5 among them, it says to update BamDude instead. The hint
  on the key field names **Control Printer** too.

## [1.1.0] - 2027-01-01

- **Works with BamDude 0.7.5; two things wait for a newer BamDude.** Connecting, Print, Send, the queue, the library
  folders, the camera and the history work as before. The Device tab's controls, and sending from the export folder,
  need a BamDude newer than 0.7.5: until then OrcaSlicer says it cannot do the first, and a notification refuses the
  second before anything is sent. A file from the export folder can be uploaded on BamDude's own library page.
- **A project with a Cyrillic name no longer arrives as `.gcode.3mf`.** OrcaSlicer's Linux AppImage can lose the whole
  name of a project when it has a single non-Latin letter, and hands the plugin an empty one; Send then put a file
  called `.gcode.3mf` in the library, and Print one called `plate.gcode.3mf`. The plugin now names such a file after
  the objects on the plate, with the plate's name or number when the project has several. A name OrcaSlicer does pass
  on, or one typed in its Send or Print dialog, is used as it is.
- **OrcaSlicer's Device tab controls the printer through BamDude.** The chamber light, pause, resume and stop, the
  bed, nozzle and chamber temperatures, the fans and the air duct, the print speed, homing and the axes, extruding,
  loading and unloading the AMS, retrying or stopping a filament change, drying, RFID refresh and AMS calibration,
  slot filament and the K-profile a slot uses, reading and editing the K-profile table, skipping objects, clearing a
  printer error, the printer's print options and AI detectors, and its device calibrations were answered "not
  supported" before; each now goes to the farm as one of BamDude's own printer commands, on the printer you
  connected, and BamDude's rules decide -- a refusal comes back as a notification with BamDude's reason. They need
  the key's Control Printer right (reading K-profiles only Read Status) and a BamDude with the printer commands for
  slicers; without them OrcaSlicer says "This printer is not configured with the hardware this control needs." and nothing is sent. The light,
  the speed level and the fans now show the printer's state. What BamDude has no command for stays "This control is not supported on this printer.":
  the flashing light, the buzzer, the air filter, camera recording, timelapse and resolution, drying by humidity, raw
  G-code, firmware, the H2C nozzle rack and the calibrations OrcaSlicer runs as a file. On a printer with two
  extruders the speed button shows no level, and loading the external spool from the Device tab is refused.
- **The export folder sends to the AutoQueue, and nothing else.** The tab's "Send to" list and its printer-model
  field are gone: the plate open in OrcaSlicer goes with Print (a printer's queue) and Send (the library), and a
  file sliced earlier goes from the export folder to the AutoQueue, where BamDude picks a free printer of the model
  the file was sliced for -- read by BamDude from the file, not typed. The window for such a file offers no action,
  only the plates (all ticked), copies, filament and library folder. The export folder's path moved out of the
  connection settings into its own block, with its own Save and a description of what the block is for. A key
  limited to some printers, or a BamDude that cannot read the model from the file, is told so in a notification
  before anything is sent.
- **The tab says what to do when OrcaSlicer greys out Print.** While a printer prints or is paused, OrcaSlicer's
  own Print dialog does not send ("The printer is busy with another print job"); the hint under **Send puts the
  file in the library without the window** says that Send, with the switch off, still queues the plate on that
  printer, where it waits. The README and the guide say the same.
- **The Ukrainian texts use the short dash.** Where the tab wrote the long em dash it now writes the en dash, as
  BamDude itself does: the long one was hard to read.
- **BamDude's reasons come in OrcaSlicer's language.** A refusal the plugin shows in BamDude's own words -- a send, a
  control on the Device tab, the history -- came in the server's language; it now comes in the one the plugin speaks:
  Ukrainian with OrcaSlicer in Ukrainian, English otherwise.

## [1.0.2] - 2026-12-06

- **OrcaSlicer's Plugin Hub gets 1.0.1's fixes.** 1.0.1 reached GitHub Releases only; this version is the same
  plugin, published to the Plugin Hub as well. Sending works from a Plugin Hub installation on Windows, a printer with
  one nozzle shows its nozzle, AMS and external spool, and the plugin's log says why it could not write its history
  or copy the file. The details are under 1.0.1.

## [1.0.1] - 2026-12-06

- **Sending works from a Plugin Hub installation on Windows.** Every Print and Send was refused with "the plugin
  could not write its history, so nothing was sent": a Plugin Hub installation keeps its data deeper in OrcaSlicer's
  folder, and the temporary file the history is written through ran past the 260-character path limit OrcaSlicer
  works within on Windows. The plugin's own file names are shorter now. Nothing was sent by the refused attempts.
- **A printer with one nozzle shows its nozzle, AMS and external spool in OrcaSlicer.** BamDude reports two nozzle
  entries for every printer, the second one empty on a P1, X1 or A1, and the plugin took that for a printer with
  two extruders it could not describe -- so the Device tab showed the bed's temperature and the file, and the Print
  dialog had no AMS to match filament to. An empty entry no longer counts as a nozzle.
- **The plugin's log says why it could not write its history or copy the file.** Such a refusal was logged as
  `code=journal` or `code=disk_error` alone; the line now also names the error's kind, its system error number and
  where it happened -- never the file's path. The README and the guide name the log's folder for a Plugin Hub
  installation too, not only for a wheel file.

## [1.0.0] - 2026-12-06

The first stable release. It needs BamDude 0.7.4 or newer, the first release with the slicer connector; putting
files into a library folder needs BamDude 0.7.5.

- **The plugin can be installed from OrcaSlicer's Plugin Hub.** Stable versions are published to Orca Cloud as
  well as to GitHub Releases, and an installation from the Plugin Hub finds its own settings and keeps its history
  in its own folder. Switching between the Plugin Hub and a wheel file keeps the settings: an installation that has
  none of its own offers the other's in the BamDude tab -- the connection and the folders -- and uses them once you
  press Use these settings; a printer preset's address carries over as it is.
- **Printers with two extruders (H2D, X2D, H2C) show both.** OrcaSlicer counted one extruder, so its Print
  dialog matched filament only against the right side and put a spool loaded in an AMS on the left one down as the
  external spool. The plugin now tells it about both extruders -- their temperatures, hotends, which slot feeds
  each -- and both external spools in their own holders, so the Device tab and the Print dialog show each AMS on
  its side and match filament to it, and choosing "The slots chosen in OrcaSlicer" in the plugin's window can
  name the left or the right external spool. When BamDude does not know all of it, nothing changes from before.
- **Sending works on OrcaSlicer 2.5.0-rc and every newer version.** It was enabled for 2.5.0-rc alone, so on
  2.5.3 Print and Send were refused with "this OrcaSlicer version is not supported for sending". An older 2.5
  build, or one whose version cannot be read, still monitors without sending, and the notice now says which
  version sending needs.
- **A log of its own.** OrcaSlicer's log says only that a send failed; the plugin now writes
  `orca_plugins/plugin_data/orca_bamdude_any/logs/orca-bamdude.log` in OrcaSlicer's data folder: OrcaSlicer's version and whether sending is
  on, every notification, every send's outcome with its reason, a connection to the server lost and found again,
  a refused printer. Never the server's address, the key, an access code or a proxy header; about 1.5 MB at most.
- **A library folder for what you send.** On the BamDude tab, choose the library folder files from OrcaSlicer
  go into; the send window starts with it and offers every folder your key may upload into. The folder is kept
  for each BamDude server separately. If the folder cannot take the file -- deleted meanwhile, no longer
  yours, a read-only share -- the file goes into the library's root and the notification says so; a file that
  was already in the library stays where it was, and the notification names that folder. The folder, like the
  switch below, is saved the moment it is chosen, without Save. It needs a BamDude
  server that files connector uploads into folders; with an older one the tab says files go to the root.
- **Delete files from the export folder.** The tab's export folder has **Delete** beside each file and **Clear
  the folder** for all of them, each asked once on the tab. Only the listed `.3mf` files are deleted, never
  other files or folders, and a file changed since the list was read is left alone. OrcaSlicer asks before
  each delete, unless the plugin has Full access in its plugin settings; a No stops the rest.
- The export folder's files are listed right after OrcaSlicer starts. Until the farm had been read once --
  a printer chosen, live monitoring or Refresh -- the first **List the files** came back empty.
- **Live monitoring stays on.** It reads the farm until you switch it off, and is on again when OrcaSlicer starts;
  it no longer switches itself off ten minutes after your last action in the tab. While OrcaSlicer is minimised it
  reads nothing, as before.
- **A tidier send window.** The file, its size and the printer sit together at the top, the action is a
  row of choices, and the buttons stay at the bottom; plates, copies and filament are dimmed while "Only put
  it in the library" is chosen. OrcaSlicer's own styles had pressed the text against the window's edge.
- **Send without the window.** A switch on the tab makes OrcaSlicer's Send and Send all put the file in the
  library folder at once, without the plugin's window. Print still opens the window, to choose the queue.
- **The API key is a field you can see.** The tab hid the key behind a list whose first choice was "Keep the saved
  key", so a person who found "A key is saved" did not know how to change it. The field is always there now: a key
  pasted into it replaces the saved one on Save, an empty field keeps it, and *Remove the saved key* removes it on
  Save. With no key saved, the tab says where to create one in BamDude and which rights to tick.
- **The certificate field says when it is needed.** The certificate authority and the proxy headers moved under
  **Advanced**, which opens by itself only when one of them is set, each with a line on when it is needed: the
  certificate only for an `https://` address with a certificate the system does not trust, the headers only for a
  proxy that asks for its own. A certificate kept beside an `http://` address is pointed out, since only a printer
  preset with an `https://` address can use it. The preset's own certificate field says the same.
- The server address field says to enter the address as BamDude opens in a browser, port included. The README points
  to the full guide on the documentation site, and says that clearing the plugin's data keeps its settings, which live
  in OrcaSlicer's own plugin configuration file.

## [1.0.0b1] - 2026-11-08

The first pre-release: OrcaBamDude sends plates from OrcaSlicer 2.5.0-rc to a BamDude farm and shows its printers. It
needs a BamDude server with the slicer connector (`/api/v1/connector/`), which no BamDude release has yet. It has been
tried in OrcaSlicer on Windows 11; on Linux and macOS only its tests have run.

- The plugin's host-independent core: connection settings that accept one server URL and refuse anything that could
  send the key elsewhere, an HTTP client that always verifies TLS (against a private CA pasted as PEM text, never a
  file path), never follows a redirect and reaches a server name at whichever of its addresses answers, a bounded
  reader for sliced 3MF files, the plugin's own hashed copy of
  the file being sent, and a journal that records every operation before its first request so a lost answer never
  queues the work twice. Its records are versioned and older ones stay readable, and the history shows what was
  sent to another server, or before a restore, as unknown -- it is never sent again from there. A record is written only
  over the revision it was read at, under a lock other OrcaSlicer processes honour, so an older view of it -- or a
  second OrcaSlicer still closing down -- can never undo a newer write, bring back a deleted record, replace a damaged
  one or forget a notification already shown. On Windows, a file read while another thread or OrcaSlicer process
  saves it is waited for, never taken for a damaged one.
- A local relay for the printer camera. OrcaSlicer's video player cannot send an API key or proxy headers, so it plays
  a fixed address on 127.0.0.1 behind a long secret, and the plugin opens the farm's stream for it with its own
  credentials. One viewer at a time; a stream the server ends after its time limit is reopened under the same viewer,
  which is where the server checks the key again; a camera that sends no picture is reported as such, never as
  working.
- One scheduler for everything the plugin reads from the farm. It asks only while something is on screen or tracked,
  never more often than the server allows, backs off when the server is slow or unreachable, asks again when an
  answer was cut off on the way, stops asking when the key or the address is wrong instead of retrying forever, and
  shows a printer it has not heard about for 30 seconds as unknown rather than idle.
- The plugin registers with OrcaSlicer 2.5 as a printer agent named "BamDude" and a "BamDude" tab, and asks for its
  permissions once, at start-up: its own threads, OrcaSlicer's temporary model files, a local camera relay, and the
  farm address you configured. If you answer No, OrcaSlicer turns the plugin off; when you turn it back on, the
  addresses that prompt was about are not asked for again until you ask for them in the tab or change them, so one
  refusal does not repeat on every start; a request in the tab, or a change, made before that refusal cannot bring
  the address back, and the tab says when a request was not recorded. A printer preset can point the plugin at another address of the farm; the
  API key and proxy headers always come from the tab, never from the preset, because presets are exported and
  shared. OrcaSlicer's own configuration editor never shows the key.
- Farm printers in OrcaSlicer's device list. Choosing the BamDude agent lists the printers your key may see whose
  model OrcaSlicer knows, under their BamDude names; the selected one shows its state, temperatures, progress, AMS
  and external spool on the Device tab, and its live camera through the local relay. Nothing BamDude does not know is
  shown as known: a printer BamDude cannot reach stays selectable -- the farm can still queue work for it through
  Send, while OrcaSlicer's Print waits for a firmware version BamDude has not read -- but its state and temperatures
  are left out, and a printer with two nozzles shows no nozzle temperature rather than the
  wrong one -- nor an external spool or an AMS on a side BamDude did not name. An AMS HT and an AMS 2 Pro show as
  what they are, and a slot shows a spool when the printer's own sensor says so, not because a filament was once set
  for it. When the farm stops answering, the plugin stops reporting and OrcaSlicer shows the printer offline about
  a minute after the last answer; it comes back by itself when the farm answers again. The camera plays only while
  the printer is connected and up to date and your key may watch it: it stops when the printer goes stale, is
  deselected, the connection or the key's rights change, or the plugin is turned off. After a restore, another key
  or another address, the earlier devices are not reused: OrcaSlicer says the printer belongs to an earlier BamDude
  connection, in English or Ukrainian as OrcaSlicer is set, and you choose it again. Without the tab open the plugin
  reads only the printer you selected, and turning the plugin off ends every request it had in flight.
- Print and Send from OrcaSlicer to the farm. Pressing Print or Send for a BamDude printer opens a window over the
  plugin's own copy of the sliced file -- its name, size and hash, its plates, the printer -- where you choose what
  BamDude does: print when the queue allows, add it to the queue and start it by hand, or only put it in the library;
  how many copies; whether BamDude chooses the filament or the external spool feeds it. Print offers the queue first;
  Send offers the library first and queues nothing you did not tick. Bed levelling, flow and nozzle offset
  calibration, timelapse and first layer inspection go as OrcaSlicer's dialog set them; vibration calibration is not
  supported by BamDude and you are told so. A notification says where the file went -- the printer's queue or only
  the library -- because OrcaSlicer's own message after Send speaks of the printer's storage. Cancel in OrcaSlicer's
  dialog returns at once; if the farm already had the request, the plugin asks it to stop what it has not yet
  started. Cancel in the plugin's window sends nothing and leaves OrcaSlicer's dialog free, with its general "Failed
  to send" while the notification says the send was cancelled. An answer the farm did not give in time is reported as not yet confirmed, never as failed, so the same
  plate is not sent twice; when OrcaSlicer starts again the plugin asks the farm what became of it and says so. The
  AMS slots you chose in OrcaSlicer can be kept for a single plate when the printer's current state shows them;
  otherwise the window says they cannot be kept and BamDude chooses. Sending is enabled for OrcaSlicer 2.5.0-rc.
- The BamDude tab. It shows where the connection comes from -- the tab or a printer preset -- and edits it: the
  address, the API key (kept, replaced or removed; never shown), proxy headers whose values are never shown, a
  certificate authority pasted as PEM text and the export folder. "Check the connection" goes step by step --
  OrcaSlicer's permission, reaching the server, the BamDude connector, the key, the printers, the rights -- names
  what is missing and says in a sentence why a step failed. The farm view reads every printer only while "Live monitoring" is on: it starts off and switches
  itself off, saying so, ten minutes after your last action in the tab; "Refresh" reads once. A camera picture of a
  printer, sending a file from the export folder to a printer or to the AutoQueue, the history of what was sent with
  its actions (check, go on, cancel what has not started, send as new after a confirmation) and Open BamDude are
  there too. In a printer preset's Capabilities the agent's own page edits that preset's address and CA only, with
  "Restore to global"; the key and the proxy headers always come from the tab. The tab carries BamDude's icon.
- What you sent is followed for a day while OrcaSlicer is open: a notification when it is in the queue, when BamDude
  chooses a printer for an AutoQueue job, when it starts, when the first layer starts, and when it finishes, fails
  or is cancelled -- each once, also after a restart, and a print run again counts as a new run. When BamDude can no
  longer follow a job (moved to another queue, its printer outside the key's printers, the server restored), you are
  told once; when the key loses its rights or the connector is switched off, following pauses with an explanation
  and the tab's "Follow again". The history shows each send's last milestone.
- A reproducible wheel build (`tools/build_wheel.py`) and releases from `v<version>` tags: the wheel and its
  checksums are attached to each GitHub release.
