"""Route tree."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mojolicious.router.pattern import Pattern, PlaceholderType

if TYPE_CHECKING:
    from mojolicious.router.router import Router

type Action = Callable[..., Any]
type RouteArg = str | list[str] | Action


@dataclass(slots=True)
class Requirement:
    """Condition a route requires to match."""

    condition: str
    requirement: Any


class Route:
    """Route in the route tree, most methods can be chained.

    Routes are also decorators, which makes the decorated function the route action.

    >>> @app.get('/user/:id', id=r'\\d+').name('user')
    ... async def user(ctx): ...
    """

    def __init__(self) -> None:
        self.children: list[Route] = []
        self.custom_name: str | None = None
        self.default_name: str | None = None
        self.is_under = False
        self.is_websocket = False
        self.methods: list[str] = []
        self.parent: Route | None = None
        self.pattern = Pattern()
        self.requirements: list[Requirement] = []
        self.root: Router | None = None

    def __call__[F: Action](self, fn: F) -> F:
        # Decorated functions name their route, like "index" for "@app.get('/')"
        self.default_name = getattr(fn, '__name__', self.default_name)
        self._reset_lookup()
        self.to(fn)
        return fn

    def __repr__(self) -> str:
        return f'<Route {self.pattern.unparsed or "/"!r}>'

    def add_child(self, child: 'Route') -> 'Route':
        """Add a child route."""
        child.remove()
        self.children.append(child)
        child.parent = self
        # Routes might have been generated before the subtree was attached to the router
        root = self.root
        queue = [child]
        for route in queue:
            route.root = root
            if root is not None:
                route.pattern.types = root.types
                if route.requirements:
                    root.cache = None
            queue.extend(route.children)
        self._reset_lookup()
        return child

    def any(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching the listed request methods, or all methods if there are none.

        >>> r.any(['GET', 'POST'], '/user/:id', id=r'\\d+').to('user#show')
        """
        child = Route()
        pattern = child.pattern
        for arg in args:
            if isinstance(arg, str):
                child.default_name = re.sub(r'[^0-9a-zA-Z]+', '_', arg).strip('_')
                pattern.parse(arg)
            elif isinstance(arg, list):
                child.methods = [str(method).upper() for method in arg]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            else:
                pattern.defaults['fn'] = arg
        pattern.constraints.update(constraints)
        if self.root is not None:
            pattern.types = self.root.types
        return self.add_child(child)

    def delete(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `DELETE` requests."""
        return self.any(['DELETE'], *args, **constraints)

    def get(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `GET` requests."""
        return self.any(['GET'], *args, **constraints)

    def has_websocket(self) -> bool:
        """Check if this route or one of its parents is a WebSocket route."""
        return any(route.is_websocket for route in self.branch())

    @property
    def is_endpoint(self) -> bool:
        """Check if the route has no children."""
        return not self.children

    def name(self, name: str) -> 'Route':
        """Set a custom name for the route, used to generate URLs."""
        self.custom_name = name
        self._reset_lookup()
        return self

    def options(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `OPTIONS` requests."""
        return self.any(['OPTIONS'], *args, **constraints)

    def patch(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `PATCH` requests."""
        return self.any(['PATCH'], *args, **constraints)

    def post(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `POST` requests."""
        return self.any(['POST'], *args, **constraints)

    def put(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `PUT` requests."""
        return self.any(['PUT'], *args, **constraints)

    def query(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only `QUERY` requests."""
        return self.any(['QUERY'], *args, **constraints)

    def remove(self) -> 'Route':
        """Remove the route from its parent."""
        if self.parent is not None:
            self._reset_lookup()
            self.parent.children = [route for route in self.parent.children if route is not self]
            self.parent = None
        return self

    def render(self, values: dict[str, Any] | None = None) -> str:
        """Render the route into a path with placeholder values."""
        values = values or {}
        branch = self.branch()
        parts = [route.pattern.render(values, is_endpoint=route.is_endpoint) for route in branch[:-1]]
        return ''.join(reversed(parts))

    def requires(
        self,
        *,
        agent: str | re.Pattern[str] | None = None,
        headers: Mapping[str, str | re.Pattern[str]] | None = None,
        host: str | re.Pattern[str] | None = None,
        **conditions: Any,
    ) -> 'Route':
        """Add conditions the route requires to match, this disables the routing cache. Unknown conditions raise
        `LookupError`.

        >>> r.get('/').requires(host=re.compile(r'example\\.com'), agent=r'Firefox').to('example#index')
        """
        builtin = {'agent': agent, 'headers': headers, 'host': host}
        conditions = {**{name: value for name, value in builtin.items() if value is not None}, **conditions}
        for name, requirement in conditions.items():
            if self.root is not None and name not in self.root.conditions:
                raise LookupError(f'Condition "{name}" does not exist')
            self.requirements.append(Requirement(name, requirement))
        if self.root is not None:
            self.root.cache = None
        return self

    def suggested_method(self) -> str:
        """Suggest an HTTP method for reaching this route, `GET` and `POST` are preferred."""
        suggestions: list[str] = []
        for route in self.branch():
            if route.methods:
                suggestions = [m for m in suggestions if m in route.methods] if suggestions else list(route.methods)
        if 'POST' in suggestions and 'GET' not in suggestions:
            return 'POST'
        return 'GET' if 'GET' in suggestions or not suggestions else suggestions[0]

    def to(self, *targets: str | Action, **defaults: Any) -> 'Route':
        """Set the route destination and default values.

        >>> r.get('/').to('example#welcome', title='Hello')
        """
        pattern_defaults = self.pattern.defaults
        for target in targets:
            if isinstance(target, str):
                controller, _, action = target.partition('#')
                if controller:
                    pattern_defaults['controller'] = controller
                if action:
                    pattern_defaults['action'] = action
            else:
                pattern_defaults['fn'] = target
        pattern_defaults.update(defaults)
        return self

    def under(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route with an intermediate destination, returning `False` from its action stops dispatch.

        >>> admin = r.under('/admin').to(authenticate)
        >>> admin.get('/dashboard').to('admin#dashboard')
        """
        child = self.any(*args, **constraints)
        child.is_under = True
        return child

    def websocket(self, *args: RouteArg, **constraints: PlaceholderType) -> 'Route':
        """Generate a child route matching only WebSocket handshakes."""
        child = self.any(*args, **constraints)
        child.is_websocket = True
        return child

    def branch(self) -> list['Route']:
        """Get this route and all its parents, starting with this route."""
        branch: list[Route] = [self]
        while (parent := branch[-1].parent) is not None:
            branch.append(parent)
        return branch

    def _reset_lookup(self) -> None:
        # Names can change and routes can be added at any time, the router rebuilds its index on the next lookup
        if self.root is not None:
            self.root._lookup_index = None  # pyright: ignore[reportPrivateUsage]
