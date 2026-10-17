# https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens?productId=account-and-profile

from urllib.parse import urlencode

from future_package.github.token.ai_agents_settings import (
    ACCOUNT_PERMISSIONS,
    ORGANIZATION_PERMISSIONS,
    PARTIAL_DESCRIPTION,
    PARTIAL_NAME,
    REPOSITORY_PERMISSIONS,
)

BASE_URL = "https://github.com/settings/personal-access-tokens/new"
EXPIRATION_DAYS = 30


def get_pat_url_for_ai_agents(target_name: str, repo_name: str) -> str:
    params = {
        "name": PARTIAL_NAME.format(repo_name=repo_name),
        "description": PARTIAL_DESCRIPTION.format(
            target_name=target_name, repo_name=repo_name
        ),
        "target_name": target_name,  # user or organization slug
        "expires_in": EXPIRATION_DAYS,
        **ACCOUNT_PERMISSIONS,
        **REPOSITORY_PERMISSIONS,
        **ORGANIZATION_PERMISSIONS,
    }
    return f"{BASE_URL}?{urlencode(params)}"
