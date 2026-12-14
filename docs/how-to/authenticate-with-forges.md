# Log in to GitHub or GitLab

Give Claude a token for this project when it needs to push, or to use
the GitHub or GitLab API.

## Log in

If you start Claude with `claude-sandbox`, run these on the host in your
project folder, or in `claude-sandbox shell`. If you use a devcontainer, run
them in a VS Code terminal.

```bash
claude-sandbox gh-auth
claude-sandbox glab-auth gitlab.example.com
```

Each command asks you to paste a token, so it stays out of your shell
history. They don't work from inside Claude's sandbox, because Claude would
see the token as you type it.

Claude can read the tokens you store. They stay in the project's
container, so after `claude-sandbox --recreate` or a devcontainer rebuild
you log in again.

:::{admonition} DLS: Diamond GitLab
:class: note

Use `claude-sandbox glab-auth` with no hostname for `gitlab.diamond.ac.uk`.
The shipped network config already allows its IP. Other internal GitLab servers need
an [allow-ip entry](network-egress-jail.md#allow-a-machines-ip-address).
:::

## Use several GitHub tokens

A fine-grained token covers one user or organisation. To push to
repositories in more than one organisation, or to use several narrow tokens
instead of one broad one, add each extra token with a name:

```bash
claude-sandbox gh-auth                 # gh's own login
claude-sandbox gh-auth --add acme      # a further token, named acme
claude-sandbox gh-auth --add beta-ro --add beta-rw   # several at once
```

Each named token is saved as `~/.config/gh/scoped/NAME.token`, next to
gh's own login, and is lost on recreate in the same way. Names may use
letters, digits, `_`, `.` and `-`.

You don't say which token is for which repository. On the first push
to a repository, the sandbox asks GitHub which of your tokens may push
there (gh's own login first, then the named ones in alphabetical order) and
remembers the first that can. If none can, it uses gh's own login, so
fetching still works. If GitHub can't be reached, that first push may pause
for about 10 seconds per token.

Inside Claude's sandbox, `gh` picks a token for each repository in the
same way. The check is only whether a token can push: GitHub can't say
whether it can open pull requests, so give the token that pushes Pull
requests permission too.

With no named token stored, nothing changes: git and gh use gh's own login
and nothing is probed.

To see the tokens, their expiry (when GitHub reported one) and which
repositories each is used for, and to make the sandbox ask again:

```bash
claude-sandbox gh-auth --status
claude-sandbox gh-auth --forget OWNER/REPO   # or no argument, to forget all
```

Storing a new token also forgets the repositories no token could push to.
To remove a token, delete its file under `~/.config/gh/scoped/` from
`claude-sandbox shell` or a devcontainer terminal. Named tokens are used
only inside Claude's sandbox; your own terminals keep using gh's own login.
[ADR 0029](../explanations/decisions/0029-multiple-github-tokens.md)
explains the design.

## Choose permissions

The sandbox doesn't check what a token can do, so set its permissions
carefully. Limit it to this project and give it a short expiry, such as 7
to 30 days.

For GitHub, select only the required repository. Pushing needs **Contents:
Read and write**; add Issues or Pull requests write permission only for those
tasks. The `gh-auth` prompt suggests read-only Contents. Choose Read and
write instead if Claude needs to push. Avoid workflow or administrative
permissions unless required. See
[GitHub's permission reference](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens).

For GitLab, prefer a project access token. Git-over-HTTPS push uses
`write_repository`; broader API operations may require `api`.
The `glab-auth` prompt also suggests `api`; leave it out unless Claude
needs the GitLab API. See [GitLab's token scopes](https://docs.gitlab.com/security/tokens/access_token_scopes/).
A project token can sometimes read other Internal projects too. See
[GitLab's project-token documentation](https://docs.gitlab.com/user/project/settings/project_access_tokens/).

## Run without push access

If Claude doesn't need GitHub or GitLab, you can hide all stored tokens
from it. Add this line to `/etc/claude-sandbox.conf` (from
`claude-sandbox shell`, or a devcontainer terminal), then start Claude
again:

```ini
no-forge
```

Or use the environment variable instead. If you start Claude with
`claude-sandbox`, create the container with it (recreating loses installed
packages and logins):

```bash
CLAUDE_SANDBOX_NO_FORGE=1 claude-sandbox --recreate
```

If you use a devcontainer, set `CLAUDE_SANDBOX_NO_FORGE=1` in `remoteEnv` or
in the terminal you start Claude from.

This hides only the tokens the sandbox stores. Claude can still push
with any other token you put in the project or give it directly.
