from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from server.runtime.processes.registry import ProcessDef
from server.runtime.processes.memory_maintenance import jobs


def register_scheduler(scheduler):
    scheduler.add_job(jobs.daily_personality_decay, CronTrigger(hour=0, minute=0), id="decay")
    scheduler.add_job(jobs.daily_memory_compaction, CronTrigger(hour=3, minute=0), id="memory_compact")
    scheduler.add_job(jobs.confidence_decay, CronTrigger(day_of_week="sun", hour=2, minute=0), id="confidence_decay")
    scheduler.add_job(jobs.mine_behavioral_patterns, CronTrigger(hour=4, minute=0), id="pattern_mining")
    # Luna reviews her own memory (rules only, no model call): junk and duplicates fixed, doubts flagged.
    scheduler.add_job(jobs.audit_memory, CronTrigger(hour=4, minute=15), id="audit_memory")
    # The day that ended, written up on the Library's Journal shelf (after consolidation and pattern mining).
    scheduler.add_job(jobs.write_journal, CronTrigger(hour=4, minute=30), id="write_journal")
    # Learn from every conversation once it goes quiet (not only long ones).
    scheduler.add_job(jobs.learn_quiet_conversations, IntervalTrigger(minutes=5), id="learn_quiet_conversations",
                      max_instances=1, coalesce=True)


PROCESS = ProcessDef(
    id="memory_maintenance",
    name="Memory maintenance",
    description="Personality decay, memory compaction, confidence decay, and behavior pattern mining.",
    area="memory",
    register_scheduler=register_scheduler,
)
