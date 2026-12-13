#!/usr/bin/env python3
"""Detect Claw 2 asset packs that need packaging and upload to the `latest` release."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import urllib.request

RELEASE_INDEX_URL = "https://captainclawnet.github.io/Claw2/release-index.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-url", default=RELEASE_INDEX_URL)
    parser.add_argument("--local-index", type=Path, default=Path("release-index.json"))
    parser.add_argument("--save-upstream", type=Path, required=True)
    parser.add_argument("--release-assets-file", type=Path, default=None)
    parser.add_argument("--force-packs", default="")
    parser.add_argument("--github-output", type=Path, default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    req = urllib.request.Request(
        args.index_url,
        headers={"User-Agent": "claw2-assets-packs/1.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw_upstream = resp.read()

    args.save_upstream.parent.mkdir(parents=True, exist_ok=True)
    args.save_upstream.write_bytes(raw_upstream)

    upstream = json.loads(raw_upstream.decode("utf-8"))
    upstream_packs = upstream.get("packs", {})

    local_packs: dict = {}
    local_raw: bytes | None = None
    if args.local_index.is_file():
        local_raw = args.local_index.read_bytes()
        local_packs = json.loads(local_raw.decode("utf-8")).get("packs", {})

    existing_assets: set[str] = set()
    if args.release_assets_file and args.release_assets_file.is_file():
        existing_assets = {
            line.strip()
            for line in args.release_assets_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }

    forced = {p.strip() for p in args.force_packs.split(",") if p.strip()}
    unknown_forced = sorted(forced - set(upstream_packs.keys()))
    if unknown_forced:
        raise ValueError(f"Unknown force_packs: {', '.join(unknown_forced)}")

    changed: list[str] = []
    for pack, meta in upstream_packs.items():
        tag = str(meta["tag"])
        zip_name = f"{pack}-{tag}.zip"
        local_meta = local_packs.get(pack, {})
        manifest_changed = local_meta.get("manifest_sha256") != meta.get("manifest_sha256")
        missing_on_release = zip_name not in existing_assets
        if missing_on_release or manifest_changed or pack in forced:
            changed.append(pack)

    index_changed = local_raw != raw_upstream
    changed_csv = ",".join(changed)
    print(f"changed_packs={changed_csv}")
    print(f"index_changed={'true' if index_changed else 'false'}")

    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as fh:
            fh.write(f"changed_packs={changed_csv}\n")
            fh.write(f"index_changed={'true' if index_changed else 'false'}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
