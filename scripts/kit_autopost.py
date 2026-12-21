"""Schedule a Restore Britain branch kit on a Facebook Page, automatically.

Run by the GitHub Actions workflow in a branch's own copy of rb-kit-autopost-template. It reads the
branch's config.json, takes posts from its kit's calendar (in this repo, kits/Kit_N), fills in the
branch's hashtag and imprint, and schedules every post in the next --days days on the Page as a
scheduled photo post. Every slot scheduled is recorded in the branch repo's state file, so nothing
is ever posted twice. Facebook's rate limit just pauses it: the next run carries on.

  python3 kit_autopost.py --kits <rb-kits>/kits --config config.json --state state/scheduled.json --days 14
  ... --dry-run    show what would be scheduled, change nothing
  ... --check      test the token and show the Page name
  ... --post-now ID  publish images/ID.png with captions/ID.txt from the branch repo straight away, once

Optional extras in a branch's own repo, beside config.json (without them it posts the plain kit):
  images/ID.png    the branch's own version of a graphic, used instead of the kit's. It must carry the
                   imprint: set "imprint_on_images": true in config.json to leave it out of those captions
  captions/ID.txt  the branch's own caption, used as it is
  extra.csv        the branch's own posts: date,time,post_id (each needs an image and a caption as above)
  "swaps" in config.json: {"2026-12-23 midday": "P18-17"} puts a different post in a kit slot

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


def caption(text, c, imprint=True):
    tag = (c.get("hashtag") or "").strip()
    if tag and not tag.startswith("#"): tag = "#" + tag
    text = text.replace("#YOURTOWN ", f"{tag} " if tag else "").replace("#YOURTOWN", tag)
    lines = [ln for ln in text.rstrip().split("\n")]
    lines = [c["imprint"].strip() if ln.startswith("[Promoted by") else ln for ln in lines
             if imprint or not ln.startswith("[Promoted by")]
    local = (c.get("local_line") or "").strip()
    out = "\n".join(lines).rstrip()
    if local:
        out = out.replace("\n\n", f"\n\n{local}\n\n", 1)
    assert "YOURTOWN" not in out and "[Promoted" not in out
    return out


def upload(page, token, img, text, when=None):
    fields = {"caption": text}
    if when: fields.update(published="false", scheduled_publish_time=str(int(when.timestamp())))
    return graph(f"{page}/photos", token, fields, files={"source": (img.name, img.read_bytes())})


def slots(c, kits, kd, own, times):
    """Every post as (key, day, time, post id, image, caption), kit and branch extras together, in date order."""
    out, swaps = [], c.get("swaps", {})
    for r in csv.DictReader(open(kd / "calendar.csv", encoding="utf-8")):
        if r["slot"] == "evening" and c.get("evenings") is False:
            continue
        key = f"{r['date']} {r['slot']}"
        pid = swaps.get(key, r["post_id"])
        mine = own / "images" / f"{pid}.png"
        img = mine if mine.exists() else kits / "Images" / f"{pid}.png"
        cap = own / "captions" / f"{pid}.txt"
        if cap.exists():
            text = cap.read_text(encoding="utf-8").strip()
        else:
            on_image = mine.exists() and c.get("imprint_on_images") is True
            text = caption((kd / "captions" / f"{pid}.txt").read_text(encoding="utf-8"), c, imprint=not on_image)
        out.append((key, r["date"], times[r["slot"]], pid, img, text))
    if (own / "extra.csv").exists():
        for r in csv.DictReader(open(own / "extra.csv", encoding="utf-8")):
            pid = r["post_id"]
            out.append((f"{r['date']} {r['time']}", r["date"], r["time"], pid, own / "images" / f"{pid}.png",
                        (own / "captions" / f"{pid}.txt").read_text(encoding="utf-8").strip()))
    return sorted(out, key=lambda x: (x[1], x[2]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kits", required=True); ap.add_argument("--config", required=True)
    ap.add_argument("--state", required=True); ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--check", action="store_true")
    ap.add_argument("--post-now", default="")
    a = ap.parse_args()
    c = None if a.check or a.post_now else load_config(a.config)
    page, token = os.environ.get("FB_PAGE_ID"), os.environ.get("FB_PAGE_TOKEN")
    if page and page.strip().startswith("EAA"):
        sys.exit("FB_PAGE_ID holds the Page key, not the Page ID. Edit FB_PAGE_ID and put the Page ID "
                 "(the number shown next to your Page in step 4) in it, then add the key as a separate "
                 "secret called FB_PAGE_TOKEN. See https://daemeous.github.io/rb-kits/autopost.html step 5.")
    if token and page and token.strip().isdigit() and not page.strip().isdigit():
        sys.exit("FB_PAGE_ID and FB_PAGE_TOKEN look swapped round: FB_PAGE_ID should be the number, "
                 "FB_PAGE_TOKEN the long key starting EAA.")
    missing = [n for n, v in (("FB_PAGE_ID", page), ("FB_PAGE_TOKEN", token)) if not v]
    if missing:
        sys.exit(f"The {' and '.join(missing)} secret{'s' if len(missing) > 1 else ''} "
                 f"{'are' if len(missing) > 1 else 'is'} missing or empty. Add {'them' if len(missing) > 1 else 'it'} under Settings > Secrets and variables > Actions "
                 "(step 5 of https://daemeous.github.io/rb-kits/autopost.html). FB_PAGE_TOKEN is the long Page key from step 4.")
    me = graph(page, token, {"fields": "name,id"})
    who = graph("me", token, {"fields": "id,name"})
    if str(who.get("id")) != str(me.get("id")):
        sys.exit(f"FB_PAGE_TOKEN is a personal token for {who.get('name', 'a Facebook account')}, not the Page key, "
                 "so Facebook won't let it schedule posts (and it expires within hours). In step 4 of "
                 "https://daemeous.github.io/rb-kits/autopost.html, paste that token into the box and click "
                 "'Get my Page key', then put what 'Copy Page key' gives you into FB_PAGE_TOKEN.")
    if a.check:
        print(f"Token OK. Page: {me['name']} ({me['id']})"); return
    own = pathlib.Path(a.config).resolve().parent
    state = pathlib.Path(a.state); state.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(state.read_text()) if state.exists() and state.read_text().strip() else {}
    if a.post_now:
        key = f"now {a.post_now}"
        if key in done:
            sys.exit(f"{a.post_now} has already been posted ({done[key]['at']}). Nothing posted.")
        img, text = own / "images" / f"{a.post_now}.png", (own / "captions" / f"{a.post_now}.txt").read_text(encoding="utf-8").strip()
        if a.dry_run:
            print(text); return
        res = upload(page, token, img, text)
        done[key] = {"post_id": a.post_now, "fb_id": res.get("post_id") or res.get("id"), "at": dt.datetime.now(LONDON).isoformat()}
        state.write_text(json.dumps(done, indent=1))
        print(f"posted {a.post_now}: https://www.facebook.com/{done[key]['fb_id']}"); return
    kits = pathlib.Path(a.kits); kd = kits / f"Kit_{c['kit']}"
    today = dt.datetime.now(LONDON).date()
    start = max(today, dt.date.fromisoformat(c["start_date"])) if c.get("start_date") else today
    end = today + dt.timedelta(days=a.days)
    skip_dates, skip_posts = set(c.get("skip_dates", [])), set(c.get("skip_posts", []))
    times = {"midday": c["midday_time"], "evening": c["evening_time"]}
    soon = dt.datetime.now(LONDON) + dt.timedelta(minutes=15)
    n = 0
    for key, date, at, pid, img, text in slots(c, kits, kd, own, times):
        if not (start <= dt.date.fromisoformat(date) <= end) or date in skip_dates or pid in skip_posts:
            continue
        when = dt.datetime.fromisoformat(f"{date} {at}").replace(tzinfo=LONDON)
        if key in done or when < soon:
            continue
        if a.dry_run:
            print(f"would schedule {when:%a %d %b %H:%M} {pid}\n    " + text.replace("\n", "\n    ") + "\n"); n += 1; continue
        try:
            res = upload(page, token, img, text, when)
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
