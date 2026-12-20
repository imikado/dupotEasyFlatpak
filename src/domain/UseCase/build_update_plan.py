"""Pure update-planning logic (no GTK, no I/O) for the Updates tab.

`flatpak update -y` ignores our own pin list (pinned_app_list.json), so an
"Update all" with pinned apps must update the non-pinned ones one by one.
"""
from dataclasses import dataclass, field


@dataclass
class UpdatePlan:
    # True: run the global `flatpak update --user/--system -y` (no pinned app
    # has an update, nothing to protect).
    global_update: bool
    # Non-pinned items to update one by one (the caller still splits out the
    # forge/GitHub items, which are never covered by the global update).
    items: list = field(default_factory=list)
    # Pinned items left untouched by "Update all".
    skipped_pinned: list = field(default_factory=list)


def build_update_plan(items, pinned_ids) -> UpdatePlan:
    """Plan for "Update all": `items` are the UpdateAvailableEntity of the
    list, `pinned_ids` the app ids present in the pin list.

    No listed item is pinned -> global update. Otherwise -> individual updates
    of the non-pinned items only (the pinned ones keep their commit)."""
    pinned = set(pinned_ids or ())
    skipped = [item for item in items if item.app_id in pinned]
    if not skipped:
        return UpdatePlan(global_update=True, items=list(items), skipped_pinned=[])
    return UpdatePlan(
        global_update=False,
        items=[item for item in items if item.app_id not in pinned],
        skipped_pinned=skipped,
    )


def should_unpin_after_update(app_id: str, returncode, pinned_ids) -> bool:
    """A voluntary update of a pinned app releases its pin, but only once the
    update succeeded (exit code 0)."""
    return returncode == 0 and app_id in set(pinned_ids or ())

