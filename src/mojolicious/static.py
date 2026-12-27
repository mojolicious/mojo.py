"""Static file server."""

import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from mojolicious.body import CHUNK_SIZE

if TYPE_CHECKING:
    from mojolicious.context import Context

_RANGE_RE = re.compile(r'^bytes=(?:(\d+)-(\d*)|-(\d+))')
_NOT_CANONICAL_RE = re.compile(r'(?:^|/)\.{0,3}(?:/|$)|\\')
_ASSET_RE = re.compile(r'^([^.]+)\.([^.]+)\.(.+)$')


@dataclass
class Static:
    """Serve static files from public directories, with support for range requests and conditional GET.

    >>> app.static.public_paths.insert(0, app.home / 'themes' / 'blue' / 'public')
    """

    asset_dir: str = 'assets'
    """Directory for assets, relative to the public directories.

    >>> app.static.asset_dir = 'dist'
    """

    prefix: str = '/static'
    """Prefix for the URLs of all static files.

    >>> app.static.prefix = '/public'
    """

    public_paths: list[Path] = field(default_factory=lambda: [Path(__file__).parent / 'resources' / 'public'])
    """Directories to serve static files from, the first one has the highest precedence.

    >>> app.static.public_paths.append(app.home / 'more_files')
    """

    _assets: dict[str, str] = field(default_factory=dict[str, str], init=False, repr=False)

    def asset_path(self, path: str) -> str:
        """Get the path for an asset, which might have a checksum in its file name.

        >>> app.static.asset_path('/app.js')
        '/static/assets/app.js'
        """
        path = '/' + path.lstrip('/')
        return f'{self.prefix}/{self.asset_dir}{self._assets.get(path, path)}'

    async def dispatch(self, ctx: 'Context') -> bool:
        """Serve a static file for the request, returns `False` if there is none.

        >>> served = await app.static.dispatch(ctx)
        """
        req = ctx.req
        if req.method not in ('GET', 'HEAD') or not req.path.startswith(self.prefix + '/'):
            return False

        # Only canonical paths are served, so access checks can rely on the path they have seen, and drive letters like
        # "C:" would replace the public directory on Windows
        relative = req.path.removeprefix(self.prefix + '/')
        if _NOT_CANONICAL_RE.search(relative) is not None or PurePath(relative).anchor:
            return False

        for directory in self.public_paths:
            file = directory / relative
            if not file.is_file():
                continue
            # Development assets will be rebuilt a lot, do not let browsers cache them
            if ctx.app.mode == 'development' and relative.startswith(self.asset_dir + '/'):
                ctx.res.set('Cache-Control', 'no-cache')
            await self.serve_file(ctx, file)
            return True
        return False

    def file_path(self, path: str) -> str:
        """Get the path for a static file.

        >>> app.static.file_path('/images/logo.png')
        '/static/images/logo.png'
        """
        return self.prefix + '/' + path.lstrip('/')

    def is_fresh(self, ctx: 'Context', *, etag: str | None = None, last_modified: datetime | None = None) -> bool:
        """Set `ETag` and `Last-Modified` headers and check if the client already has a fresh copy of the resource.

        >>> if app.static.is_fresh(ctx, etag='abc'):
        ...     await ctx.res.status(304).send()
        """
        req, res = ctx.req, ctx.res
        # Naive values are local time, and must be comparable with the time zone aware request header
        if last_modified is not None:
            last_modified = last_modified.astimezone(UTC)
        if etag is not None:
            res.set('ETag', f'"{etag}"')
        if last_modified is not None:
            res.set('Last-Modified', format_datetime(last_modified, usegmt=True))

        # Weak comparison, because proxies like nginx turn ETags into weak ones when compressing responses
        # "If-Modified-Since" must be ignored when "If-None-Match" is present, even without an ETag (RFC 9110)
        if (if_none_match := req.get('If-None-Match')) is not None:
            return etag is not None and any(
                match.strip().removeprefix('W/').replace('"', '') in (etag, '*') for match in if_none_match.split(',')
            )

        if last_modified is not None and (if_modified_since := req.get('If-Modified-Since')) is not None:
            try:
                since = parsedate_to_datetime(if_modified_since)
            # Python 3.12 does not turn an "OverflowError" into a "ValueError"
            except (OverflowError, TypeError, ValueError):
                return False
            # Dates without a time zone ("-0000") are GMT, like in Perl's Mojo::Date
            if since.tzinfo is None:
                since = since.replace(tzinfo=UTC)
            # HTTP dates have no microseconds
            return since >= last_modified.replace(microsecond=0)

        return False

    async def serve_file(self, ctx: 'Context', file: Path) -> None:
        """Serve a file.

        >>> await app.static.serve_file(ctx, app.home / 'files' / 'report.pdf')
        """
        app, res = ctx.app, ctx.res
        if await app.hooks.run_hook('static:before', ctx, file) is True:
            return

        stat = file.stat()
        length = stat.st_size
        content_type = app.mime.ext_type(file.suffix.lstrip('.')) or 'application/octet-stream'
        res.set('Accept-Ranges', 'bytes')

        # Size too, because reproducible builds often give all files the same modification time
        last_modified = datetime.fromtimestamp(stat.st_mtime, UTC)
        if self.is_fresh(ctx, etag=f'{int(stat.st_mtime * 1000)}-{length}', last_modified=last_modified):
            return await res.status(304).send()

        # Entire file, ranges that cannot be parsed are ignored (RFC 9110)
        range_header = ctx.req.get('Range')
        if range_header is None or (match := _RANGE_RE.match(range_header)) is None:
            return await res.status(200).length(length).type(content_type).send(_read_file(file, 0, length))

        # Suffix range for the last bytes of the file
        if (suffix := match.group(3)) is not None:
            start, end = max(length - int(suffix), 0), length - 1
        else:
            start = int(match.group(1))
            end = min(int(match.group(2)), length - 1) if match.group(2) else length - 1

        # Unsatisfiable range, which includes all ranges for empty files
        if start > end:
            return await res.status(416).set('Content-Range', f'bytes */{length}').send()

        res.status(206).length(end - start + 1).type(content_type).set('Content-Range', f'bytes {start}-{end}/{length}')
        await res.send(_read_file(file, start, end - start + 1))

    def warmup(self) -> None:
        """Index assets with checksums in their names, usually called automatically.

        >>> app.static.warmup()
        """
        self._assets = {}
        for public in self.public_paths:
            assets = public / self.asset_dir
            if not assets.is_dir():
                continue
            for file in sorted(assets.rglob('*')):
                if not file.is_file() or (match := _ASSET_RE.match(file.name)) is None:
                    continue
                parent = file.parent.relative_to(assets).as_posix()
                short = '/' + (f'{parent}/' if parent != '.' else '') + f'{match.group(1)}.{match.group(3)}'
                if short not in self._assets or match.group(2) == 'development':
                    self._assets[short] = '/' + file.relative_to(assets).as_posix()


async def _read_file(file: Path, start: int, length: int) -> AsyncIterator[bytes]:
    handle = await asyncio.to_thread(file.open, 'rb')
    try:
        await asyncio.to_thread(handle.seek, start)
        while length > 0 and (chunk := await asyncio.to_thread(handle.read, min(CHUNK_SIZE, length))):
            length -= len(chunk)
            yield chunk
    finally:
        handle.close()
