# CS2 Chat Translator

Standalone Windows desktop overlay for local multilingual chat translation. V19 is a development snapshot, not a production release.

## Current functionality

- Local Argos Translate 1.11.0 with langdetect 1.0.9.
- Read-only discovery of the game's ordinary console log.
- Y/U shortcuts for all/team translation composition, passive overlay, and draft preservation.
- Enter queues translation and requests focus restoration without waiting for inference. Copy the completed result for manual delivery, or use the opt-in native confirmation-key practice-session test.
- Separate reset controls for window size and position; automatic recovery from undersized saved geometry and minimum size constraints.
- F9 in game or Ctrl+Alt+F9 opens settings.

Automatic message delivery is disabled in the V19 entry point. The optional user-triggered native configuration test is described in [native delivery](docs/NATIVE_DELIVERY.md). The optional mock development mode records commands in memory only, never executes them. No live external console connection exists. Reserve Y/U for the translator and rebind native game chat separately. The customer build uses passive foreground-scoped key detection. The native Windows subclass hotkey experiment is disabled after reports of the overlay disappearing before composer activation; it remains available only through explicit test injection. Windows may still decline foreground activation, and the bounded click fallback remains. Local focus diagnostics record transition events; the separate fatal crash log may contain source paths. Real game menu detection and same-process match detection remain incomplete.

## Run from source (Windows, Python 3.11 x64)

For a new environment:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe local_translate.py --setup
.\.venv\Scripts\python.exe local_translate.py --verify-offline
.\.venv\Scripts\python.exe v19_chat.py
```

Setup downloads dependencies and models; runtime is intended to operate offline. Close any previous translator instance first. If you already have a working V18 environment, use that environment's Python to run v19_chat.py instead. V19 uses separate settings but shares the existing instance mutex and model resources.

The graphical V19 installer supports fresh installations and updates of its own installation, with directory selection, preparation progress, Start menu and optional desktop shortcuts. It preserves offline models and V19 settings; a dedicated runtime avoids overwriting V18. The setup executable requires internet access if required components or models are absent. It is unsigned and intended for testing. See [packaging notes](docs/PACKAGING.md).

Use the V19 entry point only. Historical cloud-bridge and simulated-input code remains in the recovered baseline, but the V19 path uses local translation and disables automated sending. No cloud service credentials, gateway implementation, or native bridge script are included.

## Tests

```powershell
python -m compileall -q .
python -m unittest -v test_v19_chat test_native_cfg_delivery
```

On Linux use `xvfb-run -a python -m unittest -v test_v19_chat`. These GUI regression tests mock foreground ownership and translation responses. They do not establish real inference quality, native Windows game focus, or matchmaking compatibility.

## Privacy and distribution

No user configuration, gameplay logs, model weights, private infrastructure, or historical repository data is included. Chat text is intended to stay local in the V19 runtime; local timing logs contain language, timing and outcome metadata. Do not submit personal logs or configuration in public issues.

Source is publicly viewable. An application license has not yet been selected, and the full dependency/model license audit remains outstanding. No production release is implied.

## System tray and updates

The notification-area icon provides Settings, Show translator, Hide translator, Check for updates and Exit. Hide pauses Y/U until Show or Settings. Update checks are explicitly requested, require CS2 to be closed and run separately from offline translation. Only stable GitHub releases are compared; the checker opens the official release page for a newer release and never installs automatically. No stable release has been published yet. The pystray dependency is provisioned on install/update.
