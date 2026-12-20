"""JSON Schemas for Luna's tools.

Each tool's input is a JSON Schema object, the same shape Claude Code, the
Anthropic/OpenAI APIs and Ollama use for native tool calling. The registry
attaches these to its ToolDefs; the agent loop sends them to the model and
validates every call against them before running it.
"""
from __future__ import annotations


def _s(description: str, **extra) -> dict:
    return {"type": "string", "description": description, **extra}


def _i(description: str, **extra) -> dict:
    return {"type": "integer", "description": description, **extra}


def _b(description: str) -> dict:
    return {"type": "boolean", "description": description}


def _num(description: str, **extra) -> dict:
    return {"type": "number", "description": description, **extra}


def _obj(properties: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties or {}, "required": list(required)}


_DAY = "Local date, format YYYY-MM-DD"
_LOCAL_DT = "Local date and time, format YYYY-MM-DDTHH:MM (e.g. 2026-09-23T18:00)"
_REPO = "GitHub repo as owner/name. Empty string uses the user's default repo"
_PATH = "Path relative to the workspace root"

TOOL_SCHEMAS: dict[str, dict] = {
    # Apps and media
    "launch_app": _obj({"app": _s("App name, e.g. 'spotify', 'vs code', 'chrome'")}, ("app",)),
    "close_app": _obj({"app": _s("Name of the running app to close")}, ("app",)),
    "list_apps": _obj(),
    "brief_messages": {"type": "object", "properties": {"sources": {"type": "array", "items": {"type": "string", "enum": ["whatsapp", "gmail", "outlook"]}, "description": "Which to check. Omit for all"}}, "required": []},
    "read_website": {"type": "object", "properties": {
        "site": _s("linkedin, youtube, github, reddit, amazon, x, gmail, or a URL"),
        "query": _s("What to search for on the site, e.g. internship. Empty: the site's home page"),
        "limit": {"type": "integer", "description": "How many posts/items the user wants (default 10)"},
        "max_age_minutes": {"type": "integer", "description": "Only items at most this old, in minutes: 'within 20 mins' = 20, 'last 2 hours' = 120, 'today' = 1440. Omit if not asked"},
        "browser": _s("chrome (default), edge, brave"),
        "profile": _s("Browser profile if the user named one")},
        "required": ["site"]},
    "message_contact": _obj({"to": _s("Contact or group name exactly as the user said it, e.g. Priya, Mom, Alexandra Morgan"),
                             "text": _s("Only the message to send, written as the user would send it (first person). "
                                        "For 'tell mom I reached' that is 'I reached'"),
                             "app": _s("Messaging app. Only whatsapp for now")}, ("to", "text")),
    "open_chat": _obj({"to": _s("Contact or group name exactly as the user said it")}, ("to",)),
    # Luna's own browser (luna_browser.py): its own saved logins, runs out of sight.
    "luna_browser_open": _obj({"url": _s("Page to open, e.g. doordash.com/orders or https://www.ubereats.com/orders"),
                               "find": _s("Optional: only show the parts of the page mentioning this, e.g. 'order status'")},
                              ("url",)),
    "luna_browser_read": _obj({"find": _s("Optional: only show the parts of the page mentioning this")}),
    "luna_browser_click": _obj({"ref": _s("The element's ref from the page, e.g. e42"),
                                "element": _s("What it is, in words, e.g. 'Orders link'")}, ("ref", "element")),
    "luna_browser_type": _obj({"ref": _s("The input's ref from the page, e.g. e17"),
                               "element": _s("What it is, in words, e.g. 'search box'"),
                               "text": _s("Text to type"),
                               "submit": _b("Press Enter afterwards")}, ("ref", "element", "text")),
    "luna_browser_login": _obj({"site": _s("Site to log in to, e.g. doordash.com")}, ("site",)),
    "open_website": _obj({"site": _s("Site name (gmail, youtube, calendar) or a URL"),
                          "browser": _s("chrome, edge, firefox or brave. Empty: Chrome"),
                          "profile": _s("Browser profile: its name, account name or email domain, e.g. Work, acme. "
                                        "Empty: the user's usual profile")}, ("site",)),
    "list_open_apps": _obj(),
    "spotify_play": _obj({"query": _s("Song, artist, album or playlist. Empty resumes playback")}),
    "spotify_pause": _obj(),
    "spotify_next": _obj(),
    "spotify_prev": _obj(),
    "spotify_queue": _obj({"query": _s("Song to add to the queue")}, ("query",)),
    "server_screen": _obj({"screen": _s("'engine' or 'infra'")}, ("screen",)),
    "switch_audio": _obj({"device_name": _s("Output device, e.g. 'bathroom', 'headphones', 'realtek'")}, ("device_name",)),
    # Tasks and calendar
    "create_task": _obj({
        "title": _s("Short task title"),
        "due": _s(f"When it is due. {_LOCAL_DT}. Omit when no time was given"),
        "priority": _s("Priority", enum=["low", "medium", "high"]),
    }, ("title",)),
    "create_event": _obj({
        "title": _s("Short event title"),
        "datetime": _s(f"Start time. {_LOCAL_DT}"),
        "duration": _i("Length in minutes", minimum=1, maximum=1440),
    }, ("title", "datetime")),
    # Web
    "browse_url": _obj({"url": _s("http(s) URL to open in the browser")}, ("url",)),
    "web_search": _obj({"query": _s("Search query")}, ("query",)),
    "use_skill": _obj({
        "skill": _s("Skill id from the Skills section, e.g. 'job-search', 'paper-search', 'product-search'"),
        "request": _s("The user's request in their own words"),
    }, ("skill", "request")),
    "web_research": _obj({"query": _s("Research topic")}, ("query",)),
    "deep_research": _obj({"question": _s("The research question, in full"),
                           "rounds": _i("Search rounds, 1-3 (default 2: plan, then fill gaps)")}, ("question",)),
    "dataset_search": _obj({"query": _s("What data is needed")}, ("query",)),
    "start_recipe": _obj({"dish": _s("What to cook, in the user's words, e.g. 'butter chicken' or 'vegan brownies'"),
                          "notes": _s("Anything that changes the recipe: servings, diet, what they have or lack, equipment")}, ("dish",)),
    "search_library": _obj({"query": _s("What to look for, in plain words; leave empty to list what's in the library"),
                            "shelf": _s("Only this shelf: Notes, Documents, Web pages, Reference, or one the user made")}, ()),
    "reference_search": _obj({"query": _s("What to look up, in plain words (a topic or question)"),
                              "collection": _s("Optional: wikipedia, medical, repair, textbooks, travel, cooking, linux, computers, dictionary or code")}, ("query",)),
    "save_to_library": _obj({"url": _s("A web page or PDF link to keep"),
                             "text": _s("Text to keep, exactly as the user gave it"),
                             "title": _s("A short title"),
                             "shelf": _s("Shelf to put it on, e.g. Reference; a new name makes a new shelf")}, ()),
    "recipe_control": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["next", "back", "goto", "repeat", "timer", "cancel_timer", "finish"],
                   "description": "What to do with the recipe being cooked"},
        "step": _i("For goto: the step number, from 1"),
        "minutes": _i("For timer: minutes; leave out to use the current step's own time")}, "required": ["action"]},
    "work_briefing": {"type": "object", "properties": {
        "sources": {"type": "array", "items": {"type": "string", "enum": ["calendar", "tasks", "github", "taiga", "gmail", "slack", "jira"]},
                    "description": "Leave this out for a normal briefing: it then covers every tool. Only set it when the user names specific tools, e.g. only GitHub"},
        "hours": _i("How far ahead to look for meetings and due tasks, in hours (default 24)")}, "required": []},
    "analyze_data": {"type": "object", "properties": {
        "file": _s("A CSV/Excel/JSON file attached in this chat (its name) or a workspace path. Empty: the table attached most recently"),
        "operation": _s("summary: columns, types, stats, first rows. query: filter/group/aggregate/sort rows. "
                        "chart: text bar chart of y by x. correlate: which numeric columns move together",
                        enum=["summary", "query", "chart", "correlate"]),
        "sheet": _s("Excel sheet name. Empty: the first sheet with data"),
        "filters": {"type": "array", "description": "Keep only rows matching all of these",
                    "items": {"type": "object", "properties": {
                        "column": _s("Column name"),
                        "op": _s("Comparison", enum=["=", "!=", ">", ">=", "<", "<=", "contains", "not_contains",
                                                      "in", "empty", "not_empty"]),
                        "value": _s("Value to compare with; for 'in', comma-separated values")},
                        "required": ["column"]}},
        "group_by": {"type": "array", "items": {"type": "string"}, "description": "Columns to group by (query)"},
        "aggregates": {"type": "array", "description": "What to compute per group, or over all rows if no group_by",
                       "items": {"type": "object", "properties": {
                           "func": _s("Function", enum=["count", "sum", "mean", "median", "min", "max", "distinct"]),
                           "column": _s("Column (not needed for count)")}, "required": ["func"]}},
        "columns": {"type": "array", "items": {"type": "string"},
                    "description": "query without aggregates: columns to show. correlate: columns to compare"},
        "sort_by": _s("Column to sort by: a source column or an aggregate like 'sum of revenue'"),
        "descending": _b("Largest first (default for aggregates)"),
        "x": _s("chart: column for the bars (category, month…)"),
        "y": _s("chart: numeric column to total. Empty: count rows"),
        "agg": _s("chart: how to combine y", enum=["sum", "mean", "median", "min", "max", "count"]),
        "limit": _i("Most rows/groups/bars to show (default 20, max 200)")},
        "required": []},
    "web_fetch": _obj({"url": _s("http(s) URL to read")}, ("url",)),
    "web_download_file": _obj({"url": _s("http(s) URL of the file"), "path": _s(f"Where to save it. {_PATH}")}, ("url", "path")),
    "browser_open": _obj({"url": _s("http(s) URL")}, ("url",)),
    "browser_read": _obj({"url": _s("http(s) URL of a public page")}, ("url",)),
    # Workspace files
    "project_read_file": _obj({"file": _s("File name or path inside the project, e.g. chat.py or src/app.py"),
                               "project": _s("Project folder name, e.g. mem-lm. Empty: the projects open in VS Code")}, ("file",)),
    "claude_code": _obj({"task": _s("What Claude Code should do, written as a full instruction"),
                         "project": _s("Project folder name, e.g. mem-lm. Empty: the project open in VS Code")}, ("task",)),
    "check_claude_code": _obj({"project": _s("Project folder name. Empty: the project open in VS Code")}),
    "workspace_read": _obj({"path": _s(_PATH)}, ("path",)),
    "workspace_write": _obj({"path": _s(_PATH), "content": _s("Full file content")}, ("path", "content")),
    "workspace_read_base64": _obj({"path": _s(_PATH)}, ("path",)),
    "workspace_write_base64": _obj({"path": _s(_PATH), "content_base64": _s("File bytes, base64-encoded")}, ("path", "content_base64")),
    "list_skills": _obj(),
    "search_conversation": _obj({
        "query": _s("Keywords to find in this conversation: names, topics, numbers, e.g. 'base62 encoder alphabet'"),
    }, ("query",)),
    "save_skill": _obj({
        "name": _s("Short name, e.g. 'Book a padel court'"),
        "description": _s("One sentence: what the skill does"),
        "steps": {"type": "array", "items": {"type": "string"}, "minItems": 2,
                  "description": "The concrete steps that worked, in order, including which tool to call and with what"},
        "when_to_use": _s("What requests this skill is for (optional)"),
        "keywords": {"type": "array", "items": {"type": "string"},
                     "description": "Words that mean a request is for this skill (optional)"},
        "tools": {"type": "array", "items": {"type": "string"}, "description": "Tool names the steps use (optional)"},
    }, ("name", "description", "steps")),
    "search_past_conversations": _obj({
        "query": _s("Keywords to find in memories, the journal and earlier conversations: names, topics, decisions, "
                    "e.g. 'apartment lease Porto'"),
        "days": {"type": "integer", "description": "Only search the last N days (optional)"},
    }, ("query",)),
    "create_agent_task": _obj({"description": _s("What the long-running task should achieve")}, ("description",)),
    # System controls
    "get_volume": _obj(),
    "set_volume": _obj({"level": _i("Volume 0-100", minimum=0, maximum=100)}, ("level",)),
    "mute_audio": _obj(),
    "unmute_audio": _obj(),
    "get_brightness": _obj(),
    "set_brightness": _obj({"level": _i("Brightness 0-100", minimum=0, maximum=100)}, ("level",)),
    "lock_screen": _obj(),
    "turn_off_display": _obj(),
    "sleep_system": _obj(),
    "get_clipboard": _obj(),
    "set_clipboard": _obj({"text": _s("Text to copy")}, ("text",)),
    "get_system_info": _obj(),
    "save_memory": _obj({
        "fact": _s("One standalone sentence about the user with every detail they gave, "
                   "e.g. \"User's dog Quillon is a 3-year-old border collie\""),
        "category": _s("personal, preference, relationship, event, goal or health", enum=[
            "personal", "preference", "relationship", "event", "goal", "health"]),
    }, ("fact",)),
    "forget_memory": _obj({"about": _s("The subject to forget, e.g. \"my dog\" or \"my old job\"")}, ("about",)),
    "daily_news": _obj({
        "topic": _s("Only headlines about this, e.g. \"technology\" or \"India\". Empty for the top stories"),
        "limit": _i("How many headlines, 1-20 (default 8)", minimum=1, maximum=20),
    }),
    "calculate": _obj({"expression": _s("Arithmetic expression, e.g. 17*23 or (1200*0.15)+40")}, ("expression",)),
    # Money: Luna's double-entry ledger (services/ledger_tools.py, ported from Budget Buddy)
    "expenses_record": _obj({
        "amount": _num("How much was spent, in the user's currency", exclusiveMinimum=0),
        "category": _s("An existing spending category, e.g. Groceries (the part after 'Expenses:')"),
        "item": _s("What was bought, in a few plain words: 'milk', 'petrol'"),
        "paid_from": _s("Account the money came from, e.g. 'Assets:HDFC Savings'. Omit for the usual account"),
        "date": _s(f"Day it was spent. {_DAY}. Omit for today"),
        "note": _s("Short note"),
        "confirmed": _b("true only after the user said yes to a large amount"),
    }, ("amount", "category")),
    "ledger_income": _obj({
        "amount": _num("How much came in", exclusiveMinimum=0),
        "source": _s("Income account, e.g. 'Income:Salary', 'Income:Interest', 'Income:Other'"),
        "into_account": _s("Account it landed in. Omit for the usual account"),
        "date": _s(f"{_DAY}. Omit for today"), "note": _s("Short note"),
        "confirmed": _b("true only after the user said yes to a large amount"),
    }, ("amount", "source")),
    "ledger_transfer": _obj({
        "amount": _num("How much moved", exclusiveMinimum=0),
        "from_account": _s("Full account name money left, e.g. 'Assets:HDFC Savings'"),
        "to_account": _s("Full account name it went to, e.g. 'Assets:Cash' or 'Liabilities:HDFC Credit Card'"),
        "date": _s(f"{_DAY}. Omit for today"), "note": _s("Short note"),
        "confirmed": _b("true only after the user said yes to a large amount"),
    }, ("amount", "from_account", "to_account")),
    "ledger_undo": _obj({
        "entry_id": _i("Entry to undo. Omit to undo the last entry from the last day"),
        "entry_ids": {"type": "array", "items": {"type": "integer"}, "description": "Several entries to undo"},
    }),
    "ledger_add_account": _obj({
        "name": _s("Full name with its type: 'Assets:HDFC Savings', 'Liabilities:Credit Card', 'Income:Rent', "
                   "'Expenses:School Fees'"),
        "opening_balance": _num("For a bank, cash, wallet, card or loan account: what is in it (or owed) today"),
    }, ("name",)),
    "ledger_opening_balance": _obj({
        "account": _s("Money account, e.g. 'Assets:HDFC Savings'"),
        "balance": _num("What is really in it (or owed on it) today"),
    }, ("account", "balance")),
    "budget_set": _obj({
        "category": _s("Spending category, e.g. Groceries"),
        "monthly": _num("Monthly limit. 0 removes the budget from that month on", minimum=0),
        "from_month": _s("First month it applies, YYYY-MM. Omit for this month"),
    }, ("category", "monthly")),
    "budget_status": _obj({"month": _s("YYYY-MM. Omit for this month")}),
    "ledger_report": _obj({"month": _s("YYYY-MM. Omit for this month")}),
    "ledger_balances": _obj(),
    "ledger_entries": _obj({
        "month": _s("Only this month, YYYY-MM"),
        "category": _s("Only this spending category"),
        "limit": _i("How many, newest first (default 20, at most 50)", minimum=1, maximum=50),
    }),
    "room_where_is": _obj({"thing": _s("The thing to find, e.g. keys, glasses, black bag")}, ("thing",)),
    "room_inventory": _obj({}),
    "room_changes": _obj({"minutes": _i("How far back to look, in minutes (default 120)")}),
    "room_near": _obj({"thing": _s("A thing in the room, e.g. desk, lamp")}, ("thing",)),
    "compare_store_prices": _obj({
        "product": _s("The one product to price, as specific as the user was: brand, size, count "
                      "(e.g. 'Tide Pods 81 count', 'Kirkland paper towels 12 rolls')"),
        "stores": {"type": "array", "items": {"type": "string"},
                   "description": "Only these stores, if the user named some: Walmart, Costco, Target, Sam's Club, Safeway. "
                                  "Leave out to compare all five"},
    }, ("product",)),
    # GitHub
    "github_list_repos": _obj(),
    "github_list_issues": _obj({"repo": _s(_REPO)}),
    "github_create_issue": _obj({
        "repo": _s(_REPO), "title": _s("Issue title"), "body": _s("Issue body (Markdown)"),
        "labels": {"type": "array", "items": {"type": "string"}, "description": "Label names"},
    }, ("title",)),
    "github_comment": _obj({"repo": _s(_REPO), "number": _i("Issue or PR number"), "body": _s("Comment (Markdown)")}, ("number", "body")),
    "github_list_prs": _obj({"repo": _s(_REPO)}),
    "github_get_pr": _obj({"repo": _s(_REPO), "number": _i("PR number")}, ("number",)),
    "github_summarize_user_pr": _obj({
        "repo": _s(_REPO), "user": _s("GitHub username"),
        "state": _s("Which PRs to consider", enum=["open", "closed", "all"]),
    }, ("user",)),
    "github_create_pr": _obj({
        "repo": _s(_REPO), "title": _s("PR title"), "head": _s("Branch with the changes (already pushed)"),
        "base": _s("Branch to merge into, usually main"), "body": _s("PR description (Markdown)"),
        "draft": _b("Open as a draft"),
    }, ("title", "head")),
    # Slack and Jira
    "slack_search_messages": _obj({"query": _s("Slack search query"), "count": _i("Max results", minimum=1, maximum=50)}, ("query",)),
    "slack_channel_history": _obj({
        "channel_id": _s("Slack channel id, e.g. C0123456"),
        "oldest": {"type": "number", "description": "Only messages after this Unix timestamp"},
        "limit": _i("Max messages", minimum=1, maximum=200),
    }, ("channel_id",)),
    "jira_search_issues": _obj({"jql": _s("JQL query"), "max_results": _i("Max issues", minimum=1, maximum=50)}, ("jql",)),
    "jira_get_issue": _obj({"issue_key": _s("Issue key, e.g. PROJ-123")}, ("issue_key",)),
    "taiga_search": _obj({
        "text": _s("Words to search for"), "project": _s("Taiga project slug; empty for the default; luna-self-health for problems Luna found in herself"),
        "max_results": _i("Max items", minimum=1, maximum=25),
    }, ("text",)),
    "taiga_get_item": _obj({"ref": _s("Reference like #12 or project-slug#12"), "project": _s("Taiga project slug")}, ("ref",)),
    "taiga_comment": _obj({"ref": _s("Reference like #12"), "text": _s("Comment (Markdown)"), "project": _s("Taiga project slug")}, ("ref", "text")),
    "taiga_set_status": _obj({"ref": _s("Reference like #12"), "status": _s("Status name, e.g. In progress, Closed. In luna-self-health (Luna's own problems): Approved deploys a fix that is Fix ready; Won't fix discards it; Ready for fix sends it to Claude Code again"), "project": _s("Taiga project slug; luna-self-health for Luna's own problems ('self-health #3')")}, ("ref", "status")),
    "taiga_create_issue": _obj({"subject": _s("Issue title"), "description": _s("Details (Markdown)"), "project": _s("Taiga project slug")}, ("subject",)),
    "enterprise_bugfix_workflow": _obj({
        "bug_query": _s("The bug to fix, in the user's words"), "repo": _s(_REPO),
        "jira_key": _s("Related Jira issue key"), "taiga_ref": _s("Related Taiga reference, e.g. #12"),
        "pr_number": _i("Related PR number"),
        "slack_query": _s("Slack search for the discussion"), "slack_channel": _s("Slack channel id"),
        "test_command": _s("Command that runs the tests"),
    }, ("bug_query",)),
    # Google / Microsoft
    "google_workspace": _obj({
        "service": _s("Google service", enum=["gmail", "calendar", "drive", "docs", "sheets", "slides", "tasks", "people"]),
        "action": _s("Action, e.g. search_messages, send_message, list_events, create_event, search_files, get_values, create_document"),
        "args": {"type": "object", "description": "Arguments for the action, e.g. {\"q\": \"is:unread\", \"maxResults\": 5}"},
    }, ("service", "action")),
    "microsoft_workspace": _obj({
        "service": _s("Microsoft 365 service", enum=["mail", "calendar", "drive", "excel", "todo", "teams"]),
        "action": _s("Action, e.g. search_messages, list_events, search_files, get_values, list_tasks"),
        "args": {"type": "object", "description": "Arguments for the action"},
    }, ("service", "action")),
    # Coding workspace
    "code_read_file": _obj({"path": _s(_PATH)}, ("path",)),
    "code_edit_file": _obj({
        "path": _s(_PATH), "old_string": _s("Exact text to replace (must be unique in the file)"),
        "new_string": _s("Replacement text"),
    }, ("path", "old_string", "new_string")),
    "code_write_file": _obj({"path": _s(_PATH), "content": _s("Full file content")}, ("path", "content")),
    "code_list_files": _obj({"path": _s(f"Directory. {_PATH}. Empty for the root")}),
    "code_search": _obj({"pattern": _s("Text or regex to find"), "path": _s(f"Directory to search. {_PATH}")}, ("pattern",)),
    "code_delete_file": _obj({"path": _s(_PATH)}, ("path",)),
    "code_rename_file": _obj({"old_path": _s(_PATH), "new_path": _s(_PATH)}, ("old_path", "new_path")),
    "code_web_search": _obj({"query": _s("Search query")}, ("query",)),
    "code_web_fetch": _obj({"url": _s("http(s) URL")}, ("url",)),
    "code_run_shell": _obj({"command": _s("Shell command to run in the workspace")}, ("command",)),
}

# Tools with no side effects: safe to run concurrently and to repeat.
READ_ONLY_TOOLS: frozenset[str] = frozenset({
    "list_apps", "list_open_apps", "project_read_file", "read_website", "luna_browser_read", "brief_messages", "web_search", "use_skill", "web_research", "deep_research", "dataset_search", "analyze_data", "work_briefing", "web_fetch", "browser_read",
    "workspace_read", "workspace_read_base64", "list_skills", "search_conversation", "search_past_conversations",
    "get_volume", "get_brightness", "get_clipboard", "get_system_info", "calculate", "daily_news", "compare_store_prices",
    "budget_status", "ledger_report", "ledger_balances", "ledger_entries",
    "room_where_is", "room_changes", "room_near", "room_inventory",
    "github_list_repos", "github_list_issues", "github_list_prs", "github_get_pr", "github_summarize_user_pr",
    "slack_search_messages", "slack_channel_history", "jira_search_issues", "jira_get_issue",
    "code_read_file", "code_list_files", "code_search", "code_web_search", "code_web_fetch",
})
