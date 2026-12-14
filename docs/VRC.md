# LunarTube-VRC — VRChat Direct Links

Automatically download YouTube videos and hand out **direct links** that anyone can paste into
a VRChat in-world video player. One self-contained Docker container: YTPTube + embedded Caddy
HTTPS edge + configurable link expiry.

```
YouTube ──yt-dlp──> /downloads/files/vrc/ ──> GET /vrc/<file>.mp4 ──> Caddy (HTTPS) ──> VRC video player
                          ^                              ^
                   retention sweeper              Range requests (seeking)
                   (YTP_VRC_RETENTION_DAYS)       public route, no auth
```

## How it works

1. Download videos as usual (queue, presets, scheduled tasks). Point a preset's output path at
   the VRC library folder (`/downloads/files/vrc` in the container) — or just drop files there.
2. When a download completes inside the library folder, the app logs a **VRC Direct Link**
   (visible in the UI log feed) like:
   `https://vrc.example.com/vrc/My Video Title.mp4 (link expires 2027-03-14)`
3. Paste that URL into any VRC video player. The route supports HTTP Range requests, so seeking works.
4. After `YTP_VRC_RETENTION_DAYS` the file is swept automatically and the link dies
   (`410 Gone`, then `404`).

## Endpoints

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/vrc/library` | yes | JSON index: name, size, modified, `expires_at`, direct `url` per video |
| `GET/HEAD /vrc/{file}` | **no** (public) | Serve the video with `Accept-Ranges`, correct MIME, cache + expiry headers |

Supported containers: `.mp4`, `.m4v`, `.webm` (what VRChat players accept — no `.mkv`).

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `YTP_VRC_PATH` | `<download_path>/vrc` | Library folder served at `/vrc/` |
| `YTP_VRC_PUBLIC_URL` | *(empty)* | Base URL for generated links, e.g. `https://vrc.example.com`. Empty falls back to `http://localhost:<port>` |
| `YTP_VRC_RETENTION_DAYS` | `0` | Days before a video file is deleted. `0` = keep forever |
| `YTP_CADDY_ENABLED` | `false` | Run the embedded Caddy edge proxy in the same container |
| `YTP_VRC_SITE` | `:8443` | Caddy site address: real domain = automatic Let's Encrypt; `:8443` = plain HTTP (for tunnels) |
| `YTP_ACME_EMAIL` | *(empty)* | Email for Let's Encrypt account |
| `YTP_CADDY_FILE` | `/etc/caddy/Caddyfile` | Override Caddyfile location |

## Quick start

```bash
git clone <your-fork-url> && cd LunarTube-VRC
# .env (optional): YTP_VRC_PUBLIC_URL=https://vrc.example.com  YTP_VRC_RETENTION_DAYS=90
docker compose -f compose.vrc.yaml up -d --build
```

- UI/API: `http://localhost:8081`
- Direct links: `http://localhost:8443/vrc/<file>.mp4` (HTTP mode)

### HTTPS modes

| Mode | Setup | Notes |
|---|---|---|
| **Real domain** (recommended) | DNS A/AAAA record → your public IP, publish ports `80`/`443`, set `YTP_VRC_SITE=videos.example.com` | Caddy obtains/renews Let's Encrypt certs automatically. Required for Quest/Android playback |
| **Cloudflare Tunnel / Tailscale Funnel** | Tunnel → `http://localhost:8443`, leave `YTP_VRC_SITE=:8443` | The tunnel terminates TLS; no open ports needed |
| **LAN only** | `YTP_VRC_SITE=:8443` | Plain HTTP works on PC VRC with "Allow Untrusted URLs"; **Quest/Android refuse non-HTTPS hosts** |

The image grants Caddy `cap_net_bind_service` so it can bind 80/443 while running as non-root.

## VRChat-side requirements

From VRChat's video player allowlist rules (2026):

- **Your domain is not on the trusted allowlist.** Viewers must enable
  **Settings → Allow Untrusted URLs**, or you add your domain to the world's
  **Video Player Allowed Domains** field on [vrchat.com](https://vrchat.com/home/content/worlds)
  (required for Public/Group Public instances).
- **VRChat on Android/Quest will not play video from a non-HTTPS host.** Use a real domain or a
  tunnel that provides TLS.
- Tracked/shortened URLs must resolve directly to your domain (no redirect chains through
  non-allowlisted hosts).
- Fun fact: `*.googlevideo.com` *is* allowlisted, but those URLs expire and can be IP-locked —
  which is exactly why this fork downloads and self-hosts.

## Preset recommendation (VRC-friendly downloads)

In a preset, target the library folder and prefer H.264/AAC MP4 (universally playable in VRC):

- **Path / output folder:** the VRC library folder (container: `/downloads/files/vrc`)
- **Format:** `bestvideo[ext=mp4][height<=?1080]+bestaudio[ext=m4a]/best[ext=mp4][height<=?1080]`
- **Merge output format:** `mp4`
- Keep filenames URL-safe if you can (spaces are fine — links are percent-encoded automatically)

## Expiry / retention

- Expiry is based on file modification time + `YTP_VRC_RETENTION_DAYS`.
- A background sweeper runs every 6 hours and on library listing; expired files are deleted and
  logged. Requests to expired links get `410 Gone` until the sweeper removes the file, then `404`.
- `0` disables expiry entirely (links live forever).

## Development notes

- Fork hygiene: upstream stays as the `upstream` git remote; fork changes are additive
  (`app/features/vrc/`, `container/caddy/`, `compose.vrc.yaml`, `docs/VRC.md`) plus small hooks
  in `app/main.py`, `app/library/config.py`, `Dockerfile`, `container/start-services.sh`.
- The media route is `public=True` on purpose: VRC clients cannot authenticate.
- Note: when `YTP_BGUTIL_ENABLED=false`, `start-services` execs the app directly and Caddy is
  skipped. Keep bgutil enabled (the default) for the all-in-one setup.
