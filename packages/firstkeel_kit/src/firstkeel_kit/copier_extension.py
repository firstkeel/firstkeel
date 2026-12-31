import shlex

from jinja2 import Environment
from jinja2.ext import Extension

from firstkeel_kit import (
    copier_questionnaire_defaults as cqd,
)
from firstkeel_kit import (
    dates,
    executables,
    lab,
    quoting,
    releases,
    slug,
    text,
    validation,
)
from firstkeel_kit.components.catalog import (
    component,
    component_choices,
    component_stack,
    is_asked,
    resolve_components,
)
from firstkeel_kit.components.model import DEV_USER
from firstkeel_kit.components.object_storage import DEVELOPMENT_BUCKET
from firstkeel_kit.components.partials import contributions
from firstkeel_kit.github.token.url_generation import get_pat_url_for_ai_agents
from firstkeel_kit.github.user import get_default_email, get_default_username
from firstkeel_kit.pins.catalog import (
    docker_image,
    docker_image_major,
    docker_image_name,
    github_action,
    github_release_version,
    python_package_version,
)
from firstkeel_kit.project_types.catalog import (
    project_dependencies,
    project_type_choices,
    project_type_spec,
)
from firstkeel_kit.python.catalog import (
    python_version_choices,
    python_version_spec,
    supported_python_lines,
)


class CopierExtension(Extension):
    def __init__(self, environment: Environment) -> None:
        """Register the project's filters and globals on the Jinja environment."""
        super().__init__(environment)
        environment.filters["slugify"] = slug.slugify
        environment.filters["acronym"] = slug.acronym
        environment.filters["reflow_text"] = text.reflow_text
        environment.globals["LINE_LENGTH"] = text.LINE_LENGTH
        # For answers rendered into shell scripts: is_email lets quotes and `$`
        # through, so an answer must never reach the shell unquoted.
        environment.filters["shell_quote"] = shlex.quote
        # The same for the other formats a free-text answer lands in: JSON
        # takes Jinja's own `tojson`, which suits neither Python nor TOML.
        environment.filters["markdown_text"] = quoting.markdown_text
        environment.filters["python_string"] = quoting.python_string
        environment.filters["python_text"] = quoting.python_text
        environment.filters["toml_string"] = quoting.toml_string
        environment.globals["executable_paths"] = executables.executable_paths
        environment.globals["lab_name"] = lab.lab_name
        environment.globals["LAB_GRAFANA_PORT"] = lab.GRAFANA_PORT
        environment.globals["LAB_API_PORT"] = lab.API_PORT
        environment.globals["release_workflows"] = releases.release_workflows
        environment.globals["FIRST_RELEASE_TAG"] = releases.FIRST_RELEASE_TAG
        # The function, not its result: it shells out, so only call it when needed.
        environment.globals["default_git_user"] = get_default_username
        environment.globals["default_git_email"] = get_default_email
        environment.globals["current_year"] = dates.current_year
        environment.globals["unset_if_none"] = cqd.unset_if_none
        environment.globals["is_owner"] = validation.is_owner
        environment.globals["is_repo_name"] = validation.is_repo_name
        environment.globals["is_package_name"] = validation.is_package_name
        environment.globals["package_name_or_none"] = validation.package_name_or_none
        environment.globals["PACKAGE_NAME_HELP"] = validation.PACKAGE_NAME_HELP
        environment.globals["PACKAGE_NAME_MAX_LENGTH"] = (
            validation.PACKAGE_NAME_MAX_LENGTH
        )
        environment.globals["is_project_name"] = validation.is_project_name
        environment.globals["PROJECT_NAME_HELP"] = validation.PROJECT_NAME_HELP
        environment.globals["is_project_description"] = (
            validation.is_project_description
        )
        environment.globals["PROJECT_DESCRIPTION_HELP"] = (
            validation.PROJECT_DESCRIPTION_HELP
        )
        environment.globals["PROJECT_NAME_MAX_LENGTH"] = (
            validation.PROJECT_NAME_MAX_LENGTH
        )
        environment.globals["PROJECT_DESCRIPTION_MAX_LENGTH"] = (
            validation.PROJECT_DESCRIPTION_MAX_LENGTH
        )
        environment.globals["owner_or_none"] = validation.owner_or_none
        environment.globals["repo_name_or_none"] = validation.repo_name_or_none
        environment.globals["OWNER_HELP"] = validation.OWNER_HELP
        environment.globals["REPO_NAME_HELP"] = validation.REPO_NAME_HELP
        environment.globals["is_email"] = validation.is_email
        environment.globals["email_or_none"] = validation.email_or_none
        environment.globals["EMAIL_HELP"] = validation.EMAIL_HELP
        environment.globals["get_pat_url_for_ai_agents"] = get_pat_url_for_ai_agents
        environment.globals["docker_image"] = docker_image
        environment.globals["docker_image_major"] = docker_image_major
        environment.globals["docker_image_name"] = docker_image_name
        environment.globals["github_action"] = github_action
        environment.globals["github_release_version"] = github_release_version
        environment.globals["python_package_version"] = python_package_version
        environment.globals["dependencies"] = project_dependencies
        environment.globals["component_choices"] = component_choices
        environment.globals["is_asked"] = is_asked
        environment.globals["resolve_components"] = resolve_components
        environment.globals["component_stack"] = component_stack
        environment.globals["component"] = component
        environment.globals["dev_user"] = DEV_USER
        environment.globals["DEVELOPMENT_BUCKET"] = DEVELOPMENT_BUCKET
        environment.globals["contributions"] = contributions
        environment.globals["project_type_choices"] = project_type_choices
        environment.globals["project_type_spec"] = project_type_spec
        environment.globals["python_version_choices"] = python_version_choices
        environment.globals["python_version_spec"] = python_version_spec
        environment.globals["supported_python_lines"] = supported_python_lines
