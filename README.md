# opentelemetry-instrumentation-eopf

[![PyPI version](https://badge.fury.io/py/opentelemetry-instrumentation-eopf.svg)](https://pypi.org/project/opentelemetry-instrumentation-eopf)

OpenTelemetry [Instrumentation Library](https://opentelemetry.io/docs/specs/otel/overview/#instrumentation-libraries) for ESA Copernicus Earth Observation Processor Framework ([EOPF](https://eopf.copernicus.eu))

## EOPF OpenTelemetry Instrumentation

`EopfInstrumentor` provides automatic OpenTelemetry tracing for the **EOPF processing framework**.
It instruments key execution points of the framework in order to generate spans describing workflow execution and processing units.

It requires Python >= 3.13 and EOPF (`eopf`, the EOPF CPM) >= 3.0.0.

### What it does

The instrumentor automatically creates spans for:

- `EORunner.run`
- `WorkflowInputManager.open_input_products`
- `EOProcessorWorkFlow.run_workflow`
- `EOProcessingUnit.run`
- `EOProcessingUnit.run_validating`

Each span is named using the pattern:

```
<ClassName>.<method>
```

Example:

```
MyProcessingUnit.run
```

### Automatic instrumentation of processing units

All subclasses of `EOProcessingUnit` are instrumented automatically:

- **Existing subclasses** are detected and instrumented when the instrumentor is activated.
- **Future subclasses** are instrumented dynamically by patching `EOProcessingUnit.__init_subclass__`.

This ensures that any processing unit loaded later (in particular via dynamic imports made by eopf triggering) is automatically traced.

### Span attributes

The instrumentor enriches spans with contextual information extracted from method arguments and instance attributes, such as:

- payload information
- workflow I/O configuration, and I/O requested by the workflow plan
- processing unit inputs and ADFs
- working directory and payload directory

### Error handling

If an exception occurs during the execution of an instrumented method:

- the exception is recorded in the span
- the span status is set to `ERROR`

### Uninstrumentation

The instrumentor can be safely disabled.
When uninstrumented, it restores the original methods and removes all wrappers.

### Metrics

Metric instrumentation hooks are present but currently not implemented.

## CLI wrapper for subprocess trace propagation

This package also provides a small CLI wrapper named `eopf_otel` to enable **OpenTelemetry trace context propagation when `eopf` is executed as a subprocess**.

When launching `eopf` from another Python process, the parent process can inject the current trace context into environment variables using OpenTelemetry propagation APIs. The `eopf_otel` wrapper restores this context before invoking the original `eopf` CLI so that all spans produced during the execution belong to the same distributed trace.

This is particularly useful when orchestrating EOPF processing pipelines from external services or workflow engines.

### How it works

The wrapper performs the following steps:

1. Reads the `OTEL_TRACE_CONTEXT` environment variable containing a JSON-encoded propagation carrier.
2. Restores the OpenTelemetry context using `opentelemetry.propagate.extract`.
3. Attaches the context to the current execution.
4. Executes the original `eopf` CLI.

### Example usage

Parent process:

```python
from opentelemetry.propagate import inject
import json
import os

carrier = {}
inject(carrier)

env = os.environ.copy()
env["OTEL_TRACE_CONTEXT"] = json.dumps(carrier)
```

## Log messages of unsupported types

`init_traces()`, called by the `eopf_otel` wrapper, installs a log record factory (`logging.setLogRecordFactory`) that
**converts to `str` the log messages that cannot be exported as OpenTelemetry log bodies**.

When a log message is not a `str` and has no args, e.g. `logger.info(paths)` with a list of path objects, the
OpenTelemetry SDK logging handler exports the message object itself as the log body, not its `str`. The OTLP body is an
`AnyValue`: `None`, `bool`, `int`, `float`, `str`, `bytes`, or a sequence or a mapping with `str` keys of such values.
With a value of another type, the OTLP exporter fails to encode the **whole batch** of log records, which are lost:

```
Exception while exporting Log.
...
Exception: Invalid type <class 's1_ard_core.computing.io.Path'> of value s3://...
```

With the log record factory:

- The messages without args that are not `AnyValue` are replaced by their `str` when the log record is created, so
  for all the logging handlers, even the ones set after `init_traces()` (e.g. by the `logging.basicConfig(force=True)`
  of the EOPF CLI). The other handlers log the same message as before: without args, `record.getMessage()` returns
  `str(record.msg)`.
- The messages that are `AnyValue` (e.g. a `dict` of `str`) are kept as they are, and exported as structured log
  bodies.
- The messages with args are not changed: they are formatted by the logging handlers.

The factory wraps the log record factory that is set when `init_traces()` is called: a factory set later must call the
previous one to keep this conversion.

### structlog

When structlog is installed (e.g. for the S1 ARD processor), `opentelemetry-bootstrap -a install` also installs the
OpenTelemetry structlog instrumentation. It adds a processor to the structlog chain that emits the OpenTelemetry log
records itself, with the structlog event as body, without creating a `logging.LogRecord`: the log record factory does
not apply, and e.g. `structlog_logger.info(paths)` makes the export fail the same way.

`init_traces()` also patches this processor (`StructlogProcessor`) so that it **exports as `str` the events that are
not `AnyValue`**. Only the exported log record is changed: the next structlog processors, e.g. the renderer, get the
original event. Nothing is done if the structlog instrumentation is not installed.

## Contributing

This projects adheres to the OpenTelemetry Python [guidelines for instrumentations](https://github.com/open-telemetry/opentelemetry-python-contrib/blob/main/CONTRIBUTING.md#guideline-for-instrumentations).

## Licensing

The code in this project is licensed under Apache License 2.0.

Test data: Contains Copernicus data (2026), ESA. It has been downloaded from [Copernicus Browser](https://browser.dataspace.copernicus.eu).

---

![](https://raw.githubusercontent.com/RS-PYTHON/.github/refs/heads/main/profile/banner_logo.jpg)

This project is funded by the EU and ESA.
