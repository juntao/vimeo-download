#!/usr/bin/env python3
"""
Download all videos from a Vimeo account using API listing + yt-dlp.

Works with all Vimeo plans including Plus and Free.
For private videos, temporarily sets them to unlisted, downloads, then restores.

Requires: yt-dlp (brew install yt-dlp / pip install yt-dlp)
Token scopes: public, private, video_files, edit

Usage:
    python3 download_plus.py YOUR_TOKEN
    python3 download_plus.py YOUR_TOKEN -o ~/my-videos --browser chrome
    python3 download_plus.py YOUR_TOKEN --dry-run
"""

import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API_BASE = "https://api.vimeo.com"
PER_PAGE = 100
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def api_request(endpoint: str, token: str, method: str = "GET", data: dict = None) -> dict:
    """Make an authenticated request to the Vimeo API."""
    url = endpoint if endpoint.startswith("http") else f"{API_BASE}{endpoint}"
    body = json.dumps(data).encode() if data else None
    req = Request(url, data=body, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.vimeo.*+json;version=3.4",
        "Content-Type": "application/json",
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


def set_privacy(video_id: str, token: str, view: str) -> dict:
    """Change a video's privacy setting."""
    return api_request(
        f"/videos/{video_id}?fields=uri,link,privacy",
        token, "PATCH", {"privacy": {"view": view}},
    )


def download_with_ytdlp(
    url: str, dest_template: str, browser: str, use_dash: bool = False
) -> tuple[bool, str]:
    """Download a video using yt-dlp. Returns (success, error_message)."""
    cmd = [
        "yt-dlp",
        "--cookies-from-browser", browser,
        "-o", dest_template,
        "--no-overwrites",
        "--no-playlist",
    ]
    if use_dash:
        # Force non-HTTPS protocol to avoid 302 redirect issues
        cmd.extend(["-f", "bv*[protocol!=https]+ba[protocol!=https]/bv*+ba/b"])

    cmd.append(url)

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            return False, result.stderr.strip()[-300:]
        return True, ""
    except subprocess.TimeoutExpired:
        return False, "timeout (>15 min)"
    except Exception as e:
        return False, str(e)


def fetch_all_videos(token: str) -> list:
    """Fetch all videos with pagination."""
    videos = []
    page = 1
    while True:
        data = api_request(
            f"/me/videos?per_page={PER_PAGE}&page={page}"
            f"&fields=uri,name,created_time,duration,link,privacy",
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
        description="Download all Vimeo videos (works with Plus/Free plans)")
    parser.add_argument("token", help="Vimeo API access token")
    parser.add_argument("-o", "--output", default="./vimeo-videos", help="Output directory")
    parser.add_argument("--dry-run", action="store_true", help="List videos without downloading")
    parser.add_argument("--browser", default="safari",
                        help="Browser for cookie extraction (default: safari)")
    parser.add_argument("--start", type=int, default=1, help="Start from video # (1-indexed)")
    args = parser.parse_args()

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Verify token
    print("Verifying account...")
    try:
        verify = api_request("/oauth/verify", args.token)
        scope = verify.get("scope", "")
        account = verify.get("user", {}).get("account", "unknown")
        user_name = verify.get("user", {}).get("name", "unknown")
        print(f"  User: {user_name}")
        print(f"  Account: {account}")
        print(f"  Scopes: {scope}")

        if "video_files" not in scope:
            print("\n⚠️  Token missing 'video_files' scope.")
            print("   Regenerate with: public, private, video_files, edit")
            sys.exit(1)
        if "edit" not in scope:
            print("\n⚠️  Token missing 'edit' scope. Cannot change privacy for private videos.")
            print("   Regenerate with: public, private, video_files, edit")
            print("   Without edit, only public/unlisted videos can be downloaded.")
    except HTTPError as e:
        print(f"  Token verification failed: {e}")
        sys.exit(1)

    # Check yt-dlp
    try:
        subprocess.run(["yt-dlp", "--version"], capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        print("\n⚠️  yt-dlp not found. Install it:")
        print("   brew install yt-dlp  (macOS)")
        print("   pip install yt-dlp   (Linux/Windows)")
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
        privacy_counts = Counter(
            v.get("privacy", {}).get("view", "?") for v in videos
        )
        for i, v in enumerate(videos, 1):
            priv = v.get("privacy", {}).get("view", "?")
            dur = v.get("duration", 0)
            m, s = divmod(dur, 60)
            print(f"  {i}. [{priv}] {v['name']} [{m}:{s:02d}]")
        print(f"\nPrivacy breakdown: {dict(privacy_counts)}")
        return

    # Download
    failed = []
    skipped = 0
    downloaded = 0
    has_edit = "edit" in scope

    for i, v in enumerate(videos, 1):
        if i < args.start:
            continue

        name = unique_names[i - 1]
        video_id = v["uri"].split("/")[-1]
        privacy = v.get("privacy", {}).get("view", "nobody")

        if video_exists(out_dir, name):
            print(f"[{i}/{len(videos)}] {name} — exists, skipping")
            skipped += 1
            continue

        print(f"[{i}/{len(videos)}] {name} (privacy: {privacy})")

        # If private, temporarily make unlisted
        changed_privacy = False
        download_url = v["link"]

        if privacy in ("nobody", "password", "disable"):
            if not has_edit:
                print(f"  ⚠ Skipping private video (no edit scope)")
                failed.append({"index": i, "name": v["name"],
                               "reason": "private video, no edit scope"})
                continue
            try:
                resp = set_privacy(video_id, args.token, "unlisted")
                download_url = resp.get("link", download_url)
                changed_privacy = True
                print(f"  → Set to unlisted")
            except Exception as e:
                print(f"  ✗ Privacy change failed: {e}")
                failed.append({"index": i, "name": v["name"],
                               "reason": f"privacy change failed: {e}"})
                continue

        # Download — try default format first, fall back to DASH on 302 error
        dest = str(out_dir / f"{name}.%(ext)s")
        ok, err = download_with_ytdlp(download_url, dest, args.browser)

        if not ok and "302" in err:
            print(f"  ⚠ HTTP 302 error, retrying with DASH format...")
            ok, err = download_with_ytdlp(download_url, dest, args.browser, use_dash=True)

        # Restore privacy
        if changed_privacy:
            try:
                set_privacy(video_id, args.token, privacy)
                print(f"  → Restored to {privacy}")
            except Exception as e:
                print(f"  ⚠ Failed to restore privacy to {privacy}: {e}")

        if ok:
            print(f"  ✓ Done")
            downloaded += 1
        else:
            print(f"  ✗ FAILED: {err[:150]}")
            failed.append({"index": i, "name": v["name"], "reason": err[:300]})

        # Small delay to avoid rate limits
        time.sleep(0.5)

    # Summary
    print(f"\n{'='*60}")
    print(f"Done! Output: {out_dir}")
    print(f"  Downloaded: {downloaded} | Skipped: {skipped} | Failed: {len(failed)}")

    total_files = sum(1 for f in out_dir.iterdir() if f.suffix in VIDEO_EXTS)
    print(f"  Total video files on disk: {total_files}")

    if failed:
        print(f"\nFailed ({len(failed)}):")
        for f in failed:
            print(f"  {f['index']}. {f['name']}: {f['reason'][:100]}")
        with open(out_dir / "failed.json", "w") as fp:
            json.dump(failed, fp, indent=2)
        print(f"\nFailed list saved to {out_dir / 'failed.json'}")
        print(f"Retry: python3 {sys.argv[0]} {args.token} --start <N>")


if __name__ == "__main__":
    main()
