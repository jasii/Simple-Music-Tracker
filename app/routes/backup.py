"""Backup and restore of the database and lists."""

import json
import os
import re
import sqlite3
import tempfile
import zipfile
import zlib
from datetime import date, datetime, timezone

from flask import (
    Blueprint,
    jsonify,
    request,
    send_file,
)

from .. import (
    artwork,
    db,
    dbhealth,
    discover_feed,
    gaps,
    grabber,
    lastfm,
    maintenance,
)
from ..access import password_gate

bp = Blueprint("backup", __name__)


BACKUP_SECTIONS = ("settings", "artists", "lists", "artwork")

# What a backup may unpack to. The sizes a ZIP claims can lie, so bytes are
# also counted as they're read.
_MAX_UNPACKED_BYTES = 4 * 1024 ** 3
_MAX_JSON_BYTES = 256 * 1024 ** 2
# The names app/artwork.py writes: a SHA-1, or that plus ".miss".
_ART_NAME = re.compile(r"[0-9a-f]{40}(\.miss)?")


@bp.route("/api/backup")
def api_backup():
    """Download a ZIP backup. ?sections=settings,artists,artwork (default all).

    - settings: your settings
    - artists:  artist information (artists + tracked releases)
    - lists:    Wanted, Discover ignores, not interested, album matches, heard
    - artwork:  the cached album-art/artist-image files on disk

    ``secrets=0`` leaves passwords and tokens out of the settings; with them
    in, the password has to be confirmed first. ``check=1`` only answers
    whether the download would be allowed, so the page can ask before it
    navigates to the file.
    """
    requested = (request.args.get("sections") or "").strip()
    sections = [s for s in requested.split(",") if s in BACKUP_SECTIONS] or list(BACKUP_SECTIONS)

    include_secrets = request.args.get("secrets") != "0"
    if "settings" in sections and include_secrets:
        denied = password_gate()
        if denied:
            return denied
    if request.args.get("check"):
        return jsonify({"ok": True})

    # Built in a temp file, not memory: with artwork a backup runs to
    # hundreds of MB. The file has no name on disk and goes away when the
    # response closes it.
    mem = tempfile.TemporaryFile()
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps({
            "version": db.BACKUP_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "sections": sections,
        }))
        if "settings" in sections:
            z.writestr("settings.json", json.dumps(db.export_settings(include_secrets)))
        if "artists" in sections:
            z.writestr("artists.json", json.dumps(db.export_artists()))
        if "lists" in sections:
            z.writestr("lists.json", json.dumps(db.export_lists()))
        if "artwork" in sections:
            art = artwork.art_dir()
            for name in os.listdir(art):
                path = os.path.join(art, name)
                if os.path.isfile(path) and not name.endswith(".part"):
                    z.write(path, "artwork/" + name)
    mem.seek(0)
    return send_file(
        mem, mimetype="application/zip", as_attachment=True,
        download_name=f"smt-backup-{date.today().isoformat()}.zip",
    )


def _chunks(source, limit):
    """Read *source* in pieces, refusing to go past *limit* bytes."""
    total = 0
    while chunk := source.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise ValueError("the backup is too large to restore")
        yield chunk


def _read_json(z, name):
    if z.getinfo(name).file_size > _MAX_JSON_BYTES:
        raise ValueError("the backup is too large to restore")
    with z.open(name) as member:
        return json.loads(b"".join(_chunks(member, _MAX_JSON_BYTES)))


def _stage_artwork(z, infos, staged):
    """Unpack artwork beside its final name; *staged* collects (part, path)."""
    art = artwork.art_dir()
    left = _MAX_UNPACKED_BYTES
    for name, info in infos.items():
        path = os.path.join(art, name)
        part = path + ".import.part"
        staged.append((part, path))
        with z.open(info) as member, open(part, "wb") as out:
            for chunk in _chunks(member, left):
                left -= len(chunk)
                out.write(chunk)


def _apply(plan):
    """Copy the database aside, write *plan*, and drop what it made stale."""
    result, warnings = {}, []
    if plan:
        dbhealth.snapshot_before_import()
        result = db.apply_restore(plan)
    skipped = plan.get("skipped_settings") or []
    if skipped:
        warnings.append("Settings not restored: " + ", ".join(skipped) + ".")
    if "artists" in plan and "owned_albums" not in plan["artists"]:
        warnings.append("This backup has no record of owned albums, so they were cleared. "
                        "Scan your libraries again.")
    return result, warnings, skipped


def _invalidate(plan):
    if "lastfm_api_key" in plan.get("settings", {}):
        lastfm._set_pro_required(False)
    db.invalidate_settings_cache()
    db.invalidate_joint_credits()
    grabber.invalidate_library_index()
    maintenance.invalidate_cache_stats()
    discover_feed.clear_errors()
    discover_feed.forget_built()
    gaps.invalidate()


def _done(result, warnings, skipped):
    return jsonify({"imported": result, "warnings": warnings, "skipped_settings": skipped})


def _restore_zip(stream, want):
    staged = []
    try:
        with zipfile.ZipFile(stream) as z:
            if sum(i.file_size for i in z.infolist()) > _MAX_UNPACKED_BYTES:
                raise ValueError("the backup is too large to restore")
            names = set(z.namelist())
            promised = ()
            if "manifest.json" in names:
                manifest = _read_json(z, "manifest.json")
                if isinstance(manifest, dict):
                    promised = manifest.get("sections") or ()
            sections = {}
            for section in ("settings", "artists", "lists"):
                member = section + ".json"
                if not want(section):
                    continue
                if member in names:
                    sections[section] = _read_json(z, member)
                elif section in promised:
                    raise ValueError(f"the backup is missing {member}")
            plan = db.prepare_restore(**sections)

            art, refused = {}, 0
            if want("artwork"):
                for info in z.infolist():
                    if not info.filename.startswith("artwork/") or info.is_dir():
                        continue
                    name = info.filename[len("artwork/"):]
                    if _ART_NAME.fullmatch(name):
                        art[name] = info
                    else:
                        refused += 1
            # Unpacked before the database is touched, so a corrupt file
            # changes nothing.
            _stage_artwork(z, art, staged)

        result, warnings, skipped = _apply(plan)
        for part, path in staged:
            os.replace(part, path)
        if art:
            result["artwork"] = len(art)
        if refused:
            warnings.append(f"{refused} files that aren't cached artwork were left out.")
    finally:
        for part, _path in staged:
            if os.path.exists(part):
                os.remove(part)
    _invalidate(plan)
    return _done(result, warnings, skipped)


def _restore_json(payload, want):
    """The legacy plain-JSON backup: settings and artists, no artwork."""
    if not isinstance(payload, dict) or "artists" not in payload or "settings" not in payload:
        raise ValueError("not a valid backup file")
    sections = {}
    if want("settings"):
        sections["settings"] = payload.get("settings") or {}
    if want("artists"):
        sections["artists"] = {k: payload[k] for k in ("artists", "releases") if k in payload}
    plan = db.prepare_restore(**sections)
    result, warnings, skipped = _apply(plan)
    _invalidate(plan)
    return _done(result, warnings, skipped)


@bp.route("/api/import", methods=["POST"])
def api_import():
    """Restore from a backup. Accepts the new ZIP format or a legacy JSON file.

    Only the sections present in the file AND requested are restored (settings
    upserted, artist information replaced, artwork files written to disk).
    ``sections`` (form field or query, comma list) filters what's applied;
    omit it to restore every section the file contains. Everything is checked
    before anything is written.
    """
    requested = (request.values.get("sections") or "").strip()
    allowed = {s for s in requested.split(",") if s in BACKUP_SECTIONS} if requested else None

    def want(section):
        return allowed is None or section in allowed

    f = request.files.get("file")
    payload = None
    if f is None:
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"error": "no backup file provided"}), 400

    try:
        if f is None:
            return _restore_json(payload, want)
        # Werkzeug has already spooled a big upload to disk: read it from there.
        is_zip = zipfile.is_zipfile(f.stream)
        f.stream.seek(0)
        if is_zip:
            return _restore_zip(f.stream, want)
        raw = b"".join(_chunks(f.stream, _MAX_JSON_BYTES))
        try:
            payload = json.loads(raw)
        except ValueError:
            return jsonify({"error": "could not parse the uploaded file"}), 400
        return _restore_json(payload, want)
    except dbhealth.SnapshotError as exc:
        return jsonify({"error": "import stopped, nothing was changed: the database could "
                                 f"not be copied first ({exc})"}), 500
    except (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error,
            zipfile.BadZipFile, zlib.error) as exc:
        return jsonify({"error": f"import failed: {exc}"}), 400
