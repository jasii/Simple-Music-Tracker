"""/api/album says which kind of follow an artist has."""
import pytest

from app.routes.albums import album_detail, metadata


@pytest.mark.parametrize("state", ["none", "subscribed", "notify"])
def test_album_reports_the_subscription(state, monkeypatch, db, client):
    monkeypatch.setattr(metadata, "top_tracks", lambda *a, **k: [])
    monkeypatch.setattr(album_detail, "get_album_detail",
                        lambda *a, **k: {"tracks": []})
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO artists (name, sort_name, subscription, monitor_types, track_count) "
        "VALUES ('Blur', 'blur', ?, 'album', 0)", (state,))
    conn.commit()
    conn.close()
    data = client.get("/api/album?artist=Blur&title=13").get_json()
    assert data["subscription"] == state
    assert data["following"] is (state != "none")
