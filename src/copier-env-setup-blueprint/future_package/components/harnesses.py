# The coding harnesses - the `harnesses` question. Each one's CLI is an
# npm.agents package (package_sets.toml): .devcontainer/agents/package.json
# pins it, the dev stage's `npm ci` bakes it in, and Dependabot bumps it like
# any other npm tool. CI never installs them.

from future_package.components.model import Category, Component

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="claude_code",
        category=Category.HARNESSES,
        label="Claude Code",
        package_sets=("claude_code",),
        vscode_extensions=("anthropic.claude-code",),
        named_volumes={"claude-home": "/root/.claude"},
    ),
    Component(
        name="openai_codex",
        category=Category.HARNESSES,
        label="OpenAI Codex",
        package_sets=("openai_codex",),
        vscode_extensions=("openai.chatgpt",),
        named_volumes={"codex-home": "/root/.codex"},
    ),
    Component(
        name="opencode",
        category=Category.HARNESSES,
        label="OpenCode",
        package_sets=("opencode",),
        vscode_extensions=("sst-dev.opencode",),
        # XDG: settings under ~/.config, the login (auth.json) and sessions
        # under ~/.local/share.
        named_volumes={
            "opencode-config": "/root/.config/opencode",
            "opencode-data": "/root/.local/share/opencode",
        },
    ),
)
