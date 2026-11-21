# Description

This project will be used to learn about copier, with real world examples.

[Architecture decisions](docs/architecture/README.md)
[Copier Documentation](https://copier.readthedocs.io/en/stable/)
[Copier GitHub](https://github.com/copier-org/copier)
[Jinja Documentation](https://jinja.palletsprojects.com/en/stable/templates/)
[VS Code Plugin](https://github.com/samuelcolvin/jinjahtml-vscode)

## Render a project with the published image

Each GitHub Release publishes an image with everything the template needs: Python,
copier, the unpublished `blueprint_kit` package, uv, Node and the template itself. With
Docker installed, nothing else is needed - no clone, no devcontainer, no `--trust` on
your machine.

From the folder the project should go in:

```sh
docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" \
  ghcr.io/ka-rb0/copier-env-setup-blueprint:<version> my-project
```

This asks the template's questions, then writes `./my-project`, lockfiles included.
Rendering needs network access. Copier's options go after the name, such as
`my-project --data-file /project/answers.yml` to answer from a file in the current
folder. `--user` makes the files yours on a Linux host. Docker Desktop maps the owner on
its own. While the repository is private, `docker login ghcr.io` with a token that has
`read:packages` first.

To re-render a project later with the same image, keeping its answers:

```sh
docker run --rm -it --user "$(id -u):$(id -g)" --volume "$PWD:/project" \
  --entrypoint copier ghcr.io/ka-rb0/copier-env-setup-blueprint:<version> \
  recopy --trust --overwrite --skip-answered my-project
```

### Publishing it

Publish a GitHub Release whose tag (`v1.2.3`) is a commit on `main` with CI green.
`.github/workflows/publish-image.yml` checks both, builds the `cli` stage of
`.devcontainer/Dockerfile`, scans it with Grype and pushes
`ghcr.io/ka-rb0/copier-env-setup-blueprint:1.2.3`. The release then gets the image's
SBOM, written by Syft, as `copier-env-setup-blueprint-1.2.3.spdx.json`. The weekly audit
scans the latest release's image again. Restrict the `production` environment under
Settings -> Environments -> Deployment branches and tags to `v*`. To build it locally,
from the host:

```sh
docker build --file .devcontainer/Dockerfile --target cli --tag copier-env-setup-blueprint .
```

See [docs/architecture/cli-image.md](docs/architecture/cli-image.md).
