"""Resource profiles and bounded output capture for Docker executions."""
import os
import selectors
from contextvars import ContextVar
import subprocess
import threading
import time
from codecs import getincrementaldecoder
from dataclasses import dataclass


SECONDS = 10
OUTPUT_BYTES = 16 * 1024


@dataclass(frozen=True)
class Limits:
    memory_mib: int
    cpus: str
    pids: int
    seconds: int


def project_limits():
    values = []
    for key, default, maximum in (
        ("MEMORY_MIB", 2048, 16384), ("CPUS", 2, 16),
        ("PIDS", 256, 4096), ("SECONDS", 600, 1800),
    ):
        value = int(os.environ.get("TOSAI_PROJECT_CHECK_" + key, default))
        if not 1 <= value <= maximum:
            raise ValueError("Project check limit out of bounds")
        values.append(value)
    memory, cpus, pids, seconds = values
    return Limits(memory, str(cpus), pids, seconds)


CANCEL = ContextVar("project_check_cancel", default=None)
STOPPED = "Project check stopped."


def capture(process, *, output_limit=OUTPUT_BYTES, timeout=SECONDS, on_output=None):
    decoder = getincrementaldecoder("utf-8")(errors="replace")
    deadline = time.monotonic() + timeout
    output = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        stop = CANCEL.get()
        while (remaining := deadline - time.monotonic()) > 0:
            if stop is not None and stop.is_set():
                return {"error": STOPPED}
            if not selector.select(remaining if stop is None else min(0.2, remaining)):
                continue
            chunk = os.read(process.stdout.fileno(), output_limit + 1 - len(output))
            if on_output:
                visible = chunk[:output_limit - len(output)]
                message = decoder.decode(visible, final=not chunk or len(visible) < len(chunk))
                if message:
                    on_output(message)
            if not chunk:
                if stop is None:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                else:
                    while process.poll() is None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            return {"error": "Execution exceeded the time limit."}
                        if stop.wait(min(0.2, remaining)):
                            return {"error": STOPPED}
                return {"exit_code": process.returncode, "output": output.decode(errors="replace")}
            output.extend(chunk)
            if len(output) > output_limit:
                return {"error": "Execution exceeded the output limit.", "output": output[:output_limit].decode(errors="replace")}
            if time.monotonic() >= deadline:
                break
    return {"error": "Execution exceeded the time limit."}



def _feed(process, data):
    """Feed a bounded in-memory input while the caller drains stdout."""
    def write():
        try:
            with process.stdin:
                process.stdin.write(data)
        except OSError:
            pass
        finally:
            data.release()

    writer = threading.Thread(target=write)
    writer.start()
    return writer



def capture_attached(command, env, archive, timeout, on_output, output_limit):
    memory_input = output_limit is not None
    with subprocess.Popen(command, env=env, stdin=subprocess.PIPE if memory_input else archive,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        writer = _feed(process, archive.getbuffer()) if memory_input else None
        try:
            return capture(process, timeout=timeout, on_output=on_output,
                           output_limit=OUTPUT_BYTES if output_limit is None else output_limit)
        finally:
            if process.poll() is None:
                process.kill()
            if writer is not None:
                writer.join()
