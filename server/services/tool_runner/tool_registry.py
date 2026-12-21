"""Luna tool registry.

Every tool has a JSON Schema for its input (tool_schemas.py). The agent loop
sends those schemas to the model for native tool calling and validates each
call against them before it runs.
"""
from dataclasses import dataclass, field
from enum import Enum

from server.services.tool_runner.tool_schemas import READ_ONLY_TOOLS, TOOL_SCHEMAS


class RiskLevel(str, Enum):
    SAFE = "safe"
    RISKY = "risky"
    DANGEROUS = "dangerous"


@dataclass
class ToolDef:
    name: str
    description: str
    risk: RiskLevel
    params: list[str] = field(default_factory=list)
    confirm_template: str = ""
    input_schema: dict = field(default_factory=dict)
    read_only: bool = False

    def __post_init__(self) -> None:
        if not self.input_schema:
            self.input_schema = TOOL_SCHEMAS.get(self.name) or {"type": "object", "properties": {}, "required": []}
        self.read_only = self.read_only or self.name in READ_ONLY_TOOLS


TOOL_REGISTRY: dict[str, ToolDef] = {
    "launch_app": ToolDef("launch_app", "Open an application on the current desktop platform", RiskLevel.SAFE, ["app"]),
    "close_app": ToolDef("close_app", "Close/quit a running application by name", RiskLevel.RISKY, ["app"], "Close {app}? Any unsaved work in it may be lost."),
    "open_website": ToolDef("open_website", "Open a website (Gmail, YouTube, a URL) in the browser, in a chosen browser profile so Chrome skips its profile picker, and check it loaded", RiskLevel.SAFE, ["site", "browser", "profile"]),
    "message_contact": ToolDef("message_contact", "Send a WhatsApp message to a contact or group by name, on this computer. Luna checks each step on screen (right chat open, text typed, message sent) and stops without sending if anything looks wrong", RiskLevel.RISKY, ["to", "text", "app"], "Send a WhatsApp message to {to}: “{text}”"),
    "open_chat": ToolDef("open_chat", "Open a WhatsApp chat by contact or group name on this computer and leave it on screen. Types nothing", RiskLevel.SAFE, ["to"]),
    "read_website": ToolDef("read_website", "Open a site in the user's own logged-in browser and read what's on it (screenshots + OCR, scrolling). For LinkedIn posts it returns each post's author, text and exact age, filtered by how recent. Read-only: never clicks, likes or posts", RiskLevel.SAFE, ["site", "query", "limit", "max_age_minutes"]),
    "luna_browser_open": ToolDef("luna_browser_open", "Open a page in Luna's own browser (runs out of sight, keeps its own logins) and read it: text, links and buttons, each with a ref. Use for sites the user logged in to there, like delivery orders. Doesn't touch the user's own browser or screen", RiskLevel.SAFE, ["url", "find"]),
    "luna_browser_read": ToolDef("luna_browser_read", "Read the page open in Luna's own browser again (after it changed, or to find something on it)", RiskLevel.SAFE, ["find"]),
    "luna_browser_click": ToolDef("luna_browser_click", "Click a link or button in Luna's own browser by its ref from the page", RiskLevel.RISKY, ["ref", "element"], "Click “{element}” in Luna's browser?"),
    "luna_browser_type": ToolDef("luna_browser_type", "Type into a field in Luna's own browser by its ref from the page", RiskLevel.RISKY, ["ref", "element", "text", "submit"], "Type “{text}” into {element} in Luna's browser?"),
    "luna_browser_login": ToolDef("luna_browser_login", "Open a site in a visible Luna browser window so the user can log in once; Luna's browser remembers the login after that", RiskLevel.SAFE, ["site"]),
    "brief_messages": ToolDef("brief_messages", "Who has messaged the user: unread WhatsApp chats (name, count, first line) and unread mail (sender, subject). Reads the lists only; opens nothing and marks nothing as read",
                              RiskLevel.SAFE, ["sources"]),
    "list_apps": ToolDef("list_apps", "List apps Luna can launch on this platform", RiskLevel.SAFE),
    "list_open_apps": ToolDef("list_open_apps", "List the apps open right now (with a visible window) and their window titles", RiskLevel.SAFE),
    "spotify_play": ToolDef("spotify_play", "Play music on Spotify", RiskLevel.SAFE, ["query"]),
    "spotify_pause": ToolDef("spotify_pause", "Pause Spotify playback", RiskLevel.SAFE),
    "spotify_next": ToolDef("spotify_next", "Skip to the next track", RiskLevel.SAFE),
    "spotify_prev": ToolDef("spotify_prev", "Go to the previous track", RiskLevel.SAFE),
    "spotify_queue": ToolDef("spotify_queue", "Add a song to the Spotify queue", RiskLevel.SAFE, ["query"]),
    "server_screen": ToolDef("server_screen", "Switch the dashboard on the server's own monitor: 'engine' is Luna's dashboard (her brain, knowledge, tools, agents, logs), 'infra' is the infra hub", RiskLevel.SAFE, ["screen"]),
    "switch_audio": ToolDef("switch_audio", "Switch the Windows default audio output device", RiskLevel.SAFE, ["device_name"]),
    "create_task": ToolDef("create_task", "Save a to-do or reminder the user asked for (never for steps of your own answer)", RiskLevel.SAFE, ["title", "due", "priority"]),
    "create_event": ToolDef("create_event", "Put a meeting or appointment on the user's calendar when they ask for it", RiskLevel.SAFE, ["title", "datetime", "duration"]),
    "browse_url": ToolDef("browse_url", "Open a URL in the system browser", RiskLevel.SAFE, ["url"]),
    "web_search": ToolDef("web_search", "Search the web via DuckDuckGo and return results", RiskLevel.SAFE, ["query"]),
    "use_skill": ToolDef("use_skill", "Web lookup with a specialised search: job postings, research papers, products to buy, local places, news, or official docs. Only for finding current information online, never for writing, designing or explaining", RiskLevel.SAFE, ["skill", "request"]),
    "web_research": ToolDef("web_research", "Search the web, fetch top readable sources, and return cited research context", RiskLevel.SAFE, ["query"]),
    "deep_research": ToolDef("deep_research", "Research a question in depth: plan several searches, read the sources, search again for gaps, and write a report citing every claim [n] with a reference list. Takes about a minute", RiskLevel.SAFE, ["question", "rounds"]),
    "analyze_data": ToolDef("analyze_data", "Compute exact answers from a table (CSV, Excel, JSON) attached in chat or in the workspace: summary stats, filter, group and aggregate (sum, mean, count…), sort, top-N, bar charts, correlations. Use it for any number from a spreadsheet instead of reading rows yourself", RiskLevel.SAFE, ["file", "operation", "sheet", "filters", "group_by", "aggregates", "columns", "sort_by", "descending", "x", "y", "agg", "limit"]),
    "start_recipe": ToolDef("start_recipe", "Cook something with the user: writes the recipe, saves it in their Recipes and puts it on their screen as a step-by-step card (ingredients to tick off, the current step, timers) that stays while they cook. Use whenever they ask for a recipe or how to cook, make or bake a dish. Then say the dish and what they need briefly and give step 1; don't write out the whole recipe", RiskLevel.SAFE, ["dish", "notes"]),
    "search_library": ToolDef("search_library", "Search the user's library: notes from the Notes app and the documents, PDFs, web pages and text they saved. Use for anything they wrote down or saved ('what did my notes say about…', 'check the manual', 'in my docs'), and cite the document you used. With no query, lists what's in it", RiskLevel.SAFE, ["query", "shelf"]),
    "reference_search": ToolDef("reference_search", "Look things up in Luna's offline reference collections: Wikipedia (every article's summary), WikiMed (medical), iFixit (repair guides), Wikibooks (textbooks, cookbook), Wikivoyage (travel), Cooking Q&A and Arch Wiki (Linux). Use for settled facts, how things work, how to fix or repair something, health and medicine, travel, cooking technique and Linux, before web_search; cite the article. Not for news, prices or anything recent", RiskLevel.SAFE, ["query", "collection"]),
    "save_to_library": ToolDef("save_to_library", "Keep something in the user's library so it can be searched later from any chat: a web link, some text, or the file attached in this chat (leave url and text out for that). Use when they say save, keep, add to my library/docs/reference", RiskLevel.SAFE, ["url", "text", "title", "shelf"]),
    "recipe_control": ToolDef("recipe_control", "While the user is cooking a recipe (see 'Cooking now'): move to the next step, go back, jump to a step, start or cancel a timer, or finish. Use for 'next', 'what's next', 'go back', 'step 4', 'set a timer', 'I'm done cooking'", RiskLevel.SAFE, ["action", "step", "minutes"]),
    "work_briefing": ToolDef("work_briefing", "One briefing across the user's tools: meetings coming up, overdue and due tasks, GitHub PRs waiting for their review and issues assigned to them, open Taiga tickets, unread Gmail, Slack messages to them, their Jira issues. Ranks what needs them first and says which tools aren't connected. Use for 'brief me', 'what's on my plate', 'what needs my attention'", RiskLevel.SAFE, ["sources", "hours"]),
    "dataset_search": ToolDef("dataset_search", "Search dataset portals and primary data publishers such as Kaggle, UCI, Hugging Face, data.gov, NOAA/NCEI, and World Bank", RiskLevel.SAFE, ["query"]),
    "web_fetch": ToolDef("web_fetch", "Fetch a URL and return readable text content", RiskLevel.SAFE, ["url"]),
    "web_download_file": ToolDef("web_download_file", "Download any HTTP(S) file into Luna's workspace with source metadata", RiskLevel.RISKY, ["url", "path"], "Download {url} to workspace file {path}?"),
    "browser_open": ToolDef("browser_open", "Open a URL in the browser through Luna's browser layer", RiskLevel.SAFE, ["url"]),
    "browser_read": ToolDef("browser_read", "Read a public webpage into clean text", RiskLevel.SAFE, ["url"]),
    "project_read_file": ToolDef("project_read_file", "Read a file from one of your code projects (read-only). Without a project, looks in the projects open in VS Code first", RiskLevel.SAFE, ["file", "project"]),
    "claude_code": ToolDef("claude_code", "Open Claude Code in a new terminal window in one of your code projects with a task (it asks you there before changing files). Without a project, uses the one open in VS Code", RiskLevel.RISKY, ["task", "project"], "Open Claude Code in a new terminal with this task: {task}"),
    "check_claude_code": ToolDef("check_claude_code", "Check on Claude Code in one of your projects: is it still running, plus a fresh screenshot of its terminal and the text on it", RiskLevel.SAFE, ["project"]),
    "workspace_read": ToolDef("workspace_read", "Read a file from Luna's controlled workspace", RiskLevel.SAFE, ["path"]),
    "workspace_write": ToolDef("workspace_write", "Write a file inside Luna's controlled workspace", RiskLevel.RISKY, ["path", "content"], "Write {path} in Luna's workspace?"),
    "workspace_read_base64": ToolDef("workspace_read_base64", "Read any binary file from Luna's controlled workspace as base64", RiskLevel.SAFE, ["path"]),
    "workspace_write_base64": ToolDef("workspace_write_base64", "Write any binary file type inside Luna's controlled workspace from base64", RiskLevel.RISKY, ["path", "content_base64"], "Write binary file {path} in Luna's workspace?"),
    "list_skills": ToolDef("list_skills", "List installed Luna skills", RiskLevel.SAFE),
    "save_skill": ToolDef("save_skill", "Save a workflow that just worked as a reusable skill, so you follow the same steps next time a request like it comes in. Use after finishing a multi-step task the user is likely to ask for again, or when the user says to remember how to do something", RiskLevel.RISKY, ["name", "description", "steps", "when_to_use", "keywords", "tools"], "Save a skill “{name}” that Luna will follow next time: {description}"),
    "search_conversation": ToolDef("search_conversation", "Search this whole conversation, including older turns no longer in view: earlier decisions, code you wrote, numbers the user gave", RiskLevel.SAFE, ["query"]),
    "search_past_conversations": ToolDef("search_past_conversations", "Search everything you remember about the user: saved memories (with how you know them), the journal of their days, and earlier conversations (not this one). For what was discussed or decided before, when they told you something, or a past chat about a topic", RiskLevel.SAFE, ["query"]),
    "create_agent_task": ToolDef("create_agent_task", "Create a persistent multi-step agent task", RiskLevel.SAFE, ["description"]),
    # ── System controls ──────────────────────────────────────────────────────────
    "get_volume":       ToolDef("get_volume", "Get current system volume level (0–100)", RiskLevel.SAFE),
    "set_volume":       ToolDef("set_volume", "Set system volume to a level 0–100", RiskLevel.SAFE, ["level"]),
    "mute_audio":       ToolDef("mute_audio", "Mute system audio output", RiskLevel.SAFE),
    "unmute_audio":     ToolDef("unmute_audio", "Unmute system audio output", RiskLevel.SAFE),
    "get_brightness":   ToolDef("get_brightness", "Get current display brightness (0–100)", RiskLevel.SAFE),
    "set_brightness":   ToolDef("set_brightness", "Set display brightness to a level 0–100", RiskLevel.SAFE, ["level"]),
    "lock_screen":      ToolDef("lock_screen", "Lock the workstation / screen immediately", RiskLevel.SAFE),
    "turn_off_display": ToolDef("turn_off_display", "Turn off the display without sleeping", RiskLevel.SAFE),
    "sleep_system":     ToolDef("sleep_system", "Put the computer to sleep / suspend", RiskLevel.RISKY, [], "Put the system to sleep?"),
    "get_clipboard":    ToolDef("get_clipboard", "Read current clipboard text content", RiskLevel.SAFE),
    "set_clipboard":    ToolDef("set_clipboard", "Write text to the system clipboard", RiskLevel.SAFE, ["text"]),
    "get_system_info":  ToolDef("get_system_info", "Get OS, RAM, battery and machine info", RiskLevel.SAFE),
    "save_memory":      ToolDef("save_memory", "Save something the user asks you to remember about them, with every detail they gave", RiskLevel.SAFE, ["fact"]),
    "forget_memory":    ToolDef("forget_memory", "Forget what you remember about a subject when the user asks you to", RiskLevel.SAFE, ["about"]),
    "daily_news":       ToolDef("daily_news", "Today's top news headlines with sources and links, optionally about one topic", RiskLevel.SAFE, ["topic"]),
    "room_where_is":    ToolDef("room_where_is", "Where the room camera last saw a thing (keys, glasses, a bag…), when, and what it's near. Use it for any 'where is my…' question", RiskLevel.SAFE, ["thing"]),
    "room_changes":     ToolDef("room_changes", "What changed in the room recently, from the camera: things that moved or went missing, what the user touched, camera moves", RiskLevel.SAFE, ["minutes"]),
    "room_inventory":   ToolDef("room_inventory", "Everything the room camera remembers in the room: what's in view now, what's usually there, and what was seen earlier and when. Use it for 'what's in my room' / 'list everything here'", RiskLevel.SAFE, []),
    "room_near":        ToolDef("room_near", "What the room camera remembers near a given thing (e.g. what's on or by the desk)", RiskLevel.SAFE, ["thing"]),
    "calculate":        ToolDef("calculate", "Work out arithmetic exactly. Use it for any calculation instead of doing math in your head", RiskLevel.SAFE, ["expression"]),
    # Money (double-entry ledger; ported from Budget Buddy). Writes are local and undoable with ledger_undo,
    # like create_task; amounts above budget_confirm_above ask the user first.
    "expenses_record":  ToolDef("expenses_record", "Record money the user spent on something, under one of their spending categories. Several things for one total: one call per thing", RiskLevel.SAFE, ["amount", "category", "item", "paid_from", "date", "note", "confirmed"]),
    "ledger_income":    ToolDef("ledger_income", "Record money the user received: salary, pension, interest, a gift", RiskLevel.SAFE, ["amount", "source", "into_account", "date", "note", "confirmed"]),
    "ledger_transfer":  ToolDef("ledger_transfer", "Move money between two of the user's own accounts: cash withdrawal, bank transfer, paying a credit card. Not for spending", RiskLevel.SAFE, ["amount", "from_account", "to_account", "date", "note", "confirmed"]),
    "ledger_undo":      ToolDef("ledger_undo", "Undo money entries by reversing them (the last one from the last day if no id is given)", RiskLevel.SAFE, ["entry_id", "entry_ids"]),
    "ledger_add_account": ToolDef("ledger_add_account", "Add a money account or a spending/income category, optionally with today's balance", RiskLevel.SAFE, ["name", "opening_balance"]),
    "ledger_opening_balance": ToolDef("ledger_opening_balance", "Set what is really in (or owed on) a money account today; posts the difference", RiskLevel.SAFE, ["account", "balance"]),
    "budget_set":       ToolDef("budget_set", "Set a monthly spending limit for a category ('groceries 8000 a month')", RiskLevel.SAFE, ["category", "monthly", "from_month"]),
    "budget_status":    ToolDef("budget_status", "How much of each category's monthly budget is used", RiskLevel.SAFE, ["month"]),
    "ledger_report":    ToolDef("ledger_report", "What the user spent per category and received per source in a month, and what was saved", RiskLevel.SAFE, ["month"]),
    "ledger_balances":  ToolDef("ledger_balances", "Balances of the user's money accounts (cash, banks, cards, loans)", RiskLevel.SAFE),
    "ledger_entries":   ToolDef("ledger_entries", "List recent money entries with their ids, by month or category", RiskLevel.SAFE, ["month", "category", "limit"]),
    "compare_store_prices": ToolDef("compare_store_prices", "Compare the current price of one product at Walmart, Costco, Target, Sam's Club and Safeway, from Google Shopping listings. Use it when the user asks where something is cheapest, wants prices compared across stores, or names these stores", RiskLevel.SAFE, ["product", "stores"]),
    # ── GitHub ──────────────────────────────────────────────────────────────────
    "github_list_repos": ToolDef("github_list_repos", "List your GitHub repositories sorted by last updated", RiskLevel.SAFE),
    "github_list_issues": ToolDef("github_list_issues", "List open issues in a GitHub repository", RiskLevel.SAFE, ["repo"]),
    "github_create_issue": ToolDef("github_create_issue", "Create a new GitHub issue", RiskLevel.RISKY, ["repo", "title", "body"], "Create GitHub issue '{title}' in {repo}?"),
    "github_comment": ToolDef("github_comment", "Post a comment on a GitHub issue or pull request", RiskLevel.RISKY, ["repo", "number", "body"], "Post comment on {repo}#{number}?"),
    "github_list_prs": ToolDef("github_list_prs", "List open pull requests in a GitHub repository", RiskLevel.SAFE, ["repo"]),
    "github_get_pr": ToolDef("github_get_pr", "Get details about a specific pull request", RiskLevel.SAFE, ["repo", "number"]),
    "github_summarize_user_pr": ToolDef("github_summarize_user_pr", "Find the latest pull request by a GitHub user in a repository and summarize changed files", RiskLevel.SAFE, ["repo", "user", "state"]),
    "github_create_pr": ToolDef("github_create_pr", "Open a GitHub pull request from an already-pushed branch", RiskLevel.RISKY, ["repo", "title", "head", "base", "body", "draft"], "Open GitHub PR '{title}' in {repo}?"),
    "slack_search_messages": ToolDef("slack_search_messages", "Search Slack messages using Slack Web API", RiskLevel.SAFE, ["query", "count"]),
    "slack_channel_history": ToolDef("slack_channel_history", "Read recent Slack messages from a channel", RiskLevel.SAFE, ["channel_id", "oldest", "limit"]),
    "jira_search_issues": ToolDef("jira_search_issues", "Search Jira issues with JQL", RiskLevel.SAFE, ["jql", "max_results"]),
    "jira_get_issue": ToolDef("jira_get_issue", "Read a Jira issue by key", RiskLevel.SAFE, ["issue_key"]),
    "taiga_search": ToolDef("taiga_search", "Search Taiga issues, stories and tasks by text", RiskLevel.SAFE, ["text", "project", "max_results"]),
    "taiga_get_item": ToolDef("taiga_get_item", "Read a Taiga issue, story or task by #ref, with recent comments", RiskLevel.SAFE, ["ref", "project"]),
    "taiga_comment": ToolDef("taiga_comment", "Post a comment on a Taiga issue, story or task", RiskLevel.RISKY, ["ref", "text", "project"], "Post a comment on Taiga #{ref}?"),
    "taiga_set_status": ToolDef("taiga_set_status", "Move a Taiga issue, story or task to another status", RiskLevel.RISKY, ["ref", "status", "project"], "Move Taiga {project}#{ref} to '{status}'?"),
    "taiga_create_issue": ToolDef("taiga_create_issue", "Create a Taiga issue", RiskLevel.RISKY, ["subject", "description", "project"], "Create Taiga issue '{subject}'?"),
    "enterprise_bugfix_workflow": ToolDef("enterprise_bugfix_workflow", "Gather Jira/GitHub/Slack context, run the coding agent, run tests, and open a draft PR", RiskLevel.RISKY, ["bug_query", "repo", "jira_key", "pr_number", "slack_query", "slack_channel", "test_command"], "Run enterprise bugfix workflow for '{bug_query}'?"),
    # Google Workspace / Microsoft 365
    "google_workspace": ToolDef("google_workspace", "Call Google Workspace services such as Gmail, Calendar, Drive, Docs, Sheets, Slides, Tasks, and People", RiskLevel.RISKY, ["service", "action", "args"], "Run Google Workspace action {service}.{action}?"),
    "microsoft_workspace": ToolDef("microsoft_workspace", "Call Microsoft 365 services through Microsoft Graph such as Outlook, Calendar, OneDrive, Excel, To Do, and Teams", RiskLevel.RISKY, ["service", "action", "args"], "Run Microsoft 365 action {service}.{action}?"),
    # ── Coding agent ─────────────────────────────────────────────────────────────
    "code_read_file":   ToolDef("code_read_file",   "Read a file from the coding workspace",                                RiskLevel.SAFE,      ["path"]),
    "code_edit_file":   ToolDef("code_edit_file",   "Replace an exact string in a coding workspace file (patch semantics)", RiskLevel.RISKY,     ["path", "old_string", "new_string"], "Edit {path} in coding workspace?"),
    "code_write_file":  ToolDef("code_write_file",  "Write or overwrite a file in the coding workspace",                    RiskLevel.RISKY,     ["path", "content"],  "Write workspace file {path}?"),
    "code_list_files":  ToolDef("code_list_files",  "List files in a coding workspace directory",                           RiskLevel.SAFE,      ["path"]),
    "code_search":      ToolDef("code_search",      "Search for a text/regex pattern across coding workspace files",        RiskLevel.SAFE,      ["pattern", "path"]),
    "code_delete_file": ToolDef("code_delete_file", "Permanently delete a file from the coding workspace",                  RiskLevel.RISKY,     ["path"],             "Delete workspace file {path}?"),
    "code_rename_file": ToolDef("code_rename_file", "Move or rename a file within the coding workspace",                    RiskLevel.RISKY,     ["old_path", "new_path"], "Rename {old_path} → {new_path}?"),
    "code_web_search":  ToolDef("code_web_search",  "Search the web for docs, answers, or packages from within the coding agent", RiskLevel.SAFE, ["query"]),
    "code_web_fetch":   ToolDef("code_web_fetch",   "Fetch a URL and return readable text from within the coding agent",   RiskLevel.SAFE,      ["url"]),
    "code_run_shell":   ToolDef("code_run_shell",   "Run a shell command inside the coding workspace (needs approval)",     RiskLevel.DANGEROUS, ["command"],          "Run shell command: {command}?"),
}


def get_tool(name: str) -> ToolDef | None:
    return TOOL_REGISTRY.get(name)


def model_tool_spec(name: str) -> dict | None:
    """The tool in the function-calling format Ollama and OpenAI-style APIs take."""
    tool = get_tool(name)
    if tool is None:
        return None
    return {"type": "function", "function": {
        "name": tool.name, "description": tool.description, "parameters": tool.input_schema,
    }}


_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}


def _coerce(value, schema: dict):
    """Small models send "60" for 60 and "true" for true; accept those."""
    kind = schema.get("type")
    if isinstance(value, str):
        text = value.strip()
        if kind == "integer" and text.lstrip("-").isdigit():
            return int(text)
        if kind == "number":
            try:
                return float(text)
            except ValueError:
                return value
        if kind == "boolean" and text.lower() in _TRUE | _FALSE:
            return text.lower() in _TRUE
        if kind == "array":
            if text.startswith("["):
                import json
                try:
                    return json.loads(text)
                except ValueError:
                    return value
            return [part.strip() for part in text.split(",") if part.strip()]
        if kind == "object" and text.startswith("{"):
            import json
            try:
                return json.loads(text)
            except ValueError:
                return value
    if kind == "integer" and isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def validate_tool_args(name: str, args) -> tuple[dict, str | None]:
    """Check a call against the tool's schema. Returns (clean_args, error_or_None).

    Unknown keys are dropped and empty optional values removed rather than
    rejected; wrong types and missing required fields are errors the model sees.
    """
    import jsonschema

    tool = get_tool(name)
    if tool is None:
        return {}, f"unknown tool '{name}'"
    if not isinstance(args, dict):
        return {}, "arguments must be a JSON object"
    props = tool.input_schema.get("properties", {})
    required = set(tool.input_schema.get("required", []))
    clean = {}
    for key, value in args.items():
        if key not in props:
            continue
        if key not in required and (value is None or value == ""):
            continue
        clean[key] = _coerce(value, props[key])
    try:
        jsonschema.validate(clean, tool.input_schema)
    except jsonschema.ValidationError as e:
        where = ".".join(str(p) for p in e.absolute_path)
        return clean, f"invalid arguments{f' for {where}' if where else ''}: {e.message}"
    return clean, None


def get_tool_rules_for_prompt() -> str:
    """How to use tools when the model calls them natively (schemas travel separately)."""
    return "\n".join([
        "## Tools",
        "You have tools (native function calling) for things you can't do from your own knowledge.",
        "- Answer directly, without tools, whenever your own knowledge is enough: explanations, writing, "
        "advice, code, math, ideas. Never refuse because \"there's no tool\" for something you can just answer.",
        "- Health, repairs, travel and Linux: check reference_search (offline encyclopedias and guides) before "
        "answering from memory, and name the article you used. Also use it for facts you aren't sure of. Use web_search for "
        "news, prices, recent events, or when the references don't cover it.",
        "- Things the user wrote down or saved (notes, documents, manuals, saved pages) are in their library: "
        "use the 'From your library' passages when given, or call search_library, and name the document you used.",
        "- A recipe, or how to cook, make or bake a dish: call start_recipe. It finds a tested recipe from a recipe "
        "site and puts it on their screen to cook step by step; don't write the recipe out yourself.",
        "- Call a tool when the request needs live or current data, the user's accounts, this computer, or saving "
        "something. Then do it; never describe an action instead of doing it.",
        "- Code, schemas, designs and drafts go in your reply as text. Write a file only when the user asks you to "
        "save or create a file.",
        "- Don't search the web for general knowledge you already have (how things work, design patterns, "
        "standard libraries). Search for current events, prices, specific pages, or things you don't know.",
        "- Never say something is done (saved, sent, opened, closed, scheduled) unless a tool result says it happened.",
        "- Call several tools in one step when they don't depend on each other; they run in parallel. "
        "You see every result before you answer, and you can keep calling tools until the job is done.",
        "- Never answer from memory about the current state of this computer or the user's accounts "
        "(volume, brightness, files, mail, repos): call the tool each time.",
        "- After the results, answer briefly but say what happened: what you found, and what was saved or changed "
        "with its exact day and time as the tool reported it. Only use links that appear in tool results.",
        "- Dates and times in tool arguments are the user's local time, format YYYY-MM-DDTHH:MM.",
        "- Never use a tool for today's date, the day of the week, or the local time: read them from 'Right now'.",
        "- For lookups, use use_skill with a skill id from the Skills section when one fits; otherwise web_search.",
        "- Deep research runs only when the user types /research <topic>.",
        "- If a tool you need is not loaded, call tool_search to load it.",
        "- When the user refers to something earlier in this chat that isn't in view (a decision, a number, code "
        "you wrote), call search_conversation instead of guessing. Stay consistent with what was decided.",
        "- If a tool fails, say what failed. Don't retry the same call with the same arguments.",
    ])


def get_tools_for_prompt() -> str:
    """Return a compact tool list for inclusion in Luna's system prompt."""
    lines = [
        "## Tool calling — MANDATORY rules",
        "",
        "To call a tool, emit this JSON anywhere in your reply (the parser extracts it):",
        '  {"tool_call": {"tool": "<name>", "args": {<key:value>}, "speak": "<one-line confirmation>"}}',
        "",
        "RULES — you MUST call a tool (not just describe it) when:",
        "  - User asks to SEARCH the web, find current info, news, or prices → web_search",
        "  - NEVER call web_research yourself — deep research only runs when the user types /research <topic> or says 'deep research on <topic>'",
        "  - A request matches one of the lookup skills listed under Skills (e.g. finding postings, papers, products, places) "
        "→ use_skill with that skill's id and the user's request; for anything else that needs the web → web_search",
        "  - NEVER search the web for today's date, day of the week, or the local time — read them from the 'Right now' section",
        "  - User asks for a DATASET, data file, or training data → dataset_search",
        "  - User asks to CREATE or SAVE a file in the workspace → workspace_write",
        "  - User asks to READ a file from the workspace → workspace_read",
        "  - User asks about a file in one of their code projects (e.g. the chat.py open in VS Code) → project_read_file",
        "  - User asks to have Claude Code do something, or wants a coding task done in one of their projects → claude_code",
        "  - User asks how Claude Code is doing, whether it finished, or what it shows → check_claude_code",
        "  - User asks to check/read/fetch/search mail, mails, email, emails, inbox, messages, or anything in Gmail → google_workspace",
        "  - User asks about GitHub repos, PRs, pull requests, issues, commits, changed files, or what a user updated in a PR → github_* tools",
        "  - User says 'my repo' or 'my Luna repo' with a GitHub/PR/issue question → use github_default_repo or the local GitHub origin, not web_search",
        "  - User asks about calendar, Drive, Docs, Sheets, Slides, Tasks, or any Google service → google_workspace",
        "  - User asks about Outlook, OneDrive, Teams, Excel, To Do, or any Microsoft service → microsoft_workspace",
        "  - User asks to SWITCH audio device → switch_audio",
        "  - User asks to CLOSE, QUIT, or KILL a running app → close_app (never claim it's closed without calling this)",
        "  - User asks which apps/windows are OPEN or RUNNING right now → list_open_apps (never guess)",
        "  - User asks WHO messaged/emailed them, for new/unread messages, or to be caught up → brief_messages",
        "  - User asks to TEXT / MESSAGE / WhatsApp someone ('open whatsapp and text Priya I'm late') → message_contact "
        "with to = their name and text = only the message itself. Don't just launch WhatsApp",
        "  - User asks to OPEN someone's chat ('open Meera's chat') → open_chat, not launch_app",
        "  - User asks to FIND / READ / LIST things on a site they're logged into ('find 10 internship posts on LinkedIn from the last 20 minutes') → read_website, then answer only from what it returns",
        "  - User asks to OPEN Gmail/YouTube/a website in the browser, or to use a browser/Chrome PROFILE → open_website "
        "(not google_workspace, which reads mail through the API)",
        "  - launch_app failed to find an app → the result lists close names; retry launch_app with one of them, don't web_search",
        "  - User asks to CREATE a task or calendar event → create_task / create_event",
        "  - User says they SPENT, PAID or BOUGHT something → expenses_record; got PAID / received money → ledger_income; "
        "asks what they spent, how much budget is left, or their balances → ledger_report / budget_status / ledger_balances",
        "",
        "DO NOT describe what you would do — DO IT by emitting the tool_call JSON.",
        "DO NOT say 'Sure, checking your Gmail' without also emitting the tool_call JSON.",
        "If the user says a vague follow-up like 'do it now', 'go ahead', 'try again', or 'yes' after you already "
        "described an action — that means: actually run that SAME action now via its tool_call/bracket command. "
        "Never respond with 'I'm trying to...' or 'please wait while I...' as filler text with no tool_call attached — "
        "that is a lie. Either call the tool for real, or say plainly that you can't and why.",
        "",
        "Examples:",
        '  User: "search for latest AI news"',
        '  → {"tool_call": {"tool": "web_search", "args": {"query": "latest AI news 2025"}, "speak": "Searching now."}}',
        "",
        '  User: "save a CSV with employee data"',
        '  → {"tool_call": {"tool": "workspace_write", "args": {"path": "employees.csv", "content": "id,name,role\\n1,Jane,Engineer"}, "speak": "Saved employees.csv."}}',
        "",
        '  User: "check my Gmail" / "check my mails" / "get my emails" / "get me most recent 5 mail"',
        '  → {"tool_call": {"tool": "google_workspace", "args": {"service": "gmail", "action": "search_messages", "args": {"q": "", "maxResults": 5}}, "speak": "Fetching your recent emails."}}',
        "",
        '  User: "find a climate dataset"',
        '  → {"tool_call": {"tool": "dataset_search", "args": {"query": "global climate temperature dataset"}, "speak": "Searching dataset portals."}}',
        "",
        '  User: "what did alice update in her PR in my repo"',
        '  → {"tool_call": {"tool": "github_summarize_user_pr", "args": {"repo": "", "user": "alice", "state": "all"}, "speak": "Checking GitHub PRs."}}',
        "",
        "Available tools:",
    ]
    for name, tool in TOOL_REGISTRY.items():
        params = ", ".join(tool.params) if tool.params else "-"
        lines.append(f"  {name}({params}) — {tool.description}")
    lines.append("")
    lines.append("Bracket tags (for map, Spotify, launches, simple URL): use as instructed in the behavior section.")
    lines.append("Google Workspace service/action pairs: gmail/search_messages, gmail/send_message, calendar/list_events, calendar/create_event, drive/search_files, sheets/get_values, docs/create_document.")
    lines.append("Microsoft Workspace service/action pairs: mail/search_messages, calendar/list_events, drive/search_files, excel/get_values, todo/list_tasks.")
    lines.append("Enterprise workflow: enterprise_bugfix_workflow can gather Jira/GitHub/Slack context, edit code, run tests, and open a draft PR after confirmation.")
    return "\n".join(lines)
