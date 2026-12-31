"""Post branches' kits on X from this PC, for branches without a computer of their own.

Branches connect their X account from a phone at the X connect link (apps-script/x-connect.gs.txt);
this collects those connections, and once you approve a branch it posts that branch's kit on X
shortly after each slot time, using the same calendar and caption rules as the GitHub robots.

  python x_central.py --setup                 once: your X app's Client ID and Secret (asked, never shown)
  python x_central.py --list                  branches, their X accounts, and whether they're approved
  python x_central.py --approve redditch --kit 2        switch a branch on (makes its config.json)
  python x_central.py --approve redditch --from-repo RedditchRestore/rb-redditch-autopost
                                              ... or copy the settings from the branch's own robot
  python x_central.py --pause redditch        stop posting for a branch (--approve again to restart)
  python x_central.py --check redditch        test that branch's X login
  python x_central.py --dry-run               show what's due or coming up for every approved branch
  python x_central.py                         collect new connections and post anything due
  python x_central.py --install               run that every 30 minutes, 07:50 to 22:50 (Windows)

Your files live in DATA (below), outside every repo: secrets.json (your X app keys and the collection
key), and branches/<name>/ (config.json, x.json, the sealed X login, and the record of what's posted).
Run it on ONE computer only: X logins work once each, so two computers would lock each other out.
"""
import argparse, contextlib, datetime as dt, getpass, io, json, os, pathlib, re, secrets, subprocess, sys, time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kit_autopost as K  # noqa: E402

DATA = pathlib.Path(os.environ.get("RB_X_CENTRAL", r"F:\Leaflets\Restore_Britain\x_central"))
CONNECT = "https://script.google.com/macros/s/AKfycbx1-BuFsvQ_X-BKAX6_mAXJRAVmJXNFY7lSyBC6mYX1s5Z4cGEWMObLc01Yl2xfLnm14Q/exec"
KITS = HERE.parent / "kits"
IMPRINT = "Promoted by Restore Britain {town} of Suite 4, Millennium House, Gapton Hall Road, Great Yarmouth, NR31 0NL"


def log(msg):
    line = f"{dt.datetime.now(K.LONDON):%Y-%m-%d %H:%M} {msg}"
    print(line)
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "log.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\s*restore\s+(britain\s+)?", "", name, flags=re.I).lower()).strip("-")


def secrets_file():
    f = DATA / "secrets.json"
    if not f.exists():
        sys.exit("Not set up yet: run  python x_central.py --setup")
    return json.loads(f.read_text())


def connect(action, **body):
    req = urllib.request.Request(CONNECT, data=json.dumps(dict(body, action=action)).encode(),
                                 headers={"Content-Type": "text/plain"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("The X connect web app didn't answer properly. It may need authorising: open it in a "
                           f"browser signed in as its owner and click Authorize.\n{CONNECT}") from None


def setup():
    old = json.loads((DATA / "secrets.json").read_text()) if (DATA / "secrets.json").exists() else {}
    print(f"In your X app's User authentication settings, the Callback URI must be exactly:\n  {CONNECT}\n"
          "and the app type 'Web App, Automated App or Bot', permissions 'Read and write'.\n")
    cid = input("Client ID: ").strip()
    csec = getpass.getpass("Client Secret (won't show; press Enter after pasting): ").strip()
    if not cid or not csec:
        sys.exit("Both are needed.")
    key = secrets.token_urlsafe(32)
    res = connect("setup", client_id=cid, client_secret=csec, pull_key=key, redirect_uri=CONNECT, old_key=old.get("pull_key", ""))
    if not res.get("ok"):
        sys.exit(f"The X connect web app refused: {res.get('error')}")
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "secrets.json").write_text(json.dumps({"client_id": cid, "client_secret": csec, "pull_key": key}, indent=1))
    print(f"Saved in {DATA / 'secrets.json'}. Branches connect at:\n  {CONNECT}?branch=Theirtown")


def bdir(name):
    d = DATA / "branches" / slug(name)
    if not d.exists():
        sys.exit(f"No branch called {name!r}. Run --list to see them.")
    return d


def meta(d):
    f = d / "x.json"
    return json.loads(f.read_text()) if f.exists() else {}


def collect(s):
    """Fetch new connections from the web app, seal each X login here, then tell the web app to forget it."""
    res = connect("pull", key=s["pull_key"])
    if not res.get("ok"):
        raise RuntimeError(f"Couldn't collect new connections: {res.get('error')}")
    done = []
    for p in res.get("pending", []):
        d = DATA / "branches" / slug(p["branch"])
        d.mkdir(parents=True, exist_ok=True)
        m = meta(d)
        if m.get("username") and m["username"].lower() != (p.get("username") or "").lower():
            log(f"NOTE {p['branch']}: X account changed from @{m['username']} to @{p.get('username')}: needs approving again")
            m["approved"] = False
        m.update(branch=p["branch"], username=p.get("username", ""), name=p.get("name", ""), connected=p["at"])
        m.setdefault("approved", False)
        (d / "x_login.json").write_text(json.dumps({"sealed": K.x_seal(s["client_secret"], p["refresh_token"]),
                                                    "from_secret": "", "renewed": p["at"]}, indent=1))
        (d / "x.json").write_text(json.dumps(m, indent=1))
        log(f"connected: Restore Britain {p['branch']} as @{p.get('username')}{'' if m['approved'] else ' (waiting for approval)'}")
        done.append(p["id"])
    if done:
        connect("ack", key=s["pull_key"], ids=done)


def branches():
    root = DATA / "branches"
    return sorted(d for d in root.iterdir() if d.is_dir()) if root.exists() else []


def approve(a):
    d = bdir(a.approve)
    m = meta(d)
    cfg = d / "config.json"
    if a.from_repo:
        raw = subprocess.run(["gh", "api", f"repos/{a.from_repo}/contents/config.json", "-H", "Accept: application/vnd.github.raw"],
                             capture_output=True, text=True, encoding="utf-8")
        if raw.returncode:
            sys.exit(f"Couldn't read config.json from {a.from_repo}: {raw.stderr.strip()}")
        c = json.loads(raw.stdout)
        c.pop("swaps", None) if not a.keep_swaps else None
        cfg.write_text(json.dumps(c, indent=2))
    elif a.kit:
        town = m.get("branch") or a.approve
        c = json.loads(cfg.read_text()) if cfg.exists() else {"day_one": dt.date.today().isoformat()}
        c.update(enabled=True, kit=a.kit, branch_name=f"Restore Britain {town}",
                 hashtag=c.get("hashtag") or re.sub(r"[^A-Za-z0-9]", "", town), imprint=IMPRINT.format(town=town))
        for k, v in {"midday_time": "12:15", "evening_time": "17:45", "evenings": True, "start_date": "",
                     "skip_dates": ["2026-12-25"], "skip_posts": []}.items():
            c.setdefault(k, v)
        cfg.write_text(json.dumps(c, indent=2))
    elif not cfg.exists():
        sys.exit("Say which kit: --kit <1-10>, or --from-repo <owner/repo> to copy a branch robot's settings.")
    K.load_config(cfg)  # checks it, exits with a plain message if something's wrong
    m["approved"] = True
    (d / "x.json").write_text(json.dumps(m, indent=1))
    c = json.loads(cfg.read_text())
    log(f"approved: {c['branch_name']} (Kit {c['kit']}) posting as @{m.get('username', '?')}")
    print(f"Settings: {cfg}  (edit times, skip_dates or x_max_chars there if needed)")


def run_branch(d, s, dry_run=False, check=False):
    """One branch: the same X code as the GitHub robots, with this branch's folder as its state."""
    os.environ["X_CLIENT_ID"], os.environ["X_CLIENT_SECRET"], os.environ["X_REFRESH_TOKEN"] = s["client_id"], s["client_secret"], ""
    a = argparse.Namespace(state=str(d / "scheduled.json"), dry_run=dry_run, x_check=check)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            if check:
                K.run_x(a, None, [], d)
            else:
                c = K.load_config(d / "config.json"); K.settle_day_one(c, a.state, dry_run)
                K.run_x(a, c, K.wanted(c, KITS, d, days=1, back=1), d)
        return True, out.getvalue().strip()
    except SystemExit as e:
        return False, (out.getvalue() + ("\n" + str(e.code) if e.code not in (None, 0) else "")).strip()
    except Exception as e:  # one branch's problem mustn't stop the others
        return False, (out.getvalue() + f"\n{type(e).__name__}: {e}").strip()


def install():
    if sys.platform != "win32":
        sys.exit("--install is for Windows. Elsewhere, run this script from cron every 30 minutes, 07:50 to 22:50.")
    pyw = pathlib.Path(sys.executable).with_name("pythonw.exe")
    cmd = f'"{pyw if pyw.exists() else sys.executable}" "{pathlib.Path(__file__).resolve()}" --quiet'
    r = subprocess.run(["schtasks", "/Create", "/F", "/TN", "RB X poster", "/SC", "DAILY", "/ST", "07:50",
                        "/RI", "30", "/DU", "15:01", "/TR", cmd], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    if r.returncode == 0:
        print("It runs every 30 minutes from 07:50 to 22:50 while you're signed in to Windows. "
              f"Log: {DATA / 'log.txt'}. To remove it:  schtasks /Delete /TN \"RB X poster\" /F")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--setup", action="store_true"); ap.add_argument("--list", action="store_true")
    ap.add_argument("--approve"); ap.add_argument("--kit", type=int); ap.add_argument("--from-repo")
    ap.add_argument("--keep-swaps", action="store_true"); ap.add_argument("--pause")
    ap.add_argument("--check"); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--install", action="store_true"); ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    if a.setup: return setup()
    if a.install: return install()
    s = secrets_file()
    if a.approve: return approve(a)
    if a.pause:
        d = bdir(a.pause); m = meta(d); m["approved"] = False
        (d / "x.json").write_text(json.dumps(m, indent=1)); return log(f"paused: {m.get('branch', a.pause)}")
    if a.check:
        ok, out = run_branch(bdir(a.check), s, check=True); print(out); sys.exit(0 if ok else 1)

    lock = DATA / "running.lock"   # two runs at once would both try to use the same single-use X login
    if lock.exists() and time.time() - lock.stat().st_mtime < 1800:
        return print("Another run is still going.")
    lock.write_text(str(os.getpid()))
    try:
        try:
            collect(s)
        except Exception as e:
            log(f"collect failed: {e}")
        if a.list:
            for d in branches():
                m, cfg = meta(d), d / "config.json"
                kit = json.loads(cfg.read_text()).get("kit") if cfg.exists() else "-"
                posted = json.loads((d / "posted_x.json").read_text()) if (d / "posted_x.json").exists() else {}
                last = max((v["at"] for v in posted.values()), default="never")[:16]
                print(f"{d.name:22} @{m.get('username', '?'):18} {'APPROVED' if m.get('approved') else 'waiting ':8}  kit {kit}  "
                      f"connected {m.get('connected', '?')[:10]}  last post {last}")
            return
        if not a.dry_run:
            subprocess.run(["git", "-c", "safe.directory=*", "-C", str(HERE.parent), "pull", "-q", "--ff-only"],
                           capture_output=True)  # latest kit captions and fixes; carries on if offline
        for d in branches():
            m = meta(d)
            if not m.get("approved"):
                continue
            ok, out = run_branch(d, s, dry_run=a.dry_run)
            if a.dry_run:
                print(f"=== {m.get('branch')} (@{m.get('username')}) ===\n{out}\n")
            elif not ok or "posted on X" in out:
                log(f"{m.get('branch')}: {out}")
            elif not a.quiet:
                print(f"{m.get('branch')}: {out}")
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
