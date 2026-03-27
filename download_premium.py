#!/usr/bin/env python3
"""
Download all videos from a Vimeo account using API direct download links.

Requires: Standard, Pro, Business, Premium, or Enterprise plan.
Token scopes: public, private, video_files

Usage:
    python3 download_premium.py YOUR_TOKEN
    python3 download_premium.py YOUR_TOKEN -o ~/my-videos --dry-run
"""

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_BASE = "https://api.vimeo.com"
PER_PAGE = 100
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def api_get(endpoint: str, token: str) -> dict:
    """Make an authenticated GET request to the Vimeo API."""
    url = endpoint if endpoint.startswith("http") else f"{API_BASE}{endpoint}"
    req = Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.vimeo.*+json;version=3.4",
    })
    with urlopen(req) as resp:
        return json.loads(resp.read())


def sanitize_filename(name: str) -> str:
    """Remove characters that are problematic in filenames."""
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    name = name.strip('. ')
    return name[:200] if name else "untitled"


def make_unique_names(videos: list) -> dict:
    """Generate unique filenames, appending video ID for duplicates."""
    names = [sanitize_filename(v["name"]) for v in videos]
    counts = Counter(names)
    dupe_names = {n for n, c in counts.items() if c > 1}

    result = {}
    for i, v in enumerate(videos):
        sname = sanitize_filename(v["name"])
        video_id = v["uri"].split("/")[-1]
        if sname in dupe_names:
            result[i] = f"{sname} ({video_id})"
        else:
            result[i] = sname
    return result


def video_exists(out_dir: Path, name: str) -> bool:
    """Check if a video file with this name already exists."""
    return any(
        (out_dir / f"{name}{ext}").exists() and (out_dir / f"{name}{ext}").stat().st_size > 0
        for ext in VIDEO_EXTS
    )


def download_file(url: str, dest: Path, retries: int = 3):
    """Download a file with retry logic and progress output."""
    for attempt in range(1, retries + 1):
        try:
            req = Request(url)
            with urlopen(req) as resp:
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                with open(dest, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 1024)  # 1MB chunks
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            pct = downloaded * 100 // total
                            mb = downloaded / (1024 * 1024)
                            total_mb = total / (1024 * 1024)
                            print(f"\r  {mb:.1f}/{total_mb:.1f} MB ({pct}%)", end="", flush=True)
                print()
                return
        except (HTTPError, URLError, OSError) as e:
            print(f"\n  Attempt {attempt}/{retries} failed: {e}")
            if attempt < retries:
                time.sleep(2 ** attempt)
            else:
                raise


def get_best_download(video: dict) -> dict | None:
    """Pick the source/original file from download links."""
    downloads = video.get("download")
    if not downloads:
        return None
    # Prefer "source" quality
    for d in downloads:
        if d.get("quality") == "source":
            return d
    # Fallback: highest resolution by width
    return max(downloads, key=lambda d: d.get("width", 0) or 0)


def fetch_all_videos(token: str) -> list:
    """Fetch all videos with pagination."""
    videos = []
    page = 1
    while True:
        data = api_get(
            f"/me/videos?per_page={PER_PAGE}&page={page}"
            f"&fields=uri,name,created_time,duration,link,privacy,download",
            token,
        )
        videos.extend(data.get("data", []))
        total = data.get("total", len(videos))
        print(f"  {len(videos)}/{total}...")
        if data.get("paging", {}).get("next"):
            page += 1
        else:
            break
    return videos


def main():
    parser = argparse.ArgumentParser(
        description="Download all Vimeo videos (Standard/Pro/Business/Premium/Enterprise)")
    parser.add_argument("token", help="Vimeo API access token")
    parser.add_argument("-o", "--output", default="./vimeo-videos", help="Output directory")
    parser.add_argument("--dry-run", action="store_true", help="List videos without downloading")
    parser.add_argument("--start", type=int, default=1, help="Start from video # (1-indexed)")
    args = parser.parse_args()

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Verify token and plan
    print("Verifying account...")
    try:
        verify = api_get("/oauth/verify", args.token)
        scope = verify.get("scope", "")
        account = verify.get("user", {}).get("account", "unknown")
        print(f"  Account: {account}")
        print(f"  Scopes: {scope}")
        if "video_files" not in scope:
            print("\n⚠️  Token missing 'video_files' scope. Regenerate with: public, private, video_files")
            sys.exit(1)
    except HTTPError as e:
        print(f"  Token verification failed: {e}")
        sys.exit(1)

    # Fetch videos
    print("\nFetching video list...")
    manifest_path = out_dir / "manifest.json"
    if manifest_path.exists() and args.start > 1:
        print("  Loading cached manifest...")
        with open(manifest_path) as f:
            videos = json.load(f)
    else:
        videos = fetch_all_videos(args.token)
        with open(manifest_path, "w") as f:
            json.dump(videos, f, indent=2)

    unique_names = make_unique_names(videos)
    print(f"\n{len(videos)} videos total.\n")

    if args.dry_run:
        for i, v in enumerate(videos, 1):
            dl = get_best_download(v)
            if dl:
                size = f"{dl['size'] / (1024*1024):.1f} MB" if dl.get("size") else "? MB"
                quality = dl.get("quality", "?")
            else:
                size = "NO DOWNLOAD LINK"
                quality = "—"
            print(f"  {i}. [{quality}] {v['name']} ({size})")

        no_dl = sum(1 for v in videos if not get_best_download(v))
        if no_dl:
            print(f"\n⚠️  {no_dl} videos have no download link.")
            print("   This usually means your plan doesn't support API downloads.")
            print("   Try download_plus.py instead (uses yt-dlp).")
        return

    # Download
    failed = []
    skipped = 0
    downloaded = 0

    for i, v in enumerate(videos, 1):
        if i < args.start:
            continue

        name = unique_names[i - 1]
        dl = get_best_download(v)

        if not dl:
            print(f"[{i}/{len(videos)}] {name} — NO DOWNLOAD LINK")
            failed.append({"index": i, "name": v["name"], "reason": "no download link"})
            continue

        if video_exists(out_dir, name):
            print(f"[{i}/{len(videos)}] {name} — exists, skipping")
            skipped += 1
            continue

        ext = dl.get("type", "video/mp4").split("/")[-1]
        if ext == "quicktime":
            ext = "mov"
        dest = out_dir / f"{name}.{ext}"

        size_mb = dl["size"] / (1024 * 1024) if dl.get("size") else 0
        print(f"[{i}/{len(videos)}] {name} ({size_mb:.1f} MB)")

        try:
            download_file(dl["link"], dest)
            downloaded += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            failed.append({"index": i, "name": v["name"], "reason": str(e)[:300]})
            # Clean up partial file
            if dest.exists():
                dest.unlink()

    print(f"\n{'='*60}")
    print(f"Done! Output: {out_dir}")
    print(f"  Downloaded: {downloaded} | Skipped: {skipped} | Failed: {len(failed)}")
    if failed:
        print(f"\nFailed:")
        for f in failed:
            print(f"  {f['index']}. {f['name']}: {f['reason'][:100]}")
        with open(out_dir / "failed.json", "w") as fp:
            json.dump(failed, fp, indent=2)
        print(f"\nRetry: python3 {sys.argv[0]} {args.token} --start <N>")


if __name__ == "__main__":
    main()
