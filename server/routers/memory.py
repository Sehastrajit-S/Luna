from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from server.models.database import get_db, Fact, FactRelationship, Message, MoodEvent
from server.models.schemas import FactOut, FactCreate, StatusResponse
from server.services.memory_manager import MemoryManager
from server.services.personality import PersonalityEngine, compute_time_mood
from server.models.schemas import FeltIn, MoodEventOut, MoodOut, PersonalityOut

router = APIRouter(prefix="/api/memory", tags=["memory"])


@router.get("/facts", response_model=list[FactOut])
def get_facts(category: str = None, db: Session = Depends(get_db)):
    memory = MemoryManager(db)
    return memory.get_all_facts(category)


@router.post("/facts", response_model=FactOut)
async def add_fact(fact: FactCreate, db: Session = Depends(get_db)):
    memory = MemoryManager(db)
    fact_id = await memory.store_fact(fact.content, fact.category, confidence=fact.confidence)
    if not fact_id:
        raise HTTPException(422, "The current date or time isn't saved as a memory; it changes.")
    return db.query(Fact).filter_by(id=fact_id).first()


@router.delete("/facts/{fact_id}", response_model=StatusResponse)
def delete_fact(fact_id: int, db: Session = Depends(get_db)):
    MemoryManager(db).forget_fact(fact_id)             # the fact, its vector and summaries naming it
    return StatusResponse(status="ok")


@router.get("/search")
async def search_memories(q: str = Query(..., min_length=2), db: Session = Depends(get_db)):
    memory = MemoryManager(db)
    results = await memory.retrieve_relevant(q, n=10)
    return {"results": results, "query": q}


@router.get("/personality", response_model=PersonalityOut)
def get_personality(db: Session = Depends(get_db)):
    engine = PersonalityEngine(db)
    return engine.get_state()


@router.get("/mood", response_model=MoodOut)
def get_mood(limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)):
    """Luna's mood, what the hour suggests now, and why each recent mood came about (newest first)."""
    engine = PersonalityEngine(db)
    return {
        "state": engine.get_state(),
        "time_mood": compute_time_mood(datetime.now().hour)[0],
        "events": engine.recent_moods(limit),
    }


@router.post("/mood/{event_id}/felt", response_model=MoodEventOut)
def correct_feeling(event_id: int, body: FeltIn, db: Session = Depends(get_db)):
    """The user says how they really felt when they wrote that message."""
    event = PersonalityEngine(db).correct_feeling(event_id, body.felt)
    if event is None:
        raise HTTPException(404, "That mood isn't kept any more.")
    return event


@router.get("/mood/corrections")
def feeling_corrections(db: Session = Depends(get_db)):
    """Corrected messages, for the nightly learning. A deleted message or chat drops out by itself."""
    rows = (db.query(Message.content, MoodEvent.felt).join(MoodEvent, MoodEvent.message_id == Message.id)
            .filter(MoodEvent.felt.isnot(None), Message.role == "user").order_by(MoodEvent.id).all())
    return {"corrections": [{"text": text, "feeling": felt} for text, felt in rows]}


@router.post("/compact")
async def compact_memory(db: Session = Depends(get_db)):
    memory = MemoryManager(db)
    removed = await memory.compact_facts()
    return {"ok": True, "removed": removed}


@router.get("/graph")
def get_memory_graph(db: Session = Depends(get_db)):
    """Return active facts + detected relationships for analysis."""
    from datetime import datetime as _dt
    now = _dt.utcnow()
    facts = (
        db.query(Fact)
        .filter(Fact.is_active == True)
        .order_by(Fact.importance.desc())
        .limit(200)
        .all()
    )
    fact_ids = {f.id for f in facts}
    edges = (
        db.query(FactRelationship)
        .filter(
            FactRelationship.fact_id_a.in_(fact_ids),
            FactRelationship.fact_id_b.in_(fact_ids),
        )
        .all()
    )
    return {
        "nodes": [
            {
                "id": f.id, "content": f.content, "category": f.category,
                "memory_type": f.memory_type, "importance": f.importance,
                "confidence": f.confidence,
            }
            for f in facts
        ],
        "edges": [
            {
                "source": e.fact_id_a, "target": e.fact_id_b,
                "relationship": e.relationship, "confidence": e.confidence,
                "note": e.note,
            }
            for e in edges
        ],
    }


@router.get("/activities")
def get_activities(db: Session = Depends(get_db)):
    from server.services.activity.activity_tracker import ActivityTracker, Activity
    tracker = ActivityTracker(db)
    # get_current_activities applies the expiry rules (and closes what has run its course), so "current" is
    # exactly what Luna's prompt sees as going on now.
    current = {a.id for a in tracker.get_current_activities()}
    acts = tracker.get_recent_activities(20)
    return [
        {
            "id": a.id,
            "title": a.title,
            "description": a.description,
            "status": a.status,
            "current": a.id in current,
            "category": a.category,
            "started_at": a.started_at.isoformat() if a.started_at else None,
            "last_updated": a.last_updated.isoformat() if a.last_updated else None,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
            "progress_notes": a.progress_notes or [],
        }
        for a in acts
    ]
