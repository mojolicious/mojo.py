"""HTTP message body shared by server requests and user-agent responses."""

import asyncio
import json
import shutil
import zlib
from collections.abc import AsyncIterator
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import TYPE_CHECKING, Any

import yaml
from python_multipart.multipart import MultipartParser, parse_options_header

from mojolicious.headers import Headers
from mojolicious.params import Params
from mojolicious.util import HTTPError

if TYPE_CHECKING:
    from mojolicious.dom import DOM

# Uploads larger than this are spooled to a temporary file
UPLOAD_MEMORY_LIMIT = 1024 * 1024


class Upload:
    """File uploaded with a `multipart/form-data` request."""

    def __init__(self, name: str, filename: str, content_type: str) -> None:
        self.name = name
        self.filename = filename
        self.content_type = content_type
        self.size = 0
        # Closed together with the body, after the request has been handled
        self._file: SpooledTemporaryFile[bytes] = SpooledTemporaryFile(max_size=UPLOAD_MEMORY_LIMIT)  # noqa: SIM115

    def __repr__(self) -> str:
        return f'Upload(name={self.name!r}, filename={self.filename!r}, size={self.size})'

    def close(self) -> None:
        """Delete the temporary file, this happens automatically after the request has been handled."""
        self._file.close()

    async def read(self) -> bytes:
        """Read the whole upload into memory."""
        return await asyncio.to_thread(self._read)

    async def save(self, path: str | Path) -> None:
        """Save the upload to a file."""
        await asyncio.to_thread(self._save, Path(path))

    def _read(self) -> bytes:
        self._file.seek(0)
        return self._file.read()

    def _save(self, path: Path) -> None:
        self._file.seek(0)
        with path.open('wb') as target:
            shutil.copyfileobj(self._file, target)

    def _write(self, data: bytes) -> None:
        self.size += len(data)
        self._file.write(data)


class Body:
    """HTTP message body with headers and a stream of content chunks that can be consumed once."""

    def __init__(self, headers: Headers, stream: AsyncIterator[bytes]) -> None:
        self.auto_decompress = True
        self.headers = headers
        self.max_message_size: int | None = None
        self._stream = stream
        self._consumed = False
        self._buffer: bytes | None = None
        self._form: Params | None = None
        self._uploads: list[Upload] | None = None

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self._chunks()

    async def close(self) -> None:
        """Release resources, like the temporary files of uploads."""
        for upload in self._uploads or []:
            upload.close()

    async def buffer(self) -> bytes:
        """Read the whole body into memory, the result is cached so it can be read again."""
        if self._buffer is None:
            self._buffer = b''.join([chunk async for chunk in self._read_stream()])
        return self._buffer

    async def files(self) -> AsyncIterator[Upload]:
        """Iterate over the file uploads of a `multipart/form-data` body."""
        await self._parse_form()
        for upload in self._uploads or []:
            yield upload

    async def form(self) -> Params:
        """Get the form parameters from an `application/x-www-form-urlencoded` or `multipart/form-data` body."""
        await self._parse_form()
        return self._form if self._form is not None else Params()

    def get(self, name: str) -> str | None:
        """Get a header value."""
        return self.headers.get(name)

    async def html(self) -> 'DOM':
        """Parse the body as HTML."""
        from mojolicious.dom import DOM

        return DOM(await self.text())

    async def json(self) -> Any:
        """Parse the body as JSON."""
        return json.loads(await self.buffer())

    def set(self, name: str, value: str) -> 'Body':
        """Set a header value."""
        self.headers.set(name, value)
        return self

    async def text(self, charset: str = 'utf-8') -> str:
        """Decode the body as text."""
        return (await self.buffer()).decode(charset, errors='replace')

    async def upload(self, name: str) -> Upload | None:
        """Get a file upload by form field name."""
        async for upload in self.files():
            if upload.name == name:
                return upload
        return None

    async def xml(self) -> 'DOM':
        """Parse the body as XML."""
        from mojolicious.dom import DOM

        return DOM(await self.text(), xml=True)

    async def yaml(self) -> Any:
        """Parse the body as YAML."""
        return yaml.safe_load(await self.buffer())

    async def _parse_form(self) -> None:
        if self._form is not None:
            return
        self._form = Params()
        self._uploads = []
        content_type, options = parse_options_header(self.get('Content-Type') or '')
        if content_type == b'application/x-www-form-urlencoded':
            self._form = Params((await self.buffer()).decode('utf-8', errors='replace'))
        elif content_type == b'multipart/form-data' and b'boundary' in options:
            await _MultipartReader(self._form, self._uploads).read(options[b'boundary'], self._chunks())

    def _too_large(self) -> Exception:
        return HTTPError(413, 'Maximum message size exceeded')

    async def _chunks(self) -> AsyncIterator[bytes]:
        if self._buffer is not None:
            yield self._buffer
        else:
            async for chunk in self._read_stream():
                yield chunk

    async def _read_stream(self) -> AsyncIterator[bytes]:
        if self._consumed:
            raise RuntimeError('Body has already been consumed')
        self._consumed = True

        limit = self.max_message_size
        if limit is not None and int(self.get('Content-Length') or 0) > limit:
            raise self._too_large()

        decompressor = None
        if self.auto_decompress and (self.get('Content-Encoding') or '').lower() == 'gzip':
            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)

        size = 0
        async for raw in self._stream:
            chunk = decompressor.decompress(raw) if decompressor is not None else raw
            # Count after decompression, so small gzip bodies cannot unpack to huge ones
            size += len(chunk)
            if limit is not None and size > limit:
                raise self._too_large()
            if chunk:
                yield chunk
        if decompressor is not None and (rest := decompressor.flush()):
            yield rest


class _MultipartReader:
    """Collect form fields and file uploads from a streaming multipart parser."""

    def __init__(self, form: Params, uploads: list[Upload]) -> None:
        self._form = form
        self._uploads = uploads
        self._header_field = b''
        self._header_value = b''
        self._headers: dict[bytes, bytes] = {}
        self._field: tuple[str, bytearray] | None = None
        self._upload: Upload | None = None

    async def read(self, boundary: bytes, stream: AsyncIterator[bytes]) -> None:
        parser = MultipartParser(
            boundary,
            {
                'on_part_begin': self._on_part_begin,
                'on_header_field': self._on_header_field,
                'on_header_value': self._on_header_value,
                'on_header_end': self._on_header_end,
                'on_headers_finished': self._on_headers_finished,
                'on_part_data': self._on_part_data,
                'on_part_end': self._on_part_end,
            },
        )
        async for chunk in stream:
            parser.write(chunk)
        parser.finalize()

    def _on_part_begin(self) -> None:
        self._headers = {}

    def _on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._header_field += data[start:end]

    def _on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._header_value += data[start:end]

    def _on_header_end(self) -> None:
        self._headers[self._header_field.lower()] = self._header_value
        self._header_field = self._header_value = b''

    def _on_headers_finished(self) -> None:
        _, options = parse_options_header(self._headers.get(b'content-disposition', b''))
        name = options.get(b'name', b'').decode('utf-8', errors='replace')
        filename = options.get(b'filename')
        if filename is None:
            self._field = (name, bytearray())
        else:
            content_type = self._headers.get(b'content-type', b'application/octet-stream').decode('latin-1')
            self._upload = Upload(name, filename.decode('utf-8', errors='replace'), content_type)

    def _on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._upload is not None:
            self._upload._write(data[start:end])  # pyright: ignore[reportPrivateUsage]
        elif self._field is not None:
            self._field[1].extend(data[start:end])

    def _on_part_end(self) -> None:
        if self._upload is not None:
            self._uploads.append(self._upload)
        elif self._field is not None:
            self._form.append(self._field[0], self._field[1].decode('utf-8', errors='replace'))
        self._field = self._upload = None


async def empty_stream() -> AsyncIterator[bytes]:
    """Stream without content."""
    for chunk in ():
        yield chunk
