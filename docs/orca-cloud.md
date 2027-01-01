# OrcaBamDude

Send sliced plates from OrcaSlicer to a [BamDude](https://github.com/kainpl/bamdude) print farm and watch its printers
without leaving the slicer. BamDude is a self-hosted server that archives prints and runs a farm of Bambu Lab printers;
this plugin talks to its HTTP API with an API key, so it works across a reverse proxy and from outside the farm's
network.

## What it does

- **The farm's printers in OrcaSlicer's device list**, under their BamDude names, with state, temperatures, progress,
  AMS and camera on the Device tab, whose controls act through BamDude. A printer with two extruders shows both, with each AMS on the side it feeds.
- **Print and Send go to the farm.** OrcaSlicer's own buttons open a window over the sliced file: print when the queue
  allows, queue it to start by hand, or only put it in the BamDude library, in the folder you choose; how many copies;
  filament chosen by BamDude, an external spool, or the slots chosen in OrcaSlicer. A printer's queue or the farm's
  Auto-Queue. Send can also put the file in the library without the window.
- **Sends are followed** while OrcaSlicer is open: queued, printer chosen, printing, first layer, done, failed or
  cancelled, each once. A send repeated after a lost answer never queues a second copy.
- **A BamDude tab**: connection settings with a step-by-step check, the farm with live monitoring and camera snapshots,
  sending from an export folder, the history of sends, and a button that opens BamDude.

## What it needs

- OrcaSlicer 2.5 or newer, with *Preferences → Developer → Use printer agents instead of print hosts*. Sending needs
  2.5.0-rc or newer; an older 2.5 build shows the farm and the camera only.
- A BamDude server with the slicer connector, and an API key for the plugin. The connection check in the tab names
  every permission the key lacks. The Device tab's controls and sending from the export folder need a BamDude newer
  than 0.7.5; everything else works with 0.7.5.
- Used in OrcaSlicer on Windows 11; on Linux and macOS only its own tests have run, OrcaSlicer itself has not been tried there.

## More

- How to install, create the key, connect and use it:
  [docs.bamdude.top/addons/orca-bamdude](https://docs.bamdude.top/addons/orca-bamdude/)
  ([українською](https://docs.bamdude.top/uk/addons/orca-bamdude/))
- Source, issues and every release: [github.com/kainpl/orca-bamdude](https://github.com/kainpl/orca-bamdude)
- Licence: AGPL-3.0
