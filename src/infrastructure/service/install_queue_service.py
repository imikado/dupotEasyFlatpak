import threading
from dataclasses import dataclass, field
from typing import Callable, List

from gi.repository import GLib


def _dispatch(cb: Callable, *args):
    # One-shot on the UI thread whatever the subscriber returns: a truthy
    # return (e.g. a lambda returning GLib.idle_add's source id) would make
    # GLib re-run the idle source forever.
    GLib.idle_add(_invoke_once, cb, *args)


def _invoke_once(cb: Callable, *args):
    cb(*args)
    return GLib.SOURCE_REMOVE


@dataclass
class InstallQueueItem:
    app_id: str
    app_name: str
    scope: str = "user"
    status: str = "installing"
    external_pid: int | None = None
    external_action: str = ""
    show_output_default: bool = False
    # Set once the "is installing" toast was shown — any later queue change
    # (another enqueue, a clear) must not announce this item again.
    announced: bool = False
    output_lines: List[str] = field(default_factory=list)
    _output_callbacks: List[Callable] = field(default_factory=list)
    _status_callbacks: List[Callable] = field(default_factory=list)

    def subscribe_output(self, cb: Callable):
        self._output_callbacks.append(cb)

    def unsubscribe_output(self, cb: Callable):
        if cb in self._output_callbacks:
            self._output_callbacks.remove(cb)

    def subscribe_status(self, cb: Callable):
        self._status_callbacks.append(cb)

    def unsubscribe_status(self, cb: Callable):
        if cb in self._status_callbacks:
            self._status_callbacks.remove(cb)

    def append_output(self, line: str):
        self.output_lines.append(line)
        # Subscribers touch GTK widgets — always notify on the UI thread,
        # whoever calls us (workers stream output from their own thread).
        for cb in list(self._output_callbacks):
            _dispatch(cb, line)

    def set_status(self, status: str):
        self.status = status
        for cb in list(self._status_callbacks):
            _dispatch(cb, status)
        InstallQueueService()._notify_item_status(self, status)


class InstallQueueService:
    _instance = None
    _instance_lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    instance._items = []
                    instance._change_callbacks = []
                    instance._item_status_callbacks = []
                    instance._external_detection_claimed = False
                    cls._instance = instance
        return cls._instance

    def claim_external_detection(self) -> bool:
        """One-shot guard: True only the first time it is called."""
        with self._instance_lock:
            if self._external_detection_claimed:
                return False
            self._external_detection_claimed = True
            return True

    def enqueue_external(self, pid: int, app_id: str, app_name: str, action: str = "") -> InstallQueueItem | None:
        """Register a flatpak process started outside this app. Returns None if already tracked."""
        with self._instance_lock:
            for item in self._items:
                if item.external_pid == pid:
                    return None
            item = InstallQueueItem(app_id=app_id, app_name=app_name, external_pid=pid, external_action=action)
            self._items.append(item)
        self._notify_changed()
        return item

    def enqueue(self, app_id: str, app_name: str, scope: str = "user", show_output_default: bool = False) -> InstallQueueItem:
        item = InstallQueueItem(app_id=app_id, app_name=app_name, scope=scope, show_output_default=show_output_default)
        with self._instance_lock:
            self._items.append(item)
        self._notify_changed()
        return item

    def _notify_changed(self):
        # Subscribers rebuild widgets / show toasts — marshal to the UI
        # thread: enqueue callers include background detection threads.
        for cb in list(self._change_callbacks):
            _dispatch(cb)

    def _notify_item_status(self, item: InstallQueueItem, status: str):
        for cb in list(self._item_status_callbacks):
            _dispatch(cb, item, status)

    def clear_finished(self) -> int:
        """Drop done/failed items (and their logs). Returns how many."""
        with self._instance_lock:
            kept = [i for i in self._items if i.status == "installing"]
            removed = len(self._items) - len(kept)
            self._items = kept
        if removed:
            self._notify_changed()
        return removed

    def get_all(self) -> List[InstallQueueItem]:
        return list(self._items)

    def subscribe_changes(self, cb: Callable):
        self._change_callbacks.append(cb)

    def unsubscribe_changes(self, cb: Callable):
        if cb in self._change_callbacks:
            self._change_callbacks.remove(cb)

    # Prefer this to item.subscribe_status for long-lived UI: one listener
    # for every item, removable in one call — per-item lambdas can't be
    # unsubscribed and pin the widgets they close over forever.
    def subscribe_item_status(self, cb: Callable):
        self._item_status_callbacks.append(cb)

    def unsubscribe_item_status(self, cb: Callable):
        if cb in self._item_status_callbacks:
            self._item_status_callbacks.remove(cb)
