# Potential next steps

## Thoughts

The current blueprint scaffold is adapted from
[python-package-blueprint](https://github.com/ka-rb0/python-package-blueprint).
Should we create a new bluprint scaffold for non-package projects adapted from
[fastapi-website-blueprint](https://github.com/ka-rb0/fastapi-website-blueprint)
Or put it on the same one with bitflags?

## Considerations

- Currently `/copier-env-setup-blueprint/.devcontainer/copier_settings.yml` gets copied to the image but we don't use copier in that project. Should we start using it and have a bitflag?
