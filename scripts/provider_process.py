# Run registered argv adapters with bounded JSON pipes and POSIX group cleanup (process tree on Windows).

import errno
import json
import os
import selectors
import signal
import subprocess
import sys
import threading
import time

WINDOWS = sys.platform == "win32"

MAX_BYTES = 4 * 1024 * 1024


class ProcessError(Exception):
    def __init__(self, category):
        self.category = category
        super().__init__(category)


def _signal_group(process, sig):
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        return False
    except PermissionError as error:
        # macOS may return EPERM for a zombie-only group. Recheck/reap the
        # leader after killpg: it can exit between the preceding poll and killpg.
        if error.errno != errno.EPERM:
            raise
        if process.poll() is None:
            # The kernel can report the dying group before waitpid sees exit.
            try:
                process.wait(timeout=.1)
            except subprocess.TimeoutExpired:
                raise error from None
        return False
    return True


def _stop_windows(process):
    # Windows has no process groups to signal: end the adapter's whole tree.
    if process.poll() is None:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    process.wait()


def stop(process, grace=2):
    if WINDOWS:
        return _stop_windows(process)
    # Cleanup must finish even if the caller receives another interruption.
    previous = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, signal.SIG_IGN)
        deadline = time.monotonic() + grace
        process.poll()
        if _signal_group(process, signal.SIGTERM):
            while True:
                process.poll()
                if not _signal_group(process, 0):
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _signal_group(process, signal.SIGKILL)
                    break
                time.sleep(min(.05, remaining))
        process.wait()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _capture_windows(command, payload, timeout, environment, cwd):
    # Windows pipes do not work with selectors: a thread per stream, the same byte limit and deadline.
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment, cwd=cwd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    except OSError:
        raise ProcessError("adapter_unavailable") from None
    output, errors, lock, state = bytearray(), bytearray(), threading.Lock(), {"received": 0, "over": False}

    def read(stream, keep):
        while True:
            chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
            if not chunk:
                return
            with lock:
                state["received"] += len(chunk)
                if state["received"] > MAX_BYTES:
                    state["over"] = True
                    return
                (output if keep else errors).extend(chunk)

    def write():
        try:
            process.stdin.write(payload)
        except OSError:
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    threads = [threading.Thread(target=write, daemon=True),
               threading.Thread(target=read, args=(process.stdout, True), daemon=True),
               threading.Thread(target=read, args=(process.stderr, False), daemon=True)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads[1:]:
            while thread.is_alive():
                if state["over"]:
                    raise ProcessError("output_limit")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ProcessError("timeout")
                thread.join(min(.1, remaining))
        if state["over"]:
            raise ProcessError("output_limit")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProcessError("timeout")
        process.wait(timeout=remaining)
        return bytes(output), bytes(errors), process.returncode
    except subprocess.TimeoutExpired:
        raise ProcessError("timeout") from None
    except OSError:
        raise ProcessError("adapter_io_failed") from None
    finally:
        _stop_windows(process)
        for stream in (process.stdout, process.stderr):
            try:
                stream.close()
            except OSError:
                pass


def invoke(command, request, timeout, environment=None):
    payload = (json.dumps(request, ensure_ascii=False) + "\n").encode()
    if len(payload) > MAX_BYTES:
        raise ProcessError("input_limit")
    output, _, returncode = capture(command, payload, timeout, environment)
    return parse_reply(output, returncode)


def parse_reply(output, returncode):
    try:
        reply = json.loads(output)
    except (ValueError, UnicodeError):
        raise ProcessError("invalid_protocol") from None
    if returncode and isinstance(reply, dict) and reply.get("state") != "failed":
        raise ProcessError("adapter_failed")
    return reply


def capture(command, payload, timeout, environment=None, cwd=None, *, stdout_chunk=None):
    """Capture bounded output. A truthy stdout callback starts a two-second exit grace."""
    if WINDOWS:
        if stdout_chunk is not None:
            raise ProcessError("platform_unsupported")
        return _capture_windows(command, payload, timeout, environment, cwd)
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment, cwd=cwd, start_new_session=True)
    except OSError:
        raise ProcessError("adapter_unavailable") from None
    output, errors = bytearray(), bytearray()
    received = 0
    completion_deadline = None
    try:
        pending = memoryview(payload)
        os.set_blocking(process.stdin.fileno(), False)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
            selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map() or completion_deadline is not None:
                remaining = (completion_deadline or deadline) - time.monotonic()
                if remaining <= 0:
                    if completion_deadline is not None:
                        return bytes(output), bytes(errors), process.poll()
                    raise ProcessError("timeout")
                exited = completion_deadline is not None and process.poll() is not None
                ready = selector.select(0 if exited else min(.1, remaining))
                if exited and not ready:
                    # Descendants can keep the pipes open after the leader exits.
                    return bytes(output), bytes(errors), process.returncode
                for key, _mask in ready:
                    if key.data == "stdin":
                        try:
                            count = os.write(key.fd, pending[:65536])
                            pending = pending[count:]
                        except OSError as error:
                            if not isinstance(error, BrokenPipeError) and error.errno != errno.EPIPE:
                                raise
                            pending = pending[:0]
                        if not pending:
                            selector.unregister(key.fileobj)
                            process.stdin.close()
                            process.stdin = None
                        continue
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    received += len(chunk)
                    if received > MAX_BYTES:
                        raise ProcessError("output_limit")
                    if stdout_chunk is not None and key.data == "stdout" and stdout_chunk(chunk):
                        if completion_deadline is None:
                            completion_deadline = min(deadline, time.monotonic() + 2)
                    (output if key.data == "stdout" else errors).extend(chunk)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProcessError("timeout")
        process.wait(timeout=remaining)
        return bytes(output), bytes(errors), process.returncode
    except subprocess.TimeoutExpired:
        raise ProcessError("timeout") from None
    except OSError:
        raise ProcessError("adapter_io_failed") from None
    finally:
        try:
            stop(process, grace=0 if stdout_chunk is not None else 2)
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
