import shlex

from future_package import (
    copier_questionnaire_defaults as cqd,
)
from future_package import (
    dates,
    slug,
    validation,
)
from future_package.databases.catalog import (
    chosen_databases,
    database_type_choices,
    example_databases,
    server_databases,
    server_spec,
)
from future_package.dependencies.catalog import package_set_choices
from future_package.github.token.url_generation import get_pat_url_for_ai_agents
from future_package.github.user import get_default_email, get_default_username
from future_package.harnesses.catalog import dev_coding_harness_choices, harness_specs
from future_package.pins.catalog import (
    docker_image,
    docker_image_major,
    docker_image_name,
    github_action,
)
from future_package.project_types.catalog import (
    project_dependencies,
    project_type_choices,
    project_type_spec,
)
from future_package.python.catalog import (
    python_version_choices,
    python_version_spec,
    supported_python_lines,
)
from future_package.web_automation.catalog import (
    chosen_web_tools,
    example_web_tools,
    web_automation_choices,
)
from jinja2 import Environment
from jinja2.ext import Extension


class CopierExtension(Extension):
    def __init__(self, environment: Environment) -> None:
        """Register the project's filters and globals on the Jinja environment."""
        super().__init__(environment)
        environment.filters["slugify"] = slug.slugify
        environment.filters["acronym"] = slug.acronym
        # For answers rendered into shell scripts: is_email lets quotes and `$`
        # through, so an answer must never reach the shell unquoted.
        environment.filters["shell_quote"] = shlex.quote
        # The function, not its result: the lookup shells out to `gh` and git,
        # so it only runs when a default actually needs it.
        environment.globals["default_git_user"] = get_default_username
        environment.globals["default_git_email"] = get_default_email
        environment.globals["current_year"] = dates.current_year
        environment.globals["unset_if_none"] = cqd.unset_if_none
        environment.globals["is_slug"] = validation.is_slug
        environment.globals["is_package_name"] = validation.is_package_name
        environment.globals["slug_or_none"] = validation.slug_or_none
        environment.globals["SLUG_HELP"] = validation.SLUG_HELP
        environment.globals["is_email"] = validation.is_email
        environment.globals["email_or_none"] = validation.email_or_none
        environment.globals["EMAIL_HELP"] = validation.EMAIL_HELP
        environment.globals["get_pat_url_for_ai_agents"] = get_pat_url_for_ai_agents
        environment.globals["docker_image"] = docker_image
        environment.globals["docker_image_major"] = docker_image_major
        environment.globals["docker_image_name"] = docker_image_name
        environment.globals["github_action"] = github_action
        environment.globals["dependencies"] = project_dependencies
        environment.globals["package_set_choices"] = package_set_choices
        environment.globals["database_type_choices"] = database_type_choices
        environment.globals["select_databases"] = chosen_databases
        environment.globals["select_server_databases"] = server_databases
        environment.globals["select_example_databases"] = example_databases
        environment.globals["server_spec"] = server_spec
        environment.globals["web_automation_choices"] = web_automation_choices
        environment.globals["select_web_tools"] = chosen_web_tools
        environment.globals["select_example_web_tools"] = example_web_tools
        environment.globals["dev_coding_harness_choices"] = dev_coding_harness_choices
        environment.globals["harness_specs"] = harness_specs
        environment.globals["project_type_choices"] = project_type_choices
        environment.globals["project_type_spec"] = project_type_spec
        environment.globals["python_version_choices"] = python_version_choices
        environment.globals["python_version_spec"] = python_version_spec
        environment.globals["supported_python_lines"] = supported_python_lines
