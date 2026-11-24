# 3. Failure recording

Date: 2026-11-24

## Status

Accepted

## Context

BoardGameGeek responses have many corner cases: missing elements, single
elements where lists are expected, placeholder values such as `0` or
`Not Ranked`, and error documents returned with a 200 status. When processing a
response fails, the error message alone is rarely enough to understand why, and
the response is lost. Keeping the data that caused a failure makes it possible
to reproduce it and turn it into a test.

Failures can happen anywhere in the service, not only in providers, so recording
them must not be tied to BGG or to HTTP responses. Failures are stored locally
for now, but they should be sent to an error tracker such as Sentry later
without changing the code that records them.

No library does this directly. The options considered were:

- **A custom recorder interface** (`record(error, context)`) passed to each
  component. Simple, but it duplicates what `logging` already offers, has to be
  passed to every component that records failures, and needs a custom Sentry
  implementation.
- **The Sentry SDK directly**, with `capture_exception` and response bodies as
  attachments, viewed locally with Spotlight. It uses the final API from the
  start, but adds a dependency before Sentry is needed, and failures are shown in
  a viewer instead of files that can be copied into tests.
- **Standard `logging`**, with failures logged as errors with their context and
  handlers deciding where they go. Sentry's logging integration turns error
  records into events, so moving to Sentry does not change the code that records
  failures.
- **VCR.py / pytest-recording**, which record every HTTP interaction as test
  cassettes. Useful to write tests from recorded failures, but they record all
  traffic, not only failures, and only HTTP.

## Decision

- Failures are recorded with standard `logging`, in `carton.failures`:
  - `recording_failures(context, expected=())` wraps the code that may fail. Errors
    other than `expected` ones are logged as errors in the `carton.failures`
    logger, with the exception and the context in the `failure_context` record
    attribute, and re-raised. Expected domain errors, such as games or users not
    found, are not failures.
  - The context is a JSON serializable mapping describing the data being
    processed. `response_context(response)` describes remote responses: request
    method and URL, and response status, headers and body. Request headers are
    never recorded, as they contain authentication.
  - `FailureFileHandler` stores each failure as a JSON file with its timestamp,
    error, traceback and context.
  - `configure_failure_recording()` enables the file handler with the
    `CARTON_FAILURES_DIR` directory, or `--failures-dir` in the CLI. Recording is
    disabled when it is not set.
- The `carton.failures` logger does not propagate. The same errors are already
  reported with short messages in regular logs, and failure records may carry
  large contexts such as full response bodies.
- Recording must never hide or replace the original error: handler errors go
  through `logging.Handler.handleError`.
- Components do not receive a recorder: they call `recording_failures` and the
  application entrypoints configure the handlers.

## Consequences

- Recording a failure anywhere in the service only needs `recording_failures`
  with a context, without changing constructors.
- Moving to Sentry means initializing the SDK in the entrypoints. Sentry
  truncates long values, so a `before_send` hook, or a handler, should move large
  contexts such as response bodies to attachments.
- Recorded responses are not anonymized beyond excluding request headers: URLs
  include user names, and files must be treated as service data.
- The failures directory grows without limit and has to be cleaned manually.
- Tests cannot use `caplog` to check that failures do not reach regular logs, as
  pytest adds its handlers to non propagating loggers too.
