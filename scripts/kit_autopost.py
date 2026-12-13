"""Schedule a Restore Britain branch kit on a Facebook Page, automatically.

Run by the GitHub Actions workflow in a branch's own copy of rb-kit-autopost-template. It reads the
branch's config.json, takes posts from its kit's calendar (in this repo, kits/Kit_N), fills in the
branch's hashtag and imprint, and schedules every post in the next --days days on the Page as a
scheduled photo post. Every slot scheduled is recorded in the branch repo's state file, so nothing
is ever posted twice. Facebook's rate limit just pauses it: the next run carries on.

  python3 kit_autopost.py --kits <rb-kits>/kits --config config.json --state state/scheduled.json --days 14
  ... --dry-run    show what would be scheduled, change nothing
  ... --check      test the token and show the Page name

Credentials (GitHub secrets, never in the repo): FB_PAGE_ID, FB_PAGE_TOKEN.
"""
import csv, json, os, re, sys, time, pathlib, argparse, datetime as dt
from zoneinfo import ZoneInfo
import urllib.request, urllib.parse, urllib.error

LONDON = ZoneInfo("Europe/London")
V = "v24.0"


def graph(path, token, fields=None, files=None, method=None):
    url = f"https://graph.facebook.com/{V}/{path}"
    fields = dict(fields or {}, access_token=token)
    if files is None:
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(fields), method=method)
    else:
        b = "rbkitboundary"
        body = b"".join(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode() for k, v in fields.items())
        for k, (name, data) in files.items():
            body += (f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{name}\"\r\n"
                     "Content-Type: image/png\r\n\r\n").encode() + data + b"\r\n"
        body += f"--{b}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        err = json.loads(e.read() or b"{}").get("error", {})
        raise RuntimeError(f"{err.get('message')} (code {err.get('code')})") from None


def load_config(path):
    c = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not c.get("enabled", False):
        print('Not switched on yet: "enabled" is false in config.json (see step 6 of the setup page). Nothing posted.')
        sys.exit(0)
    problems = []
    if c.get("kit") not in (1, 2, 3, 4, 5): problems.append('"kit" must be a number from 1 to 5')
    imp = (c.get("imprint") or "").strip()
    if not imp.lower().startswith("promoted by") or "YOUR" in imp or "[" in imp:
        problems.append('"imprint" must be your real imprint line, starting "Promoted by ..." (the law requires it on every post)')
    for k in ("midday_time", "evening_time"):
        if not re.fullmatch(r"\d\d:\d\d", c.get(k, "")): problems.append(f'"{k}" must look like "12:15"')
    if problems:
        sys.exit("config.json needs fixing:\n  - " + "\n  - ".join(problems))
    return c


def caption(text, c):
    tag = (c.get("hashtag") or "").strip()
    if tag and not tag.startswith("#"): tag = "#" + tag
    text = text.replace("#YOURTOWN ", f"{tag} " if tag else "").replace("#YOURTOWN", tag)
    lines = [ln for ln in text.rstrip().split("\n")]
    lines = [c["imprint"].strip() if ln.startswith("[Promoted by") else ln for ln in lines]
    local = (c.get("local_line") or "").strip()
    out = "\n".join(lines)
    if local:
        out = out.replace("\n\n", f"\n\n{local}\n\n", 1)
    assert "YOURTOWN" not in out and "[Promoted" not in out
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kits", required=True); ap.add_argument("--config", required=True)
    ap.add_argument("--state", required=True); ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    c = None if a.check else load_config(a.config)
    page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    if not (page and token):
        sys.exit("The FB_PAGE_ID and FB_PAGE_TOKEN secrets aren't set: see step 5 of the setup page.")
    if a.check:
        me = graph(page, token, {"fields": "name,id"})
        print(f"Token OK. Page: {me['name']} ({me['id']})"); return
    kits = pathlib.Path(a.kits); kd = kits / f"Kit_{c['kit']}"
    state = pathlib.Path(a.state); state.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(state.read_text()) if state.exists() and state.read_text().strip() else {}
    today = dt.datetime.now(LONDON).date()
    start = max(today, dt.date.fromisoformat(c["start_date"])) if c.get("start_date") else today
    end = today + dt.timedelta(days=a.days)
    skip_dates, skip_posts = set(c.get("skip_dates", [])), set(c.get("skip_posts", []))
    times = {"midday": c["midday_time"], "evening": c["evening_time"]}
    soon = dt.datetime.now(LONDON) + dt.timedelta(minutes=15)
    n = 0
    for r in csv.DictReader(open(kd / "calendar.csv", encoding="utf-8")):
        day = dt.date.fromisoformat(r["date"])
        if not (start <= day <= end) or r["date"] in skip_dates or r["post_id"] in skip_posts:
            continue
        if r["slot"] == "evening" and c.get("evenings") is False:
            continue
        key = f"{r['date']} {r['slot']}"
        when = dt.datetime.fromisoformat(f"{r['date']} {times[r['slot']]}").replace(tzinfo=LONDON)
        if key in done or when < soon:
            continue
        pid = r["post_id"]
        text = caption((kd / "captions" / f"{pid}.txt").read_text(encoding="utf-8"), c)
        img = kits / "Images" / f"{pid}.png"
        if a.dry_run:
            print(f"would schedule {when:%a %d %b %H:%M} {pid}\n    " + text.replace("\n", "\n    ") + "\n"); n += 1; continue
        try:
            res = graph(f"{page}/photos", token, {"caption": text, "published": "false",
                                                 "scheduled_publish_time": str(int(when.timestamp()))},
                        files={"source": (img.name, img.read_bytes())})
        except RuntimeError as e:
            print(f"Facebook refused {key} {pid}: {e}")
            if "code 4)" in str(e) or "code 32)" in str(e) or "code 368)" in str(e):
                print("Rate-limited: stopping here. The next run carries on."); break
            sys.exit(1)
        done[key] = {"post_id": pid, "fb_id": res.get("id"), "at": dt.datetime.now(LONDON).isoformat()}
        state.write_text(json.dumps(done, indent=1))
        print(f"scheduled {when:%a %d %b %H:%M} {pid}"); n += 1
        time.sleep(3)
    print(f"{'Would schedule' if a.dry_run else 'Scheduled'} {n} post(s) between {start} and {end}.")


main()
