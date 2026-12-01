# Firefox Extension

The standalone Kiosque extension supports **Rugbyrama and La Dépêche only**.
It displays text already transmitted in JSON-LD directly inside the article,
without Python, credentials, a local service or additional article requests.

The experiments on other sites were removed: reformatting open articles was not
the intended feature. The [site audit](firefox-site-audit.md) records observations,
not a list of enabled sites.

## Permanent private distribution

The source is public in `extensions/firefox/`. Signing and downloads live in
the separate private [xoolive/kiosque-firefox](https://github.com/xoolive/kiosque-firefox)
repository, following the Hoax model.

Its manually triggered GitHub Actions workflow signs the extension as **unlisted**
on Mozilla and publishes the signed XPI only in private GitHub releases.
Repository access is required. Mozilla still receives the extension and its
source for review. Review/signing delays are not guaranteed.

After the first successful release, download its signed XPI and install via
`about:addons` → gear menu → **Install Add-on From File…**.
Remove the temporary addon first. Updates use the same manual installation,
with a higher version and the same addon ID. No automatic updater is configured.

The extension requires Firefox 142+. Click its icon on an article; a second
click restores the original page. Missing text is not retrieved and completeness
is not guaranteed. Body images, links and embedded content are not reconstructed.

## Temporary development installation

1. Open `about:debugging#/runtime/this-firefox`.
2. Select **Load Temporary Add-on…**.
3. Choose `extensions/firefox/manifest.json`.
4. Refresh the article after reloading the addon.

The temporary extension disappears when Firefox restarts.

## Development

```sh
uv run tools/export_firefox_sites.py --check
cd extensions/firefox
npm ci
npm test
npm run lint
npm run package
```

The local ZIP is unsigned. Signing credentials never belong in the public
repository. See `extensions/firefox/README.md` for permissions and limitations.
