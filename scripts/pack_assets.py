#!/usr/bin/env python3
"""Download, verify, and package Claw 2 asset packs into deterministic zip archives."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import http.client
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

RELEASE_INDEX_URL = "https://captainclawnet.github.io/Claw2/release-index.json"
UPSTREAM_OWNER = "captainclawnet"
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}


def install_root(pack: str) -> str:
    """Return the relative VFS directory inside assets/ for a given pack name."""
    if pack == "BaseAssets":
        return "BaseAssets"
    if pack == "Strings":
        return "LangAssets"
    return f"LangAssets/{pack}"


def validate_rel_path(rel_path: str) -> str:
    """Validate that an asset path is a safe relative POSIX path."""
    if not rel_path or "\\" in rel_path or rel_path.startswith("/"):
        raise ValueError(f"Unsafe asset path: {rel_path!r}")
    parts = PurePosixPath(rel_path).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Unsafe asset path traversal: {rel_path!r}")
    return "/".join(parts)


def fetch_bytes(url: str, max_attempts: int = 5, timeout: int = 60) -> bytes:
    """Fetch URL bytes with exponential backoff on transient HTTP/network errors."""
    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "claw2-assets-packs/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code not in RETRYABLE_HTTP_CODES or attempt == max_attempts:
                raise
            retry_after = err.headers.get("Retry-After") if err.headers else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else min(30.0, 2.0 ** (attempt - 1))
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as err:
            last_err = err
            if attempt == max_attempts:
                raise
            delay = min(30.0, 2.0 ** (attempt - 1))
        time.sleep(delay)
    assert last_err is not None
    raise last_err


def sha256_file(path: Path) -> tuple[int, str]:
    """Return (byte_size, sha256_hex) for a file on disk."""
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            hasher.update(chunk)
            size += len(chunk)
    return size, hasher.hexdigest()


def verify_cached_file(path: Path, expected_size: int, expected_sha256: str) -> bool:
    """Return True if path exists and matches expected size and SHA-256."""
    if not path.is_file():
        return False
    if path.stat().st_size != expected_size:
        return False
    size, digest = sha256_file(path)
    return size == expected_size and digest == expected_sha256


def download_asset(
    pack: str,
    tag: str,
    entry: dict,
    staging_dir: Path,
    local_cache: Path | None,
) -> tuple[str, Path, bool]:
    """Resolve one asset from local cache or download and verify it.

    Returns (zip_arcname, source_path, was_reused).
    """
    rel_path = validate_rel_path(str(entry["path"]))
    asset_name = str(entry["asset"])
    expected_size = int(entry["size"])
    expected_sha256 = str(entry["sha256"]).lower()
    zip_arcname = f"{install_root(pack)}/{rel_path}"

    if local_cache is not None:
        cached_path = local_cache / zip_arcname
        if verify_cached_file(cached_path, expected_size, expected_sha256):
            return zip_arcname, cached_path, True

    encoded_asset = urllib.parse.quote(asset_name, safe="")
    url = f"https://github.com/{UPSTREAM_OWNER}/{pack}/releases/download/{urllib.parse.quote(tag, safe='')}/{encoded_asset}"
    data = fetch_bytes(url)
    if len(data) != expected_size:
        raise ValueError(
            f"{pack}/{rel_path}: size mismatch (expected {expected_size}, got {len(data)})"
        )
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise ValueError(
            f"{pack}/{rel_path}: SHA-256 mismatch (expected {expected_sha256}, got {digest})"
        )

    dest_path = staging_dir / zip_arcname
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(data)
    return zip_arcname, dest_path, False


def package_pack(
    pack: str,
    pack_meta: dict,
    out_dir: Path,
    local_cache: Path | None,
    workers: int,
) -> Path:
    """Download/verify all files for one pack and write <pack>-<tag>.zip."""
    tag = str(pack_meta["tag"])
    expected_manifest_sha256 = str(pack_meta["manifest_sha256"]).lower()

    manifest_url = (
        f"https://github.com/{UPSTREAM_OWNER}/{pack}/releases/download/"
        f"{urllib.parse.quote(tag, safe='')}/manifest.json"
    )
    raw_manifest = fetch_bytes(manifest_url)
    actual_manifest_sha256 = hashlib.sha256(raw_manifest).hexdigest()
    if actual_manifest_sha256 != expected_manifest_sha256:
        raise ValueError(
            f"{pack} ({tag}): manifest.json SHA-256 mismatch "
            f"(expected {expected_manifest_sha256}, got {actual_manifest_sha256})"
        )

    manifest = json.loads(raw_manifest.decode("utf-8"))
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{pack} ({tag}): manifest.json has no files")

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{pack}-{tag}.zip"
    tmp_zip_path = out_dir / f"{pack}-{tag}.zip.tmp"

    staging_dir = Path(tempfile.mkdtemp(prefix=f"claw2-{pack}-"))
    try:
        resolved: list[tuple[str, Path, bool]] = []
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [
                pool.submit(download_asset, pack, tag, entry, staging_dir, local_cache)
                for entry in entries
            ]
            for fut in as_completed(futures):
                resolved.append(fut.result())

        resolved.sort(key=lambda item: item[0])
        reused_count = sum(1 for _, _, reused in resolved if reused)
        downloaded_count = len(resolved) - reused_count

        with zipfile.ZipFile(
            tmp_zip_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as zf:
            for arcname, src_path, _ in resolved:
                info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, src_path.read_bytes())

        tmp_zip_path.replace(zip_path)
        zip_size = zip_path.stat().st_size
        print(
            f"[ok] {pack} ({tag}): {len(resolved)} files "
            f"(reused={reused_count}, downloaded={downloaded_count}) -> "
            f"{zip_path.name} ({zip_size} bytes)"
        )
        return zip_path
    finally:
        if tmp_zip_path.exists():
            tmp_zip_path.unlink()
        shutil.rmtree(staging_dir, ignore_errors=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-url", default=RELEASE_INDEX_URL)
    parser.add_argument("--save-index", type=Path, default=None)
    parser.add_argument("--packs", default="all", help='Comma-separated pack names or "all"')
    parser.add_argument("--out", type=Path, default=Path("dist"))
    parser.add_argument("--local-cache", type=Path, default=None)
    parser.add_argument("--workers", type=int, default=4)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    raw_index = fetch_bytes(args.index_url)
    index = json.loads(raw_index.decode("utf-8"))

    packs_map = index.get("packs")
    if not isinstance(packs_map, dict) or not packs_map:
        raise ValueError("release-index.json contains no packs")

    if args.save_index is not None:
        args.save_index.parent.mkdir(parents=True, exist_ok=True)
        args.save_index.write_bytes(raw_index)

    if args.packs.strip().lower() == "all":
        selected = list(packs_map.keys())
    else:
        selected = [p.strip() for p in args.packs.split(",") if p.strip()]
        unknown = [p for p in selected if p not in packs_map]
        if unknown:
            raise ValueError(f"Unknown packs requested: {', '.join(unknown)}")

    for pack in selected:
        package_pack(
            pack=pack,
            pack_meta=packs_map[pack],
            out_dir=args.out,
            local_cache=args.local_cache,
            workers=args.workers,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
