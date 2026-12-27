"""MIME types and content negotiation."""

import mimetypes
import re

_ACCEPT_RE = re.compile(r'^\s*([^,;\s]+)\s*(?:;\s*q\s*=\s*(\d+(?:\.\d+)?))?')


class Mime:
    """Map file extensions to MIME types and detect formats from `Accept` headers.

    >>> app.mime.custom['twt'] = 'text/tweet'
    >>> app.mime.ext_type('twt')
    'text/tweet'
    """

    def __init__(self) -> None:
        # Only use the built-in table, system files would make results differ between machines
        self._types = mimetypes.MimeTypes()
        self.custom: dict[str, str] = {
            'html': 'text/html; charset=utf-8',
            'json': 'application/json; charset=utf-8',
            'txt': 'text/plain; charset=utf-8',
            # The built-in table would detect "application/xml" as "xsl"
            'xml': 'application/xml',
            'yaml': 'text/yaml; charset=utf-8',
        }
        """MIME types by file extension, they take precedence over the built-in ones.

        >>> app.mime.custom['foo'] = 'text/foo; charset=utf-8'
        """

    def detect(self, accept: str) -> list[str]:
        """Detect file extensions from an `Accept` header, sorted by quality.

        >>> Mime().detect('application/xml;q=0.1, application/json, text/html;q=0.9')
        ['json', 'html', 'xml']
        """
        types: list[tuple[float, int, str]] = []
        for index, part in enumerate(accept.split(',')):
            if (match := _ACCEPT_RE.match(part)) is not None:
                quality = float(match.group(2)) if match.group(2) is not None else 1.0
                # "q=0" means not acceptable (RFC 9110)
                if quality > 0:
                    types.append((-quality, index, match.group(1).lower()))

        exts: list[str] = []
        for _, _, mime_type in sorted(types):
            ext = next((ext for ext, value in self.custom.items() if value.split(';')[0] == mime_type), None)
            if ext is None and (guessed := self._types.guess_extension(mime_type, strict=False)) is not None:
                ext = guessed.lstrip('.')
            if ext is not None and ext not in exts:
                exts.append(ext)
        return exts

    def ext_type(self, ext: str) -> str | None:
        """Get the MIME type for a file extension, or `None` if it is unknown.

        >>> Mime().ext_type('png'), Mime().ext_type('txt')
        ('image/png', 'text/plain; charset=utf-8')
        """
        if ext in self.custom:
            return self.custom[ext]
        return self._types.guess_type(f'file.{ext}', strict=False)[0]
