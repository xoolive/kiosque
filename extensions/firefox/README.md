# Kiosque for Firefox

Displays article text already delivered by **Rugbyrama and La Dépêche** directly
inside the original article. No Python installation, credentials, network
requests or telemetry at runtime. No generic fallback or other sites enabled.

## Install

Requires Firefox 142+. The addon ID is permanently `kiosque@xoolive.org`.

For permanent installation, download the **Mozilla-signed XPI** from the private
[xoolive/kiosque-firefox releases](https://github.com/xoolive/kiosque-firefox/releases).
Access requires permission to that repository. In Firefox: `about:addons` →
gear menu → **Install Add-on From File…**. Remove the earlier temporary extension
first. Install newer signed XPIs the same way; no automatic updater is configured.

The private release pipeline is prepared separately. Until its first successful
publication, there is no signed XPI to download. Non-listed on Mozilla means
absent from its catalogue, not invisible to Mozilla's reviewers.

For temporary development installation: open
`about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on…** and select
this directory's `manifest.json`. This disappears when Firefox restarts.

## Use and limits

Click **Kiosque** on an article to replace its body with the supplied JSON-LD
text and hide its associated subscription block. Click again to restore.
Reloading the page also restores it.

- Only HTTPS Rugbyrama and La Dépêche pages and their subdomains.
- No missing content is downloaded; completeness is not guaranteed.
- Unsupported or ambiguous pages remain unchanged; a **!** badge and tooltip
  explain failure.
- The title, introduction and navigation stay in place. Body links, images,
  embeds and inline formatting are not reconstructed.
- Permissions: `activeTab` and `scripting`, only after clicking.
- No credentials or Mozilla signing keys are included in this repository or XPI.
- Respect publishers' terms and authors' rights.

## Shared rules and development

`website-rules.js` is generated from the two existing Python extractors, without
importing Kiosque or accessing configuration:

```sh
uv run tools/export_firefox_sites.py
uv run tools/export_firefox_sites.py --check
cd extensions/firefox
npm ci
npm test
npm run lint
npm run package
```

Node.js 22+ is required for development. The local ZIP is **unsigned**, not the
permanently installable XPI. It contains only the seven runtime files.
Optional integration tests accept `RUGBYRAMA_HTML` and `LADEPECHE_HTML` paths.

Official private builds add `kiosque-build.json` with exact public source and
private orchestration revisions. It binds a signed XPI to both commits and
prevents an incorrect resume from relabelling a different build.

Source code and unsigned checks remain here; manual signing and all downloadable
release artifacts live in the private distribution repository. Its workflow
supports read-only `verify`, new `publish`, and no-resubmission `resume`.
