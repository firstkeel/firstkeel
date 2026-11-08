# Devcontainer

## The devcontainer runs as a non-root user, `dev`

**Decision:** The dev image creates `dev` with UID and GID 1000 and ends on `USER 1000`.
`devcontainer.json` sets `remoteUser: dev` and `updateRemoteUserUID: true`. Its volumes
mount in `/home/dev`.

**Why:** On a Linux filesystem, such as a WSL checkout, root's files in the bind-mounted
repository belong to root on the host too, and git refuses a repository its user doesn't
own. Only the UID crosses the bind mount, never the name. 1000 is the first user's UID on
WSL and most Linux distros, and VS Code renumbers `dev` to the host user's UID when that
differs. Running as non-root also limits what a prompt-injected agent can do.

On a Windows filesystem (`C:\`) the files show up as root's, but writes still succeed, so
the same image works there.

**Revisit when:** Not expected to change.

## Volume mount points are created in the image, owned by `dev`

**Decision:** The Dockerfile creates the directory at every volume's mount point, owned
by `dev`, group `devtools`, mode `2775`. `tests/repo/test_devcontainer_volumes.py` checks
that list against `docker-compose.yml`.

**Why:** A new, empty volume copies its owner and mode from the image's directory at its
mount point. Without that directory the volume belongs to root, and `dev` can't write its
caches or the agents' logins.

Docker copies the owner only into a new volume. A volume created while the container
still ran as root stays root's: change its owner once, from the host, rather than delete
it and lose its history:

```sh
docker run --rm --user root -v <volume>:/v <the dev image> chown -R 1000:1000 /v
```

**Revisit when:** Not expected to change.

## `dev` can install packages, but can't become root

**Decision:** A `devtools` group, with `dev` in it, may write every directory under
`/usr/local`. That lets `uv add`, `pip install` and `npm install -g` write into the
system interpreter and npm's global prefix. `no-new-privileges` in `docker-compose.yml`
makes `sudo` and `su` useless, so `dev` can't run `apt-get` or edit `/etc`. A system
package goes in the Dockerfile.

We turned down a virtual environment owned by `dev`, with `/usr/local` left to root. It
looks safer but isn't: a tool `dev` can install on its PATH can also shadow `uv`, `node`
or `python`, whether that PATH entry is `/usr/local/bin` or a venv's `bin`. It would also
make dev use a different interpreter from production and install the runtime packages
twice.

**Why:** The coding agents should be able to install whatever a task needs without
asking. Non-root keeps what matters: no system packages or `/etc` changes, files owned by
the host user, and a user that Chromium's sandbox can run as. A rebuild wipes anything
installed or tampered with outside the mounts. Microsoft's devcontainer features for
Python and Node use the same group pattern.

The group gets write access to directories only. Adding, replacing or deleting a file
needs write access to its directory, not the file. A recursive `chgrp` of the files
would copy each one into a new image layer. The group is `devtools` rather than `dev`'s
own: renumbering changes `dev`'s UID and primary group, never this one.

**Revisit when:** Not expected to change.

## Copier's settings file sits in `/etc`, not in `dev`'s home

**Decision:** The playground's image copies `copier_settings.yml` to
`/etc/copier/settings.yml` and points `COPIER_SETTINGS_PATH` at it.

**Why:** A `COPY` into `/home/dev/.config/copier` leaves `~/.config` owned by root. gh and
other tools that write their config there then fail.

**Revisit when:** Not expected to change.
