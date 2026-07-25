# Grinding & Polishing Machine — Android Control App

Android port of `grinding_polishing_gui.py`. Same three tabs (Manual
Control / Sample Run / Material Profiles) and same CSV/JSON logging —
`machine_protocol.py`, `run_logger.py`, `sample_logger.py`, and
`profile_store.py` are carried over completely unchanged. Only the
transport layer changed: `bluetooth_worker.py` replaces `pyserial` with
an Android Bluetooth Classic (SPP) connection to your HC-05/HC-06 module.

## 1. Pair the HC-05/HC-06 first

The app only connects to devices already paired in Android's Bluetooth
settings — it doesn't do discovery itself.

1. On the phone: **Settings → Bluetooth → Pair new device**
2. Select your module (often named `HC-05` or similar)
3. Enter the PIN when prompted — usually **1234** or **0000** (check your module)
4. Once paired, open this app, tap **Refresh**, and it'll show up in the device list

## 2. Building the APK

I can write the code, but actually compiling it into an installable
`.apk` needs the Android SDK/NDK toolchain downloaded, which isn't
possible in this sandbox (no internet access here). Pick whichever of
these is easiest for you:

### Option A — Buildozer on your own Linux machine / WSL
```bash
pip install buildozer
cd gp_android_app
buildozer -v android debug
```
First run downloads the Android SDK/NDK (a few GB) and takes a while.
The finished APK lands in `bin/*.apk`. Copy it to your phone and install
it (you'll need to allow "install from unknown sources" once).

### Option B — GitHub Actions (no local setup, free for public repos)
1. Push this folder to a GitHub repo
2. Add a workflow file `.github/workflows/build.yml`:
```yaml
name: Build APK
on: [push, workflow_dispatch]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - run: pip install buildozer cython
      - run: buildozer -v android debug
      - uses: actions/upload-artifact@v4
        with:
          name: apk
          path: bin/*.apk
```
3. Push, let the Action run (~20-30 min first time), then download the
   `apk` artifact from the Actions tab.

### Option C — Google Colab
Buildozer also runs fine in a Colab notebook (has internet + enough
disk), if you'd rather not touch GitHub Actions.

## 3. Where your data goes

Logs and `profiles.json` are stored in the app's private storage
(`context.getExternalFilesDir()`), normally at:
```
/storage/emulated/0/Android/data/org.yourlab.grindingpolishingcontrol/files/
```
Use a file manager app, or plug the phone into a PC via USB (MTP), to
pull CSVs off — Android 11+ hides this path from the built-in Files app,
so a third-party file manager or USB access is the reliable way to get
them.

## 4. Known limitations vs. the desktop app

- The live plot is a lightweight custom line-draw widget, not matplotlib
  (matplotlib is heavy and fragile to cross-compile for Android) —
  same data, simpler rendering.
- No "Export to..." save dialog (Android's scoped storage makes that
  fiddly) — files just live in the folder above; use your file manager's
  share/copy feature to move them wherever you need.
- Bluetooth Classic (SPP) only — if your module is BLE instead of
  Classic (HC-05/06 are Classic; HM-10 or most ESP32 setups are usually
  BLE), this won't connect and would need a different Bluetooth API.
