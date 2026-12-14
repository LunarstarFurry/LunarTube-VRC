"""VRC direct-link routes: public video serving and library listing."""

import datetime as dt

from aiohttp import web

from app.features.core.utils import api_error_response
from app.features.vrc.service import PLAYABLE_EXTENSIONS, PLAYABLE_MIME, VrcService
from app.library.Utils import get_file
from app.library.router import route

CACHE_CONTROL: str = "public, max-age=3600"


def library_items(vrc: VrcService) -> list[dict]:
    root = vrc.root
    items: list[dict] = []
    if not root.is_dir():
        return items

    for entry in root.iterdir():
        if not entry.is_file() or entry.suffix.lower() not in PLAYABLE_EXTENSIONS:
            continue
        stat = entry.stat()
        expires = vrc.expires_at(entry)
        items.append({
            "name": entry.name,
            "size": stat.st_size,
            "modified": dt.datetime.fromtimestamp(stat.st_mtime, tz=dt.UTC).isoformat(),
            "expires_at": expires.isoformat() if expires else None,
            "url": vrc.direct_url(entry.name),
        })

    items.sort(key=lambda item: item["modified"], reverse=True)
    return items


@route("GET", "api/vrc/library", "vrc_library")
async def vrc_library(vrc: VrcService) -> web.Response:
    vrc.sweep()
    items = library_items(vrc)
    return web.json_response({
        "count": len(items),
        "path": str(vrc.root),
        "retention_days": vrc.retention_days,
        "items": items,
    })


@route(["GET", "HEAD"], "vrc/{filename}", "vrc_media", public=True)
async def vrc_media(request: web.Request, vrc: VrcService) -> web.Response:
    filename: str = request.match_info["filename"]
    root = vrc.root

    file, status = get_file(root, filename)
    if 200 != status or not file.is_file() or file.suffix.lower() not in PLAYABLE_EXTENSIONS:
        return api_error_response("Video not found in the VRC library.", code="NOT_FOUND", status=404)

    try:
        if not file.resolve().is_relative_to(root.resolve()):
            return api_error_response("Invalid file path.", code="FORBIDDEN", status=403)
    except OSError:
        return api_error_response("Invalid file path.", code="FORBIDDEN", status=403)

    if vrc.is_expired(file):
        return api_error_response("This video link has expired.", code="EXPIRED", status=410)

    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": CACHE_CONTROL,
    }
    if expires := vrc.expires_at(file):
        headers["Expires"] = web.dt_to_http(expires)

    return web.FileResponse(
        path=file,
        headers=headers,
        content_type=PLAYABLE_MIME.get(file.suffix.lower(), "application/octet-stream"),
    )
