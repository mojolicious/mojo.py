"""Renderer for dynamic content."""

import asyncio
import gzip
import json as _json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from mojolicious.util import yaml_dump

if TYPE_CHECKING:
    from mojolicious.context import Context


class _Unset:
    """Marker for options where `None` is a valid value, like `json=None`."""

    def __repr__(self) -> str:
        return 'UNSET'


UNSET: Any = _Unset()

_VIEW_RE = re.compile(r'^(.+)\.([^.]+?)(?:\+([^.]+))?\.([^.]+)$')


@dataclass
class RenderOptions:
    """Options for a single render operation.

    Also available as `view` in templates, and passed to `render:before` hooks.

    >>> @app.hook('render:before')
    ... async def pretty_json(ctx, options):
    ...     options.pretty = True
    """

    text: str | None = None
    """Text to render."""

    json: Any = UNSET
    """Data to render as JSON."""

    yaml: Any = UNSET
    """Data to render as YAML."""

    data: bytes | None = None
    """Bytes to render."""

    inline: str | None = None
    """Inline template to render."""

    inline_layout: str | None = None
    """Inline template to use as layout for an inline template."""

    view: str | None = None
    """Name of the view, like `users/list`."""

    layout: str | None = None
    """Name of the layout, like `default` for the view `layouts/default`."""

    format: str | None = None
    """Format of the content, like `html`, also used for the `Content-Type` header."""

    variant: str | None = None
    """Variant of the view, like `phone` for `list.html+phone.jinja`."""

    engine: str | None = None
    """Name of the template engine."""

    status: int | None = None
    """Status code of the response."""

    pretty: bool = False
    """Indent JSON to make it easier to read."""

    view_path: Path | None = None
    """File of the view, set by the renderer."""


@dataclass(slots=True)
class RenderResult:
    """Rendered output and its format."""

    output: bytes
    format: str


@dataclass(slots=True)
class ViewSuggestion:
    """View file found in one of the view directories."""

    path: Path
    format: str
    engine: str
    variant: str | None = None


class Engine(Protocol):
    """Template engine."""

    async def render(self, ctx: 'Context', options: RenderOptions) -> str: ...


@dataclass
class Renderer:
    """Render text, JSON, YAML, and views with template engines.

    >>> app.renderer.view_paths.append(app.home / 'more_views')
    """

    auto_compress: bool = True
    """Compress responses with `gzip` if the client supports it.

    >>> app.renderer.auto_compress = False
    """

    default_engine: str = 'jinja'
    """Template engine for inline templates.

    >>> app.renderer.default_engine = 'mako'
    """

    default_format: str = 'html'
    """Format to use if none has been requested.

    >>> app.renderer.default_format = 'txt'
    """

    engines: dict[str, Engine] = field(default_factory=dict[str, Engine])
    """Registered template engines by name.

    >>> jinja = app.renderer.engines['jinja']
    """

    min_compress_size: int = 860
    """Minimum size of responses that get compressed in bytes.

    >>> app.renderer.min_compress_size = 1024
    """

    view_paths: list[Path] = field(default_factory=lambda: [Path(__file__).parent / 'resources' / 'views'])
    """Directories to look for views in, the first one has the highest precedence.

    >>> app.renderer.view_paths.insert(0, app.home / 'themes' / 'blue' / 'views')
    """

    _index: dict[str, list[ViewSuggestion]] | None = field(default=None, init=False, repr=False)

    def add_engine(self, name: str, engine: Engine) -> 'Renderer':
        """Register a template engine, the name is also the file extension of its views.

        >>> class UpperEngine:
        ...     async def render(self, ctx, options):
        ...         source = options.inline if options.inline is not None else options.view_path.read_text()
        ...         return source.upper()
        >>> app.renderer.add_engine('upper', UpperEngine())
        """
        self.engines[name] = engine
        return self

    def find_view(self, options: RenderOptions) -> ViewSuggestion | None:
        """Find the best view for the given options, or `None` if there is none.

        Considers format, engine, and variant.

        >>> view = app.renderer.find_view(RenderOptions(view='users/list', format='html'))
        """
        if options.view is None:
            return None
        views = self._view_index().get(options.view, [])
        if options.format is not None:
            views = [view for view in views if view.format == options.format]
        if options.engine is not None:
            views = [view for view in views if view.engine == options.engine]
        if not views:
            return None
        if (exact := next((view for view in views if view.variant == options.variant), None)) is not None:
            return exact
        return next((view for view in views if view.variant is None), views[0])

    async def render(self, ctx: 'Context', options: RenderOptions) -> RenderResult | None:
        """Render content, or return `None` if nothing could be rendered.

        See `ctx.render()` for a more user-friendly interface.

        >>> result = await app.renderer.render(ctx, RenderOptions(text='Hello World!'))
        """
        log = ctx.log
        if options.text is not None:
            log.trace('Rendering text response')
            return RenderResult(options.text.encode(), options.format or 'txt')

        if options.data is not None:
            log.trace('Rendering binary response')
            return RenderResult(options.data, options.format or 'bin')

        if options.json is not UNSET:
            log.trace('Rendering JSON response')
            indent = 2 if options.pretty else None
            separators = None if options.pretty else (',', ':')
            output = _json.dumps(options.json, indent=indent, separators=separators, ensure_ascii=False)
            return RenderResult(output.encode(), options.format or 'json')

        if options.yaml is not UNSET:
            log.trace('Rendering YAML response')
            output = yaml_dump(options.yaml)
            return RenderResult(output.encode(), options.format or 'yaml')

        if options.inline is not None:
            log.trace('Rendering inline view')
            if (result := await self._render_inline(ctx, options)) is None or options.inline_layout is None:
                return result
            options.inline = options.inline_layout
            ctx.content['main'] = result.output.decode()
            log.trace('Rendering inline layout')
            return await self._render_inline(ctx, options)

        stash = ctx.stash
        if options.view is None and options.engine is not None:
            if (engine := self.engines.get(options.engine)) is None:
                return None
            log.trace(f'Rendering response with "{options.engine}" engine')
            return RenderResult((await engine.render(ctx, options)).encode(), options.format or self.default_format)

        if options.view is None and isinstance(stash.get('controller'), str) and isinstance(stash.get('action'), str):
            options.view = f'{stash["controller"]}/{stash["action"]}'
        if options.view is None:
            return None

        # The format detected from the route extension selects the view, like "foo.json.jinja" for "/foo.json"
        if options.format is None:
            options.format = ext if isinstance(ext := stash.get('ext'), str) else self.default_format
        log.trace(f'Rendering view "{options.view}"')
        if (result := await self._render_view(ctx, options)) is None or options.layout is None:
            return result
        options.view = f'layouts/{options.layout}'
        ctx.content['main'] = result.output.decode()
        log.trace(f'Rendering layout "{options.view}"')
        return await self._render_view(ctx, options)

    async def respond(self, ctx: 'Context', result: RenderResult, status: int | None = None) -> bool:
        """Send rendered content as response, compressed if possible.

        Returns `False` if a response has already been sent.

        >>> result = await app.renderer.render(ctx, RenderOptions(json={'hello': 'world'}))
        >>> sent = await app.renderer.respond(ctx, result, 201)
        """
        res = ctx.res
        if res.is_sent:
            return False

        output = result.output
        if self.auto_compress and len(output) >= self.min_compress_size:
            res.append('Vary', 'Accept-Encoding')
            # Content that is already encoded, like pre-compressed files, must not be compressed again
            if _accepts_gzip(ctx.req.get('Accept-Encoding') or '') and 'Content-Encoding' not in res.headers:
                res.set('Content-Encoding', 'gzip')
                # Level 9 is several times slower for barely smaller output, 6 is the zlib default, and large responses
                # would block all other requests while being compressed (like mojo.js)
                output = await asyncio.to_thread(gzip.compress, output, compresslevel=6)

        if status is not None:
            res.status(status)
        if (content_type := ctx.app.mime.ext_type(result.format)) is not None:
            res.type(content_type)
        await res.send(output)
        return True

    def warmup(self) -> None:
        """Index all views, usually called automatically.

        >>> app.renderer.warmup()
        """
        self._index = None
        self._view_index()

    async def _render_inline(self, ctx: 'Context', options: RenderOptions) -> RenderResult | None:
        if (engine := self.engines.get(options.engine or self.default_engine)) is None:
            return None
        try:
            output = await engine.render(ctx, options)
        except Exception as error:
            # There is no file the debug page could read the source from
            error.__dict__.setdefault('template_source', options.inline)
            raise
        return RenderResult(output.encode(), options.format or self.default_format)

    async def _render_view(self, ctx: 'Context', options: RenderOptions) -> RenderResult | None:
        view = self.find_view(options)
        # Views added while the application is running, like Perl's Mojolicious checks for files on every render
        if view is None and ctx.app.mode == 'development':
            self.warmup()
            view = self.find_view(options)
        if view is None or (engine := self.engines.get(view.engine)) is None:
            return None
        options.view_path = view.path
        return RenderResult((await engine.render(ctx, options)).encode(), view.format)

    def _view_index(self) -> dict[str, list[ViewSuggestion]]:
        if self._index is None:
            self._index = {}
            for directory in self.view_paths:
                if not directory.is_dir():
                    continue
                for file in sorted(directory.rglob('*')):
                    if (match := _VIEW_RE.match(file.relative_to(directory).as_posix())) is None:
                        continue
                    name, fmt, variant, engine = match.groups()
                    self._index.setdefault(name, []).append(ViewSuggestion(file, fmt, engine, variant))
        return self._index


def _accepts_gzip(accept_encoding: str) -> bool:
    for part in accept_encoding.split(','):
        name, _, params = part.partition(';')
        if name.strip().lower() == 'gzip':
            quality = re.search(r'q\s*=\s*(\d+(?:\.\d+)?)', params)
            return quality is None or float(quality.group(1)) > 0
    return False
