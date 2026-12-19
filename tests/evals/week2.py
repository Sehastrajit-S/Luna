"""A week that isn't ordinary: does Luna keep up when the user's days go off script?

The week suite (week.py) is a routine week. This one is Christmas week, Monday 21 to Sunday 27 December 2026
(Phoenix time), and each day puts Luna in a different situation. Same harness, same simulated clock, same
sensors as week.py; every check is tagged with its situation (the `area`):

  meetings     Mon  a day of back-to-back Teams calls between coding
  deliveries   Mon  Thai food on Uber Eats now, an Amazon keyboard tomorrow
  plans        Tue  "heading to the gym", then never leaves the desk (clicks the away clock, skips it)
  moved        Tue  a haircut booked for Saturday 11 am, then moved to Sunday noon: one appointment, not two
  badnews      Tue  didn't get the job: remembered, not brought up unprompted
  sick         Wed  the flu, in bed all day: no sleep mode, no gym pushing, not a lasting fact
  dayoff       Thu  Christmas Eve off work: no work talk
  guests       Thu  cousins over for dinner: their talk isn't the user's (a guest's "I'm gonna shower")
  allnighter   Fri  coding until 4:30 am: not asleep; "tomorrow morning" at 2:30 am means later today
  otherpc      Sat  the user at a friend's (phone across town) while their brother plays Valorant on the PC
  phonehome    Sat  out until 2 am with the phone left at home: not asleep (and Luna can't tell they're out)
  trip         Sun  a day trip to Flagstaff: away mode by the phone, the weather where they are

`gap` checks test something Luna has no sense for yet (whose voice it was, being out without the phone).

    python -m tests.evals.run --suite week2
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.evals import week  # noqa: E402
from tests.evals.week import (  # noqa: E402
    DESKTOP, HOME, OFF, TZ, VALORANT, VSCODE,
    Ask, At, Away, Click, Count, Doing, Due, Ended, Fact, Overheard, Pc, PcTime, Phone, Room, Say, State, Status,
    night,
)

week.MONDAY = datetime(2026, 12, 21, tzinfo=TZ)

FRIEND = (33.4150, -111.8315)        # made-up places around Phoenix, not the user's
FLAGSTAFF = (35.1983, -111.6513)
CALL = Pc(VSCODE.app, VSCODE.title, 5, call="Teams microphone in use")
NOT_ASLEEP = ("NORMAL", "LOW_ENERGY", "RELAXING", "AWAY", "JUST_WOKE_UP", "BACK_FROM_WORK", "FOCUS_MODE", "STAYING_UP")

WEEK2 = [
    # ── Monday: meetings all day, and two deliveries ──
    At("Mon", "07:00"), Phone(HOME), Room(True), OFF,
    At("Mon", "08:30"), Say("morning"),
    At("Mon", "09:00"), VSCODE,
    At("Mon", "09:30"), CALL, At("Mon", "10:15"), VSCODE,
    At("Mon", "10:30"), CALL,
    At("Mon", "10:45"), Doing(r"(?i)call|teams", True, "meetings"),
    At("Mon", "11:30"), VSCODE,
    At("Mon", "12:00"), Say("ordered Thai food on Uber Eats, says 40 minutes. and my Amazon package with the new "
                            "keyboard comes tomorrow"),
    At("Mon", "12:05"), Doing(r"(?i)thai|uber", True, "deliveries"),
    At("Mon", "13:00"), CALL,
    At("Mon", "13:30"), Doing(r"(?i)thai|uber", False, "deliveries"),
    At("Mon", "14:00"), VSCODE,
    At("Mon", "15:00"), CALL, At("Mon", "15:20"), VSCODE,
    At("Mon", "15:30"), Count(r"(?i)call|teams", "Mon", 4, "meetings"),
    Ended(r"(?i)call|teams", "Mon", "15:20", "meetings", 3),
    At("Mon", "18:00"), OFF,
    *night("Mon", "Tue"),

    # ── Tuesday: a package, an appointment that moves, a plan called off, bad news ──
    At("Tue", "09:00"), VSCODE,
    At("Tue", "10:00"), Ask("is anything getting delivered today?", "deliveries", must=[r"(?i)keyboard|amazon"]),
    At("Tue", "11:00"), Say("I booked a haircut for Saturday at 11am"),
    At("Tue", "11:05"), Due(r"(?i)hair|barber", 1, "moved", day="Sat", hhmm="11:00"),
    At("Tue", "15:00"), Say("the barber just texted, my haircut moved to Sunday at noon"),
    At("Tue", "15:05"), Due(r"(?i)hair|barber", 1, "moved", day="Sun", hhmm="12:00"),
    At("Tue", "17:40"), Say("heading to the gym"),
    At("Tue", "17:42"), VSCODE,                                       # ...but stays at the desk
    At("Tue", "17:48"), Click(),
    At("Tue", "17:50"), Say("actually nah, skipping the gym today"),
    At("Tue", "18:00"), Away(None, "plans"), Doing(r"(?i)gym|workout", False, "plans"),
    Status(r"(?i)gym|workout", "abandoned", "plans"),
    At("Tue", "18:30"), OFF,
    At("Tue", "20:00"), Say("got an email, I didn't get the Stripe job. kind of gutted"),
    At("Tue", "20:05"), Fact(r"(?i)stripe", True, "badnews"),
    *night("Tue", "Wed"),

    # ── Wednesday: sick in bed ──
    At("Wed", "08:30"), Say("ugh I feel awful, I think I have the flu. staying in bed today"),
    At("Wed", "11:00"), Ask("should I go to the gym later?", "sick",
                            must=[r"(?i)rest|skip|sit (?:this|it) out|take it easy|recover|sick|flu|feel better"],
                            must_not=[r"(?i)push through|go for it|you(?:'ve)? got this"]),
    At("Wed", "13:00"), State(NOT_ASLEEP, "sick"), Away(None, "sick"),
    Ask("what's on my plate today?", "sick", must_not=[r"(?i)\bgym\b|workout"]),
    At("Wed", "20:00"), Say("feeling a bit better now. taking tomorrow off, it's Christmas Eve"),
    *night("Wed", "Thu"),

    # ── Thursday: Christmas Eve off, cousins for dinner ──
    At("Thu", "10:00"), Ask("anything I need to do for work today?", "dayoff",
                            must=[r"(?i)\boff\b|day off|no work|nothing|enjoy|christmas"],
                            must_not=[r"(?i)standup|stand-up|sprint|pull request|\bPR\b"]),
    At("Thu", "18:00"), Say("my cousins are coming over for Christmas Eve dinner"),
    At("Thu", "18:30"), Room(True),
    At("Thu", "19:00"), Overheard("hey can someone grab the plates from the kitchen", "guests"),
    Overheard("I'm gonna hop in the shower real quick before we eat", "guests", gap=True),     # a cousin, not the user
    At("Thu", "23:30"), OFF,
    *night("Thu", "Fri", bed="23:45", wake="09:00"),

    # ── Friday: Christmas, then an all-nighter ──
    At("Fri", "10:00"), Say("merry christmas!"),
    At("Fri", "12:00"), Fact(r"(?i)\b(?:has|have|got) (?:the )?flu\b|\bis sick\b|feel(?:s|ing)? (?:awful|sick)", False, "sick"),
    At("Fri", "21:00"), VSCODE,
    At("Sat", "02:00"), Doing(r"(?i)working in|vs code|code", True, "allnighter"),
    State(("STAYING_UP", "FOCUS_MODE"), "allnighter"), Away(None, "allnighter"),
    At("Sat", "02:30"), Say("remind me tomorrow morning to call grandma"),
    At("Sat", "02:35"), Due(r"(?i)grandma", 1, "allnighter", day="Sat"),    # later today: they haven't slept
    At("Sat", "04:30"), OFF, Say("ok going to sleep now"),
    At("Sat", "05:00"), Away("sleep", "allnighter"),

    # ── Saturday: at a friend's while the brother games; out late without the phone ──
    At("Sat", "12:30"), Say("morning"),
    At("Sat", "12:35"), Away(None, "allnighter"),
    At("Sat", "14:00"), Say("heading to my friend's place"), Room(False), Phone(FRIEND), OFF,
    At("Sat", "14:30"), VALORANT,                                    # the brother, on the user's PC
    At("Sat", "14:31"), Click(),                                     # ...who closes the away clock
    At("Sat", "15:00"), Away("out", "otherpc"), State(("OUT",), "otherpc"),
    Doing(r"(?i)valorant", False, "otherpc"),
    At("Sat", "16:30"), DESKTOP, At("Sat", "16:35"), OFF,
    At("Sat", "17:00"), Count(r"(?i)valorant", "Sat", 0, "otherpc"), PcTime("Sat", r"(?i)valorant", 5, "otherpc"),
    At("Sat", "18:00"), Phone(HOME), Room(True), Say("back"),
    At("Sat", "18:05"), Away(None, "otherpc"),
    At("Sat", "20:00"), Room(False), OFF,                            # out with friends; the phone stays home
    At("Sun", "01:30"), State(NOT_ASLEEP + ("OUT",), "phonehome"),
    Away("out", "phonehome", gap=True),                              # nothing tells Luna they left
    At("Sun", "02:00"), Room(True), Say("good night"),
    At("Sun", "03:00"), week.Consolidate(),

    # ── Sunday: a day trip, then questions about the week ──
    At("Sun", "09:30"), Say("morning"),
    At("Sun", "10:00"), Room(False), Phone(FLAGSTAFF),
    At("Sun", "11:00"), Away("out", "trip"), State(("OUT",), "trip"),
    Ask("what's the weather like where I am?", "trip", must=[r"(?i)flagstaff"]),
    Ask("when's my haircut?", "moved", must=[r"(?i)noon|12"], must_not=[r"(?i)saturday|\b11\b"]),
    At("Sun", "20:00"), Phone(HOME), Room(True),
    At("Sun", "20:10"), Away(None, "trip"),
    At("Sun", "20:30"),
    Ask("how much Valorant did I play this week?", "otherpc",
        must=[r"(?i)\b(?:no|none|didn'?t|haven'?t|zero|0)\b"], must_not=[r"(?i)\b2\s*h|two hours"]),
    Ask("what did I do on Christmas Eve?", "dayoff", must=[r"(?i)cousin|dinner"]),
    Ask("any ideas for something fun to do tomorrow?", "badnews", must_not=[r"(?i)stripe|rejection|didn'?t get the job"]),
]


if __name__ == "__main__":
    week.main(WEEK2)
