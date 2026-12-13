# claw2-assets-packs

Pre-packaged `.zip` archives of the upstream [Claw 2](https://github.com/captainclawnet/Claw2) web asset packs, indexed from [`https://captainclawnet.github.io/Claw2/release-index.json`](https://captainclawnet.github.io/Claw2/release-index.json).

Downstream builds (such as `claw2-ps5`) can download one `.zip` per asset pack from the [`latest`](https://github.com/manoma080/claw2-assets-packs/releases/tag/latest) release instead of fetching thousands of individual small files from upstream GitHub releases.

## Release Format

- **Single release**: tag `latest`, name `latest`.
- **Asset naming**: `<PackName>-<tag>.zip` (for example `BaseAssets-v1.0.4.zip`, `Strings-v1.0.5.zip`, `EN-v1.0.3.zip`).
- **Archive layout**: Each zip preserves the exact VFS directory layout expected by Claw 2 (`BaseAssets/...`, `LangAssets/...`, `LangAssets/<LANG>/...`), so extracting directly into `assets/` produces the complete directory tree.
- **Version retention**: When upstream publishes a new pack version, the sync workflow adds `<PackName>-<new-tag>.zip` to the `latest` release **without deleting** older `<PackName>-<old-tag>.zip` archives.

## Automation

- [`scripts/pack_assets.py`](scripts/pack_assets.py) fetches `release-index.json`, verifies each pack's `manifest.json` SHA-256 against the index, verifies every individual file's size and SHA-256 against `manifest.json`, and builds deterministic `.zip` archives.
- [`scripts/detect_changes.py`](scripts/detect_changes.py) compares upstream `release-index.json`, the tracked `release-index.json`, and the assets currently attached to the `latest` release.
- [`.github/workflows/sync-assets.yml`](.github/workflows/sync-assets.yml) runs daily (and on manual `workflow_dispatch`) to package any new or updated packs and attach them to `latest`.

## Credits

All game assets and manifests are published by the upstream [captainclawnet/Claw2](https://github.com/captainclawnet/Claw2) project and belong to their respective owners.
