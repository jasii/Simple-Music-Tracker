"""Backup and restore of the database and lists."""

import io
import json
import os
import tempfile
import zipfile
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
    gaps,
)

bp = Blueprint("backup", __name__)


BACKUP_SECTIONS = ("settings", "artists", "lists", "artwork")


@bp.route("/api/backup")
def api_backup():
    """Download a ZIP backup. ?sections=settings,artists,artwork (default all).

    - settings: your settings
    - artists:  artist information (artists + tracked releases)
    - lists:    Wanted, Discover ignores, not interested, album matches, heard
    - artwork:  the cached album-art/artist-image files on disk
    """
    requested = (request.args.get("sections") or "").strip()
    sections = [s for s in requested.split(",") if s in BACKUP_SECTIONS] or list(BACKUP_SECTIONS)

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
            z.writestr("settings.json", json.dumps(db.export_settings()))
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


@bp.route("/api/import", methods=["POST"])
def api_import():
    """Restore from a backup. Accepts the new ZIP format or a legacy JSON file.

    Only the sections present in the file AND requested are restored (settings
    upserted, artist information replaced, artwork files written to disk).
    ``sections`` (form field or query, comma list) filters what's applied;
    omit it to restore every section the file contains.
    """
    requested = (request.values.get("sections") or "").strip()
    allowed = {s for s in requested.split(",") if s in BACKUP_SECTIONS} if requested else None

    def want(section):
        return allowed is None or section in allowed

    f = request.files.get("file")
    raw = f.read() if f is not None else None
    if raw is None:
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"error": "no backup file provided"}), 400
        raw = json.dumps(payload).encode("utf-8")

    result = {}
    if zipfile.is_zipfile(io.BytesIO(raw)):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = set(z.namelist())
                if want("settings") and "settings.json" in names:
                    result["settings"] = db.import_settings(json.loads(z.read("settings.json")))
                if want("artists") and "artists.json" in names:
                    info = json.loads(z.read("artists.json"))
                    result.update(db.import_artists(info.get("artists"), info.get("releases")))
                # After artists: album matches are looked up by artist name.
                if want("lists") and "lists.json" in names:
                    result["lists"] = db.import_lists(json.loads(z.read("lists.json")))
                    gaps.invalidate()
                art_names = [n for n in names if n.startswith("artwork/") and not n.endswith("/")]
                if want("artwork") and art_names:
                    art = artwork.art_dir()
                    for n in art_names:
                        base = os.path.basename(n)  # sha1 name; strips any path
                        if base:
                            with open(os.path.join(art, base), "wb") as out:
                                out.write(z.read(n))
                    result["artwork"] = len(art_names)
        except (ValueError, OSError, KeyError) as exc:
            return jsonify({"error": f"import failed: {exc}"}), 400
        return jsonify({"imported": result})

    # Legacy plain-JSON backup (settings + artist info only; no artwork).
    try:
        payload = json.loads(raw)
    except ValueError:
        return jsonify({"error": "could not parse the uploaded file"}), 400
    if not isinstance(payload, dict) or "artists" not in payload or "settings" not in payload:
        return jsonify({"error": "not a valid backup file"}), 400
    if want("settings"):
        result["settings"] = db.import_settings(payload.get("settings") or {})
    if want("artists"):
        result.update(db.import_artists(payload.get("artists") or [], payload.get("releases") or []))
    return jsonify({"imported": result})
