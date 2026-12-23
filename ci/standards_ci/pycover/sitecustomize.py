"""Which lines ran, in this Python and in every Python it starts: found through PYTHONPATH, so a script
a test runs counts like a module it imports. `sys.monitoring` (3.12) tells of a line once and is then
switched off for it, so a test run costs almost nothing more. Nothing happens without STANDARDS_COVER."""

import atexit
import json
import os
import sys


def _start() -> None:
    folder, root = os.environ.get("STANDARDS_COVER"), os.environ.get("STANDARDS_COVER_ROOT", "")
    if not folder or not root or not hasattr(sys, "monitoring"):
        return
    m, seen, own = sys.monitoring, {}, {}
    try:
        m.use_tool_id(m.COVERAGE_ID, "standards")
    except ValueError:  # a coverage tool of the project's own is at work
        return

    def line(code, number):
        name = own.get(code.co_filename)
        if name is None:
            path = os.path.realpath(code.co_filename)
            name = own[code.co_filename] = path[len(root) + 1:] if path.startswith(root + os.sep) else ""
        if name:
            seen.setdefault(name, set()).add(number)
        return m.DISABLE

    def write():
        m.set_events(m.COVERAGE_ID, 0)
        if seen:
            with open(os.path.join(folder, f"py-{os.getpid()}-{os.urandom(4).hex()}.json"), "w") as f:
                json.dump({k: sorted(v) for k, v in seen.items()}, f)

    m.register_callback(m.COVERAGE_ID, m.events.LINE, line)
    m.set_events(m.COVERAGE_ID, m.events.LINE)
    atexit.register(write)


_start()
