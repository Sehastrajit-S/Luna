from apscheduler.triggers.interval import IntervalTrigger

from server.runtime.processes.registry import ProcessDef
from server.runtime.processes.delivery_watch import jobs


def register_scheduler(scheduler):
    scheduler.add_job(jobs.check_deliveries, IntervalTrigger(minutes=3), id="delivery_watch")


PROCESS = ProcessDef(
    id="delivery_watch",
    name="Delivery watch",
    description="While a food or package delivery is being waited on, checks Gmail for a delivered email or a new ETA.",
    area="activity",
    register_scheduler=register_scheduler,
)
