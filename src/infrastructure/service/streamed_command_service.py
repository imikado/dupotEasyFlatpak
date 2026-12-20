import subprocess
import threading

from gi.repository import GLib

# After the process exits, how long to wait for the rest of its output. Through
# flatpak-spawn the host command writes straight into our pipe: a descendant
# that inherits stdout would keep it open forever and EOF would never come.
_DRAIN_TIMEOUT_SECONDS = 5


def run_streamed(cmd: list, queue_item, on_line=None, finalize: bool = True) -> int:
    """Run `cmd`, stream its merged stdout/stderr to `queue_item` and always
    end by setting the queue item status ("done" / "failed", exactly once).
    Never raises: any error is appended to the output and reported as a
    failure. Blocking — call from a thread. Returns the exit code, or -1 when
    the command could not be run or read. With finalize=False the status is
    left to the caller (multi-step flows that set it after extra work)."""
    returncode = -1
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        read_errors = []

        def _read():
            try:
                for line in process.stdout:
                    GLib.idle_add(queue_item.append_output, line)
                    if on_line:
                        on_line(line)
            except Exception as e:
                read_errors.append(e)

        reader = threading.Thread(target=_read, daemon=True)
        reader.start()
        returncode = process.wait()
        reader.join(_DRAIN_TIMEOUT_SECONDS)
        if read_errors:
            raise read_errors[0]
    except Exception as e:
        returncode = -1
        GLib.idle_add(queue_item.append_output, f"Error: {e}\n")
    finally:
        if finalize:
            GLib.idle_add(
                queue_item.set_status, "done" if returncode == 0 else "failed"
            )
    return returncode
