# The web crawling and browser automation tools - the `web_automation`
# question - and what they add together. Both run in the devcontainer
# itself; Playwright's Chromium is baked into its image.

from future_package.components.model import Category, Component, Ignore

COMPONENTS: tuple[Component, ...] = (
    # src/<package>/crawler.py - over plain HTTP, parsing the HTML with parsel.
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
    # src/<package>/browser.py - a headless Chromium, the build the locked
    # playwright names, in the Dockerfile's runtime stage: its headless shell,
    # and the full browser too if full_chromium says so.
    Component(
        name="playwright",
        category=Category.WEB_AUTOMATION,
        label="Playwright - drive a headless Chromium for JavaScript-heavy pages",
        package_sets=("playwright",),
        example=True,
        # Whether the image gets the full Chromium build next to the headless
        # shell - browser.py can launch either.
        questions=("full_chromium",),
    ),
    # With a browser at hand, Crawlee's PlaywrightCrawler renders pages in the
    # same Chromium.
    Component(
        name="crawlee-playwright",
        category=Category.WEB_AUTOMATION,
        label="Crawlee's PlaywrightCrawler",
        selected_with=("crawlee", "playwright"),
        package_sets=("crawlee_playwright",),
    ),
    # The coding agents' own browser: Microsoft's @playwright/cli, which
    # drives a Chromium of its own from the shell - only when there is a
    # browser to drive and an agent to drive it.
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
