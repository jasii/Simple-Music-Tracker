"""Library scans, missing and incomplete albums, downloads, metadata fill."""

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    db,
    downloads,
    gaps,
    grabber,
    librarytrack,
    metascan,
    plugins,
    quality,
    scanner,
    scans,
    tracker,
)
from ..plugins import downloader

bp = Blueprint("library", __name__)


# --- what the library is missing -------------------------------------------

def _library_page(kind):
    """Shared handler for the missing / incomplete lists (same filters, same shape)."""
    args = request.args
    types = [t for t in (args.get("types") or "").split(",") if t]
    try:
        limit = min(int(args.get("limit", 100)), 500)
    except ValueError:
        limit = 100
    try:
        offset = max(int(args.get("offset", 0)), 0)
    except ValueError:
        offset = 0
    rows, matching, total = gaps.filtered(
        kind,
        q=args.get("q", ""),
        types=types,
        sort=args.get("sort") or "artist",
        limit=limit,
        offset=offset,
        refresh=args.get("refresh") == "1",
        include_secondary=args.get("include_secondary") == "1",
    )
    totals = gaps.counts()
    return jsonify({
        "rows": rows,
        "total": total,
        "filtered": matching,
        "missing_total": totals["missing"],
        "incomplete_total": totals["incomplete"],
        "computed_at": totals["computed_at"],
        "rebuilding": gaps.rebuilding(),
        "grab_ready": bool(downloader.clients()),
    })


@bp.route("/api/library/missing")
def api_library_missing():
    """Release groups the library doesn't own, across every scanned artist.

    Built from cached discographies + owned_albums, so it costs no network
    calls. Params: q, types (album,ep,single), sort, limit, offset, refresh=1.
    """
    return _library_page("missing")


@bp.route("/api/library/incomplete")
def api_library_incomplete():
    """Albums the library holds fewer tracks of than MusicBrainz lists."""
    return _library_page("incomplete")


@bp.route("/api/library/grab-missing", methods=["POST"])
def api_library_grab_missing():
    """Fetch the tracks a partly-owned album is missing.

    Body: {"artist", "title", "mbid"?, "tracks"?, "downloader"?, "owned_format"?}.
    Without *tracks* the server works out which are missing by asking each
    library for every song on the tracklist.
    """
    payload = request.get_json(silent=True) or {}
    artist = (payload.get("artist") or "").strip()
    title = (payload.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    tracks = [str(t).strip() for t in payload.get("tracks") or [] if str(t).strip()]
    if not tracks:
        tracks, total = grabber.missing_tracks(
            artist, title, mbid=(payload.get("mbid") or "").strip() or None)
        if not total:
            return jsonify({"error": "no tracklist for this release"}), 404
        if not tracks:
            return jsonify({"error": "every track is in the library already"}), 409
    result = grabber.grab_missing(
        artist, title, tracks,
        downloader_key=(payload.get("downloader") or "").strip() or None,
        owned_format=(payload.get("owned_format") or "").strip() or None,
    )
    if result.get("error"):
        return jsonify(result), 404
    result["tracks"] = tracks
    return jsonify(result)


# --- followed downloads (app/downloads) ---------------------------------------

@bp.route("/api/downloads")
def api_downloads():
    """Recent Soulseek download jobs, newest first. Params: active=1, limit."""
    try:
        limit = min(int(request.args.get("limit", 100)), 500)
    except ValueError:
        limit = 100
    return jsonify({"jobs": downloads.list_jobs(
        limit=limit, active_only=request.args.get("active") == "1")})


def _download_action(job_id, action):
    try:
        job = action(job_id)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 409
    if job is None:
        return jsonify({"error": "no such download"}), 404
    return jsonify(job)


@bp.route("/api/downloads/<int:job_id>/retry", methods=["POST"])
def api_download_retry(job_id):
    """Ask again for every file that hasn't landed."""
    return _download_action(job_id, downloads.retry)


@bp.route("/api/downloads/<int:job_id>/another-peer", methods=["POST"])
def api_download_another_peer(job_id):
    """Move every file that hasn't landed to a different peer."""
    return _download_action(job_id, downloads.another_peer)


@bp.route("/api/downloads/<int:job_id>/cancel", methods=["POST"])
def api_download_cancel(job_id):
    """Cancel a job's transfers in slskd."""
    return _download_action(job_id, downloads.cancel)


@bp.route("/api/downloads/<int:job_id>", methods=["DELETE"])
def api_download_delete(job_id):
    """Forget a job (its files stay wherever slskd put them)."""
    downloads.delete(job_id)
    return jsonify({"ok": True})


@bp.route("/api/downloads/clear", methods=["POST"])
def api_downloads_clear():
    """Forget every finished (complete or cancelled) job."""
    return jsonify({"removed": downloads.clear_finished()})


@bp.route("/api/library/grab", methods=["POST"])
def api_library_grab():
    """Grab one release through the first download client that finds it.

    Body: {"artist", "title", "downloader"?}. The file types come from the
    quality profile and the client order from the configured priority, so this
    behaves exactly like the automatic pass.
    """
    payload = request.get_json(silent=True) or {}
    artist = (payload.get("artist") or "").strip()
    title = (payload.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    result = grabber.grab(
        artist, title,
        downloader_key=(payload.get("downloader") or "").strip() or None,
    )
    if result.get("error"):
        return jsonify(result), 404
    return jsonify(result)


@bp.route("/api/quality")
def api_quality():
    """The quality profile, plus the menus the settings UI orders from."""
    profile = quality.describe()
    profile["clients"] = [
        {"key": p.key, "label": p.display_label(), "configured": p.configured()}
        for p in plugins.get_plugins("downloader")
    ]
    profile["client_order"] = [p.key for p in grabber.client_priority()]
    return jsonify(profile)


@bp.route("/api/autograb/status")
def api_autograb_status():
    """What the automatic pass would do next, without doing it."""
    items = grabber.pending()
    return jsonify({
        "enabled": (db.get_setting("autograb_enabled") or "false") == "true",
        "pending": items,
        "count": len(items),
    })


@bp.route("/api/autograb/run", methods=["POST"])
def api_autograb_run():
    """Run one automatic pass now (works even while the schedule is off)."""
    return jsonify(grabber.run_pass(force=True))


# Library scans all go through one coordinator (app/scans): one at a time, the
# rest queued, any of them cancellable. Each source registers how to run it the
# first time the registry is asked, so a plugin added later needs no wiring.
def _library_scanning(key):
    """True when this source is mid-scan (queued doesn't count as scanning)."""
    if scans.state_for(key)["state"] == "running":
        return True
    # A scan started before this process (or the per-artist path) reports
    # through the plugin's own progress.
    plugin = plugins.get_plugin("library", key)
    return bool(plugin and plugin.progress().get("running"))


def _library_error(key):
    result = scans.status()["results"].get(key)
    if result and result["status"] in ("error", "warning"):
        return result["message"]
    return None


def _confirm_removals():
    return request.args.get("confirm_removals") in ("1", "true")


@bp.route("/api/metadata/gaps")
def api_metadata_gaps():
    """What metadata the followed artists are missing, with examples."""
    return jsonify(metascan.gaps())


@bp.route("/api/metadata/fill", methods=["POST"])
def api_metadata_fill():
    """Fill the gaps from the metadata sources, in the background.

    Body: {"kinds": ["images", "bios", "genres"]} to limit it; omitted does all
    three. One run at a time.
    """
    payload = request.get_json(silent=True) or {}
    kinds = payload.get("kinds") or None
    if not metascan.start(kinds):
        return jsonify({"error": "a fill is already running",
                        **metascan.get_state()}), 409
    return jsonify({"started": True, **metascan.get_state()})


@bp.route("/api/metadata/fill/status")
def api_metadata_fill_status():
    return jsonify(metascan.get_state())


@bp.route("/api/metadata/fill/cancel", methods=["POST"])
def api_metadata_fill_cancel():
    return jsonify({"cancelling": metascan.stop(), **metascan.get_state()})


@bp.route("/api/metadata/order")
def api_metadata_order():
    """Which metadata source answers which field, in the order they're asked.

    One ordered list per field (photos, biographies, genre tags, covers), each
    naming only the sources that can answer it.
    """
    from ..plugins import metadata as meta_plugins

    described = {p.key: p.describe() for p in plugins.get_plugins("metadata")}
    fields = []
    for capability in meta_plugins.CAPABILITIES:
        label, description = meta_plugins.CAPABILITY_LABELS.get(
            capability, (capability, ""))
        fields.append({
            "key": capability,
            "label": label,
            "description": description,
            "group": meta_plugins.CAPABILITY_GROUPS.get(capability, "artist"),
            "order": meta_plugins.priority(capability),
        })
    # Not a metadata source, but the same kind of choice and the same UI: when
    # several of your own libraries hold a track, which one streams it.
    playable = [p for p in plugins.get_plugins("library")
                if getattr(p, "plays_tracks", False)]
    if playable:
        for plugin in playable:
            described.setdefault(plugin.key, plugin.describe())
        fields.append({
            "key": librarytrack.PLAYBACK_FIELD,
            "group": "playback",
            "label": "Plays your own copy",
            "description": ("Which of your libraries streams a track you have. "
                            "Whichever is first and holds the song wins; these "
                            "always come before the preview sources above."),
            "order": librarytrack.playback_order(),
        })
    groups = [
        {"key": key, "label": label, "description": description}
        for key, (label, description) in meta_plugins.GROUP_LABELS.items()
    ]
    return jsonify({"fields": fields, "groups": groups,
                    "plugins": list(described.values())})


@bp.route("/api/metadata/order", methods=["POST"])
def api_set_metadata_order():
    """Reorder one field's sources. Body: {"capability": ..., "keys": [...]}."""
    from ..plugins import metadata as meta_plugins

    payload = request.get_json(silent=True) or {}
    capability = (payload.get("capability") or "").strip()
    keys = payload.get("keys")
    if not isinstance(keys, list):
        return jsonify({"error": "keys must be a list"}), 400
    if capability == librarytrack.PLAYBACK_FIELD:
        return jsonify({"capability": capability,
                        "order": librarytrack.set_playback_order(keys)})
    if capability not in meta_plugins.CAPABILITIES:
        return jsonify({"error": "unknown metadata field"}), 400
    order = meta_plugins.set_priority(keys, capability)
    return jsonify({"capability": capability, "order": order})


@bp.route("/api/plugins/library/<key>/scan", methods=["POST"])
def api_library_scan(key):
    """Queue a library scan. ?quick=1 for the filesystem incremental sync,
    ?confirm_removals=1 to let a full one remove most of the library.

    Returns where the request landed: "started" when the worker was free,
    "queued" with its position when something else is scanning, "duplicate"
    when this source is already running or waiting.
    """
    plugin = plugins.get_plugin("library", key)
    if plugin is None:
        return jsonify({"error": "unknown library"}), 404
    if not plugin.configured():
        return jsonify({"error": "library is not configured"}), 400
    payload = request.get_json(silent=True) or {}
    quick = request.args.get("quick") in ("1", "true") or bool(payload.get("quick"))
    scans.ensure_library_runners()
    # The enqueue result says what this request did ("started" / "queued" /
    # "duplicate"); state_for would flatten all three into where it sits now.
    result = scans.enqueue(key, quick=quick,
                           confirm_removals=key == "filesystem" and _confirm_removals())
    return jsonify({"scanning": True, **result})


@bp.route("/api/plugins/library/<key>/cancel", methods=["POST"])
def api_library_cancel(key):
    """Stop this source's scan, or drop it from the queue."""
    if plugins.get_plugin("library", key) is None:
        return jsonify({"error": "unknown library"}), 404
    return jsonify(scans.cancel(key))


@bp.route("/api/plugins/library/<key>/status")
def api_library_status(key):
    """Live progress for one library: queue position plus its own counters."""
    plugin = plugins.get_plugin("library", key)
    if plugin is None:
        return jsonify({"error": "unknown library"}), 404
    return jsonify({
        "scanning": _library_scanning(key),
        "error": _library_error(key),
        **scans.state_for(key),
        **plugin.progress(),
    })


@bp.route("/api/scans")
def api_scans():
    """The whole scan queue: what runs, what waits, how the last ones went."""
    return jsonify(scans.status())


@bp.route("/api/scans/cancel", methods=["POST"])
def api_scans_cancel():
    """Cancel everything: the running scan and the whole queue."""
    return jsonify(scans.cancel())


@bp.route("/api/scan", methods=["POST"])
def api_scan():
    """Queue a filesystem scan. Body: {"quick": true} for an incremental sync.

    Shares the queue with every other library source, so this can't start a
    second scan alongside one kicked off from the settings page.
    """
    directory = db.get_setting("music_directory")
    payload = request.get_json(silent=True) or {}
    confirm = _confirm_removals()
    quick = bool(payload.get("quick")) and not confirm
    scans.ensure_library_runners()
    result = scans.enqueue("filesystem", quick=quick, confirm_removals=confirm)
    if result.get("state") == "duplicate":
        return jsonify({"error": "that scan is already running or queued",
                        **scans.state_for("filesystem")}), 409
    return jsonify({"started": result.get("state") == "started",
                    "directory": directory, "quick": quick, **result})


@bp.route("/api/scan/status")
def api_scan_status():
    state = scanner.get_scan_state()
    queue = scans.state_for("filesystem")
    state.update(queue)
    # "running" has to stay true while queued, or the Artists page stops polling
    # and never notices the scan actually starting.
    state["running"] = bool(state.get("running")) or queue["state"] in ("running", "queued")
    return jsonify(state)


@bp.route("/api/scan/cancel", methods=["POST"])
def api_scan_cancel():
    """Stop the filesystem scan (or drop it from the queue)."""
    return jsonify(scans.cancel("filesystem"))


@bp.route("/api/refresh", methods=["POST"])
def api_refresh():
    queued = tracker.enqueue_all_subscribed()
    return jsonify({"started": True, "queued": queued})


@bp.route("/api/refresh/status")
def api_refresh_status():
    return jsonify(tracker.get_refresh_state())
