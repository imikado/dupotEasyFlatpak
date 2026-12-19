import subprocess

from gi.repository import GLib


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
        for line in process.stdout:
            GLib.idle_add(queue_item.append_output, line)
            if on_line:
                on_line(line)
        returncode = process.wait()
    except Exception as e:
        returncode = -1
        GLib.idle_add(queue_item.append_output, f"Error: {e}\n")
    finally:
        if finalize:
            GLib.idle_add(
                queue_item.set_status, "done" if returncode == 0 else "failed"
            )
    return returncode
