"""The plugin list, plugin health checks and refreshes."""

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    plugins,
    scans,
)
from ..discover_feed import _discover_errors, _is_refreshing, _kick_refresh
from ..routes.library import _library_error, _library_scanning

bp = Blueprint("plugins", __name__)


@bp.route("/api/plugins")
def api_plugins():
    """Plugin metadata for the Settings UI. ?kind=discovery filters to one kind.

    Each entry reports its enable toggle, whether it's fully configured, and any
    config fields (e.g. a cookie) the settings tab should render. The field
    values themselves live in /api/settings; this only describes them.
    """
    kind = request.args.get("kind")
    kinds = [kind] if kind else plugins.kinds()
    out = []
    for k in kinds:
        for p in plugins.get_plugins(k):
            data = p.describe()
            # Discovery plugins back onto the background scrape jobs; report
            # whether one is running now and the last error, so the Plugins tab
            # can show live "Scraping..." state without hitting the Discover API.
            if k == "discovery":
                data["refreshing"] = _is_refreshing(p.key)
                data["error"] = _discover_errors.get(p.key)
            elif k == "library":
                data["scanning"] = _library_scanning(p.key)
                data.update(scans.state_for(p.key))
                data["error"] = _library_error(p.key)
                data["progress"] = p.progress()
            out.append(data)
    return jsonify({"plugins": out})


@bp.route("/api/plugins/<kind>/<key>/test", methods=["POST"])
def api_plugin_test(kind, key):
    """Run a plugin's health check (e.g. validate the Last.fm cookie)."""
    plugin = plugins.get_plugin(kind, key)
    if plugin is None:
        return jsonify({"ok": False, "message": "unknown plugin"}), 404
    result = plugin.check()
    if result is None:
        return jsonify({"ok": True, "message": "No test available for this plugin."})
    ok, message = result
    return jsonify({"ok": ok, "message": message})


@bp.route("/api/plugins/<kind>/<key>/refresh", methods=["POST"])
def api_plugin_refresh(kind, key):
    """Kick a background re-scrape for one plugin. Returns its refreshing state."""
    plugin = plugins.get_plugin(kind, key)
    if plugin is None:
        return jsonify({"error": "unknown plugin"}), 404
    if not hasattr(plugin, "fetch"):
        return jsonify({"error": "plugin is not refreshable"}), 400
    _kick_refresh(key, plugin)
    return jsonify({"refreshing": _is_refreshing(key)})
