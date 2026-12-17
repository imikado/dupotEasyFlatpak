"""Static guards (AST, no GTK needed) against two bug families that ate memory:

1. A callback given to GLib.idle_add / timeout_add that returns a truthy value
   is re-run by GLib forever (e.g. a lambda returning GLib.idle_add's source
   id rebuilt the Pending list endlessly).
2. A queue subscriber that can never be unsubscribed (a lambda, or a
   subscribe_* with no matching unsubscribe_*) pins the widgets it closes over
   for the whole session.
"""
import ast
import os
import unittest

from tests.base import SRC_DIR

UI_DIR = os.path.join(SRC_DIR, "infrastructure", "ui")

GLIB_SCHEDULERS = {"idle_add": 0, "timeout_add": 1, "timeout_add_seconds": 1}

# Sources meant to repeat: they must still have a SOURCE_REMOVE exit unless
# they are explicitly removed by id (pulse).
REPEATING_SOURCES = {"_pulse", "_append_batch", "_auto_advance"}

FALSY_RETURNS = {"None", "False", "GLib.SOURCE_REMOVE"}

# Calls whose return value is truthy (source id / bool) — never the last
# expression of a lambda scheduled on GLib.
TRUTHY_CALLS = {
    "idle_add", "timeout_add", "timeout_add_seconds",
    "grab_focus", "pop", "pop_to_page", "activate",
}

QUEUE_SUBSCRIPTIONS = (
    "subscribe_status", "subscribe_output",
    "subscribe_changes", "subscribe_item_status",
)


def _py_files(root):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(dirpath, name)


def _parse(path):
    with open(path, encoding="utf-8") as f:
        return ast.parse(f.read(), filename=path)


def _own_returns(fn):
    """Return expressions of fn itself, ignoring nested defs/lambdas."""
    out = []
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Return):
            out.append("None" if node.value is None else ast.unparse(node.value))
        stack.extend(ast.iter_child_nodes(node))
    return out


def _callee_name(node):
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


class _FileIndex:
    def __init__(self, path):
        self.path = path
        self.rel = os.path.relpath(path, SRC_DIR)
        self.tree = _parse(path)
        self.functions = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef):
                self.functions.setdefault(node.name, []).append(node)

    def scheduled_callbacks(self):
        for node in ast.walk(self.tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            idx = GLIB_SCHEDULERS.get(node.func.attr)
            if idx is None or len(node.args) <= idx:
                continue
            yield node.lineno, node.args[idx]


def _all_indexes():
    return [_FileIndex(p) for p in _py_files(SRC_DIR)]


class GLibCallbackReturnTest(unittest.TestCase):
    def test_named_callbacks_do_not_return_truthy(self):
        problems = []
        for idx in _all_indexes():
            for lineno, cb in idx.scheduled_callbacks():
                name = _callee_name(cb)
                if name is None or name in REPEATING_SOURCES:
                    continue
                for fn in idx.functions.get(name, []):
                    bad = [r for r in _own_returns(fn) if r not in FALSY_RETURNS]
                    if bad:
                        problems.append(f"{idx.rel}:{lineno} {name} returns {bad}")
        self.assertEqual(problems, [], "GLib callbacks returning truthy values re-run forever")

    def test_lambda_callbacks_do_not_return_truthy(self):
        problems = []
        for idx in _all_indexes():
            for lineno, cb in idx.scheduled_callbacks():
                if not isinstance(cb, ast.Lambda) or not isinstance(cb.body, ast.Call):
                    continue
                name = _callee_name(cb.body.func)
                if name in TRUTHY_CALLS:
                    problems.append(f"{idx.rel}:{lineno} lambda returns {name}(...)")
                    continue
                for fn in idx.functions.get(name, []):
                    bad = [r for r in _own_returns(fn) if r not in FALSY_RETURNS]
                    if bad:
                        problems.append(f"{idx.rel}:{lineno} lambda -> {name} returns {bad}")
        self.assertEqual(problems, [])

    def test_repeating_sources_can_stop(self):
        problems = []
        for idx in _all_indexes():
            for lineno, cb in idx.scheduled_callbacks():
                name = _callee_name(cb)
                if name not in REPEATING_SOURCES:
                    continue
                for fn in idx.functions.get(name, []):
                    returns = _own_returns(fn)
                    stoppable = "GLib.SOURCE_REMOVE" in returns or "source_remove" in ast.unparse(idx.tree)
                    if not stoppable:
                        problems.append(f"{idx.rel}:{lineno} {name} never stops")
        self.assertEqual(problems, [])


class QueueSubscriptionTest(unittest.TestCase):
    def _ui_subscriptions(self):
        for path in _py_files(UI_DIR):
            tree = _parse(path)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in QUEUE_SUBSCRIPTIONS
                    and node.args
                ):
                    yield os.path.relpath(path, SRC_DIR), node, tree

    def test_ui_subscribers_are_not_lambdas(self):
        problems = [
            f"{rel}:{node.lineno} {node.func.attr}(lambda ...)"
            for rel, node, _tree in self._ui_subscriptions()
            if isinstance(node.args[0], ast.Lambda)
        ]
        self.assertEqual(problems, [], "a lambda subscriber can never be unsubscribed")

    def test_every_ui_subscription_has_an_unsubscribe(self):
        ui_source = "\n".join(ast.unparse(_parse(p)) for p in _py_files(UI_DIR))
        problems = []
        for rel, node, tree in self._ui_subscriptions():
            method = node.func.attr
            unsub = "un" + method
            if method in ("subscribe_status", "subscribe_output"):
                # Per-item subscriptions: undone in the same file.
                if f".{unsub}(" not in ast.unparse(tree):
                    problems.append(f"{rel}:{node.lineno} {method} without {unsub}")
            elif f".{unsub}(" not in ui_source:
                problems.append(f"{rel}:{node.lineno} {method} without {unsub}")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
