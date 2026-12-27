"""HTTP message body shared by server requests and user-agent responses."""

import asyncio
import json
import shutil
import weakref
import zlib
from collections.abc import AsyncIterator
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl

from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header

from mojolicious.headers import Headers
from mojolicious.params import Params
from mojolicious.util import HTTPError, yaml_load

if TYPE_CHECKING:
    from mojolicious.dom import DOM

# Uploads and spooled bodies larger than this are kept in a temporary file
UPLOAD_MEMORY_LIMIT = 1024 * 1024

# Compressed bodies are unpacked, and spooled bodies are read, in chunks of at most this size
CHUNK_SIZE = 64 * 1024


class Upload:
    """File uploaded with a `multipart/form-data` request.

    >>> upload = await ctx.req.upload('avatar')
    >>> if upload is not None:
    ...     await upload.save(ctx.home / 'uploads' / 'avatar.png')
    """

    def __init__(self, name: str, filename: str, content_type: str) -> None:
        self.name = name
        """Name of the form field.

        >>> names = [upload.name async for upload in ctx.req.files()]
        """

        self.filename = filename
        """Name of the file, it comes from the client and should not be trusted.

        >>> ctx.log.debug(f'Received {upload.filename}')
        """

        self.content_type = content_type
        """MIME type of the file, it comes from the client and should not be trusted.

        >>> is_image = upload.content_type.startswith('image/')
        """

        self.size = 0
        """Size of the file in bytes.

        >>> ctx.log.debug(f'Received {upload.size} bytes')
        """

        # Closed together with the body, after the request has been handled
        self._file: SpooledTemporaryFile[bytes] = SpooledTemporaryFile(max_size=UPLOAD_MEMORY_LIMIT)  # noqa: SIM115

    def __repr__(self) -> str:
        return f'Upload(name={self.name!r}, filename={self.filename!r}, size={self.size})'

    def close(self) -> None:
        """Delete the temporary file, this happens automatically after the request has been handled.

        >>> upload.close()
        """
        self._file.close()

    async def read(self) -> bytes:
        """Read the whole upload into memory.

        >>> content = await upload.read()
        """
        return await asyncio.to_thread(_read_all, self._file)

    async def save(self, path: str | Path) -> None:
        """Save the upload to a file.

        >>> await upload.save(ctx.home / 'uploads' / 'avatar.png')
        """
        await asyncio.to_thread(_copy_to, self._file, Path(path))

    def _write(self, data: bytes) -> None:
        self.size += len(data)
        self._file.write(data)


class Body:
    """HTTP message body with headers and a stream of content chunks that can be consumed once.

    >>> async for chunk in ctx.req:
    ...     ctx.log.debug(f'Received {len(chunk)} bytes')
    """

    def __init__(self, headers: Headers, stream: AsyncIterator[bytes]) -> None:
        self.auto_decompress = True
        """Decompress bodies with `gzip` content encoding automatically, enabled by default for requests.

        The content of user agent responses has always been decompressed already.

        >>> ctx.req.auto_decompress = False
        >>> compressed = await ctx.req.buffer()
        """

        self.headers = headers
        """HTTP headers.

        >>> headers = ctx.req.headers.to_dict()
        """

        # Many tiny fields cost far more memory and CPU than their size suggests
        self.max_form_parts: int | None = 1000
        """Maximum number of form fields and uploads, defaults to `1000`, use `None` for no limit.

        >>> ctx.req.max_form_parts = 5000
        """

        self.max_message_size: int | None = None
        """Maximum size of the body in bytes, after decompression.

        Defaults to the value of `app.max_request_size` for requests, and to the `max_response_size` of the user agent
        for responses.

        >>> ctx.req.max_message_size = 1024**3
        """

        # Responses without a body, like for HEAD requests, still have the "Content-Length" of the full body
        self._is_empty = False
        self._stream = stream
        self._consumed = False
        self._buffer: bytes | None = None
        self._spool: SpooledTemporaryFile[bytes] | None = None
        self._form: Params | None = None
        self._form_error: Exception | None = None
        self._uploads: list[Upload] | None = None

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self._chunks()

    async def close(self) -> None:
        """Release resources, like the temporary files of uploads.

        >>> await res.close()
        """
        for upload in self._uploads or []:
            upload.close()
        if self._spool is not None:
            self._spool.close()

    async def buffer(self) -> bytes:
        """Read the whole body into memory, the result is cached so it can be read again.

        >>> content = await ctx.req.buffer()
        """
        if self._buffer is None:
            if (spool := self._spool) is not None:
                self._buffer = await asyncio.to_thread(_read_all, spool)
            else:
                self._buffer = b''.join([chunk async for chunk in self._read_stream()])
        return self._buffer

    async def files(self) -> AsyncIterator[Upload]:
        """Iterate over the file uploads of a `multipart/form-data` body.

        >>> async for upload in ctx.req.files():
        ...     await upload.save(ctx.home / 'uploads' / f'{upload.name}.bin')
        """
        await self._parse_form()
        for upload in self._uploads or []:
            yield upload

    async def form(self) -> Params:
        """Get the form parameters from an `application/x-www-form-urlencoded` or `multipart/form-data` body.

        >>> form = await ctx.req.form()
        >>> name = form.get('name')
        """
        await self._parse_form()
        return self._form if self._form is not None else Params()

    def get(self, name: str) -> str | None:
        """Get a header value, multiple values are joined with commas.

        >>> agent = ctx.req.get('User-Agent')
        """
        return self.headers.get(name)

    async def html(self) -> 'DOM':
        """Parse the body as HTML.

        >>> dom = await res.html()
        >>> title = dom.at('title').text()
        >>> headings = [heading.text() for heading in dom.find('h1, h2, h3')]
        """
        from mojolicious.dom import DOM

        return DOM(await self.text())

    async def json(self) -> Any:
        """Parse the body as JSON.

        Invalid JSON in requests results in a `400` response, and in responses raises `UserAgentError`.

        >>> data = await ctx.req.json()
        >>> name = data['name']
        """
        content = await self.buffer()
        try:
            return json.loads(content)
        # Too deeply nested data is invalid too, like in Perl's Mojo::JSON (which allows 512 levels)
        except (ValueError, RecursionError) as error:
            raise self._invalid('JSON') from error

    async def save(self, path: str | Path) -> None:
        """Save the body to a file, without reading all of it into memory.

        >>> await res.save('/home/sri/mojo.tar.gz')
        """
        if (spool := self._spool) is not None and self._buffer is None:
            return await asyncio.to_thread(_copy_to, spool, Path(path))
        target = await asyncio.to_thread(Path(path).open, 'wb')
        try:
            async for chunk in self._chunks():
                await asyncio.to_thread(target.write, chunk)
        finally:
            target.close()

    def set(self, name: str, value: str) -> 'Body':
        """Set a header value.

        >>> res.set('X-Test', 'works')
        """
        self.headers.set(name, value)
        return self

    async def text(self, charset: str = 'utf-8') -> str:
        """Decode the body as text, characters that cannot be decoded are replaced.

        >>> text = await ctx.req.text()
        >>> text = await ctx.req.text('iso-8859-1')
        """
        return (await self.buffer()).decode(charset, errors='replace')

    async def upload(self, name: str) -> Upload | None:
        """Get a file upload by form field name, or `None` if there is none.

        >>> upload = await ctx.req.upload('avatar')
        >>> content = await upload.read()
        """
        async for upload in self.files():
            if upload.name == name:
                return upload
        return None

    async def xml(self) -> 'DOM':
        """Parse the body as XML.

        >>> dom = await res.xml()
        >>> titles = [title.text() for title in dom.find('item > title')]
        """
        from mojolicious.dom import DOM

        return DOM(await self.text(), xml=True)

    async def yaml(self) -> Any:
        """Parse the body as YAML.

        Invalid YAML in requests results in a `400` response, and in responses raises `UserAgentError`.

        >>> data = await ctx.req.yaml()
        >>> name = data['name']
        """
        content = await self.buffer()
        try:
            return yaml_load(content)
        except (ValueError, RecursionError) as error:
            raise self._invalid('YAML') from error

    async def _parse_form(self) -> None:
        # The body can only be read once, so a failed parse fails again, instead of returning a partial form
        if self._form_error is not None:
            raise self._form_error
        if self._form is not None:
            return
        self._form = Params()
        self._uploads = []
        content_type, options = parse_options_header(self.get('Content-Type') or '')
        try:
            if content_type == b'application/x-www-form-urlencoded':
                text = (await self.buffer()).decode('utf-8', errors='replace')
                try:
                    self._form = Params(parse_qsl(text, keep_blank_values=True, max_num_fields=self.max_form_parts))
                except ValueError as error:
                    raise _too_many_parts() from error
            elif content_type == b'multipart/form-data' and b'boundary' in options:
                reader = _MultipartReader(self._form, self._uploads, self.max_form_parts)
                await reader.read(options[b'boundary'], self._chunks())
        except Exception as error:
            self._form_error = error
            raise

    def _invalid(self, kind: str) -> Exception:
        # Broken bodies are a client error, not a server error
        return HTTPError(400, f'Invalid {kind}')

    def _too_large(self) -> Exception:
        return HTTPError(413, 'Maximum message size exceeded')

    async def _chunks(self) -> AsyncIterator[bytes]:
        if self._buffer is not None:
            yield self._buffer
        elif (spool := self._spool) is not None:
            position = 0
            while chunk := await asyncio.to_thread(_read_chunk, spool, position):
                position += len(chunk)
                yield chunk
        else:
            async for chunk in self._read_stream():
                yield chunk

    async def _spool_body(self) -> None:
        """Read the whole body into a temporary file, which stays in memory for small bodies."""
        spool = self._spool = SpooledTemporaryFile(max_size=UPLOAD_MEMORY_LIMIT)  # noqa: SIM115
        # Bodies nobody closes still get their temporary file deleted
        weakref.finalize(self, spool.close)
        async for chunk in self._read_stream():
            spool.write(chunk)

    async def _read_stream(self) -> AsyncIterator[bytes]:
        if self._consumed:
            raise RuntimeError('Body has already been consumed')
        self._consumed = True

        limit = self.max_message_size
        if limit is not None and not self._is_empty and int(self.get('Content-Length') or 0) > limit:
            raise self._too_large()

        decompressor = None
        if self.auto_decompress and (self.get('Content-Encoding') or '').lower() == 'gzip':
            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)

        size = 0
        async for raw in self._stream:
            pending = raw
            while pending:
                if decompressor is None:
                    chunk, pending = pending, b''
                else:
                    # Bounded steps, a single chunk of gzip data can unpack to more than a thousand times its size
                    chunk = decompressor.decompress(pending, CHUNK_SIZE)
                    pending = decompressor.unconsumed_tail
                # Count after decompression, so small gzip bodies cannot unpack to huge ones
                size += len(chunk)
                if limit is not None and size > limit:
                    raise self._too_large()
                if chunk:
                    yield chunk
        if decompressor is not None and (rest := decompressor.flush()):
            if limit is not None and size + len(rest) > limit:
                raise self._too_large()
            yield rest


class _MultipartReader:
    """Collect form fields and file uploads from a streaming multipart parser."""

    def __init__(self, form: Params, uploads: list[Upload], max_parts: int | None) -> None:
        self._form = form
        self._uploads = uploads
        self._max_parts = max_parts
        self._parts = 0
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
        try:
            async for chunk in stream:
                parser.write(chunk)
            parser.finalize()
        except BaseException as error:
            # The upload in progress is not part of the body yet, so closing the body would not release it
            if self._upload is not None:
                self._upload.close()
            # Broken bodies are a client error, not a server error
            if isinstance(error, MultipartParseError):
                raise HTTPError(400, str(error)) from error
            raise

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
        self._parts += 1
        if self._max_parts is not None and self._parts > self._max_parts:
            raise _too_many_parts()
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


def _too_many_parts() -> HTTPError:
    return HTTPError(413, 'Maximum number of form parts exceeded')


def _copy_to(spool: SpooledTemporaryFile[bytes], path: Path) -> None:
    spool.seek(0)
    with path.open('wb') as target:
        shutil.copyfileobj(spool, target)


def _read_all(spool: SpooledTemporaryFile[bytes]) -> bytes:
    spool.seek(0)
    return spool.read()


def _read_chunk(spool: SpooledTemporaryFile[bytes], position: int) -> bytes:
    spool.seek(position)
    return spool.read(CHUNK_SIZE)


async def empty_stream() -> AsyncIterator[bytes]:
    """Stream without content."""
    for chunk in ():
        yield chunk
