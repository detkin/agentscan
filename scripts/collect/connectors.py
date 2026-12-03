"""Readable names for MCP servers that a session log names only by an id.

Connectors added through claude.ai reach Claude Code and the desktop app as servers named by a
UUID (`mcp__f68476be-...__search_threads`), and nothing on disk maps the id to a name. The tools
a server offers do say what it is, so a server is labelled by the service its tool names belong
to, and otherwise by the start of its id.

Import as `from collect.connectors import label` with scripts/ on sys.path."""

import re

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SUFFIX = " (claude.ai connector)"

# Tool names that belong to one service only. A server is labelled by the service most of its
# calls match; a call to a tool not listed here does not vote.
_SIGNATURES = {
    "Gmail": ("search_threads", "get_thread", "get_message", "list_drafts", "get_draft", "create_draft",
              "update_draft", "send_message", "list_labels", "label_thread", "trash_thread", "forward", "reply"),
    "Google Calendar": ("list_events", "create_event", "update_event", "delete_event", "get_event", "list_calendars",
                        "respond_to_event", "suggest_time", "search_events"),
    "Google Drive": ("search_files", "read_file_content", "download_file_content", "get_file_metadata",
                     "list_recent_files", "create_file", "copy_file", "share_file", "list_shared_drives"),
    "Google Docs": ("read_doc", "update_doc"),
    "Google Sheets": ("get_values", "update_values", "append_values", "get_spreadsheet"),
    "Google Slides": ("read_presentation", "read_slide_page", "update_presentation"),
    "Slack": ("slack_send_message", "slack_read_channel", "slack_read_thread", "slack_search_public",
              "slack_search_users", "slack_read_user_profile", "slack_search_channels"),
    "Linear": ("list_issues", "get_issue", "save_issue", "list_projects", "save_comment", "list_teams"),
    "Granola": ("get_meetings", "search_meetings", "get_meeting_transcript", "search_transcripts"),
    "Attio": ("search-records", "list-records", "create-record", "upsert-record", "create-note"),
    "Datadog": ("search_datadog_logs", "get_datadog_metric", "search_datadog_monitors"),
    "GitHub": ("pull_request_read", "list_pull_requests", "search_code", "issue_read", "get_file_contents"),
    "Atlassian": ("getJiraIssue", "searchJiraIssuesUsingJql", "getConfluencePage", "createJiraIssue"),
}
_BY_TOOL = {tool: service for service, tools in _SIGNATURES.items() for tool in tools}


def is_unnamed(server):
    return bool(_UUID.match(server or ""))


def label(server, tools):
    """The name to record for `server`, given a Counter of its tool names. A named server keeps
    its name."""
    if not is_unnamed(server):
        return server
    votes = {}
    for tool, calls in (tools or {}).items():
        service = _BY_TOOL.get(tool)
        if service:
            votes[service] = votes.get(service, 0) + calls
    if votes:
        return max(sorted(votes), key=lambda s: votes[s]) + SUFFIX
    return "connector " + server[:8] + SUFFIX
