"""Tag helpers for generating HTML in views, all of them are available as `ctx.tags.*` or just `tags.*` in views.

Attributes are keyword arguments, a trailing underscore is removed (`class_`), other underscores become dashes
(`aria_label`), and `data={...}` generates `data-*` attributes. `True` generates a boolean attribute, `False` and `None`
remove it.

>>> {{ tags.link_to('index', 'Home', class_='nav') }}
>>> {% call tags.form_for('login') %}{{ tags.text_field('user') }}{% endcall %}
"""

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from mojolicious.dom import DOM
from mojolicious.util import Markup, maybe_await

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context

type Content = str | Callable[[], Any] | None
type Option = str | tuple[str, str]

FIELD_TYPES = ('color', 'date', 'datetime', 'email', 'month', 'number', 'range', 'search', 'tel', 'text', 'time', 'url',
               'week')  # fmt: skip


def tag(ctx: 'Context', name: str, content: str | None = None, /, **attrs: Any) -> Markup:
    """Generate an HTML tag, content is escaped unless it is `Markup`.

    >>> ctx.tag('div', 'Hello', class_='greeting', data={'id': 23})
    Markup('<div class="greeting" data-id="23">Hello</div>')
    """
    return _tag(name, content, attrs)


def tags_plugin(app: 'App') -> None:
    """Register the tag helpers."""
    app.helper('tag')(tag)
    for name, fn in [
        ('asset', asset),
        ('button_to', button_to),
        ('check_box', check_box),
        ('csrf_field', csrf_field),
        ('favicon', favicon),
        ('file_field', file_field),
        ('form_for', form_for),
        ('hidden_field', hidden_field),
        ('image', image),
        ('input', input_),
        ('label_for', label_for),
        ('link_to', link_to),
        ('password_field', password_field),
        ('radio_button', radio_button),
        ('script', script),
        ('select_field', select_field),
        ('style', style),
        ('submit_button', submit_button),
        ('tag_with_error', tag_with_error),
        ('text_area', text_area),
    ]:
        app.helper(f'tags.{name}')(fn)
    for field_type in FIELD_TYPES:
        app.helper(f'tags.{field_type}_field')(_typed_field(field_type))


async def asset(ctx: 'Context', path: str, /, **attrs: Any) -> Markup:
    """Generate a `script`, `link`, or `img` tag for a static asset, depending on the file extension."""
    url = ctx.url_for_asset(path)
    if url.endswith('.js'):
        return _tag('script', '', {'src': url, **attrs})
    if url.endswith('.css'):
        return _tag('link', None, {'rel': 'stylesheet', 'href': url, **attrs})
    return _tag('img', None, {'src': url, **attrs})


async def button_to(
    ctx: 'Context', target: str, text: str, /, *, values: Mapping[str, Any] | None = None, **attrs: Any
) -> Markup:
    """Generate a form with a single submit button, `values` are used for the placeholders of the route.

    >>> {{ tags.button_to('delete_user', 'Delete', values={'id': 23}) }}
    """
    return await form_for(ctx, target, await submit_button(ctx, text), values=values, **attrs)


async def check_box(ctx: 'Context', name: str, value: str = 'on', /, **attrs: Any) -> Markup:
    """Generate a checkbox, it is checked automatically if the value was submitted."""
    return await input_(ctx, name, type='checkbox', value=value, **attrs)


async def csrf_field(ctx: 'Context') -> Markup:
    """Generate a hidden field with the CSRF token."""
    return _tag('input', None, {'type': 'hidden', 'name': 'csrf_token', 'value': ctx.csrf_token()})


async def favicon(ctx: 'Context', path: str = 'mojo/favicon.ico', /) -> Markup:
    """Generate a `link` tag for a favicon."""
    return _tag('link', None, {'rel': 'icon', 'href': ctx.url_for_file(path)})


async def file_field(ctx: 'Context', name: str, /, **attrs: Any) -> Markup:
    """Generate a file upload field."""
    return await _with_error(ctx, name, 'input', None, {**attrs, 'type': 'file', 'name': name})


async def form_for(
    ctx: 'Context',
    target: str,
    content: Content = None,
    /,
    caller: Callable[[], Any] | None = None,
    *,
    values: Mapping[str, Any] | None = None,
    **attrs: Any,
) -> Markup:
    """Generate a form for a route, the method is chosen automatically and `_method` is used for methods other than
    `GET` and `POST`, `values` are used for the placeholders of the route.

    >>> {% call tags.form_for('update_user', values={'id': 23}) %}...{% endcall %}
    """
    name = target
    # Paths are not route names
    route = ctx.app.router.lookup(name) if not name.startswith('/') else None
    method = route.suggested_method() if route is not None else 'GET'
    query: dict[str, str] = {}
    if method != 'GET':
        attrs['method'] = 'POST'
        if method != 'POST':
            query['_method'] = method
    attrs['action'] = ctx.url_for(name, query=query, **(values or {}))
    return _tag('form', await _content(caller or content), attrs)


async def hidden_field(ctx: 'Context', name: str, value: str, /, **attrs: Any) -> Markup:
    """Generate a hidden field."""
    return _tag('input', None, {**attrs, 'type': 'hidden', 'name': name, 'value': value})


async def image(ctx: 'Context', path: str, /, **attrs: Any) -> Markup:
    """Generate an `img` tag for a static file."""
    return _tag('img', None, {'src': ctx.url_for_file(path), **attrs})


async def input_(ctx: 'Context', name: str, /, **attrs: Any) -> Markup:
    """Generate an `input` tag, the value is filled in automatically from submitted parameters."""
    attrs['name'] = name
    if values := (await ctx.params()).get_all(name):
        if attrs.get('type') in ('checkbox', 'radio'):
            attrs['checked'] = attrs.get('value', 'on') in values
        else:
            attrs['value'] = values[-1]
    return await _with_error(ctx, name, 'input', None, attrs)


async def label_for(
    ctx: 'Context', name: str, content: Content = None, /, caller: Callable[[], Any] | None = None, **attrs: Any
) -> Markup:
    """Generate a `label` tag for a field."""
    return await _with_error(ctx, name, 'label', await _content(caller or content), {**attrs, 'for': name})


async def link_to(
    ctx: 'Context',
    target: str,
    content: Content = None,
    /,
    caller: Callable[[], Any] | None = None,
    *,
    values: Mapping[str, Any] | None = None,
    **attrs: Any,
) -> Markup:
    """Generate a link to a route, path, or URL, `values` are used for the placeholders of the route.

    >>> {{ tags.link_to('index', 'Home') }}
    >>> {{ tags.link_to('show_user', 'Sebastian', values={'id': 23}) }}
    """
    href = ctx.url_for(target, **(values or {}))
    return _tag('a', await _content(caller or content), {'href': href, **attrs})


async def password_field(ctx: 'Context', name: str, /, **attrs: Any) -> Markup:
    """Generate a password field, its value is never filled in automatically."""
    return await _with_error(ctx, name, 'input', None, {**attrs, 'type': 'password', 'name': name})


async def radio_button(ctx: 'Context', name: str, value: str, /, **attrs: Any) -> Markup:
    """Generate a radio button, it is checked automatically if the value was submitted."""
    return await input_(ctx, name, type='radio', value=value, **attrs)


async def script(ctx: 'Context', path: str, /, **attrs: Any) -> Markup:
    """Generate a `script` tag for a static file."""
    return _tag('script', '', {'src': ctx.url_for_file(path), **attrs})


async def select_field(
    ctx: 'Context', name: str, options: Sequence[Option] | Mapping[str, Sequence[Option]], /, **attrs: Any
) -> Markup:
    """Generate a `select` tag, options can be grouped with a mapping, and submitted values are selected.

    >>> {{ tags.select_field('country', [('de', 'Germany'), ('us', 'USA')]) }}
    """
    selected = (await ctx.params()).get_all(name)

    def render(group: Sequence[Option]) -> Markup:
        markup = Markup('')
        for option in group:
            value, label = (option, option) if isinstance(option, str) else option
            markup += _tag('option', label, {'value': value, 'selected': value in selected})
        return markup

    if isinstance(options, Mapping):
        content = Markup('').join(_tag('optgroup', render(group), {'label': label}) for label, group in options.items())
    else:
        content = render(options)
    return await _with_error(ctx, name, 'select', content, {**attrs, 'name': name})


async def style(ctx: 'Context', path: str, /, **attrs: Any) -> Markup:
    """Generate a `link` tag for a static stylesheet."""
    return _tag('link', None, {'rel': 'stylesheet', 'href': ctx.url_for_file(path), **attrs})


async def submit_button(ctx: 'Context', text: str = 'Ok', /, **attrs: Any) -> Markup:
    """Generate a submit button."""
    return _tag('input', None, {**attrs, 'type': 'submit', 'value': text})


async def tag_with_error(
    ctx: 'Context', name: str, content: Content = None, /, caller: Callable[[], Any] | None = None, **attrs: Any
) -> Markup:
    """Generate a tag with the `field-with-error` class added."""
    attrs['class_'] = ' '.join(filter(None, [attrs.get('class_'), 'field-with-error']))
    return _tag(name, await _content(caller or content), attrs)


async def text_area(
    ctx: 'Context', name: str, content: Content = None, /, caller: Callable[[], Any] | None = None, **attrs: Any
) -> Markup:
    """Generate a `textarea` tag, the content is filled in automatically from submitted parameters."""
    values = (await ctx.params()).get_all(name)
    text = values[-1] if values else await _content(caller or content)
    return await _with_error(ctx, name, 'textarea', text or '', {**attrs, 'name': name})


async def _content(content: Content) -> str | None:
    if callable(content):
        return await maybe_await(content())
    return content


def _typed_field(field_type: str) -> Callable[..., Any]:
    async def field(ctx: 'Context', name: str, /, **attrs: Any) -> Markup:
        return await input_(ctx, name, **{**attrs, 'type': field_type})

    field.__name__ = f'{field_type}_field'
    field.__doc__ = f'Generate an `input` tag of type `{field_type}`, the value is filled in automatically.'
    return field


async def _with_error(ctx: 'Context', name: str, tag_name: str, content: str | None, attrs: dict[str, Any]) -> Markup:
    if (await ctx.validation()).has_error(name):
        return await tag_with_error(ctx, tag_name, content, **attrs)
    return _tag(tag_name, content, attrs)


def _tag(name: str, content: str | None, attrs: Mapping[str, Any]) -> Markup:
    return Markup(str(DOM.new_tag(name, content, **attrs)))
