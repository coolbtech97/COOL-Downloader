# COOL Downloader

A Windows desktop application for saving authorized YouTube videos and playlists. It uses a private Python runtime, PySide6, yt-dlp, EJS, FFmpeg and Node.js. The queue supports concurrent transfers, pause, resume and retries.

## Version 1.2.0

Open **About** beside **Check updates** to view the installed app version, developer name and support number. **Copy number** copies the international number. **View on GitHub** opens this project.

On version 1.1, choose **Check updates**, then **Download and stage**. Confirm installation when ready. After the app restarts, check **About** for version 1.2.0.

## Updates and repair

Version 1.1 adds **Check updates** near the logo. The app checks at startup when due, hourly for the next daily check, and after failed lookups or downloads with a 30-minute cooldown. Download and installation are separate confirmations. Active transfers finish before installation. New jobs remain queued.

**Repair scan** verifies the two application files against the signed feed, checks the yt-dlp and EJS package records, and checks bundled executables. It can restore app code and engine packages, or use matching local tool copies with verified hashes. A broken runtime or missing browser can require the full installer and the small upgrade again. Python, Qt, Pillow, Node, FFmpeg and Firefox upstream versions are advisory. Those components are not automatically replaced.

App releases use a signed manifest and files pinned to a Git commit. Engine wheels are checked against PyPI SHA-256 digests, independently of the app signature. Failed post-install startup checks trigger rollback. Staging files are removed after completion. The app uses the existing local download queue and dedicated browser profile.

## Project scope

This repository contains the incremental update sources, not the 1.0 runtime or a standalone installer. On a computer with version 1.0, use the developer-provided 1.1 upgrade once. Later app releases use the in-app updater. See [RELEASE.md](RELEASE.md) for the publishing process.

No account profiles, private signing material, download history or media belong in this repository.
