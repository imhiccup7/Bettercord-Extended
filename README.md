# Bettercord Extended

Automated, zero-manual-merge overlay that applies 4 custom features on top of each clean release tag of [`Kevz-ozz/Bettercord-Patches`](https://github.com/Kevz-ozz/Bettercord-Patches) and publishes a single combined Morphe bundle (`.mpp`).

## Morphe Manager Source

Add this URL in Morphe Manager:

```
https://raw.githubusercontent.com/imhiccup7/Bettercord-Extended/main/patches-bundle.json
```

## Custom Additions

1. **Keep calls alive & low power** (`extensions/power` / `CallPower.kt`) — renewed partial wake lock, toggleable Wi-Fi lock, mid-sleep video pause, 3-minute idle disconnect guard, recent exit reason & Motorola BatteryCare warning.
2. **RNNoise noise suppression** (`extensions/rnnoise` / `libbc_rnnoise.so`, 4 ABIs, 16 KB page-aligned) — offline neural mic noise suppression replacing the Krisp UI picker with RNNoise / Standard / None.
3. **Online duration** (`onlineTime`) — tracks friends locally across Online, Idle, Do Not Disturb, and Offline / Invisible with a profile card and live status list (no polling, no network).
4. **Enhanced Bluetooth & microphone selector** (`extensions/audio` / `Handsfree.kt`) — accurate Bluetooth output icon/checkmark status on API <33 & 33+ plus a **Change Audio Input** microphone picker.

Also includes background debug-log throttling (`60s` when backgrounded, independent `Map` counters for noisy RTC stats).

## How Syncing Works

- `.github/workflows/sync-upstream.yml` checks daily for the latest `Kevz-ozz/Bettercord-Patches` release tag (no `git merge` or `git rebase`).
- It clones that clean tag, runs `overlay/custom_apply.py`, builds and checks the combined bundle (`build.py`, `--check-metadata`, `sync_release_meta.py --check`, `release_notes.py --check`), and publishes the GitHub Release + updates `patches-bundle.json` on `main`.
- If an upstream Discord bump shifts a module or anchor, the workflow stops safely, leaves the last working release and `patches-bundle.json` untouched, and opens a GitHub Issue with the exact log.

## Rebuilding RNNoise Native Libraries

```bash
bash overlay/extensions/rnnoise/native/build_native.sh
```
