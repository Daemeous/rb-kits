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

X (optional). X has no scheduling, so the workflow runs every hour in the day and each run posts the
OLDEST slots whose time has passed (within 10 hours) and that aren't on X yet: up to two per run.
  ... --x            post the oldest due slots to X
  ... --x --dry-run  show the next X posts, change nothing
  ... --x-check      test the X keys and show the account name
Secrets: X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET (an X app set to "Read and write").
X posts are shortened to fit "x_max_chars" (default 280), never contain links (X charges far more for
them), and end with the imprint unless it's printed on the image. Record: state/posted_x.json.
"""
import base64, csv, hashlib, hmac, json, os, re, secrets, sys, time, pathlib, argparse, datetime as dt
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


# ---------- X ----------
X_KEYS = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")
X_WINDOW = dt.timedelta(hours=10)
X_PER_RUN = 2   # GitHub's hourly timer often skips runs, so catch up a little, oldest first


def pct(v):
    return urllib.parse.quote(str(v), safe="~-._")


def oauth_header(method, url, keys, params=None, nonce=None, ts=None):
    """OAuth 1.0a (HMAC-SHA1) header. params: query and form fields to sign (not JSON or multipart bodies)."""
    ck, cs, tk, tsec = keys
    o = {"oauth_consumer_key": ck, "oauth_nonce": nonce or secrets.token_hex(16), "oauth_signature_method": "HMAC-SHA1",
         "oauth_timestamp": str(ts or int(time.time())), "oauth_token": tk, "oauth_version": "1.0"}
    allp = dict(params or {}, **o)
    base = "&".join((method.upper(), pct(url), pct("&".join(f"{k}={v}" for k, v in sorted((pct(k), pct(v)) for k, v in allp.items())))))
    o["oauth_signature"] = base64.b64encode(hmac.new(f"{pct(cs)}&{pct(tsec)}".encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{pct(k)}="{pct(v)}"' for k, v in sorted(o.items()))


def x_call(method, url, keys, json_body=None, files=None, fields=None):
    head = {"Authorization": oauth_header(method, url, keys)}
    data = None
    if json_body is not None:
        data, head["Content-Type"] = json.dumps(json_body).encode(), "application/json"
    elif files:
        b = "rbxboundary"
        data = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (fields or {}).items())
        for k, (name, blob, mime) in files.items():
            data += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + blob + b"\r\n"
        data += f"--{b}--\r\n".encode(); head["Content-Type"] = f"multipart/form-data; boundary={b}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=head, method=method), timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        hint = {401: "X didn't accept the keys. Check all four X secrets came from the same app and the branch's own X account.",
                402: "Your X developer account is out of credit. Top it up in the X developer console.",
                403: "X refused. If it mentions permissions, set the app to 'Read and write', then REGENERATE the Access Token and Secret and update both secrets.",
                429: "X's rate limit: the next run will try again."}.get(e.code, "")
        raise RuntimeError(f"X said {e.code}: {body}\n{hint}") from None


def x_keys():
    keys = [os.environ.get(k, "").strip() for k in X_KEYS]
    missing = [k for k, v in zip(X_KEYS, keys) if not v]
    if missing:
        sys.exit(f"X secret{'s' if len(missing) > 1 else ''} missing: {', '.join(missing)}. "
                 "See https://daemeous.github.io/rb-kits/x.html")
    return keys


def x_text(text, c, on_image, limit):
    """Shorten a Facebook caption for X: no links, local hashtag, imprint (unless it's on the image)."""
    imp = c["imprint"].strip()
    tag = (c.get("hashtag") or "").strip().lstrip("#")
    tags = " ".join(t for t in (f"#{tag}" if tag else "", "#RestoreBritain") if t)
    tail = tags + ("" if on_image else "\n" + imp)
    paras = []
    for para in re.split(r"\n\s*\n", text.strip()):
        para = para.strip()
        if (not para or para.startswith("Promoted by") or re.search(r"https?://|www\.|\b[\w-]+\.(?:uk|com|org|net)\b", para)
                or all(w.startswith("#") for w in para.split())):
            continue
        paras.append(para.replace(imp, "").strip())
    room = limit - len(tail) - 2
    body = ""
    for para in paras:
        add = (body + "\n\n" + para) if body else para
        if len(add) <= room: body = add
        elif not body:
            cut = para[:room - 1]
            cut = cut[:max(cut.rfind(". ") + 1, cut.rfind(" "))] if " " in cut else cut
            body = cut.rstrip(" ,;:") + "\u2026"
    while body.endswith(":") and "\n\n" in body:      # don't end on a lead-in to a list that isn't there
        body = body.rsplit("\n\n", 1)[0]
    out = (body + "\n\n" + tail).strip()
    assert len(out) <= limit and "http" not in out
    return out


def run_x(a, c, slot_list, own):
    keys = None if a.dry_run and not a.x_check else x_keys()
    if a.x_check:
        me = x_call("GET", "https://api.x.com/2/users/me", keys)
        print(f"X keys OK. Account: @{me['data']['username']} ({me['data']['name']})"); return
    state = pathlib.Path(a.state).with_name("posted_x.json")
    done = json.loads(state.read_text()) if state.exists() and state.read_text().strip() else {}
    now = dt.datetime.now(LONDON)
    limit = int(c.get("x_max_chars") or 280)
    due, upcoming = [], []
    for key, date, at, pid, img, text, on_image in slot_list:
        when = dt.datetime.fromisoformat(f"{date} {at}").replace(tzinfo=LONDON)
        if key in done: continue
        if when <= now <= when + X_WINDOW: due.append((when, key, pid, img, text, on_image))
        elif now < when <= now + dt.timedelta(days=3): upcoming.append((when, key, pid, img, text, on_image))
    if a.dry_run:
        for when, key, pid, img, text, on_image in (due + upcoming)[:6]:
            print(f"X {'due now' if when <= now else 'at'} {when:%a %d %b %H:%M} {pid}\n    " + x_text(text, c, on_image, limit).replace("\n", "\n    ") + "\n")
        return
    if not due:
        print(f"{now:%a %d %b %H:%M}: nothing due on X"); return
    for i, (when, key, pid, img, text, on_image) in enumerate(sorted(due)[:X_PER_RUN]):
        if i: time.sleep(60)
        try:
            x_post(keys, done, state, key, pid, img, x_text(text, c, on_image, limit), now)
        except RuntimeError as e:
            sys.exit(f"Couldn't post {pid} ({key}) on X. {e}")


def x_post(keys, done, state, key, pid, img, body, now):
    up = x_call("POST", "https://api.x.com/2/media/upload", keys, files={"media": (img.name, img.read_bytes(), "image/png")},
                fields={"media_category": "tweet_image"})
    media_id = (up.get("data") or {}).get("id") or up.get("media_id_string")
    res = x_call("POST", "https://api.x.com/2/tweets", keys, json_body={"text": body, "media": {"media_ids": [str(media_id)]}})
    done[key] = {"post_id": pid, "x_id": res["data"]["id"], "at": now.isoformat()}
    state.write_text(json.dumps(done, indent=1))
    print(f"posted on X: {key} {pid} -> https://x.com/i/status/{res['data']['id']}")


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
        on_image = mine.exists() and c.get("imprint_on_images") is True
        if cap.exists():
            text = cap.read_text(encoding="utf-8").strip()
        else:
            text = caption((kd / "captions" / f"{pid}.txt").read_text(encoding="utf-8"), c, imprint=not on_image)
        out.append((key, r["date"], times[r["slot"]], pid, img, text, on_image))
    if (own / "extra.csv").exists():
        for r in csv.DictReader(open(own / "extra.csv", encoding="utf-8")):
            pid = r["post_id"]
            out.append((f"{r['date']} {r['time']}", r["date"], r["time"], pid, own / "images" / f"{pid}.png",
                        (own / "captions" / f"{pid}.txt").read_text(encoding="utf-8").strip(), c.get("imprint_on_images") is True))
    return sorted(out, key=lambda x: (x[1], x[2]))


def wanted(c, kits, own, days, back=0):
    """The branch's slots from start date (or `back` days ago) to `days` ahead, minus skipped dates and posts."""
    today = dt.datetime.now(LONDON).date()
    first = today - dt.timedelta(days=back)
    if c.get("start_date"): first = max(first, dt.date.fromisoformat(c["start_date"]))
    last = today + dt.timedelta(days=days)
    skip_dates, skip_posts = set(c.get("skip_dates", [])), set(c.get("skip_posts", []))
    times = {"midday": c["midday_time"], "evening": c["evening_time"]}
    return [s for s in slots(c, kits, kits / f"Kit_{c['kit']}", own, times)
            if first <= dt.date.fromisoformat(s[1]) <= last and s[1] not in skip_dates and s[3] not in skip_posts]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kits", required=True); ap.add_argument("--config", required=True)
    ap.add_argument("--state", required=True); ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--check", action="store_true")
    ap.add_argument("--post-now", default="")
    ap.add_argument("--x", action="store_true"); ap.add_argument("--x-check", action="store_true")
    a = ap.parse_args()
    if a.x_check:
        return run_x(a, None, [], None)
    c = None if a.check or a.post_now else load_config(a.config)
    if a.x:
        own = pathlib.Path(a.config).resolve().parent
        return run_x(a, c, wanted(c, pathlib.Path(a.kits), own, days=1, back=1), own)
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
    today = dt.datetime.now(LONDON).date()
    start = max(today, dt.date.fromisoformat(c["start_date"])) if c.get("start_date") else today
    end = today + dt.timedelta(days=a.days)
    soon = dt.datetime.now(LONDON) + dt.timedelta(minutes=15)
    n = 0
    for key, date, at, pid, img, text, _ in wanted(c, pathlib.Path(a.kits), own, days=a.days):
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
