from firstkeel_kit.components.model import Category, Component, Ignore

COMPONENTS: tuple[Component, ...] = (
    Component(
        name="crawlee",
        category=Category.WEB_AUTOMATION,
        label="Crawlee - crawl sites over HTTP and parse the HTML (no browser)",
        package_sets=("crawlee",),
        gitignore=(
            Ignore(
                "storage/",
                "Crawlee's file-system storage, where CRAWLEE_STORAGE_DIR doesn't "
                "move it (outside the devcontainer)",
            ),
        ),
        example=True,
    ),
    Component(
        name="playwright",
        category=Category.WEB_AUTOMATION,
        label="Playwright - drive a headless Chromium for JavaScript-heavy pages",
        package_sets=("playwright",),
        example=True,
        questions=("full_chromium",),
    ),
    Component(
        name="crawlee-playwright",
        category=Category.WEB_AUTOMATION,
        label="Crawlee's PlaywrightCrawler",
        selected_with=("crawlee", "playwright"),
        package_sets=("crawlee_playwright",),
    ),
    # The coding agents' own browser (@playwright/cli).
    Component(
        name="agent-browser",
        category=Category.WEB_AUTOMATION,
        label="A browser for the coding agents (playwright-cli)",
        selected_with=("playwright", "harnesses"),
        package_sets=("playwright_cli",),
        gitignore=(
            Ignore(
                ".playwright-cli/",
                "The coding agents' browser snapshots and screenshots (playwright-cli)",
            ),
        ),
    ),
)
