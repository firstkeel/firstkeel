_WARNING = "\n\nDON'T CREATE AS IS!\nON REPOSITORY ACCESS CLICK 'Only selected repositories'\nAND SELECT '{target_name}/{repo_name}'"

PARTIAL_NAME = "ai-agents_{repo_name}"
PARTIAL_DESCRIPTION = (
    f"Specific repository access PAT for AI-agent development.{_WARNING}"
)
ACCOUNT_PERMISSIONS: dict[str, str] = {}
REPOSITORY_PERMISSIONS = {
    "actions": "read",
    "administration": "read",
    "artifact_metadata": "read",
    "attestations": "read",
    "code_quality": "read",
    "security_events": "read",
    "statuses": "read",
    "contents": "read",
    "vulnerability_alerts": "read",
    "deployments": "read",
    "environments": "read",
    "issues": "read",
    "metadata": "read",
    "pull_requests": "read",
    "repository_hooks": "read",
}
ORGANIZATION_PERMISSIONS: dict[str, str] = {}
