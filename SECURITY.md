# Security Policy

## Reporting a vulnerability

Please do not open a public issue for security problems.

Use GitHub's private vulnerability reporting instead: on the repository page, go to
**Security → Report a vulnerability**. You should get a response within a month.

## Supported versions

Only the latest release receives security fixes.

## Scope

In scope: the template and what it puts in a generated project, the code in `packages/`
and `extensions/`, the published image, the CI workflows, and the dev container
configuration.

Out of scope:

- Vulnerabilities in third-party dependencies that are already fixed upstream.
  Dependabot, Renovate and the CI audits, including the image scans, handle those - but
  a report is welcome if this project or its template pins a vulnerable version and they
  miss it.
- Code that a generated project's owner added or changed. Report that to the project
  itself.
