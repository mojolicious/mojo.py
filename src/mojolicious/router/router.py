"""Router dispatching requests to actions."""

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from mojolicious.cache import Cache
from mojolicious.router.pattern import PlaceholderType
from mojolicious.router.route import Route
from mojolicious.util import maybe_await

if TYPE_CHECKING:
    from mojolicious.context import Context

type Condition = Callable[['Context', Any], Any]


@dataclass
class Plan:
    """Dispatch plan for a request, with captured values for every route in the branch."""

    endpoint: Route | None = None
    steps: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    stops: list[bool] = field(default_factory=list[bool])

    def render(self, values: dict[str, Any] | None = None) -> tuple[str, bool]:
        """Render the path of the planned route, returns the escaped path and whether it is a WebSocket route."""
        if self.endpoint is None:
            return '', False
        merged: dict[str, Any] = {}
        for step in [*self.steps, values or {}]:
            merged.update(step)
        return self.endpoint.render(merged), self.endpoint.has_websocket()


class Router(Route):
    """Root of the route tree.

    >>> app.router.add_type('slug', r'[a-z0-9-]+')
    >>> app.router.namespaces.append('myapp.controllers')
    """

    def __init__(self) -> None:
        super().__init__()
        self.root = self
        self.cache: Cache[Plan] | None = Cache()
        """Routing cache, disabled automatically if there are routes with conditions.

        >>> app.router.cache = None
        """

        self.conditions: dict[str, Condition] = {}
        """Registered conditions.

        >>> sorted(app.router.conditions)
        ['agent', 'headers', 'host']
        """

        self.namespaces: list[str] = []
        """Packages to load controllers from.

        >>> app.router.namespaces.append('myapp.controllers')
        """

        self.types: dict[str, PlaceholderType] = {'num': r'[0-9]+'}
        """Registered placeholder types.

        >>> app.router.types['num']
        '[0-9]+'
        """

        self._lookup_index: dict[str, Route] | None = None

    def add_condition(self, name: str, fn: Condition) -> 'Router':
        """Register a condition for `requires()`.

        It gets the context and the value passed to `requires()`, and returns `True` if the route can match.

        >>> app.router.add_condition('secure', lambda ctx, value: ctx.req.is_secure is value)
        >>> app.get('/account').requires(secure=True).to('account#show')
        """
        self.conditions[name] = fn
        return self

    def add_type(self, name: str, value: PlaceholderType) -> 'Router':
        """Register a placeholder type, which can be a regular expression or a list of alternatives.

        >>> app.router.add_type('lower', r'[a-z]+')
        >>> app.router.add_type('role', ['admin', 'guest'])
        >>> app.get('/user/<name:lower>/<role:role>').to('user#show')
        """
        self.types[name] = value
        return self

    async def dispatch(self, ctx: 'Context') -> bool:
        """Dispatch a request to the actions of the matching routes, returns `False` if there are none.

        >>> found = await app.router.dispatch(ctx)
        """
        plan = await self._get_plan(ctx)
        if plan is None:
            return False
        ctx.plan = plan

        stash = ctx.stash
        for step, stop in zip(plan.steps, plan.stops, strict=True):
            stash.update({key: value for key, value in step.items() if key != 'fn'})
            if not stop:
                continue

            if (fn := step.get('fn')) is not None:
                ctx.log.trace('Routing to function')
            elif isinstance(stash.get('controller'), str) and isinstance(stash.get('action'), str):
                fn = self.load_action(stash['controller'], stash['action'])
                ctx.log.trace(f'Routing to "{stash["controller"]}#{stash["action"]}"')
            else:
                continue

            if await maybe_await(fn(ctx)) is False:
                break

        return True

    def load_action(self, controller: str, action: str) -> Callable[..., Any]:
        """Load an action function from a controller module in one of the namespaces.

        Only public functions defined in the module itself can be actions.

        >>> action = app.router.load_action('user', 'show')
        """
        module_name = controller.replace('/', '.')
        for namespace in self.namespaces:
            try:
                module = importlib.import_module(f'{namespace}.{module_name}')
            except ModuleNotFoundError as error:
                if error.name is not None and f'{namespace}.{module_name}'.startswith(error.name):
                    continue
                raise
            fn = getattr(module, action, None)
            # Action names can come from the URL, so private and imported functions must not be reachable
            if action.startswith('_') or not callable(fn) or getattr(fn, '__module__', None) != module.__name__:
                raise LookupError(f'Action "{action}" does not exist in controller "{controller}"')
            return fn
        raise LookupError(f'Controller "{controller}" does not exist')

    def lookup(self, name: str) -> Route | None:
        """Find a route by name, custom names take precedence over default names.

        All names are cached by the first lookup, because routes are final once the application has started handling
        requests.

        >>> route = app.get('/user/:id').name('show_user')
        >>> app.router.lookup('show_user') is route
        True
        """
        if self._lookup_index is None:
            self._lookup_index = self._build_lookup_index()
        return self._lookup_index.get(name)

    async def plot(self, method: str, path: str, *, websocket: bool, ctx: 'Context | None' = None) -> Plan | None:
        """Plan the dispatch of a request, returns `None` if there is no matching route.

        >>> plan = await app.router.plot('GET', '/user/23', websocket=False)
        """
        plan = Plan()
        for child in self.children:
            if await self._walk(plan, child, method, path, websocket, ctx):
                break
            plan.steps.pop()
            plan.stops.pop()
        return plan if plan.endpoint is not None else None

    def _build_lookup_index(self) -> dict[str, Route]:
        default_names: dict[str, Route] = {}
        custom_names: dict[str, Route] = {}
        queue = list(self.children)
        for route in queue:
            if route.custom_name is not None and route.custom_name not in custom_names:
                custom_names[route.custom_name] = route
            elif route.default_name is not None and route.default_name not in default_names:
                default_names[route.default_name] = route
            queue.extend(route.children)
        return {**default_names, **custom_names}

    async def _get_plan(self, ctx: 'Context') -> Plan | None:
        req = ctx.req
        method = req.method
        if method == 'POST' and (override := req.query.get('_method')) is not None:
            method = override.upper()
        if method == 'HEAD':
            method = 'GET'

        path = req.path
        websocket = req.is_websocket
        ctx.log.trace(f'{req.method} "{path}"')

        if self.cache is None:
            return await self.plot(method, path, websocket=websocket, ctx=ctx)

        # Not a string, the method can come from the query ("_method") and could make keys collide
        key = (method, path, websocket)
        if (cached := self.cache.get(key)) is not None:
            return cached
        plan = await self.plot(method, path, websocket=websocket, ctx=ctx)
        if plan is not None:
            self.cache.set(key, plan)
        return plan

    async def _walk(
        self, plan: Plan, route: Route, method: str, path: str, websocket: bool, ctx: 'Context | None'
    ) -> bool:
        # Path
        is_endpoint = route.is_endpoint
        result = route.pattern.match_partial(path, is_endpoint=is_endpoint)
        plan.stops.append(is_endpoint or route.is_under)
        if result is None:
            plan.steps.append({})
            return False
        plan.steps.append(result.captures)
        if is_endpoint and result.remainder not in ('', '/'):
            return False

        # Methods
        if route.methods and method not in route.methods:
            return False

        # WebSocket
        if route.is_websocket and not websocket:
            return False

        # Conditions
        for requirement in route.requirements:
            condition = self.conditions.get(requirement.condition)
            if condition is None:
                raise LookupError(f'Condition "{requirement.condition}" does not exist')
            if ctx is None or not await maybe_await(condition(ctx, requirement.requirement)):
                return False

        # Endpoint
        if is_endpoint:
            plan.endpoint = route
            return True

        # Children
        for child in route.children:
            if await self._walk(plan, child, method, result.remainder, websocket, ctx):
                return True
            plan.steps.pop()
            plan.stops.pop()

        return False
