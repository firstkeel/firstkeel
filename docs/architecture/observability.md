# Observability

What a generated service logs and traces, and why the template never picks a backend.

## Whatever owns a production image gets OpenTelemetry, unasked

**Decision:** The `opentelemetry` component is never offered. `web-api` requires it, so
every FastAPI service has it, and no project type without a production image gets it.
There is no copier question for it and none for a backend. A deployment turns export on
or off with OpenTelemetry's own variables (`OTEL_EXPORTER_OTLP_ENDPOINT`,
`OTEL_SDK_DISABLED`, ...).

**Why:** Turning it off is a runtime decision, so a question would only add a knob
nobody should turn. The image speaks OTLP and reads `OTEL_*` only, so one image runs on
Kubernetes (the OpenTelemetry Operator), Azure Container Apps (its OpenTelemetry agent)
or compose with a collector. The backend is the deployment's choice and can change
without a rebuild. A CLI gains little from traces, and a library must not depend on an
SDK.

**Revisit when:** The crawler service gets its spans. It requires the component then,
and its CLI entry point calls `configure_telemetry()`.

## FastAPI traces itself, the template only installs the SDK

**Decision:** `create_app()` installs the SDK's providers (`telemetry.py`) and lets
FastAPI's native telemetry (`fastapi.telemetry`, FastAPI 0.165 as of 2026-11) make the
spans and the `http.server.request.duration` metric. `/health` is left out through
`FastAPI(telemetry={"exclude": ...})`. We turned down
`opentelemetry-instrumentation-fastapi`, and FastAPI's own `auto_configure`.

**Why:** The native integration is FastAPI's own, uses the stable HTTP semantic
conventions without an opt-in, and turns its tracing off when it finds the contrib
middleware, so running both would leave the old one in charge. `auto_configure` logs a
warning on a bad `OTEL_*` value and starts anyway, and names no service. `telemetry.py`
fails at startup with the fix, and defaults `service.name` to the repo name.

**Revisit when:** FastAPI's `auto_configure` fails loudly and sets a service name. Then
`create_providers()` can go.

## The SDK is installed even when nothing is exported

**Decision:** `configure_telemetry()` installs a `TracerProvider` whatever the
environment says, and adds exporters only for the signals an endpoint names.
HTTP/protobuf is the only OTLP transport installed. `grpc`, an exporter other than
`otlp` or `none`, or an endpoint that is not an absolute http(s) URL stops the service
at startup.

**Why:** The provider mints the trace IDs the JSON logs carry. Filtering logs on one
`trace_id` is useful with no backend at all. The gRPC exporter would pull `grpcio` into
every image. A transport mismatch would otherwise lose every span with one warning per
export.

**Revisit when:** Not expected to change.

## One correlation ID: the trace ID

**Decision:** No `X-Request-ID`. Log records inside a request carry `trace_id` and
`span_id` as top-level JSON fields, through `TraceContextFilter` on the root handler.
The response carries a W3C `traceresponse` header so a client can quote the ID.
`logging_config.py` stays free of OpenTelemetry: it moves `CONTEXT_FIELDS` to the top
level when a record has them, and takes the filter as an argument.

**Why:** A request ID is HTTP-only, and the crawler has no requests, while a trace ID
fits every service. Two IDs for the same thing would need joining. The fields' names are
OpenTelemetry's, so a backend that joins logs to traces needs no mapping. An all-zero ID
outside a span is left off, not written: a backend would join every unrelated record on
it.

**Revisit when:** Not expected to change.

## Unhandled errors are logged inside their span

**Decision:** `TraceCorrelationMiddleware` catches an unhandled exception, logs it with
`logger.exception`, records it on the span and answers 500 itself, so uvicorn never sees
it. It must stay the last `add_middleware` call. An exception after the response has
started still goes to uvicorn.

**Why:** uvicorn logs "Exception in ASGI application" after FastAPI's span has ended, so
the traceback, the line most worth finding, would be the one record without a
`trace_id`. Handling it here also logs it once rather than twice. A response that has
started can't become a 500.

**Revisit when:** FastAPI or uvicorn logs unhandled exceptions inside the span.

## Logs stay on stderr

**Decision:** Logs are not exported over OTLP. The production image sets
`LOG_FORMAT=json`, and the platform collects stderr. `OTEL_LOGS_EXPORTER` set to
anything but `none` logs a warning that it is ignored.

**Why:** Every target platform already collects container stderr, and `docker logs`
still works. The Python logs SDK is still `opentelemetry.sdk._logs`, experimental, as of
2026-11 (SDK 1.45). A warning, not a failure: a platform that sets the variable for its
own agent shouldn't stop the service.

**Revisit when:** The devcontainer gets a local telemetry viewer (`otel-lgtm`), which
has no log scraper, or the Python logs SDK becomes stable.

## OpenTelemetry pins move in lockstep

**Decision:** `opentelemetry-api`, `-sdk` and `-exporter-otlp-proto-http` share a
version and are released together, and each requires the others' exact version. Refresh
them together. If `scripts/update_cached_versions` lands between two of their releases,
the render's `uv lock` fails. Wait a day, or hold the newer pins back by hand.

**Why:** The packages pin each other exactly, so floors from two releases can't resolve.

**Revisit when:** Not expected to change.
