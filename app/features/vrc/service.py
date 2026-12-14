"""VRC library service: expiry sweeping and direct-link announcements."""

import asyncio
import datetime as dt
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from app.features.downloads.items import ItemDTO
from app.library.config import Config
from app.library.Events import Event, EventBus, Events
from app.library.Services import Services
from app.library.logging import get_logger

LOG = get_logger()

SWEEP_INTERVAL_SECONDS: int = 6 * 60 * 60

PLAYABLE_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".m4v", ".webm"})

PLAYABLE_MIME: dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
}


class VrcService:
    """Manages the VRChat direct-link library.

    Announces a paste-ready VRC URL whenever a download lands inside the
    library folder, and expires files after ``vrc_retention_days``.
    """

    def __init__(self, config: Config | None = None):
        self.config = config or Config.get_instance()
        self.sweeper: asyncio.Task | None = None
        self.closing: bool = False

    def attach(self, app: web.Application) -> None:
        Services.get_instance().add("vrc", self)
        app.on_startup.append(self.start)
        app.on_shutdown.append(self.shutdown)

    async def start(self, _: web.Application | None = None) -> None:
        EventBus.get_instance().subscribe(Events.ITEM_COMPLETED, self.after_download, "vrc.after_download")
        self.sweeper = asyncio.create_task(self.sweep_loop(), name="vrc-sweeper")

    async def shutdown(self, _: web.Application | None = None) -> None:
        self.closing = True
        EventBus.get_instance().unsubscribe(Events.ITEM_COMPLETED, "vrc.after_download")
        if self.sweeper is not None:
            self.sweeper.cancel()

    @property
    def root(self) -> Path:
        return Path(self.config.vrc_path)

    @property
    def retention_days(self) -> int:
        try:
            return max(int(self.config.vrc_retention_days), 0)
        except (TypeError, ValueError):
            return 0

    def public_base(self) -> str:
        configured: str = (self.config.vrc_public_url or "").strip().rstrip("/")
        if configured:
            return configured
        return f"http://localhost:{self.config.port}"

    def link_prefix(self) -> str:
        return (self.config.base_path or "/").rstrip("/")

    def direct_url(self, filename: str) -> str:
        return f"{self.public_base()}{self.link_prefix()}/vrc/{quote(filename)}"

    def expires_at(self, file: Path) -> dt.datetime | None:
        days: int = self.retention_days
        if days <= 0:
            return None
        try:
            modified: dt.datetime = dt.datetime.fromtimestamp(file.stat().st_mtime, tz=dt.UTC)
        except OSError:
            return None
        return modified + dt.timedelta(days=days)

    def is_expired(self, file: Path) -> bool:
        expires: dt.datetime | None = self.expires_at(file)
        return bool(expires and dt.datetime.now(tz=dt.UTC) >= expires)

    def in_library(self, file: Path | None) -> bool:
        if file is None:
            return False
        try:
            return file.resolve().is_relative_to(self.root.resolve()) and file.suffix.lower() in PLAYABLE_EXTENSIONS
        except OSError:
            return False

    def sweep(self) -> int:
        """Delete expired files from the library. Returns how many files were removed."""
        if self.retention_days <= 0 or not self.root.is_dir():
            return 0

        removed: int = 0
        for entry in self.root.iterdir():
            if not entry.is_file() or entry.suffix.lower() not in PLAYABLE_EXTENSIONS or not self.is_expired(entry):
                continue
            try:
                entry.unlink()
            except OSError:
                LOG.exception("Could not remove expired VRC file '%s'.", entry.name)
                continue
            removed += 1
            LOG.info("Removed expired VRC library file '%s'.", entry.name)

        return removed

    async def sweep_loop(self) -> None:
        while not self.closing:
            try:
                self.sweep()
            except Exception:
                LOG.exception("VRC library sweep failed.")
            await asyncio.sleep(SWEEP_INTERVAL_SECONDS)

    async def after_download(self, event: Event, _: str, **kwargs) -> None:
        item = event.data
        if not isinstance(item, ItemDTO):
            return

        file: Path | None = item.get_file()
        if not self.in_library(file):
            return

        assert file is not None
        url: str = self.direct_url(file.name)
        expires: dt.datetime | None = self.expires_at(file)
        expiry: str = f" (link expires {expires:%Y-%m-%d})" if expires else ""

        LOG.info("VRC direct link for '%s': %s%s", item.title, url, expiry)
        EventBus.get_instance().emit(
            Events.LOG_SUCCESS,
            data={"url": url, "file": file.name, "title": item.title},
            title="VRC Direct Link",
            message=f"{url}{expiry}",
        )
