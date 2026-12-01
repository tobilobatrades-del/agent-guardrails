"""Offline self-test for git_mirror_backup.py. Touches no real repository and no network.

Run:  python test_git_mirror_backup.py

A local bare repository stands in for GitHub (Git rewrites the GitHub URL to it),
the GitHub CLI calls are faked, and the alert command is a stub that records what it got.
"""
import atexit
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import git_mirror_backup as gb  # noqa: E402

# One fixed scratch folder that every run reuses and removes (git-ignored).
tmp = HERE / ".test_scratch"


def _rm_readonly(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)  # git marks its object files read-only
    func(path)


def _clear_scratch():
    shutil.rmtree(tmp, onerror=_rm_readonly)


def _final_cleanup():
    if tmp.exists():
        _clear_scratch()
    if tmp.exists():
        raise SystemExit(f"scratch folder was not removed: {tmp}")


if tmp.exists():
    _clear_scratch()
tmp.mkdir(parents=True)
atexit.register(_final_cleanup)
bare = tmp / "bare.git"
work = tmp / "discover" / "alpha"
work.mkdir(parents=True)
OWNER = "example-user"
SLUG = f"{OWNER}/selftest"
state = {"private": "true"}


def sh(*cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    assert p.returncode == 0, f"{cmd}: {p.stderr}"
    return p.stdout.strip()


def commit(name, text="x", amend=False):
    (work / name).write_text(text, encoding="utf-8")
    sh("git", "add", "--", name, cwd=work)
    extra = ["--amend"] if amend else []
    sh("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", f"add {name}", *extra, cwd=work)
    return sh("git", "rev-parse", "HEAD", cwd=work)


def remote_refs():
    out = sh("git", "--git-dir", str(bare), "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ") for line in out.splitlines())


real_run = gb.run


def fake_run(cmd, timeout=180):
    if cmd[0] == gb.GH:
        if cmd[1:3] == ["api", f"repos/{SLUG}"]:
            return subprocess.CompletedProcess(cmd, 0, state["private"] + "\n", "")
        if cmd[1:4] == ["api", "-X", "POST"]:
            fields = dict(a.split("=", 1) for a in cmd if a.startswith(("ref=", "sha=")))
            sh("git", "--git-dir", str(bare), "update-ref", fields["ref"], fields["sha"])
            return subprocess.CompletedProcess(cmd, 0, "", "")
        raise AssertionError(f"unexpected gh call: {cmd}")
    return real_run(cmd, timeout)


sh("git", "init", "-q", "--bare", str(bare))
sh("git", "init", "-q", "-b", "main", str(work))
stub = tmp / "alert_stub.py"
sent = tmp / "sent.txt"
stub.write_text(
    "import sys, pathlib\n"
    "subject, body_file = sys.argv[1], sys.argv[2]\n"
    f"open(r'{sent}', 'a', encoding='utf-8').write('SUBJECT ' + subject + '\\n' + "
    "pathlib.Path(body_file).read_text(encoding='utf-8') + '\\n=====\\n')\n",
    encoding="utf-8",
)
config = tmp / "config.json"
config.write_text(json.dumps({
    "owner": OWNER,
    "targets": [{"github": "selftest", "discover": str(work.parent)}],
    "alert_command": [sys.executable, str(stub), "{subject}", "{body_file}"],
}), encoding="utf-8")
gb.run = fake_run
gb.ENV.update(
    GIT_CONFIG_COUNT="1",
    GIT_CONFIG_KEY_0="url." + bare.as_uri() + ".insteadOf",
    GIT_CONFIG_VALUE_0=f"https://github.com/{SLUG}.git",
)
BRANCH = "refs/heads/alpha/main"


def run_backup(*argv):
    return gb.main(["--config", str(config), *argv])


def status():
    return json.loads((tmp / "backup_status.json").read_text(encoding="utf-8"))


# 1. first upload
c1 = commit("a.txt")
assert run_backup() == 0 and remote_refs() == {BRANCH: c1}
print("ok 1 first upload lands under <folder>/<branch>")

# 2. --verify sees a new commit, pushes nothing and returns failure
c2 = commit("b.txt")
assert run_backup("--verify") == 1 and remote_refs() == {BRANCH: c1}
print("ok 2 --verify catches a commit that is not on the remote, without pushing")

# 3. normal run pushes the new commit
assert run_backup() == 0 and remote_refs() == {BRANCH: c2}
print("ok 3 new commit is pushed")

# 4. rewritten branch: old tip is kept under archive/, branch moves
c3 = commit("b.txt", "changed", amend=True)
assert run_backup() == 0
refs = remote_refs()
kept = [r for r, s in refs.items() if r.startswith("refs/heads/archive/alpha/main/") and s == c2]
assert refs[BRANCH] == c3 and len(kept) == 1 and len(refs) == 2, refs
print("ok 4 rewritten branch: old tip archived, nothing lost")

# 5. a secret-looking file name blocks the push
commit(".env", "SECRET=1")
assert run_backup() == 1 and remote_refs()[BRANCH] == c3
assert "secret-looking" in " ".join(status()["results"][0]["errors"])
sh("git", "reset", "-q", "--hard", c3, cwd=work)
assert run_backup() == 0
print("ok 5 commit adding .env is refused and reported")

# 6. an example file is allowed
c4 = commit(".env.example", "KEY=")
assert run_backup() == 0 and remote_refs()[BRANCH] == c4
print("ok 6 .env.example is allowed")

# 7. destination not confirmed private: nothing pushed, one alert after 3 failures
state["private"] = "false"
c5 = commit("c.txt")
for expected_alerts in (0, 0, 1, 1):
    assert run_backup() == 1 and remote_refs()[BRANCH] == c4
    alerts = sent.read_text(encoding="utf-8").count("SUBJECT ") if sent.exists() else 0
    assert alerts == expected_alerts, (alerts, expected_alerts)
assert status()["consecutive_failures"] == 4 and status()["alert_sent"] is True
assert "did not confirm it is private" in sent.read_text(encoding="utf-8")
print("ok 7 non-private destination: no push; exactly one alert after 3 failed runs")

# 8. recovery clears the failure state
state["private"] = "true"
assert run_backup() == 0 and remote_refs()[BRANCH] == c5
s = status()
assert s["ok"] and s["consecutive_failures"] == 0 and s["alert_sent"] is False and s["first_failure"] is None
print("ok 8 next good run pushes and resets the failure count")

# 9. the source repository was never changed
assert sh("git", "remote", cwd=work) == "" and sh("git", "status", "--porcelain", cwd=work) == ""
print("ok 9 no remote added, working tree untouched")
print("ALL PASSED")
