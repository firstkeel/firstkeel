"""
Run copier's CLI in forks of one process that imported it - see tests/rendering.py.

The server imports copier once, then reads one JSON request per line from
stdin: the arguments, working directory, environment and output files of a
`copier` run. It forks for each, and the fork runs copier's CLI as the `copier`
script does, then exits through `sys.exit` like any interpreter. Its exit code
goes back on stdout, one line per request.

Nothing but copier is imported before the fork, so the forks share nothing a
render loads itself - `blueprint_kit` least of all, which the template's
extension imports from the checkout it renders.
"""

import json
import os
import sys


def child(request: dict[str, object]) -> list[str]:
    """
    Make this fork the process `subprocess.run` would have started.

    Args:
        request: The run's `args`, `cwd`, `env`, `stdout` and `stderr` paths.

    Returns:
        The argument vector, for copier's CLI.
    """
    env = request["env"]
    assert isinstance(env, dict)
    os.environ.clear()
    os.environ.update(env)
    os.chdir(str(request["cwd"]))
    # The request pipe stays the server's: copier gets no stdin, as it asks
    # nothing with --defaults.
    for fd, path, flags in (
        (0, os.devnull, os.O_RDONLY),
        (1, str(request["stdout"]), os.O_WRONLY | os.O_TRUNC),
        (2, str(request["stderr"]), os.O_WRONLY | os.O_TRUNC),
    ):
        opened = os.open(path, flags)
        os.dup2(opened, fd)
        os.close(opened)
    args = request["args"]
    assert isinstance(args, list)
    return ["copier", *map(str, args)]


def main() -> None:
    # The class the `copier` script runs; its own module re-exports it.
    from copier._cli import CopierApp

    # Private copies: the forks point fds 0 and 1 at the run's own files.
    requests = os.fdopen(os.dup(0))
    replies = os.fdopen(os.dup(1), "w")
    for line in requests:
        request = json.loads(line)
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if pid == 0:
            requests.close()
            replies.close()
            sys.argv = child(request)
            sys.exit(CopierApp.run())
        _, status = os.waitpid(pid, 0)
        replies.write(f"{os.waitstatus_to_exitcode(status)}\n")
        replies.flush()


if __name__ == "__main__":
    main()
