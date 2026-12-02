# Copyright 2023-2026 Airbus, CS Group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for OpenTelemetry."""

import logging
from pathlib import PurePosixPath

import pytest

from opentelemetry.instrumentation.eopf.init_opentelemetry import (
    botocore_hook,
    init_traces,
    install_log_record_factory,
    is_otlp_any_value,
    patch_structlog_processor,
)


def test_botocore_hook(mocker):
    """Test botocore_hook() enriches a recording span with path."""

    span = mocker.Mock()
    span.is_recording.return_value = True
    api_params = {"Bucket": "my_bucket", "Key": "my_key"}

    botocore_hook(span, None, None, api_params)

    # The ASGI hook enriches the same span
    span.set_attribute.assert_any_call("_path", "s3://my_bucket/my_key")


def test_instrumentation(mocker, monkeypatch):
    """
    Call instrumentation code. It's only for the code coverage, don't run additional checks
    on the openlemetry internal code.
    """
    mocker.patch("opentelemetry.instrumentation.eopf.init_opentelemetry.INITIALIZED", False)
    monkeypatch.setenv("TEMPO_ENDPOINT", "none")

    mocker.patch("opentelemetry.instrumentation.eopf.init_opentelemetry.auto_instrumentation")
    mocker.patch("opentelemetry.instrumentation.eopf.init_opentelemetry.install_log_record_factory")
    mocker.patch("opentelemetry.instrumentation.eopf.init_opentelemetry.patch_structlog_processor")
    mocker.patch("opentelemetry.instrumentation.fastapi.FastAPIInstrumentor.instrument_app")
    mocker.patch("opentelemetry.instrumentation.instrumentor.BaseInstrumentor.instrument")

    init_traces()


class UnsupportedValue:  # pylint: disable=too-few-public-methods
    """A value of a type that cannot be exported in an OpenTelemetry log body."""

    def __str__(self):
        return "unsupported value"


@pytest.mark.parametrize(
    "value",
    [None, True, 1, 1.5, "text", b"bytes", [], ["a", 1, None], ("a", b"b"), {"a": [1, {"b": 2.0}]}],
)
def test_is_otlp_any_value(value):
    """The OTLP values, and the sequences and mappings of OTLP values, can be exported."""
    assert is_otlp_any_value(value)


@pytest.mark.parametrize(
    "value",
    [
        UnsupportedValue(),
        PurePosixPath("/path"),
        [PurePosixPath("/path")],
        ["a", ["b", UnsupportedValue()]],
        {"a": UnsupportedValue()},
        {1: "a"},
        {"a", "b"},
    ],
)
def test_is_not_otlp_any_value(value):
    """The other values, and the sequences and mappings containing them, cannot be exported."""
    assert not is_otlp_any_value(value)


@pytest.fixture(name="restore_log_record_factory")
def fixture_restore_log_record_factory():
    """Restore the log record factory after the test."""
    factory = logging.getLogRecordFactory()
    yield
    logging.setLogRecordFactory(factory)


@pytest.mark.usefixtures("restore_log_record_factory")
def test_install_log_record_factory(caplog):
    """The log messages that cannot be exported are converted to str, the others are kept."""
    install_log_record_factory()
    logger = logging.getLogger("test_install_log_record_factory")
    paths = [PurePosixPath("/path/to/orbit.EOF")]
    exportable = {"key": ["value", 1]}

    with caplog.at_level(logging.INFO, logger=logger.name):
        logger.info(paths)
        logger.info(exportable)
        logger.info("%s files", paths)

    unsupported_record, exportable_record, args_record = caplog.records
    assert unsupported_record.msg == "[PurePosixPath('/path/to/orbit.EOF')]"
    assert unsupported_record.getMessage() == str(paths)
    assert exportable_record.msg is exportable
    # The messages with args are formatted by the logging handlers, as str
    assert args_record.msg == "%s files"
    assert args_record.getMessage() == f"{paths} files"


@pytest.mark.usefixtures("restore_log_record_factory")
def test_log_body_exported_as_str():
    """The OpenTelemetry logging handler exports the log messages that cannot be exported as str."""
    # pylint: disable=import-outside-toplevel
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import (
        InMemoryLogRecordExporter,
        SimpleLogRecordProcessor,
    )

    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = LoggingHandler(logger_provider=provider)
    logger = logging.getLogger("test_log_body_exported_as_str")
    logger.addHandler(handler)
    logger.propagate = False
    paths = [PurePosixPath("/path/to/orbit.EOF")]
    try:
        # Without the log record factory, the handler exports the list of paths, that the OTLP exporter cannot encode
        logger.warning(paths)
        install_log_record_factory()
        logger.warning(paths)
    finally:
        logger.removeHandler(handler)
        provider.shutdown()

    before, after = (log.log_record.body for log in exporter.get_finished_logs())
    assert before == paths
    assert after == str(paths)


@pytest.fixture(name="restore_structlog")
def fixture_restore_structlog():
    """Restore the structlog configuration and the OpenTelemetry structlog processor after the test."""
    # pylint: disable=import-outside-toplevel
    import structlog
    from opentelemetry.instrumentation.structlog import StructlogProcessor

    translate = StructlogProcessor._translate  # pylint: disable=protected-access
    config = structlog.get_config()
    yield
    StructlogProcessor._translate = translate  # pylint: disable=protected-access
    structlog.configure(**config)


@pytest.mark.usefixtures("restore_structlog")
def test_structlog_event_exported_as_str():
    """The OpenTelemetry structlog processor exports the events that cannot be exported as str."""
    # pylint: disable=import-outside-toplevel
    import structlog
    from opentelemetry.instrumentation.structlog import StructlogProcessor
    from opentelemetry.sdk._logs import LoggerProvider
    from opentelemetry.sdk._logs.export import (
        InMemoryLogRecordExporter,
        SimpleLogRecordProcessor,
    )

    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    rendered = []

    def renderer(_logger, _method_name, event_dict):
        rendered.append(event_dict["event"])
        raise structlog.DropEvent

    structlog.configure(processors=[StructlogProcessor(logger_provider=provider), renderer])
    logger = structlog.get_logger("test_structlog_event_exported_as_str")
    paths = [PurePosixPath("/path/to/orbit.EOF")]
    exportable = {"key": ["value", 1]}
    try:
        # Without the patch, the processor exports the list of paths, that the OTLP exporter cannot encode
        logger.warning(paths)
        patch_structlog_processor()
        patch_structlog_processor()  # Patching twice has no effect
        logger.warning(paths)
        logger.warning(exportable)
    finally:
        provider.shutdown()

    before, after, exportable_body = (log.log_record.body for log in exporter.get_finished_logs())
    assert before == paths
    assert after == str(paths)
    assert exportable_body == exportable
    # The next structlog processors get the original event
    assert rendered == [paths, paths, exportable]
