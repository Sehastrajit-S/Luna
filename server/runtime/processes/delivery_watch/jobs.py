import asyncio

from server.models.database import SessionLocal


def check_deliveries():
    """While a delivery is being waited on, read Gmail for 'delivered' or a new ETA."""
    db = SessionLocal()
    try:
        from server.services.activity import delivery_watch
        asyncio.run(delivery_watch.check(db))
    except Exception as e:
        print(f"[activity] Delivery check failed: {e}")
    finally:
        db.close()
