# API Reference

All classes and functions that are part of the public API, everything else is considered internal and can change at
any time.

## Application

```{eval-rst}
.. autoclass:: mojolicious.App
   :members:
   :special-members: __call__

.. autoclass:: mojolicious.Context
   :members:

.. autoclass:: mojolicious.context.Flash
   :members:

.. autoclass:: mojolicious.router.Route
   :members:

.. autoclass:: mojolicious.router.Router
   :members:

.. autoclass:: mojolicious.router.Pattern
   :members:

.. autoclass:: mojolicious.hooks.Hooks
   :members:
```

## Requests and Responses

```{eval-rst}
.. autoclass:: mojolicious.request.ServerRequest
   :members:
   :inherited-members:

.. autoclass:: mojolicious.response.ServerResponse
   :members:

.. autoclass:: mojolicious.Headers
   :members:

.. autoclass:: mojolicious.Params
   :members:

.. autoclass:: mojolicious.Upload
   :members:

.. autoclass:: mojolicious.HTTPError
   :members:
```

## Rendering

```{eval-rst}
.. autoclass:: mojolicious.renderer.Renderer
   :members:

.. autoclass:: mojolicious.renderer.RenderOptions
   :members:

.. autoclass:: mojolicious.plugins.jinja.JinjaEngine
   :members:

.. automodule:: mojolicious.plugins.tags
   :members:
   :exclude-members: tags_plugin

.. automodule:: mojolicious.plugins.helpers
   :members:
   :exclude-members: ExceptionInfo, RouteRow, helpers_plugin

.. autoclass:: mojolicious.static.Static
   :members:

.. autoclass:: mojolicious.mime.Mime
   :members:
```

## Real-Time Web

```{eval-rst}
.. autoclass:: mojolicious.WebSocket
   :members:

.. autoclass:: mojolicious.WebSocketClosed
   :members:

.. autoclass:: mojolicious.SSEEvent
   :members:

.. autofunction:: mojolicious.sse.build_event

.. autofunction:: mojolicious.sse.parse_event
```

## Sessions and Validation

```{eval-rst}
.. autoclass:: mojolicious.session.Session
   :members:

.. autoclass:: mojolicious.validator.Validator
   :members:

.. autoclass:: mojolicious.validator.Validation
   :members:

.. autoclass:: mojolicious.validator.ValidatorResult
   :members:

.. autoclass:: mojolicious.validator.ValidatorError
   :members:
```

## User-Agent and Testing

```{eval-rst}
.. autoclass:: mojolicious.UserAgent
   :members:

.. autoclass:: mojolicious.UserAgentResponse
   :members:
   :inherited-members:

.. autoclass:: mojolicious.UserAgentError

.. autoclass:: mojolicious.user_agent.RequestOptions
   :members:

.. autoclass:: mojolicious.user_agent.WebSocketOptions
   :members:

.. autoclass:: mojolicious.TestUserAgent
   :members:
```

## DOM

```{eval-rst}
.. autoclass:: mojolicious.dom.DOM
   :members:
```

## Plugins

```{eval-rst}
.. autofunction:: mojolicious.plugins.toml_config

.. autofunction:: mojolicious.plugins.json_config

.. autofunction:: mojolicious.plugins.yaml_config

.. autofunction:: mojolicious.plugins.env_config

.. autofunction:: mojolicious.plugins.mount

.. autoclass:: mojolicious.asgi.Lifespan
   :members:
```

## Command Line Interface

```{eval-rst}
.. autoclass:: mojolicious.cli.CLI
   :members:
```
