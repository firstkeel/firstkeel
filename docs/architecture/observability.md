# Observability

What a generated service logs and traces, why the template never picks a production
backend, and the local viewer development may run instead.

## Whatever owns a production image gets OpenTelemetry, unasked

**Decision:** The `opentelemetry` component is never offered. `web-api` requires it, so
every FastAPI service has it, and no project type without a production image gets it.
There is no copier question for it and none for a production backend. The
`observability` question only picks a viewer for development (see below). A deployment
turns export on or off with OpenTelemetry's own variables
(`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SDK_DISABLED`, ...).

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

**Revisit when:** The Python logs SDK becomes stable and a target platform needs OTLP
logs rather than stderr. Development changes nothing here (see below).

## A local viewer is opt-in, and asked only with OpenTelemetry

**Decision:** The `otel-lgtm` component runs `grafana/otel-lgtm` as a compose service.
The `observability` question offers it, defaulting to none. `ASKED_WITH` asks the
question only when the `opentelemetry` component is in the project, which a component
name expresses and a category can't. We turned down having it on by default, and asking
it whenever there is a production image.

**Why:** It is heavy for a convenience. Version 0.41.1 (2026-11) is 960 MB compressed
and 2.6 GB on disk, Grafana alone 1.4 GB. Its processes, run as the image runs them,
held about 1.0 GB RSS at idle and 1.1 GB after some requests: Grafana ~370 MB, the
collector ~240 MB, the rest ~100 MB each. That is measured outside a container, with
Loki and Pyroscope not fully ready, so `docker stats` may read somewhat higher. The full
Chromium build, at ~400 MB, is opt-in for the same reason. A service image alone is the
wrong trigger: `crawler-service` owns one but makes no spans yet, so the viewer would
show it nothing.

**Revisit when:** The crawler gets its spans: then the question appears for it with no
change here. Or when the RAM matters more than Grafana's views: the .NET Aspire
dashboard is a single process that shows traces and metrics, and it keeps them in
memory.

## The viewer is a dev-only service

**Decision:** Its `Service` is `dev_only`. CI starts no service container for it and
gets no `OTEL_*` variable, and the workspace's `depends_on` leaves it out. It has no
data volume, and Dependabot doesn't hold its major. `OTEL_EXPORTER_OTLP_ENDPOINT` is set
on the workspace only, never on the `otel-lgtm` service.

**Why:** Neither the code nor the tests need it, and `tests/conftest.py` clears every
`OTEL_*` variable anyway. In CI it would cost a 960 MB pull per run for nothing. If the
workspace waited for it, a viewer's failed healthcheck would stop the devcontainer from
opening. Dev telemetry isn't worth keeping. Tempo 3 also writes its WAL to `/var/tempo`,
outside the image's `/data`, so a volume there wouldn't keep it all. With no volume,
there is no data for a new major to upgrade. The image reads
`OTEL_EXPORTER_OTLP_ENDPOINT` itself: set on the service, it makes the collector forward
everything to that address.

**Revisit when:** A dev-only service holds data worth keeping. Then it gets a
`data_path`, and its major is held like the databases'.

## The viewer is local, and its phone-home is off where we know of it

**Decision:** The viewer runs on the machine and needs no account. Its traces and
metrics go nowhere else: the service gets no `OTEL_EXPORTER_OTLP_ENDPOINT`. Its
environment also turns off Grafana's usage reports, update and plugin-update checks,
news feed, Gravatar avatars, external snapshots, plugin preinstall and signing-key
download, and passes `-reporting.enabled=false` to Tempo and Loki and
`-usage-stats.enabled=false` to Pyroscope through the image's `*_EXTRA_ARGS`. That part
is best effort: Dependabot bumps the image in a generated project with no one rechecking
it. We turned down Grafana Cloud's free tier as the dev default.

**Why:** A local tool is preferred when one does the job: it works without an account or
a connection, and dev data stays on the machine. Here one does, at the cost of RAM. A
hosted backend is still one variable away: point the workspace's
`OTEL_EXPORTER_OTLP_ENDPOINT` (and `OTEL_EXPORTER_OTLP_HEADERS`) at it instead. A usage
report a newer image adds before these settings cover it is a minor slip, not worth
holding every bump back for review. The image phones home in more places than Grafana's
three analytics settings. Tempo, Loki and Pyroscope each report usage to
`stats.grafana.org` by default (their `-help`, 2026-11). The Drilldown apps aren't in
the image: on its first start Grafana 13 downloaded 12 plugins from grafana.com. Six
were apps (the Drilldown and LLM apps, Advisor), and six were newer builds of bundled
datasources (Prometheus 13.2.5 bundled, 13.2.7 downloaded). That code wasn't covered by
the pinned digest. With preinstall off, only the digest's code runs: Explore still
searches Tempo and Prometheus, but the Drilldown apps are missing. An external snapshot
would publish a dashboard's data to `snapshots.raintank.io` on one click. Verified
2026-11-21, with the image's processes run as its scripts run them. With these variables
they opened no connection outside the machine in four minutes. With the image's
defaults, Grafana reached grafana.com and storage.googleapis.com within seconds.
Prometheus and the collector have no phone-home.

**Revisit when:** A hosted viewer does clearly more for development than a local one, or
the RAM matters more than staying local. When the template's pin moves and the image
adds a component, or a new Grafana adds an outbound default, grep the binaries for
`stats.grafana.org` and watch the connections again. Also revisit if the image starts
bundling the Drilldown apps.

## Development logs stay in the terminal

**Decision:** Development exports no logs either. The dev server's logs stay in its
terminal, the image's Loki stays empty, and Grafana's "Logs for this span" shows
nothing. The production image knows nothing about where its logs go.

**Why:** Production logs are stderr, collected by the platform. Exporting them over OTLP
in development only would put a code path and variables in the image that production
never uses, on an experimental SDK. Collecting the dev server's output from outside is
hard. The dev server is not the workspace container's main process (`sleep infinity`
is), so neither `docker logs` nor a Docker log driver sees what it prints. Collecting
any container's logs from Docker needs the Docker socket or the host's
`/var/lib/docker/containers`. That is host-level access, which the devcontainer must not
have. Filtering the terminal on a trace's ID finds the same records.

**Revisit when:** Production exports logs over OTLP (see "Logs stay on stderr"). Then
development exports them the same way, with no extra path.

## OpenTelemetry pins move in lockstep

**Decision:** `opentelemetry-api`, `-sdk` and `-exporter-otlp-proto-http` share a
version and are released together, and each requires the others' exact version. Refresh
them together. If `scripts/update_cached_versions` lands between two of their releases,
the render's `uv lock` fails. Wait a day, or hold the newer pins back by hand.

**Why:** The packages pin each other exactly, so floors from two releases can't resolve.

**Revisit when:** Not expected to change.
