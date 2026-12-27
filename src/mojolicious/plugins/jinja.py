"""Jinja2 template engine."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

import jinja2

from mojolicious.cache import Cache
from mojolicious.renderer import RenderOptions

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context


# Formats that are markup and need to be escaped automatically
ESCAPE_FORMATS = frozenset(['html', 'htm', 'xhtml', 'xml', 'svg'])

# Location of Jinja itself, its own code is never interesting for debugging
JINJA_PATH = str(Path(jinja2.__file__).parent)


class JinjaEngine:
    """Render views with Jinja2 in async mode, so helpers can be async functions.

    Templates get all helpers as functions (like `url_for()`, `include()`, `content_for()`, and `tags`), all stash
    values (which take precedence over helpers), as well as `ctx`, `stash`, `content`, and `view` (the render options).
    A layout can be selected with `{% set layout = 'default' %}`. Only markup formats like HTML and XML are escaped
    automatically, so `foo.txt.jinja` and `foo.json.jinja` views are not. The environment can be customized with
    filters and globals.

    >>> app.renderer.engines['jinja'].env.filters['shout'] = lambda value: value.upper()
    """

    def __init__(self, app: 'App') -> None:
        self.env = jinja2.Environment(
            loader=_ViewLoader(app),
            autoescape=_autoescape,
            enable_async=True,
            keep_trailing_newline=True,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        """Jinja environment, for custom filters and globals.

        >>> app.renderer.engines['jinja'].env.globals['version'] = '1.0'
        """

        self._inline: Cache[jinja2.Template] = Cache()

    async def render(self, ctx: 'Context', options: RenderOptions) -> str:
        """Render an inline template or a view file, used by the renderer.

        >>> html = await app.renderer.engines['jinja'].render(ctx, RenderOptions(inline='{{ 1 + 1 }}'))
        """
        # Only development needs to check view files for changes on every render, the mode can change at any time
        self.env.auto_reload = ctx.app.mode == 'development'
        if options.inline is not None:
            if (template := self._inline.get(options.inline)) is None:
                template = self.env.from_string(options.inline)
                self._inline.set(options.inline, template)
        elif options.view_path is not None:
            template = self.env.get_template(self._template_name(ctx, options.view_path))
        else:
            raise ValueError('Jinja engine needs an inline template or a view path')

        variables: dict[str, Any] = {name: getattr(ctx, name) for name in ctx.app.helpers}
        variables.update(
            content_for=ctx.content_for,
            url_for=ctx.url_for,
            url_for_asset=ctx.url_for_asset,
            url_for_file=ctx.url_for_file,
            url_with=ctx.url_with,
        )
        variables.update(ctx.stash)
        variables.update(ctx=ctx, stash=ctx.stash, content=ctx.content, view=options)

        # Top-level variables like "{% set layout = 'default' %}" are exported by the template module
        try:
            module = await template.make_module_async(variables)
        except Exception:
            # Make the traceback point to the template instead of the generated code
            self.env.handle_exception()
        if isinstance(layout := getattr(module, 'layout', None), str):
            options.layout = layout
        return str(module)

    @staticmethod
    def _template_name(ctx: 'Context', path: Path) -> str:
        for directory in ctx.app.renderer.view_paths:
            if path.is_relative_to(directory):
                return path.relative_to(directory).as_posix()
        raise LookupError(f'View "{path}" is outside of the view directories')


def _autoescape(name: str | None) -> bool:
    # Inline templates are HTML, views are named like "foo/bar.html+phone.jinja"
    if name is None:
        return True
    parts = name.rsplit('/', 1)[-1].split('.')
    return len(parts) < 3 or parts[-2].split('+')[0] in ESCAPE_FORMATS


class _ViewLoader(jinja2.BaseLoader):
    """Load templates relative to the view directories, which may change at any time."""

    def __init__(self, app: 'App') -> None:
        self._app = app

    def get_source(self, environment: jinja2.Environment, template: str) -> tuple[str, str | None, Any]:
        loader = jinja2.FileSystemLoader([str(path) for path in self._app.renderer.view_paths])
        return loader.get_source(environment, template)


def jinja_plugin(app: 'App') -> None:
    """Register the Jinja2 template engine as `jinja`."""
    app.renderer.add_engine('jinja', JinjaEngine(app))
