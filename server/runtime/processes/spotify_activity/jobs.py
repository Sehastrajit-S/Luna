from server.models.database import SessionLocal


def sync_spotify_activity():
    """Reconcile the tracked 'listening' activity with real Spotify playback state."""
    db = SessionLocal()
    try:
        from server.services.activity.activity_tracker import ActivityTracker
        ActivityTracker(db).sync_spotify_activity()
    except Exception as e:
        print(f"[activity] Spotify sync failed: {e}")
    finally:
        db.close()
