"""Which tool schemas the model sees on a turn.

Sending all ~70 schemas costs ~5k tokens of a 16k window and makes a small
model pick worse. Like Claude Code's deferred tools, a core set is always
loaded, topic groups load when the conversation mentions them, and
`tool_search` loads anything else on demand.
"""
from __future__ import annotations

import re

from server.services.tool_runner.tool_registry import TOOL_REGISTRY

TOOL_SEARCH = "tool_search"

# Asking about prices at Walmart, Costco, Target, Sam's Club or Safeway, or to
# compare prices across stores. Also used to route these away from the
# product-search skill (stage_dispatch), which can't compare stores.
STORE_PRICE_PATTERN = (
    r"\b(?:walmart|costco|sam'?s\s*club|safeway)\b"
    r"|\btarget\b.{0,40}\b(?:price|cost|cheap|deal)|\b(?:price|cost|cheap|deal)\w*\b.{0,40}\btarget\b"
    r"|\bcompare\s+(?:the\s+)?prices?\b|\bprice\s+(?:check|comparison)\b"
    r"|\bwhich\s+(?:store|shop)\b|\bcheapest\s+(?:place|store)\b"
)
_STORE_PRICE_RE = re.compile(STORE_PRICE_PATTERN, re.IGNORECASE)


def is_store_price_request(text: str) -> bool:
    return bool(_STORE_PRICE_RE.search(text or ""))

CORE_TOOLS = (
    "web_search", "use_skill", "web_fetch", "browse_url",
    "launch_app", "close_app", "list_open_apps", "open_website", "spotify_play", "spotify_pause", "spotify_next", "spotify_queue",
    "search_conversation", "reference_search",
)

# (pattern over the recent conversation, tools it loads)
TOOL_GROUPS: tuple[tuple[re.Pattern, tuple[str, ...]], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), tools) for pattern, tools in (
        # Saving tasks/events only when the conversation is about scheduling —
        # with them always loaded, "add a DELETE endpoint" became a calendar event.
        (r"\b(?:remind(?:er|ers)?|remember|to-?dos?|tasks?|my\s+list|calendar|schedule|meetings?|appointments?"
         r"|deadlines?|due|tonight|tomorrow|today|this\s+(?:morning|afternoon|evening|week)|next\s+week"
         r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday|o'?clock)\b"
         r"|\b\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)\b|\bat\s+\d{1,2}(?::\d{2})?\b",
         ("create_task", "create_event")),
        (r"\b(?:volume|mute|unmute|louder|quieter|brightness|dim|brighter|lock|screen|display|monitor|"
         r"clipboard|copy|paste|sleep|battery|ram|memory|cpu|system\s+info|specs?)\b",
         ("get_volume", "set_volume", "mute_audio", "unmute_audio", "get_brightness", "set_brightness",
          "lock_screen", "turn_off_display", "sleep_system", "get_clipboard", "set_clipboard", "get_system_info")),
        (r"\b(?:dashboard|infra(?:structure)?|server(?:'s)?\s+screen)\b", ("server_screen",)),
        # Money: the user's ledger and budgets (services/ledger_tools.py).
        (r"\b(?:spent|spend(?:ing)?|paid|pay(?:ing)?|bought|expenses?|budgets?|income|salary|pension|"
         r"earned|received|refund|withdr[ae]w|transfer(?:red)?|balances?|savings|saved|money|cash|bank|"
         r"rupees?|rs\.?|inr|bucks|dollars?|categor(?:y|ies)|ledger|undo\s+(?:that|it|the\s+last))\b|[₹$€£]\s?\d",
         ("expenses_record", "ledger_income", "ledger_transfer", "ledger_undo", "ledger_add_account",
          "ledger_opening_balance", "budget_set", "budget_status", "ledger_report", "ledger_balances",
          "ledger_entries")),
        (r"\b(?:audio|speakers?|headphones?|headset|realtek|output\s+device|bathroom)\b", ("switch_audio",)),
        (r"\b(?:previous|last)\s+(?:song|track)\b|\bgo\s+back\b", ("spotify_prev",)),
        (r"\bapps?\b|\bapplications?\b|\bprograms?\b", ("list_apps",)),
        (r"\b(?:whats\s*app|text|texts|message|msg|dm|tell|ping)\b", ("message_contact", "open_chat", "brief_messages")),
        (r"\bchats?\b", ("open_chat", "message_contact")),
        (r"\b(?:messages|unread|inbox|mails?|e-?mails?|who\s+(?:messaged|texted|emailed)|catch\s+me\s+up)\b",
         ("brief_messages",)),
        # Luna's own browser: deliveries and orders on sites logged in there, or asked for by name.
        (r"\b(?:deliver(?:y|ies)|orders?|track(?:ing)?|door\s*dash|uber\s*eats|instacart|grubhub|postmates"
         r"|log\s*(?:me\s+)?in(?:to)?|sign\s*in(?:to)?)\b|\b(?:luna'?s|your\s+(?:own\s+)?)\s*browser\b",
         ("luna_browser_open", "luna_browser_read", "luna_browser_click", "luna_browser_type", "luna_browser_login")),
        (r"\b(?:linked\s*in|posts?|feed|youtube|reddit|github|twitter|on\s+x|amazon|listings?|jobs?|internships?)\b",
         ("read_website", "open_website")),
        (r"\bclaude(?:\s+code)?\b|\bvs\s*code\b|\bprojects?\b|\brepo\b|\b[\w-]+\.(?:py|js|ts|tsx|json|md|toml|ya?ml|go|rs|java|cs)\b",
         ("project_read_file", "claude_code", "check_claude_code")),
        (r"\b(?:github|repos?|repository|pull\s+requests?|prs?|issues?|commits?|branch)\b",
         ("github_list_repos", "github_list_issues", "github_list_prs", "github_get_pr",
          "github_summarize_user_pr", "github_create_issue", "github_comment", "github_create_pr")),
        (r"\bslack\b", ("slack_search_messages", "slack_channel_history")),
        (r"\b(?:jira|ticket)\b", ("jira_search_issues", "jira_get_issue")),
        (r"\b(?:taiga|tickets?|backlog|user\s+stor(?:y|ies)|self[-\s]?health|self[-\s]?fix)\b",
         ("taiga_search", "taiga_get_item", "taiga_comment", "taiga_set_status", "taiga_create_issue")),
        (r"\b(?:bug|bugfix|fix)\b.{0,60}\b(?:jira|taiga|pr|pull\s+request|slack|ticket)\b", ("enterprise_bugfix_workflow",)),
        (r"\b(?:gmail|e-?mails?|mails?|inbox|google|drive|docs|sheets|slides|contacts)\b", ("google_workspace",)),
        (r"\b(?:outlook|onedrive|teams|excel|microsoft|office\s*365|m365|to\s*do)\b", ("microsoft_workspace",)),
        (r"\b(?:datasets?|training\s+data|csv\s+data)\b", ("dataset_search",)),
        # Across the user's tools: "brief me", "what's on my plate", "what needs my attention".
        (r"\bbrief\s+me\b|\bmy\s+(?:day|morning|briefing|agenda)\b|\bcatch\s+me\s+up\b|\bon\s+my\s+plate\b"
         r"|\bstand-?\s?up\b|\bwhat\s+(?:needs|should\s+i\s+(?:do|focus\s+on|work\s+on))\b|\bneeds?\s+my\s+attention\b"
         r"|\banything\s+(?:urgent|important|i\s+missed)\b|\b(?:morning|work|daily)\s+(?:summary|brief(?:ing)?)\b",
         ("work_briefing",)),
        # The library: "what did my notes say", "check the manual", "save this to my library".
        (r"\b(?:my|the)\s+(?:notes?|library|docs|documents?|manual|handbook|reference|saved\s+\w+)\b"
         r"|\b(?:i|we)\s+(?:saved|wrote\s+down|noted)\b|\b(?:save|keep|add|store)\b.{0,40}\b(?:library|docs|reference|shelf)\b",
         ("search_library", "save_to_library")),
        # Cooking: "recipe for butter chicken", "how do I make pancakes", "next step", "set a timer".
        (r"\brecipes?\b|\bcook(?:ing)?\b|\bbak(?:e|ing)\b|\bhow\s+(?:do\s+(?:i|you)|to|can\s+i)\s+(?:make|cook|bake|prepare)\b"
         r"|\bingredients?\b|\b(?:next|previous|last)\s+step\b|\bstep\s+\d+\b|\btimer\b|\bwhat'?s\s+next\b",
         ("start_recipe", "recipe_control")),
        # Numbers from a table: "total revenue by region", "average score", "chart sales per month".
        (r"\b(?:analy[sz]e|analysis|csv|tsv|spreadsheets?|excel|xlsx|sheets?|tables?|columns?|rows?"
         r"|averages?|mean|median|sum|totals?|group(?:ed)?\s+by|pivot|correlat\w*|charts?|plot|graph"
         r"|trends?|breakdown|top\s+\d+|highest|lowest|per\s+(?:month|region|category|day|week|year))\b",
         ("analyze_data",)),
        (r"\b(?:download|save\s+(?:the|this)\s+(?:file|pdf|image))\b", ("web_download_file",)),
        (r"\b(?:skills?|capabilit(?:y|ies))\b", ("list_skills",)),
        # Learned skills: "remember how to do this", "save that as a skill", "do it this way next time".
        (r"\bskills?\b|\bremember\s+how\b|\bnext\s+time\b|\b(?:workflow|procedure)s?\b"
         r"|\bsave\s+(?:this|that|it|these\s+steps)\s+as\b",
         ("save_skill",)),
        (r"\b(?:news|headlines?|what'?s\s+happening|current\s+events|briefing)\b", ("daily_news",)),
        # Store price comparison. "Target" alone is too common a word; it needs a price word nearby.
        (STORE_PRICE_PATTERN, ("compare_store_prices",)),
        (r"\b(?:remember|memor(?:y|ies)|keep\s+in\s+mind|note\s+that|don'?t\s+forget)\b", ("save_memory",)),
        # Earlier conversations: "what did we decide last week", "remember when we talked about".
        (r"\b(?:we|i|you)\s+(?:talked|discussed|chatted|spoke|decided|agreed|said|mentioned)\b"
         r"|\b(?:last|previous|earlier|other|old)\s+(?:chat|conversation|session|time)s?\b"
         r"|\bremember\s+when\b|\b(?:last|that)\s+(?:week|month)\b"
         r"|\bdid\s+i\s+(?:ever\s+)?(?:tell|mention)\b|\bhow\s+do\s+you\s+know\b|\bwhen\s+did\s+i\b",
         ("search_past_conversations",)),
        (r"\b(?:forget|erase|wipe|delete|remove)\b.{0,40}\b(?:know|remember|memor(?:y|ies)|about\s+me|about\s+my)\b"
         r"|^\s*(?:please\s+)?forget\b", ("forget_memory",)),
        # The room camera's memory: asked for when a question needs it, instead of pasted into every prompt.
        (r"\bwhere(?:'s|\s+is|\s+are|\s+did|\s+was|\s+were)\b|\b(?:find|lost|misplaced|left|put|leave|seen|saw)\b"
         r"|\b(?:moved?|changed?|missing|gone|different)\b|\b(?:near|next\s+to|beside|on\s+the\s+(?:desk|shelf|table|bed))\b"
         r"|\b(?:room|camera|in\s+view)\b", ("room_where_is", "room_changes", "room_near", "room_inventory")),
        # Arithmetic: small models multiply wrong with full confidence.
        (r"\d\s*(?:[-+*/^x×÷]|times|plus|minus|divided\s+by|multiplied\s+by|over)\s*\(?\d"
         r"|\d\s*(?:squared|cubed)\b|\b(?:calculate|compute|square\s+root|sqrt)\b|\d+(?:\.\d+)?\s*(?:%|percent)\s*of\b",
         ("calculate",)),
        # Files only when the user talks about files: "save it", "create notes.md", "read my workspace".
        (r"\b(?:save|store)\s+(?:it|this|that|them)\b|\b(?:files?|workspace|folder)\b"
         r"|\b[\w-]+\.(?:txt|md|csv|json|py|js|ts|html|sql|yaml|yml)\b",
         ("workspace_read", "workspace_write")),
    )
)

# Never offered in chat: deep research is /research only; code_* belong to the coding agent.
EXCLUDED = frozenset({"web_research", "deep_research"}) | {n for n in TOOL_REGISTRY if n.startswith("code_")}


def _recent_text(user_message: str, history: list[dict] | None) -> str:
    """This message plus the last couple of user turns ("yes, do it" follow-ups)."""
    earlier = [m.get("content", "") for m in (history or []) if m.get("role") == "user"][-2:]
    return "\n".join([*earlier, user_message or ""])


# "Use your own browser", "in Luna's browser": the user picked the tool, so other ways
# of getting a web page aren't offered (a small model took daily_news for "news.ycombinator.com").
_OWN_BROWSER_RE = re.compile(r"\b(?:luna'?s|your\s+(?:own\s+)?)\s*browser\b", re.IGNORECASE)
_OTHER_WEB_TOOLS = frozenset({"web_search", "use_skill", "web_fetch", "browse_url", "open_website",
                              "read_website", "daily_news", "browser_open", "browser_read"})


def select_tools(user_message: str, history: list[dict] | None = None) -> list[str]:
    text = _recent_text(user_message, history)
    chosen = [t for t in CORE_TOOLS if t in TOOL_REGISTRY]
    for pattern, tools in TOOL_GROUPS:
        if pattern.search(text):
            chosen.extend(t for t in tools if t in TOOL_REGISTRY and t not in chosen)
    if _OWN_BROWSER_RE.search(user_message or ""):
        chosen = [t for t in chosen if t not in _OTHER_WEB_TOOLS]
    return chosen


def deferred_tools(active: list[str]) -> list[str]:
    return [n for n in TOOL_REGISTRY if n not in active and n not in EXCLUDED]


def tool_search_spec(active: list[str]) -> dict | None:
    deferred = deferred_tools(active)
    if not deferred:
        return None
    return {"type": "function", "function": {
        "name": TOOL_SEARCH,
        "description": "Load more tools by keyword so you can call them next. Not loaded yet: " + ", ".join(deferred),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Tool names or keywords, e.g. 'volume' or 'github_create_pr'"},
        }, "required": ["query"]},
    }}


def search_tools(query: str, active: list[str], among: list[str] | None = None) -> list[str]:
    """Deferred tools (or the tools in `among`) matching the query by name or description."""
    words = [w for w in re.findall(r"[a-z0-9_]+", (query or "").lower()) if len(w) > 1]
    found = []
    for name in (among if among is not None else deferred_tools(active)):
        if name not in TOOL_REGISTRY:
            continue
        haystack = f"{name} {TOOL_REGISTRY[name].description}".lower()
        if any(w in haystack for w in words):
            found.append(name)
    return found[:12]
