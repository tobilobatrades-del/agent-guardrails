# git-mirror-backup

Back up every local Git repository you care about into **private** GitHub repositories, on a schedule, without touching the repositories themselves.

I run this every 30 minutes. It backs up thousands of commits across dozens of branches into a few private GitHub repositories.

## Why

- Your work should not live only on one laptop.
- Adding a remote to every project is easy to forget, and some tools refuse commits when a remote exists.
- Coding agents create branches all day. Backups need to pick those up without anyone remembering.

## What it does

- Pushes every local branch and tag by URL. It never adds a remote or changes your repositories.
- Stores branch `<branch>` of folder `<folder>` as `<folder>/<branch>`, so many repositories fit in one GitHub repository.
- Picks up new repositories that appear under a `discover` folder.
- Copies committed work only.

## Safety guards

| Guard | What happens |
|---|---|
| Destination must be private | It asks GitHub first. If GitHub doesn't confirm the repo is private, nothing is pushed. |
| Secret-looking files | Commits that add `.env`, `*.pem`, `*.key`, `credentials.json` and similar files are refused (`.env.example` is fine). |
| Nothing is deleted | If a local branch was rewritten, the old GitHub tip is saved as `archive/<folder>/<branch>/<time>` before the branch moves. |
| Checked after pushing | It reads GitHub again and compares every commit ID with your local copy. |
| One alert, not spam | After N failed runs in a row it runs your alert command once, then stays quiet until a run succeeds. |

## Setup

Needs Python 3.9+, Git and the [GitHub CLI](https://cli.github.com/) signed in (`gh auth login`). Standard library only.

```bash
gh repo create your-github-name/my-projects-backup --private
cp backup_config.example.json backup_config.json   # then edit it
python git_mirror_backup.py --config backup_config.json            # push, then verify
python git_mirror_backup.py --config backup_config.json --verify   # compare only
```

Schedule it with Windows Task Scheduler, cron or launchd. Results go to `backup_status.json` and `backup.log` next to the config file.

`alert_command` is optional. `{subject}` and `{body_file}` are filled in, so you can point it at any email, Slack or notification script.

## Tests

```bash
python test_git_mirror_backup.py
```

The tests run offline. A local bare repository stands in for GitHub, and the GitHub CLI calls are faked.

## License

MIT, see the [LICENSE](../../LICENSE) at the top of this repository.
