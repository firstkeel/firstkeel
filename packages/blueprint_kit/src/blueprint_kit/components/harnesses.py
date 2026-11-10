from blueprint_kit.components.model import Category, Component

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="claude_code",
        category=Category.HARNESSES,
        label="Claude Code",
        package_sets=("claude_code",),
        vscode_extensions=("anthropic.claude-code",),
        named_volumes={"claude-home": ".claude"},
    ),
    Component(
        name="openai_codex",
        category=Category.HARNESSES,
        label="OpenAI Codex",
        package_sets=("openai_codex",),
        vscode_extensions=("openai.chatgpt",),
        named_volumes={"codex-home": ".codex"},
    ),
    Component(
        name="opencode",
        category=Category.HARNESSES,
        label="OpenCode",
        package_sets=("opencode",),
        vscode_extensions=("sst-dev.opencode",),
        # Settings under ~/.config, login and sessions under ~/.local/share.
        named_volumes={
            "opencode-config": ".config/opencode",
            "opencode-data": ".local/share/opencode",
        },
    ),
)
