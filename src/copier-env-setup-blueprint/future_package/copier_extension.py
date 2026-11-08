import shlex

from future_package import (
    copier_questionnaire_defaults as cqd,
)
from future_package import (
    dates,
    slug,
    validation,
)
from future_package.components.catalog import (
    component,
    component_choices,
    component_stack,
    resolve_components,
)
from future_package.components.model import DEV_USER
from future_package.components.partials import contributions
from future_package.dependencies.catalog import package_set_choices
from future_package.github.token.url_generation import get_pat_url_for_ai_agents
from future_package.github.user import get_default_email, get_default_username
from future_package.pins.catalog import (
    docker_image,
    docker_image_major,
    docker_image_name,
    github_action,
    python_package_version,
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
        environment.globals["python_package_version"] = python_package_version
        environment.globals["dependencies"] = project_dependencies
        environment.globals["package_set_choices"] = package_set_choices
        environment.globals["component_choices"] = component_choices
        environment.globals["resolve_components"] = resolve_components
        environment.globals["component_stack"] = component_stack
        environment.globals["component"] = component
        environment.globals["dev_user"] = DEV_USER
        environment.globals["contributions"] = contributions
        environment.globals["project_type_choices"] = project_type_choices
        environment.globals["project_type_spec"] = project_type_spec
        environment.globals["python_version_choices"] = python_version_choices
        environment.globals["python_version_spec"] = python_version_spec
        environment.globals["supported_python_lines"] = supported_python_lines
