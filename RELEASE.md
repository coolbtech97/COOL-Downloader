# Publishing a small update

1. Use the original Windows release account on the signing computer. The private key is protected by Windows DPAPI in the local COOL Release Signing folder. Keep an encrypted system backup. Losing access can require a manual trust update. Do not run the initialization command again.
2. Edit the app sources and increase VERSION in maintenance.py. Keep the public key pinned. Test in a separate copy of the installed application. Run the tests below. Do not publish files with credentials, personal paths or test data.
3. Commit and push the reviewed sources to main. Use the full 40-character source commit ID. Source changes alone do not release to clients.
4. From the clean checkout run the commands below using the installed private Python. Check that the release number and source commit match. Push stable.json last.
5. Use Check updates on a test install. Confirm both download and installation, then verify restart and run Repair scan.

~~~powershell
$python = Join-Path $env:LOCALAPPDATA 'Programs\COOL Downloader\runtime\python.exe'
& $python -B test_updates.py
git status --short
git add -- 'COOL Downloader.pyw' maintenance.py
git commit -m 'Prepare the next COOL Downloader release'
git push origin main
& $python -B publish.py (git rev-parse HEAD)
if ($LASTEXITCODE -ne 0) { throw 'Signing failed' }
git add -- stable.json
git commit -m 'Release signed update'
git push origin main
~~~

The publisher requires a GitHub-authenticated Git client to push. When using a connected GitHub integration, commit the source first, sign the returned commit ID locally, and commit only the resulting manifest afterward. Never put the signing key or an access token in the repository. Do not sign changes you have not reviewed.

The update feed is limited to the two application files listed in maintenance.py. For native tool or runtime changes, test and ship a separate compatible installer. If a published app release needs reverting, publish the last working code with a higher version and a new signature.
