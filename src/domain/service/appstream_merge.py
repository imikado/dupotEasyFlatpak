SUMMARY_MERGE_FIELDS = ("download_size", "installed_size", "arches")


def merge_summary_into_appstream(appstream_obj: dict, summary_obj: dict | None) -> dict:
    """/api/v2/appstream/{id} has no sizes/architectures: those live in
    /api/v2/summary/{id}. Copy them onto the appstream object (in place)."""
    if summary_obj:
        for field in SUMMARY_MERGE_FIELDS:
            if summary_obj.get(field) not in (None, ""):
                appstream_obj[field] = summary_obj[field]
    return appstream_obj
