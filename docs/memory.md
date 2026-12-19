# Luna's memory: what she learns about you and how far she trusts it

## Learning from every conversation (`chat_background.learn_from_quiet_conversations`)
- **During a chat:** facts are extracted every 5th message and when a message sounds like personal info ("I'm…", "my sister…"). A rolling summary is made every 10 messages.
- **When a conversation goes quiet** (10 minutes without a message), the job `learn_quiet_conversations` runs every 5 minutes in the memory_maintenance process. It reads everything said since the conversation was last learned from, whatever its length:
  - it extracts facts;
  - with 4 or more messages, it also writes a summary (an episode for "what did we talk about").
- `conversations.learned_count` records how far each conversation has been learned from. A conversation is learned from once, and again only when new messages arrive.
- **Skipped:** temporary chats, conversations older than 24 hours, and chats with under 6 words from you (no model call).
- **If the model doesn't answer** (no summary comes back), the conversation isn't marked learned. The job backs off for 30 minutes and tries again.

## Trust (`memory_manager/trust.py`)
Most memories are inferred, and inferences can be wrong (test chats once became a cashew allergy, and a one-word message became a name). So each new fact gets a trust state when it's saved:

| What was said | Example | Trust | Used by Luna? |
|---|---|---|---|
| You said it outright (a first-person sentence: "I'm…", "my…", "I love…", "call me…") | "Btw I'm allergic to cashews" | `source=explicit`, trust none | Yes, at once |
| Inferred identity, health or people fact | "User has a dog named Quillon" | `unconfirmed` | No, until you say yes or it comes up in **another conversation** |
| Inferred interest or preference | "User is interested in instant ramen" (from "how do I make ramen") | `candidate` | No, until it comes up on **another day** |
| Anything else, plus moments and short-lived context | "User is working on a PV paper" | none | Yes |

- **Waiting facts** are stored with `is_active=False`, so no prompt, recall or core-facts path can see them. They still take part in duplicate matching, so a repeat can promote them (`MemoryManager._promote`). If nothing backs them up within 30 days they expire.
- **Forgetting** a fact (`MemoryManager.forget_fact`, from the Library or the memory API) ends its wait. It also removes conversation summaries that name the people or things in it.

## Asking once (`memory_manager/confirm.py`)
- At most once every 2 hours, Luna is asked to check one unconfirmed memory at the end of a normal reply: "By the way, should I remember that you're allergic to cashews?" She can skip it if the moment is wrong.
- The question only counts as asked if the reply really asks it (`facts.asked_at`). She never asks about the same fact twice, and after 3 offers that she didn't use, it pauses.
- Your next message decides:
  - **yes** confirms the memory (`trust=confirmed`);
  - **no** forgets it;
  - **anything else** leaves it waiting.
- None of this happens in temporary chats.
- You can also confirm or forget any memory in the Library (see `docs/library.md`).

## Tests
`tests/tools/test_memory_trust.py` and `tests/tools/test_memory_hygiene.py`.

## Profile (`memory_manager/profile.py`)
- Every lasting fact about you falls into a named slot, decided by its wording (no model call): name, where you live, work, school, people, pets, health, food, music, sleep, routines, projects and goals, interests.
  - Moments and passing context aren't part of the profile.
  - Short-lived facts ("finishing a draft") are.
- **One-value slots** (name, home, work, school) hold one current value. A new one that names a place retires the old one at once (`MemoryManager._fill_slot`), and Luna gets a note to mention the change. "Lives in a small apartment" names no place, so it doesn't replace "lives in Denver". Someone else's home ("User's sister lives in Mumbai") isn't yours.
- **The system prompt** shows the profile slot by slot, plus "Not known yet: where they live, …". Luna notices these if they come up, and never asks questions just to fill them.
- **In the Library**, + → "What Luna knows about you" opens the profile: filled slots first, then memories waiting to be confirmed, then the empty slots in one card.

## Journal (`services/journal.py`)
- **At 4:30 each night** (`write_journal`), the day that ended is written to the Library's **Journal** shelf. It uses no model call, so it never wakes the PC. An entry covers:
  - conversations (summary, or your first words; never temporary chats);
  - activities with times, recipes cooked, music;
  - calendar, tasks;
  - what Luna learned that day (never forgotten memories or "asked Luna to…" requests).
- **On Mondays**, last week's roll-up is written as well.
- Yesterday's entry is rewritten the next night to pick up late data. Older ones are frozen, and missing days of the last week are filled in.
- **Reading it back:** "what did I do yesterday / last Saturday / on 3 Dec / last week" adds those days' entries to the prompt (`journal_block`). Today and days without an entry are composed on the spot.

## Recall with sources (`memory_manager/recall.py`)
- Memories in the prompt carry where they came from:
  - "(you told me on 3 Dec)";
  - "(you confirmed it on …)";
  - "(not said outright: I inferred it from a conversation on …)";
  - "(from a conversation on …)".
- The agent tool `search_past_conversations` searches memories, the journal and earlier conversations together, with sources. It's offered for "did I tell you…", "how do you know…", "when did I…".

Tests: `tests/tools/test_memory_phase2.py`.

## Nightly self-audit (`memory_manager/audit.py`)
- Runs at 4:15 each night (`audit_memory`). It uses rules only, no model call.
- **Fixed automatically:**
  - junk: requests saved as lasting facts, "felt neutral about…", date/time statements;
  - duplicates in the same slot: the fuller wording stays;
  - legacy one-value slots holding two values: the newer one stays.
- **Flagged for you** (`facts.review` holds the reason; each fact is flagged once):
  - mood patterns ("feels sad on Wednesdays");
  - identity, health or people facts inferred before Phase 1;
  - inferred interests not mentioned in 60 days.
- Nothing you told Luna or confirmed is ever flagged. "Yes, that's right" clears the flag.
- The report is saved to `data/memory_audit.json`. The Library profile shows "Checked … ago: N cleared, N merged, N flagged" and a **Luna isn't sure** card.

## Recall self-test (`memory_manager/selftest.py`)
- **When:** once a day, right after a quiet-conversation pass that used the model, so the model is already awake (it never wakes the PC for this). It can also be run from the Library: **Test my memory now** (`POST /api/knowledge/memory/selftest`).
- **How:**
  - It takes up to 8 memories (told or confirmed first) and writes one first-person question for each, with key words the answer must contain. One model call.
  - It asks Luna each question as a real chat. These are temporary chats, deleted afterwards, and nothing is learned or refreshed from them.
- **Read-only turns:** with the `X-Luna-Selftest` header from localhost, the turn is read-only (`services/read_only_turn.py`). No direct commands run, and only read-only tools are allowed.
- **Results:** kept in `data/memory_selftest.json` (last 30 runs).
- **Tickets:** a score under 75%, or a drop of 25 points or more, files a self-health ticket ("Luna's own self-test failed", status *New*). All recall failures share one fingerprint, so closing it as *Done* means the next failure reopens it.

## Control (Library: tap a memory, or open the profile)
- **Correct it** (`PATCH /api/knowledge/facts/{id}` `content`): write it in any person ("I sleep with white noise"). It's stored as "User sleeps with white noise", counts as something you told Luna, and is re-indexed and re-slotted.
- **Make private / Use it in answers** (`PATCH … private`).
- **Forget everything Luna learned from that conversation** (`POST /api/knowledge/conversations/{id}/forget`): removes its memories, summary and episode. The chat itself stays in Recent.
- **Export everything** (`GET /api/knowledge/memory/export`): every memory with its status, the profile, conversation summaries and the journal, as one JSON file.
- **Temporary chats** no longer refresh the memories they recall (`retrieve_relevant(strengthen=False)`).

Tests: `tests/tools/test_memory_phase3.py`.
