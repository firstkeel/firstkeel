# Observability

What a generated service logs and traces, why the template never picks a production
backend, and the local viewer development may run instead.

## Whatever owns a production image gets OpenTelemetry, unasked

**Decision:** The `opentelemetry` component is never offered. `web-api` and
`crawler-service` require it, so every service has it, and no project type without a
production image gets it. There is no copier question for it and none for a production
backend. The `observability` question only picks a viewer for development (see below). A
deployment turns export on or off with OpenTelemetry's own variables
(`OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SDK_DISABLED`, ...).

**Why:** Turning it off is a runtime decision, so a question would only add a knob
nobody should turn. The image speaks OTLP and reads `OTEL_*` only, so one image runs on
Kubernetes (the OpenTelemetry Operator), Azure Container Apps (its OpenTelemetry agent)
or compose with a collector. The backend is the deployment's choice and can change
without a rebuild. A CLI gains little from traces, and a library must not depend on an
SDK.

**Revisit when:** A new app component owns a production image: it requires the component
too. (The crawler service's step landed 2026-11: `crawler_service.main()` calls
`configure_telemetry()`, see below.)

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
`otlp` or `none`, an endpoint that is not an absolute http(s) URL, or an
`OTEL_EXPORTER_OTLP_*TIMEOUT` that isn't a number of seconds up to 120 stops the service
at startup.

**Why:** The provider mints the trace IDs the JSON logs carry. Filtering logs on one
`trace_id` is useful with no backend at all. The gRPC exporter would pull `grpcio` into
every image. A transport mismatch would otherwise lose every span with one warning per
export. Python's OTLP exporter reads its timeout in seconds, where the specification and
the other SDKs read milliseconds (SDK 1.45, 2026-11). The specification's default,
`10000`, copied from their docs, would make an exit wait almost three hours for a
collector that is down.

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

## The crawler is traced in `crawler_service.py`; `crawler.py` has no OpenTelemetry

**Decision:** `crawler-service` runs `python -m <package>.crawler_service`, a module
only that project type renders. Its `main()` configures logging with
`TraceContextFilter` and the SDK, runs `crawler.crawl()` inside a `crawl` span with a
`TracedHttpClient`, records the outcome and flushes. `crawler.py`, the `crawlee`
component's file, imports no OpenTelemetry. It gained two things the service plugs into,
and that are of use on their own: an `http_client` argument on `open_crawler()` and
`crawl()`, and `crawl()` returning a `CrawlResult` with Crawlee's `FinalStatistics` next
to the pages. `python -m <package>.crawler` still runs an untraced crawl. Every command
the project tells a developer to run - the README's tables, the crawler's docstring, the
image's `ENTRYPOINT` - names `crawler_service`. We turned down Jinja conditionals in
`crawler.py`, putting the instrumentation in `crawler.py` on the OpenTelemetry API
alone, and taking Crawlee away from `python-project`.

**Why:** A `python-project` may choose Crawlee too, to crawl from a notebook or into a
database, and gets no OpenTelemetry. Conditionals would make `crawler.py` two programs,
each to test and cover, and the crawlee component's file would name another component.
The API alone would be a library pattern OpenTelemetry endorses, but it would put a
dependency and instrumentation code into a project that has nothing to export them to.
Giving up Crawlee there would lose a real use. A developer who runs `crawler` in a
service project sees nothing in Grafana and concludes the telemetry is broken - hence
one command everywhere.

**Revisit when:** The service needs more than one kind of crawl. Then its `main()` picks
one, and each still takes `http_client`.

## Crawlee's own `crawlee.otel` is turned down; the spans wrap its HTTP client

**Decision:** `TracedHttpClient` wraps any Crawlee `HttpClient` - `ImpitHttpClient`,
Crawlee's default, unless given another - and forwards every method of the interface:
`crawl`, `send_request`, `stream`, `cleanup`, `active` and the context manager. Each
request gets a CLIENT span named after its method, with the stable HTTP client
attributes: `http.request.method`, `url.full`, `server.address`, `server.port`,
`http.response.status_code`, `error.type`, and `http.request.resend_count` on a retry. A
4xx or 5xx response, or an exception, marks it failed. A test fails if Crawlee adds a
method to `HttpClient` that the wrapper doesn't override. `url.full` redacts credentials
and the signature query parameters the semantic conventions name. We turned down
`crawlee[otel]`'s `CrawlerInstrumentor`, and a contrib HTTP instrumentation.

**Why:** In Crawlee 1.11.2 (2026-11) the instrumentor patches private, name-mangled
methods through `wrapt` (`_BasicCrawler__run_task_function`, `_Middleware.action`,
`ContextPipeline.__call__`), so a Crawlee release can break it without an error. Its
spans are named after Crawlee's internals (`ContextPipeline`, `request_handler`,
`Commit results`), carry no status code, have no CLIENT kind and no root, and it records
no metrics. The `otel` extra also pulls in `opentelemetry-distro[otlp]`, and with it the
gRPC exporter and `grpcio` this template keeps out of the image. No contrib
instrumentation covers impit, a Rust client. The client interface is public, and
robots.txt (`send_request`) and sitemaps (`stream`) go through it as well as the pages,
so wrapping it traces every request the crawler makes.

**Revisit when:** Crawlee's instrumentation uses public hooks and the HTTP semantic
conventions, without the gRPC exporter. Or an exception raised in a request handler -
which is no fetch, so it shows in the logs and counters but on no error span - needs a
span of its own. That would take Crawlee's single `error_handler` slot, which a user
setting their own would silently replace.

## No trace context is sent to the sites a crawler visits

**Decision:** Nothing injects `traceparent`, `tracestate` or `baggage` into a crawl's
requests: `TracedHttpClient` hands the headers through untouched, and no instrumented
HTTP library is installed. A test against a local site checks every request it received.

**Why:** Context propagation is for services that share a trace. A crawled site is a
third party: the header would hand it our trace IDs, and a request carrying it no longer
looks like a browser's, which makes the crawler easier to fingerprint and block. Every
contrib HTTP instrumentation injects the header by default.

**Revisit when:** The crawler calls a service of our own that should join the trace.
Then that call, and only that one, injects the context.

## A crawl's metrics: the HTTP client convention, and two of the crawler's own

**Decision:** Three instruments. `http.client.request.duration` (seconds, the semantic
convention's buckets) for every request, with its method, scheme, server, status code
and error type. Pages fetched and fetches that failed are its count, by status or error.
`crawler.requests` (`{request}`, by `crawler.request.outcome`: `finished` or `failed`)
and `crawler.request.retries` (`{retry}`), recorded from Crawlee's `FinalStatistics`
when a run ends, and set on the `crawl` span as `crawler.request.*_count`. We turned
down separate counters for fetched and failed pages.

**Why:** The duration histogram is the stable convention, records as the crawl goes, and
already counts fetches and failures, so counters of their own would count everything
twice. No convention covers a crawl's outcome. Crawlee's statistics count a request that
failed in a request handler as well as one that failed to fetch, which the HTTP client
can't see. Recorded once at the end, they cost nothing in a batch job that exports when
it exits anyway, and a dashboard reads 0 rather than no data. `server.address` is
required by the convention, so a crawl across thousands of hosts reaches the SDK's limit
of 2000 attribute sets per metric, and the rest fall into its overflow series.

**Revisit when:** Runs grow long enough that the outcome counts should rise during a
run: then they are recorded per request, which needs a hook Crawlee doesn't offer
publicly yet. Or a semantic convention for crawlers or batch jobs appears.

## The crawler exports before it exits, SIGTERM included

**Decision:** `crawler_service.main()` calls `shutdown_telemetry()` in a `finally`. That
flushes the span batch and makes the metric reader's last export, so a run shorter than
the 60 s export interval still sends its metrics. A crash is logged with
`logger.exception` inside the `crawl` span and recorded on it, and the process exits
with 1 without re-raising. SIGTERM cancels the crawl task. Crawlee takes the first
cancel as a stop: no new requests, the fetches under way finish, and it returns the
pages so far, which are printed. Fetches still running `STOP_GRACE_SECONDS` (5) later,
or at a second SIGTERM, are cancelled. The span is marked "stopped by SIGTERM" and the
exit status is 143. SIGINT stays Crawlee's own ("Pausing..."). A collector that can't be
reached is logged by the exporter as a warning naming its host and port, and an error
per signal, and never changes the exit status. The exporter's timeout stays the SDK's
default of 10 s.

**Why:** Measured 2026-11 (SDK 1.45.2), with an endpoint set and nothing listening, the
exit takes 11.1 s when the connection is refused and 15.2 s when the host doesn't
answer. It is 2.1 s and 4.1 s with `OTEL_EXPORTER_OTLP_TIMEOUT=2`, and 0.1 s with the
SDK disabled. The rendered service took 14.8 s for a one-page crawl against a refused
port: 1.5 s crawl, the rest the two exporters' retries in turn. That delay only happens
when the telemetry is being lost anyway. A shorter default of our own would be a second
meaning for a standard variable. Python installs no SIGTERM handler, and the image runs
Python as PID 1 without an init, so before this the kernel ignored `docker stop` and
Kubernetes' SIGTERM until their SIGKILL, and no flush ran. Crawlee waits for a fetch
under way as long as it takes - 28 s for a page that answered after 30 - so the stop
grace bounds it inside `docker stop`'s 10 s and Kubernetes' 30 s, leaving the export
time. A crash left to Python would print its traceback after the span had ended, without
a trace ID, as uvicorn's would (see "Unhandled errors are logged inside their span"). A
failed export shouldn't fail a crawl that did its work: the orchestrator would retry a
job that succeeded.

**Revisit when:** A deployment's grace period is shorter than 10 s, or its fetches
legitimately need longer than 5 s to finish. Or OpenTelemetry's environment-variable
carriers (`TRACEPARENT`) become stable, so a scheduler can make a run part of its own
trace.

## A release's version and commit are build arguments, read by the service

**Decision:** `build_step()` in `templates/_partials/service_image.yml.jinja` passes
`--build-arg IMAGE_VERSION=<the tag without its v>` and
`--build-arg IMAGE_REVISION=$GITHUB_SHA`. The Dockerfile's service stage turns each into
an OCI label (`org.opencontainers.image.version`, `.revision`) and into an `ENV` of the
same name. `build_info.read_build()` reads the variables, and `telemetry.py` reports
them as `service.version` (stable) and `vcs.ref.head.revision` (a release candidate in
the VCS registry, 2026-11). The semantic conventions have no attribute for a service's
own commit, so this is the nearest. The name is spelled out rather than imported from
`opentelemetry.semconv._incubating`, which is private. The `ARG`s come after the stage's
last `RUN`, followed only by instructions that write no layer. They have no default.
`read_build()` stops the service when the version holds whitespace or a control
character, or the commit isn't a full 40- or 64-character hex ID.

The CI image job builds with test values (`0.0.0+ci`, its `GITHUB_SHA`). It is never
pushed and exports nothing. The CI job and the release then check, with
`docker image inspect`, that both labels and both variables hold what was passed.

We turned down three alternatives:

- `--label` in the workflow next to an `ENV` in the Dockerfile.
- `OTEL_RESOURCE_ATTRIBUTES` baked into the image.
- Asking git at runtime.

**Why:**

- **One source.** A hand-run `docker build` with `--label` could set the label and not
  the variable, or the reverse: two values that disagree. One input can't.
- **Labels the process can't see.** The process can't read its own labels, so the
  variable has to exist anyway.
- **No baked `OTEL_RESOURCE_ATTRIBUTES`.** A platform that sets that variable replaces
  the image's whole. The Operator appends its own attributes to the pod spec's value,
  which never holds the image's `ENV`. The version would vanish without a word.
- **Placement.** Every `RUN` below an `ARG` misses the cache when the value changes.
  Past the last `RUN`, a new commit rebuilds no layer.
- **Test values in CI.** An `ARG` in the wrong stage builds without an error and leaves
  everything empty. The CI check fails that on the pull request, not at the release.
  `GITHUB_SHA` on a pull request is its merge commit, which is fine for a value that
  never leaves CI. The no-arguments path is covered by the project's unit tests and the
  devcontainer.
- **No git at runtime.** The code a process runs needn't be any commit, and the
  production image has no git.

**Revisit when:** The semantic conventions add a commit attribute for services, or
`vcs.ref.head.revision` is renamed.

## The build's version and commit win over the platform's

**Decision:** `resource_attributes()` passes the build's version and commit to
`Resource.create()`, which puts them over `OTEL_RESOURCE_ATTRIBUTES`. Where the platform
names another build, a warning names both values, and the build's is reported. Where the
build has none, the platform's is used. The service name works the other way: the
deployment's wins. A platform value counts as agreeing when it is:

- the same version;
- `<version>@<digest>`;
- a bare digest, which the image can't check against itself.

We turned down letting the platform win, as it does for the name.

**Why:** The default service name is a guess, the repository's name. The version and
commit are what the build recorded. Kubernetes' OpenTelemetry Operator sets
`service.version` on every pod it injects, unless the pod spec's own
`OTEL_RESOURCE_ATTRIBUTES` names it. Read from its source at commit `31039f9`
(2026-11-20), its order is:

1. a `resource.opentelemetry.io/service.version` annotation;
2. the `app.kubernetes.io/version` label, when the Instrumentation opts in;
3. the image reference: the tag, `<tag>@<digest>`, or the digest alone.

If the platform won, every image deployed by digest would report a hash instead of
`1.2.3`, and the build's value would almost never be used under the Operator. The SDK
specification ranks what the code provides over `OTEL_RESOURCE_ATTRIBUTES` too. The
warning keeps a deliberate annotation from being dropped silently. The digest forms
don't trigger it, so a normal Operator setup stays quiet.

**Revisit when:** A platform's derived version becomes more exact than the build's, or
the Operator stops setting `service.version` by default.

## A build without a release reports no version

**Decision:** A build without the arguments has empty variables, and reports neither
attribute: no `service.version`, no `vcs.ref.head.revision`. That covers the
devcontainer, a hand-run `docker build` and the `dev` stage. The unreleased image's two
labels are empty: a `LABEL` can't be conditional. The startup log line says
`no version (not a release build), no commit`. The OpenAPI document needs a version and
says `unreleased`, not FastAPI's default `0.1.0`. We turned down a placeholder version
such as `0.0.0-dev`.

**Why:** A placeholder would be grouped in a backend as one version shared by every
unreleased build: a version that looks real. `0.1.0` was one.

**Revisit when:** Not expected to change.

## The version shows in the startup line and OpenAPI; the commit stays private

**Decision:**

- **Startup log line.** The line `configure_telemetry()` logs names the service, version
  and commit it reports. The "telemetry: off" line names the build's.
- **No per-record field.** No other log record carries them.
- **OpenAPI.** `info.version` is the release's version.
- **Nothing public gets the commit.** The OpenAPI document, which FastAPI serves
  publicly by default, doesn't carry it.
- **`/health`** carries neither.

**Why:**

- **The startup line.** One line per process is enough to tie a container's logs to a
  build. The platform already labels container logs with the image, and spans and
  metrics carry the resource. A field on every record would repeat a value that is
  constant per process.
- **OpenAPI.** `info.version` exists for this. FastAPI's default was an invented
  version.
- **`/health`.** Nothing that polls it needs the version: orchestrators and load
  balancers know which image they run.
- **The commit.** It would tell outsiders exactly which source a service runs.

**Revisit when:** A client needs to tell versions apart at runtime: then the version
goes in a response header, still without the commit.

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
name expresses and a category can't. Both service types require it, so both are asked.
We turned down having it on by default, and asking it whenever there is a production
image.

**Why:** It is heavy for a convenience. Version 0.41.1 (2026-11) is 960 MB compressed
and 2.6 GB on disk, Grafana alone 1.4 GB. Its processes, run as the image runs them,
held about 1.0 GB RSS at idle and 1.1 GB after some requests: Grafana ~370 MB, the
collector ~240 MB, the rest ~100 MB each. That is measured outside a container, with
Loki and Pyroscope not fully ready, so `docker stats` may read somewhat higher. The full
Chromium build, at ~400 MB, is opt-in for the same reason. A service image alone is the
wrong trigger: what the viewer shows comes from the SDK, not from the image. Until the
crawler made spans (2026-11), it owned an image the viewer would have shown nothing of.

**Revisit when:** The RAM matters more than Grafana's views: the .NET Aspire dashboard
is a single process that shows traces and metrics, and it keeps them in memory.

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
