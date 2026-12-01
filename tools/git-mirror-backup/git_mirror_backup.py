"""Back up committed work in local Git repositories to private GitHub repositories.

Run now:   python git_mirror_backup.py --config backup_config.json
Check:     python git_mirror_backup.py --config backup_config.json --verify

How it works
- Your local repositories are the source of truth. GitHub holds a copy.
- It pushes by URL. It never adds a remote or changes anything inside your repositories.
- Each local branch <branch> in folder <folder> is stored on GitHub as branch
  <folder>/<branch>, so many small repositories fit in one private GitHub repository.
- New repository folders under a "discover" directory are picked up automatically.
- Only committed work is copied. Uncommitted edits are not.

Guards
- Refuses to push unless GitHub confirms the destination repository is private.
- Refuses to push commits that add a secret-looking file (.env, *.pem, *.key, ...).
- Never deletes anything on GitHub. If a local branch was rewritten, the old GitHub tip
  is first saved as branch archive/<folder>/<branch>/<time>, then the branch moves.
- After pushing it reads GitHub again and compares every commit ID with the local one.
- After N failed runs in a row it runs your alert command once (optional).

Needs: Python 3.9+, Git, and the GitHub CLI (`gh`) signed in. Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

GH = shutil.which("gh") or "gh"
# Git asks the GitHub CLI for the login. No window can open and nothing is stored.
GIT_AUTH = [
    "-c", "credential.helper=",
    "-c", "credential.helper=!'" + GH.replace("\\", "/") + "' auth git-credential",
]
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SECRET_NAME = re.compile(
    r"(?i)(^|/)(\.env(\..+)?|id_rsa|id_ed25519|[^/]*\.(pem|pfx|p12|key|keystore|jks)"
    r"|credentials?\.json|secrets?\.(json|ya?ml|toml))$"
)
SAFE_SUFFIX = re.compile(r"(?i)\.(example|sample|template)$")


def run(cmd, timeout=180):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=ENV, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
    )


def git(repo, *args, timeout=180):
    p = run(["git", "-C", str(repo), *args], timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed in {Path(repo).name}: {p.stderr.strip()[:300]}")
    return p.stdout


def say(text):
    if sys.stdout:  # pythonw has no console
        print(text)


def now_text():
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def load_config(path):
    path = Path(path).resolve()
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not cfg.get("owner") or not cfg.get("targets"):
        raise SystemExit(f"{path}: needs 'owner' and at least one entry in 'targets'")
    cfg.setdefault("alert_after_failures", 3)
    cfg.setdefault("alert_command", None)
    state = Path(cfg.get("state_dir") or path.parent)
    cfg["status_file"] = state / "backup_status.json"
    cfg["log_file"] = state / "backup.log"
    return cfg


def find_repos(target):
    repos = [Path(p) for p in target.get("repos", [])]
    root = target.get("discover")
    if root:
        repos += sorted(p for p in Path(root).iterdir() if p.is_dir() and (p / ".git").exists())
    missing = [str(p) for p in repos if not (p / ".git").exists()]
    if missing or not repos:
        raise RuntimeError(f"repository folder not found: {missing or root}")
    return repos


def local_refs(repo):
    out = git(repo, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/tags")
    return [line.split(" ", 1) for line in out.splitlines() if line.strip()]


def remote_name(folder, ref):
    _, kind, name = ref.split("/", 2)  # refs/heads/x/y -> heads, x/y
    return f"refs/{kind}/{folder}/{name}"


def ls_remote(url):
    p = run(["git", *GIT_AUTH, "ls-remote", url])
    if p.returncode != 0:
        raise RuntimeError(f"cannot read {url}: {p.stderr.strip()[:300]}")
    refs = {}
    for line in p.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/") and not ref.endswith("^{}"):
            refs[ref] = sha
    return refs


def secret_names(repo, sha, base):
    """File names added by the commits about to be pushed that look like secrets."""
    args = ["log", "--name-only", "--format=", "--diff-filter=A", sha]
    if base:
        args.append("^" + base)
    names = set(git(repo, *args, timeout=300).splitlines())
    return sorted(n for n in names if n and SECRET_NAME.search(n) and not SAFE_SUFFIX.search(n))


def backup_target(owner, target, do_push):
    slug = f"{owner}/{target['github']}"
    url = f"https://github.com/{slug}.git"
    res = {"github": slug, "repos": 0, "refs": 0, "pushed": [], "rewritten": [], "errors": []}

    p = run([GH, "api", f"repos/{slug}", "--jq", ".private"])
    if p.returncode != 0 or p.stdout.strip() != "true":
        why = (p.stderr or p.stdout).strip()[:200]
        res["errors"].append(f"{slug}: GitHub did not confirm it is private ({why}); nothing pushed")
        return res

    repos = find_repos(target)
    res["repos"] = len(repos)
    remote = ls_remote(url)
    wanted = {}

    for repo in repos:
        folder = repo.name
        todo = []
        for sha, ref in local_refs(repo):
            dest = remote_name(folder, ref)
            wanted[dest] = sha
            have = remote.get(dest)
            if have == sha or not do_push:
                continue
            base, rewritten = None, False
            if have:
                is_ancestor = run(["git", "-C", str(repo), "merge-base", "--is-ancestor", have, sha])
                if is_ancestor.returncode == 0:
                    base = have
                else:
                    rewritten = True
            todo.append((sha, dest, have, base, rewritten))
        if not todo:
            continue
        try:
            bad = sorted({n for sha, _, _, base, _ in todo for n in secret_names(repo, sha, base)})
            if bad:
                res["errors"].append(f"{folder}: not pushed, secret-looking file name in new commits: {bad[:5]}")
                continue
            specs = []
            for sha, dest, have, base, rewritten in todo:
                if rewritten and dest.startswith("refs/heads/"):
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    keep = "refs/heads/archive/" + dest[len("refs/heads/"):] + "/" + stamp
                    a = run([GH, "api", "-X", "POST", f"repos/{slug}/git/refs", "-f", f"ref={keep}", "-f", f"sha={have}"])
                    if a.returncode != 0:
                        res["errors"].append(f"{folder}: could not save the old tip of {dest}; branch left alone ({a.stderr.strip()[:200]})")
                        continue
                    res["rewritten"].append(f"{dest} (old tip kept as {keep})")
                specs.append(("+" if rewritten else "") + f"{sha}:{dest}")
            if not specs:
                continue
            push = run(["git", "-C", str(repo), *GIT_AUTH, "push", url, *specs], timeout=900)
            if push.returncode != 0:
                res["errors"].append(f"{folder}: push failed: {push.stderr.strip()[-300:]}")
            else:
                res["pushed"] += [s.split(":", 1)[1] for s in specs]
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            res["errors"].append(f"{folder}: {e}")

    if do_push and res["pushed"]:
        remote = ls_remote(url)
    res["refs"] = len(wanted)
    behind = [
        f"{dest} (local {sha[:7]}, GitHub {(remote.get(dest) or 'missing')[:7]})"
        for dest, sha in wanted.items() if remote.get(dest) != sha
    ]
    if behind:
        res["errors"].append(f"{slug}: {len(behind)} branch(es) not backed up: {behind[:8]}")
    return res


def load_status(cfg):
    try:
        return json.loads(Path(cfg["status_file"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def send_alert(cfg, first_failure, errors):
    """Run the configured alert command. {subject} and {body_file} in it are filled in."""
    command = cfg.get("alert_command")
    if not command:
        return False
    body = (
        f"The automatic GitHub backup has failed {cfg['alert_after_failures']} runs in a row.\n"
        "Newer commits may exist only on this computer.\n\n"
        f"First failed run: {first_failure}\n"
        "Latest errors:\n" + "\n".join(f"- {e}" for e in errors[:10]) + "\n\n"
        "It keeps retrying, and this is the only alert for this failure.\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(body)
        note = f.name
    try:
        args = [a.replace("{subject}", "GitHub backup is failing").replace("{body_file}", note) for a in command]
        return run(args, timeout=120).returncode == 0
    finally:
        os.unlink(note)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=str(Path(__file__).resolve().parent / "backup_config.json"))
    ap.add_argument("--verify", action="store_true", help="compare only; push nothing, change no status")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)

    results = []
    for target in cfg["targets"]:
        try:
            results.append(backup_target(cfg["owner"], target, do_push=not args.verify))
        except Exception as e:  # one target failing must not stop the others
            results.append({"github": f"{cfg['owner']}/{target['github']}", "repos": 0, "refs": 0, "pushed": [],
                            "rewritten": [], "errors": [f"{target['github']}: {type(e).__name__}: {e}"]})
    errors = [e for r in results for e in r["errors"]]
    ok = not errors
    when = now_text()

    for r in results:
        say(f"{r['github']}: {r['repos']} repositories, {r['refs']} branches, pushed {len(r['pushed'])}, "
            f"rewritten {len(r['rewritten'])}, errors {len(r['errors'])}")
        for line in r["pushed"] + r["rewritten"]:
            say(f"   pushed  {line}")
        for line in r["errors"]:
            say(f"   ERROR   {line}")
    say("RESULT: " + ("every local branch matches GitHub" if ok else "NOT fully backed up"))
    if args.verify:
        return 0 if ok else 1

    old = load_status(cfg)
    failures = 0 if ok else old.get("consecutive_failures", 0) + 1
    first_failure = None if ok else (old.get("first_failure") or when)
    alert_sent = False if ok else old.get("alert_sent", False)
    if not ok and failures >= cfg["alert_after_failures"] and not alert_sent:
        try:
            alert_sent = send_alert(cfg, first_failure, errors)
        except Exception:
            alert_sent = False
    status = {
        "last_run": when, "ok": ok, "last_success": when if ok else old.get("last_success"),
        "consecutive_failures": failures, "first_failure": first_failure, "alert_sent": alert_sent,
        "results": results,
    }
    status_file, log_file = Path(cfg["status_file"]), Path(cfg["log_file"])
    status_file.parent.mkdir(parents=True, exist_ok=True)
    status_file.write_text(json.dumps(status, indent=2), encoding="utf-8")
    pushed = sum(len(r["pushed"]) for r in results)
    with log_file.open("a", encoding="utf-8") as f:
        f.write(f"{when} {'OK' if ok else 'FAIL'} pushed={pushed} errors={len(errors)}"
                + ("" if ok else " | " + " | ".join(errors)[:1000]) + "\n")
    if log_file.stat().st_size > 1_000_000:
        lines = log_file.read_text(encoding="utf-8").splitlines()[-2000:]
        log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
