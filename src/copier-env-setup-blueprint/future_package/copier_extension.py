from jinja2.ext import Extension
from future_package import (
    slug,
    validation,
    copier_questionnaire_defaults as cqd,
    test_delete,
)
from future_package.github.user import get_default_username
from future_package.github.token.url_generation import get_pat_url_for_ai_agents

class CopierExtension(Extension):
    def __init__(self, environment):
        super().__init__(environment)
        environment.filters["slugify"] = slug.slugify
        environment.filters["acronym"] = slug.acronym
        environment.globals["default_git_user"] = get_default_username()
        environment.globals["unset_if_none"] = cqd.unset_if_none
        environment.globals["is_slug"] = validation.is_slug
        environment.globals["is_package_name"] = validation.is_package_name
        environment.globals["slug_or_none"] = validation.slug_or_none
        environment.globals["SLUG_HELP"] = validation.SLUG_HELP
        environment.globals["test_bad_reply_func"] = test_delete.test_bad_reply_func
        environment.globals["get_pat_url_for_ai_agents"] = get_pat_url_for_ai_agents
