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

"""OpenTelemetry utility"""

import logging
import os
from collections.abc import Mapping, Sequence
from threading import Lock
from typing import Any

from opentelemetry.instrumentation.botocore import (
    AiobotocoreInstrumentor,
    BotocoreInstrumentor,
)

from opentelemetry.instrumentation import auto_instrumentation

lock = Lock()
INITIALIZED = False


def botocore_hook(span, _service_name, _operation_name, api_params: dict):
    """Callback function invoked by BotocoreInstrumentor and AiobotocoreInstrumentor"""
    if not (span and span.is_recording()):
        return
    bucket = api_params.get("Bucket", "")
    key = api_params.get("Key", "")
    span.set_attribute("_path", f"s3://{bucket}/{key}")


def is_otlp_any_value(value: Any) -> bool:
    """
    Return whether a value can be exported as the body of an OpenTelemetry log record (OTLP AnyValue): None, bool,
    int, float, str, bytes, or a sequence or a mapping with str keys of such values.
    """
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return True
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and is_otlp_any_value(item) for key, item in value.items())
    if isinstance(value, Sequence):
        return all(is_otlp_any_value(item) for item in value)
    return False


def install_log_record_factory():
    """
    Install a log record factory that converts to str the messages that cannot be exported as OpenTelemetry log
    bodies.

    When a log message is not a str and has no args, e.g. logger.info(paths) with a list of path objects, the
    OpenTelemetry logging handler exports the message object itself as the log body, instead of its str. If the object
    contains values of other types than the OTLP ones, the export of the whole batch of log records fails with
    "Exception while exporting Log", and these logs are lost.

    The message is converted to str when the record is created, so whatever the logging handlers, even if they are
    replaced after this call (e.g. by logging.basicConfig(force=True)). It doesn't change the logs of the other
    handlers: without args, record.getMessage() returns str(record.msg).
    """
    old_factory = logging.getLogRecordFactory()

    def record_factory(*args, **kwargs) -> logging.LogRecord:
        record = old_factory(*args, **kwargs)
        if not record.args and not is_otlp_any_value(record.msg):
            record.msg = str(record.msg)
        return record

    logging.setLogRecordFactory(record_factory)


def init_traces():
    """
    Init instrumentation of OpenTelemetry traces.

    NOTE: the OTEL_SERVICE_NAME and OTEL_EXPORTER_OTLP_ENDPOINT must be set by the caller.
    """
    with lock:
        global INITIALIZED  # pylint: disable=global-statement
        if INITIALIZED:
            return
        INITIALIZED = True

    # Export the log messages of unsupported types as str
    install_log_record_factory()

    # We'll use custom instrumentation for these packages (separated by ,)
    org_disabled = os.getenv("OTEL_PYTHON_DISABLED_INSTRUMENTATIONS", "")
    os.environ["OTEL_PYTHON_DISABLED_INSTRUMENTATIONS"] = f"{org_disabled},aiobotocore,botocore"

    # Run the opentelemetry auto instrumentation on all packages under opentelemetry.instrumentation.*
    # This is what the command line "opentelemetry-instrumentation" would do.
    # NOTE: we need 'opentelemetry-bootstrap -a install' to install these packages.
    try:
        auto_instrumentation.initialize()
    finally:
        os.environ["OTEL_PYTHON_DISABLED_INSTRUMENTATIONS"] = org_disabled

    #
    # Specific opentelemetry instrumentation with custom hooks
    #

    AiobotocoreInstrumentor().instrument(request_hook=botocore_hook)
    BotocoreInstrumentor().instrument(request_hook=botocore_hook)
