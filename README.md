# Vimeo Bulk Video Downloader

Download all videos from your Vimeo account at their original quality — then close your account with confidence.

This project provides two Python scripts for different Vimeo subscription tiers:

| Script | Plans | Method | Quality |
|--------|-------|--------|---------|
| `download_premium.py` | Standard, Pro, Business, Premium, Enterprise | Vimeo API direct download links | Original source file |
| `download_plus.py` | Plus, Free (and all paid plans) | Vimeo API listing + yt-dlp | Original or best available |

Both scripts are **zero-dependency** (only Python 3.10+ standard library), except `download_plus.py` which requires [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Why This Exists

Vimeo's web interface lets you download videos one at a time. If you have hundreds (or thousands) of videos and want to migrate away, that's not practical. The Vimeo API *can* return direct download links — but only for paid plans at the **Standard tier or above**. If you're on Plus or Free, the `download` and `files` fields in the API response are simply absent.

This project solves that gap. For Plus/Free users, it uses the API to list your videos, temporarily adjusts privacy settings so yt-dlp can access them, downloads each video, and restores the original privacy — all automatically.

## Getting a Vimeo API Access Token

1. Go to [developer.vimeo.com](https://developer.vimeo.com/) and log in with your Vimeo account
2. Click **My Apps** → **Create an app** (or select an existing one)
3. Give it any name (e.g., "Video Downloader")
4. Under **Authentication**, scroll to **Generate a Personal Access Token**
5. Select the required scopes:

   | Script | Required Scopes |
   |--------|----------------|
   | `download_premium.py` | `public`, `private`, `video_files` |
   | `download_plus.py` | `public`, `private`, `video_files`, **`edit`** |

   > **Why `edit`?** The Plus/Free script needs to temporarily change video privacy settings to allow yt-dlp to access private videos. Without `edit`, private videos cannot be downloaded.

6. Click **Generate** and copy the token

> ⚠️ **Keep your token secret.** It grants access to your entire Vimeo account. Delete the app after you're done downloading.

## Quick Start

### For Standard/Pro/Business/Premium/Enterprise Users

```bash
# List all videos (dry run)
python3 download_premium.py YOUR_TOKEN --dry-run

# Download everything to ./vimeo-videos/
python3 download_premium.py YOUR_TOKEN

# Download to a custom directory
python3 download_premium.py YOUR_TOKEN -o ~/my-videos
```

### For Plus/Free Users

First, install yt-dlp:
```bash
# macOS
brew install yt-dlp

# Linux
pip install yt-dlp

# Windows
winget install yt-dlp
```

Then make sure you're **logged into Vimeo** in your browser (Safari or Chrome).

```bash
# List all videos (dry run)
python3 download_plus.py YOUR_TOKEN --dry-run

# Download everything (uses Safari cookies by default)
python3 download_plus.py YOUR_TOKEN

# Use Chrome cookies instead
python3 download_plus.py YOUR_TOKEN --browser chrome

# Download to a custom directory
python3 download_plus.py YOUR_TOKEN -o ~/my-videos
```

### Resuming Interrupted Downloads

Both scripts automatically skip already-downloaded files. Just run the same command again:

```bash
# Safe to re-run — skips existing files
python3 download_plus.py YOUR_TOKEN
```

If you want to start from a specific video number (useful for very large libraries):

```bash
python3 download_plus.py YOUR_TOKEN --start 500
```

## How It Works

### Premium Script (`download_premium.py`)

1. Authenticates with the Vimeo API using your token
2. Fetches all videos with pagination (`GET /me/videos`)
3. For each video, reads the `download` field which contains direct links to the source file
4. Picks the "source" quality (original upload) or falls back to the highest resolution
5. Downloads the file via HTTP with retry logic
6. Saves a `manifest.json` with all video metadata

### Plus/Free Script (`download_plus.py`)

1. Fetches all videos via API (same as above)
2. For each video, checks the privacy setting:
   - **Public/unlisted**: downloads directly with yt-dlp
   - **Private ("nobody")**: temporarily sets to "unlisted" via API, downloads, then restores to "nobody"
   - **Password-protected**: temporarily sets to "unlisted", downloads, then restores to "password" (note: the original password is preserved by Vimeo)
3. yt-dlp authenticates using your browser cookies (Safari/Chrome)
4. If a direct HTTP download fails (302 redirect error), automatically retries with DASH format
5. Generates unique filenames by appending the Vimeo video ID when duplicate titles exist

## Edge Cases & Lessons Learned

### The 302 Redirect Problem

Vimeo serves original source files through a redirect chain: `player.vimeo.com → CDN URL`. For some videos (especially older ones or recently-changed privacy), the redirect target is broken or expired. yt-dlp's HTTP downloader can't follow these redirects and fails with:

```
ERROR: unable to download video data: HTTP Error 302: Found
```

**Solution:** Force yt-dlp to use DASH protocol instead of direct HTTP:
```
-f "bv*[protocol!=https]+ba[protocol!=https]"
```

This downloads the video in small fragments through a different CDN path that works reliably. The quality is the same resolution — you get an MP4 instead of the original MOV container, but the video/audio content is identical.

The script handles this automatically: it tries the default format first, and if it gets a 302 error, retries with the DASH format selector.

### Duplicate Video Titles

Vimeo allows multiple videos with the same title (e.g., "My Gym" uploaded on different dates). Naively using the title as a filename means later videos overwrite earlier ones.

**Solution:** The script detects duplicate titles during the manifest scan and appends the Vimeo video ID to create unique filenames:
```
My Gym (53833536).mp4
My Gym (33437992).mp4
My Gym (33265790).mp4
```

### Cookie Extraction on macOS

yt-dlp extracts browser cookies to authenticate with Vimeo. On macOS:
- **Chrome**: Cookies are encrypted with a key stored in Keychain. If your terminal doesn't have Keychain access, extraction fails silently (`0 cookies extracted`). Safari is more reliable.
- **Safari**: Cookie extraction works without special permissions on macOS.
- **Recommendation**: Use `--browser safari` on macOS (the default).

### Privacy Restoration Safety

The script restores privacy settings immediately after each download, not in a batch at the end. This minimizes the window where your private videos are exposed as unlisted. If the script crashes mid-download, at most one video will be left as unlisted.

The unlisted URLs use a hash token (e.g., `https://vimeo.com/12345/a1b2c3d4`) that's not guessable, so even during the brief unlisted window, the video is not practically discoverable.

### Password-Protected Videos

When a video has `privacy.view = "password"`, the script changes it to "unlisted" for download, then restores it to "password". Vimeo preserves the original password — you don't need to re-enter it. However, if restoration fails (API returns 400), the video may be left as unlisted. The script logs these cases.

### Videos That Can't Be Downloaded

Some videos may fail permanently:
- **Deleted/corrupted videos**: Still appear in your library but return 404 or JSON parse errors. Check if they play on vimeo.com.
- **Videos with restrictive embed settings**: Rare, but some enterprise-managed videos may block all external access.
- **Rate limiting**: Vimeo may throttle API requests. The script includes a 0.5-second delay between videos.

### API Scopes and Plan Limitations

| Feature | Free | Plus | Standard+ |
|---------|------|------|-----------|
| `GET /me/videos` (list) | ✅ | ✅ | ✅ |
| `download` field in response | ❌ | ❌ | ✅ |
| `files` field in response | ❌ | ❌ | ✅ |
| `PATCH /videos/{id}` (edit privacy) | ✅* | ✅* | ✅* |

\* Requires `edit` scope on your access token.

## File Structure

```
vimeo-videos/
├── manifest.json              # Full metadata for all videos
├── My Video Title.mov         # Original source files (premium) or MP4 (plus)
├── My Video Title (12345).mp4 # Duplicate title with video ID
├── failed.json                # List of failed downloads (if any)
└── download.log               # Download progress log
```

## Requirements

- Python 3.10+
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (for `download_plus.py` only)
- A Vimeo account with videos
- A Vimeo API access token

## License

MIT
