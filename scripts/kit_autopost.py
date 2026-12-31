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

Day one: "day_one": "2027-01-20" in config.json runs the kit from its first post on that day instead of on the kit's
own dates, so branches that start at different times are never on the same post. It stops the day before polling day.
Without it (every branch set up before 31 Dec 2026) the kit's own dates are used, exactly as before. Once
posting has begun it's fixed (state/day_one.json), so changing or adding it later does nothing.

Refresh (off unless a branch asks): "refresh_queued_before": "2026-12-30 16:00" in config.json swaps posts that
were queued on Facebook before that time for the current image, one at a time: the new post is queued first and
only then is the old one deleted, so a failure never leaves a gap. Posts due within 30 minutes, and any a person has deleted, moved or reworded, are left alone. The new copy is
recorded with a later time, so each post is only ever swapped once and the setting can stay in place.
Stafford can ask for the same thing centrally, for some branches or all, in central.json at the top of rb-kits
(see its README). That only touches posts using the kit's own images; "central_refresh": false opts a branch out.

Reels (off unless a branch asks): "reels": true in config.json also schedules one video reel a day, at "reels_time"
(default 19:00), up to a week ahead, until every reel in rb-kits/reels.json has been used once. Each branch gets its
own order. New reels are picked up by themselves. Leave one out by adding its code (like "R2-08") to "skip_posts".
A problem with a reel never stops the cards, which are scheduled first. Record: state/reels.json.

Check-in: after each scheduling run the robot tells Restore Britain Stafford the branch's name and kit number, and
nothing else, so neighbouring branches aren't given the same kit. "check_in": false in config.json turns it off.

Credentials (GitHub secrets, never in the repo): FB_PAGE_ID, FB_PAGE_TOKEN.

X (optional). X has no scheduling, so the workflow runs every hour in the day and each run posts the
OLDEST slots whose time has passed (within 10 hours) and that aren't on X yet: up to two per run.
  ... --x            post the oldest due slots to X
  ... --x --dry-run  show the next X posts, change nothing
  ... --x-check      test the X login and show the account name
Secrets: X_CLIENT_ID, X_CLIENT_SECRET (an X app's OAuth 2.0 keys) and, once, X_REFRESH_TOKEN from
scripts/x_login.py. X's refresh tokens work only once, so each run saves the new one, sealed with the
client secret, in state/x_login.json.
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
X_WINDOW = dt.timedelta(hours=10)
X_PER_RUN = 2   # GitHub's hourly timer often skips runs, so catch up a little, oldest first
X_TOKEN_URL = "https://api.x.com/2/oauth2/token"
X_GUIDE = "https://daemeous.github.io/rb-kits/x.html"


class XAuthError(RuntimeError):
    pass


def _xk(secret):
    return hashlib.sha256(b"rb-x-state:" + secret.encode()).digest()


def _xstream(k, nonce, data):
    ks = b"".join(hmac.new(k, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest() for i in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, ks))


def x_seal(secret, plain):
    """Keep the X login in the (private) repo without it being readable there. HMAC-SHA256 stream + tag, stdlib only."""
    k, nonce = _xk(secret), secrets.token_bytes(16)
    ct = _xstream(k, nonce, plain.encode())
    return base64.b64encode(nonce + hmac.new(k, b"tag" + nonce + ct, hashlib.sha256).digest() + ct).decode()


def x_unseal(secret, blob):
    raw = base64.b64decode(blob)
    k, nonce, tag, ct = _xk(secret), raw[:16], raw[16:48], raw[48:]
    if not hmac.compare_digest(tag, hmac.new(k, b"tag" + nonce + ct, hashlib.sha256).digest()):
        return None
    return _xstream(k, nonce, ct).decode()


def x_secrets():
    cid, csec = os.environ.get("X_CLIENT_ID", "").strip(), os.environ.get("X_CLIENT_SECRET", "").strip()
    missing = [n for n, v in (("X_CLIENT_ID", cid), ("X_CLIENT_SECRET", csec)) if not v]
    if missing:
        sys.exit(f"X secret{'s' if len(missing) > 1 else ''} missing: {', '.join(missing)}. See {X_GUIDE}")
    return cid, csec


def x_token(cid, csec, tokfile):
    """Swap the saved X login for a fresh 2-hour access token. X's refresh tokens work once, so save the new one at once."""
    fresh = os.environ.get("X_REFRESH_TOKEN", "").strip()
    saved = json.loads(tokfile.read_text()) if tokfile.exists() and tokfile.read_text().strip() else {}
    fresh_id = hashlib.sha256(fresh.encode()).hexdigest()[:16] if fresh else ""
    tries = []
    if fresh and fresh_id != saved.get("from_secret"):
        tries.append(fresh)                                    # a new login has been pasted in: use it first
    if saved.get("sealed"):
        old = x_unseal(csec, saved["sealed"])
        if old: tries.append(old)
    if not tries:
        raise XAuthError("There's no X login to use yet. Run x_login.py on your computer and save what it gives you "
                         f"as the secret X_REFRESH_TOKEN ({X_GUIDE}, step 5).")
    basic = base64.b64encode(f"{urllib.parse.quote(cid, safe='')}:{urllib.parse.quote(csec, safe='')}".encode()).decode()
    last = ""
    for rt in tries:
        body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": rt, "client_id": cid}).encode()
        req = urllib.request.Request(X_TOKEN_URL, data=body, method="POST", headers={
            "Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                tok = json.load(r)
        except urllib.error.HTTPError as e:
            last = e.read().decode("utf-8", "replace")[:300]
            continue
        tokfile.parent.mkdir(parents=True, exist_ok=True)
        tokfile.write_text(json.dumps({"sealed": x_seal(csec, tok["refresh_token"]), "from_secret": fresh_id,
                                       "renewed": dt.datetime.now(LONDON).isoformat(timespec="seconds")}, indent=1))
        return tok["access_token"]                             # (saved before anything else can fail)
    raise XAuthError(f"X wouldn't renew the login ({last}). It has expired or been revoked: run x_login.py again and "
                     f"replace the X_REFRESH_TOKEN secret with what it gives you ({X_GUIDE}, step 5). "
                     "If you reset the app's Client Secret, update X_CLIENT_SECRET too.")


def x_call(method, url, token, json_body=None, files=None, fields=None):
    head = {"Authorization": f"Bearer {token}"}
    data = None
    if json_body is not None:
        data, head["Content-Type"] = json.dumps(json_body).encode(), "application/json"
    elif files:
        b = "rbxboundary" + secrets.token_hex(8)
        data = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (fields or {}).items())
        for k, (name, blob, mime) in files.items():
            data += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + blob + b"\r\n"
        data += f"--{b}--\r\n".encode(); head["Content-Type"] = f"multipart/form-data; boundary={b}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=head, method=method), timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        hint = {401: "X didn't accept the login. Run x_login.py again and update X_REFRESH_TOKEN.",
                402: "Your X developer account is out of credit. Top it up in the X developer console.",
                403: "X refused. If it mentions scopes or permissions, run x_login.py again and update X_REFRESH_TOKEN. "
                     "If it mentions enrolment, the app needs to be in the Pay Per Use package.",
                429: "X's rate limit: the next run will try again."}.get(e.code, "")
        raise RuntimeError(f"X said {e.code}: {body}\n{hint}") from None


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
    tokfile = pathlib.Path(a.state).with_name("x_login.json")
    token = None
    if a.x_check or not a.dry_run:
        try:
            token = x_token(*x_secrets(), tokfile)
        except XAuthError as e:
            sys.exit(str(e))
    if a.x_check:
        me = x_call("GET", "https://api.x.com/2/users/me", token)
        print(f"X login OK. Account: @{me['data']['username']} ({me['data']['name']})"); return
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
            x_post(token, done, state, key, pid, img, x_text(text, c, on_image, limit), now)
        except RuntimeError as e:
            sys.exit(f"Couldn't post {pid} ({key}) on X. {e}")


def x_post(token, done, state, key, pid, img, body, now):
    up = x_call("POST", "https://api.x.com/2/media/upload", token, files={"media": (img.name, img.read_bytes(), "image/png")},
                fields={"media_category": "tweet_image"})
    media_id = (up.get("data") or {}).get("id") or up.get("media_id_string")
    res = x_call("POST", "https://api.x.com/2/tweets", token, json_body={"text": body, "media": {"media_ids": [str(media_id)]}})
    done[key] = {"post_id": pid, "x_id": res["data"]["id"], "at": now.isoformat()}
    state.write_text(json.dumps(done, indent=1))
    print(f"posted on X: {key} {pid} -> https://x.com/i/status/{res['data']['id']}")


def load_config(path):
    c = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not c.get("enabled", False):
        print('Not switched on yet: "enabled" is false in config.json (see step 6 of the setup page). Nothing posted.')
        sys.exit(0)
    problems = []
    if c.get("kit") not in range(1, 11): problems.append('"kit" must be a number from 1 to 10')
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


def fb_queue(page, token):
    """Everything waiting in the Page's Facebook queue: {photo id: (time, caption)}."""
    out, after = {}, None
    while True:
        q = {"fields": "id,message,scheduled_publish_time", "limit": 100}
        if after: q["after"] = after
        res = graph(f"{page}/scheduled_posts", token, q)
        for x in res.get("data", []):
            out[str(x["id"]).split("_")[-1]] = (int(x.get("scheduled_publish_time") or 0), x.get("message") or "")
        paging = res.get("paging", {})
        after = paging.get("cursors", {}).get("after") if paging.get("next") else None
        if not after: return out


def squash(t):
    return " ".join(t.split())


def mark(data):
    """Short fingerprint, kept in the state file so a later run can tell whether a caption or image has changed."""
    return hashlib.sha256(squash(data).encode() if isinstance(data, str) else data).hexdigest()[:16]


def cutoff(text):
    t = dt.datetime.fromisoformat(text)
    return t if t.tzinfo else t.replace(tzinfo=LONDON)


def central_refreshes(c, kits):
    """Refreshes in rb-kits/central.json meant for this branch, as (queued before, post ids or None for every post).
    A mistake in that file must never stop a branch posting, so a bad entry is reported and ignored."""
    f = pathlib.Path(kits).resolve().parent / "central.json"
    if c.get("central_refresh") is False or not f.exists(): return []
    plain = lambda t: re.sub(r"[^a-z0-9]", "", str(t).lower())
    me, out = [plain(c.get(k, "")) for k in ("branch_name", "hashtag", "imprint")], []
    try:
        entries = json.loads(f.read_text(encoding="utf-8")).get("refreshes", [])
    except (ValueError, AttributeError) as e:
        print(f"central.json ignored: {e}"); return []
    for e in entries:
        try:
            who = e["branches"]
            if who != "all" and not (isinstance(who, list) and any(plain(w) and plain(w) in m for w in who for m in me)): continue
            out.append((cutoff(e["queued_before"]), set(e["posts"]) if e.get("posts") else None))
            print(f"Central refresh from Stafford: {e.get('why', 'updated cards')}")
        except (KeyError, TypeError, ValueError, AttributeError) as x:
            print(f"central.json: ignored a bad entry ({x!r})")
    return out


def known_captions(c, pid, text, kits):
    """Fingerprints of every caption the kit has given this post. Posts queued before 30 Dec 2026 have none recorded, so
    without old_captions.json a caption corrected centrally would look as if the branch had reworded it."""
    try:
        old = json.loads((pathlib.Path(kits).resolve().parent / "old_captions.json").read_text(encoding="utf-8")).get(pid, [])
        return {mark(text)} | {mark(caption(t, c, imprint=i)) for t in old for i in (True, False)}
    except (OSError, ValueError, AttributeError, TypeError):
        return {mark(text)}


def refresh_plan(c, page, token, done, slot_list, kits):
    """The slots whose queued post should be swapped for the current version. See "Refresh" at the top."""
    own_cut = cutoff(c["refresh_queued_before"]) if c.get("refresh_queued_before") else None
    central = central_refreshes(c, kits)
    if not own_cut and not central: return set()
    kit_images = pathlib.Path(kits) / "Images"
    margin = dt.datetime.now(LONDON) + dt.timedelta(minutes=30)
    old = []
    for s in slot_list:
        key, date, at, pid, img = s[:5]
        when = dt.datetime.fromisoformat(f"{date} {at}").replace(tzinfo=LONDON)
        if key not in done or when <= margin: continue
        cuts = [own_cut] if own_cut else []
        if img.parent == kit_images: cuts += [t for t, posts in central if posts is None or pid in posts]
        if any(dt.datetime.fromisoformat(done[key]["at"]) < t for t in cuts): old.append((s, when))
    if not old: return set()
    try:
        queue = fb_queue(page, token)
    except RuntimeError as e:
        print(f"Refresh skipped: couldn't read the Facebook queue ({e})."); return set()
    plan = set()
    for (key, _, _, pid, img, text, _), when in old:
        was = done[key]
        ts, message = queue.get(str(was.get("fb_id")), (None, ""))
        if ts is None: why = "it's no longer in the queue"
        elif ts != int(when.timestamp()): why = "its time was changed"
        elif was["post_id"] != pid: why = "the calendar now has a different post here"
        elif mark(message) not in ({was["caption"]} if was.get("caption") else known_captions(c, pid, text, kits)): why = "its caption was changed"
        elif not img.exists(): why = "there's no image to replace it with"
        elif was.get("image") == mark(img.read_bytes()) and was.get("caption") == mark(text): why = "it's already up to date"
        else: plan.add(key); continue
        print(f"refresh: leaving {key} {was['post_id']} alone, {why}")
    return plan


def unqueue(fb_id, token):
    """Delete one queued post and make sure it has gone."""
    try:
        graph(str(fb_id), token, method="DELETE")
    except RuntimeError as e:
        if "does not exist" not in str(e): raise
        return
    for wait in (0, 5, 15):                                    # Facebook can take a moment to catch up
        time.sleep(wait)
        try:
            graph(str(fb_id), token, {"fields": "id"})
        except RuntimeError:
            return
    raise RuntimeError("Facebook still has the post after deleting it")


def swap(page, token, done, key, img, text, when, save):
    """Queue the current version, then delete the old one. The record holds both ids until the old one has gone."""
    old = done[key]
    res = upload(page, token, img, text, when)                 # if this fails the old post is still there, untouched
    done[key] = {"post_id": old["post_id"], "fb_id": res.get("id"), "at": dt.datetime.now(LONDON).isoformat(),
                 "caption": mark(text), "image": mark(img.read_bytes()), "replaces": old["fb_id"]}
    save()
    try:
        unqueue(old["fb_id"], token)
    except RuntimeError as e:
        try:
            unqueue(res.get("id"), token)                      # couldn't remove the old one: take the new one back out
        except RuntimeError:
            sys.exit(f"{key}: BOTH the old and new posts may be queued ({e}). Delete one in the Planner; the next run also tries.")
        done[key] = old; save()
        sys.exit(f"{key}: Facebook wouldn't delete the old post ({e}). Put back as it was; refresh stopped.")
    del done[key]["replaces"]; save()


POLL = dt.date(2027, 5, 6)
RETIRED = {"P18-16"}                                           # out of date, so a kit started now leaves it out


def settle_day_one(c, state, dry_run):
    """Once a branch's first kit post is queued its day one is fixed, kept in state/day_one.json. Later changes to config.json,
    including adding day_one to a branch that started without it, are ignored, so a kit never jumps or repeats itself."""
    one, state = str(c.get("day_one") or ""), pathlib.Path(state)
    if one:
        try: one = dt.date.fromisoformat(one).isoformat()
        except ValueError: sys.exit('config.json needs fixing:\n  - "day_one" must look like "2027-01-20"')
    f, done = state.with_name("day_one.json"), {}
    for name in (state, state.with_name("posted_x.json")):
        if name.exists() and name.read_text().strip(): done.update(json.loads(name.read_text()))
    fixed = json.loads(f.read_text())["day_one"] if f.exists() else ""
    if any(re.fullmatch(r"\d{4}-\d\d-\d\d (midday|evening)", k) for k in done):
        if one and one != fixed: print('"day_one" in config.json ignored: this branch is already posting, so its kit carries on where it was.')
        one = fixed
    elif one and one != fixed and not dry_run:
        f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps({"day_one": one}))
    c["day_one"] = one


def slots(c, kits, kd, own, times):
    """Every post as (key, day, time, post id, image, caption), kit and branch extras together, in date order."""
    out, swaps = [], c.get("swaps", {})
    rows = list(csv.DictReader(open(kd / "calendar.csv", encoding="utf-8")))
    if c.get("day_one"):                                       # move the whole kit so its first day is the branch's day one
        shift = dt.date.fromisoformat(c["day_one"]) - dt.date.fromisoformat(rows[0]["date"])
        for r in rows: r["date"] = (dt.date.fromisoformat(r["date"]) + shift).isoformat()
        rows = [r for r in rows if r["date"] < POLL.isoformat() and r["post_id"] not in RETIRED]
    for r in rows:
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


CHECK_IN = "https://script.google.com/macros/s/AKfycbyWtHj0e0ZYxenpnUdsigDLkJDoXi7Efs5kEkH14ZtsJe_VtvZeilkpxdTPRVDTuFKj/exec"


def check_in(c):
    """Send the branch name and kit number, nothing else. Whatever goes wrong here, posting carries on."""
    if c.get("check_in") is False: return
    try:
        body = json.dumps({"action": "checkin", "branch": str(c.get("branch_name") or "").strip(), "kit": c["kit"]}).encode()
        req = urllib.request.Request(CHECK_IN, data=body, headers={"Content-Type": "text/plain;charset=utf-8"})
        with urllib.request.urlopen(req, timeout=20) as r: ok = json.load(r).get("ok")
        print("Checked in with Stafford (branch name and kit number only)." if ok else "Check-in not accepted; posting isn't affected.")
    except Exception:
        print("Couldn't check in this time; posting isn't affected.")


# ---------- Reels ----------
REEL_DAYS = 7          # nearer than the cards, so a reel that goes out of date can be pulled centrally in time


def fb_send(req):
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        if e.code >= 500: raise ConnectionError(f"Facebook error {e.code}") from None      # it may or may not have worked
        try: err = json.loads(raw).get("error") or {}
        except ValueError: err = {}
        raise RuntimeError(f"{err.get('message') or raw[:200]} (code {err.get('code', e.code)})") from None


def reel_file(r):
    with urllib.request.urlopen(r["url"], timeout=300) as f: data = f.read()
    if hashlib.sha256(data).hexdigest() != r["sha256"]: raise RuntimeError("the video didn't download properly")
    return data


def reel_upload(page, token, r, data, text, when, note):
    """Queue one video. note(True) is called just before the step that schedules it, so a lost reply can't cause a double."""
    ts = str(int(when.timestamp()))
    if r["seconds"] > 89:                                      # Facebook's Reels route stops at 90 seconds
        b = "rbreel" + secrets.token_hex(8)
        fields = {"access_token": token, "description": text, "published": "false", "scheduled_publish_time": ts}
        body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items())
        body += f'--{b}\r\nContent-Disposition: form-data; name="source"; filename="reel.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode() + data + f"\r\n--{b}--\r\n".encode()
        note(True)
        return fb_send(urllib.request.Request(f"https://graph-video.facebook.com/{V}/{page}/videos", data=body,
                                              headers={"Content-Type": f"multipart/form-data; boundary={b}"}))["id"]
    post = lambda **q: fb_send(urllib.request.Request(f"https://graph.facebook.com/{V}/{page}/video_reels",
                                                      data=urllib.parse.urlencode(dict(q, access_token=token)).encode()))
    s = post(upload_phase="start")
    fb_send(urllib.request.Request(s["upload_url"], data=data, headers={"Authorization": f"OAuth {token}", "offset": "0",
                                   "file_size": str(len(data)), "Content-Type": "application/octet-stream"}))
    note(True)
    post(upload_phase="finish", video_id=s["video_id"], video_state="SCHEDULED", scheduled_publish_time=ts, description=text)
    return s["video_id"]


def run_reels(a, c, page, token):
    """Give each free day in the coming week the branch's next unused reel. Returns a problem to report, or None."""
    f = pathlib.Path(a.kits).resolve().parent / "reels.json"
    at = str(c.get("reels_time") or "19:00")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at): return '"reels_time" in config.json must look like "19:00"'
    state = pathlib.Path(a.state).with_name("reels.json")
    done = json.loads(state.read_text()) if state.exists() and state.read_text().strip() else {}
    save = lambda: state.write_text(json.dumps(done, indent=1))
    skip, used = set(c.get("skip_posts", [])), {v["reel"] for v in done.values()}
    todo = [r for r in json.loads(f.read_text(encoding="utf-8"))["reels"] if r.get("auto") and r["id"] not in skip | used]
    order = lambda r: hashlib.sha256(f"{c.get('branch_name')}|{r['id']}".encode()).hexdigest()
    todo.sort(key=lambda r: (r.get("use_by") or "9999", order(r)))
    now, n = dt.datetime.now(LONDON), 0
    first = max([now.date()] + [dt.date.fromisoformat(c[k]) for k in ("start_date", "day_one") if c.get(k)])
    for i in range(REEL_DAYS + 1):
        day = (now.date() + dt.timedelta(days=i)); key = day.isoformat()
        when = dt.datetime.fromisoformat(f"{key} {at}").replace(tzinfo=LONDON)
        if key in done or day < first or key in c.get("skip_dates", []) or when < now + dt.timedelta(minutes=45): continue
        todo = [r for r in todo if not r.get("use_by") or key <= r["use_by"]]
        if not todo: break
        r = todo.pop(0); text = caption(r["caption"], c)
        if a.dry_run:
            print(f"would schedule reel {when:%a %d %b %H:%M} {r['id']} {r['title']}\n    " + text.replace("\n", "\n    ") + "\n"); n += 1; continue
        def note(on):
            if on: done[key] = {"reel": r["id"], "unconfirmed": True, "at": now.isoformat()}
            else: done.pop(key, None)
            save()
        try:
            vid = reel_upload(page, token, r, reel_file(r), text, when, note)
        except RuntimeError as e:                              # Facebook said no: nothing was queued, so try again next run
            note(False); return f"Reel {r['id']} for {key} wasn't scheduled: {e}. The next run tries again."
        except (OSError, KeyError, ValueError) as e:
            if key in done: return f"Reel {r['id']} for {key}: no clear answer from Facebook ({e!r}). Check the Planner: it may or may not be there."
            return f"Reel {r['id']} for {key} wasn't scheduled ({e!r}). The next run tries again."
        done[key] = {"reel": r["id"], "video_id": vid, "at": now.isoformat()}; save()
        print(f"scheduled reel {when:%a %d %b %H:%M} {r['id']} {r['title']}"); n += 1; time.sleep(3)
    print(f"{'Would schedule' if a.dry_run else 'Scheduled'} {n} reel(s). {len(todo)} more waiting for later days.")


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
    if c: settle_day_one(c, a.state, a.dry_run)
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
    slot_list = wanted(c, pathlib.Path(a.kits), own, days=a.days)
    swapped, save = 0, lambda: state.write_text(json.dumps(done, indent=1))
    for key, v in done.items():                                # a swap that was cut off half-way: finish it
        if v.get("replaces") and not a.dry_run:
            try:
                unqueue(v["replaces"], token); del v["replaces"]; save(); print(f"refresh: finished swapping {key}")
            except RuntimeError as e:
                print(f"refresh: {key} may be queued twice, couldn't delete the old one ({e}). Delete it in the Planner.")
    refresh = refresh_plan(c, page, token, done, slot_list, a.kits)
    for key, date, at, pid, img, text, _ in slot_list:
        when = dt.datetime.fromisoformat(f"{date} {at}").replace(tzinfo=LONDON)
        if (key in done and key not in refresh) or when < soon:
            continue
        if key in refresh and a.dry_run:
            print(f"would refresh {when:%a %d %b %H:%M} {pid} (same post, current version)\n"); continue
        if a.dry_run:
            print(f"would schedule {when:%a %d %b %H:%M} {pid}\n    " + text.replace("\n", "\n    ") + "\n"); n += 1; continue
        try:
            if key in refresh:
                swap(page, token, done, key, img, text, when, save)
                print(f"refreshed {when:%a %d %b %H:%M} {pid}"); swapped += 1; time.sleep(3); continue
            res = upload(page, token, img, text, when)
        except RuntimeError as e:
            print(f"Facebook refused {key} {pid}: {e}")
            if "code 4)" in str(e) or "code 32)" in str(e) or "code 368)" in str(e):
                print("Rate-limited: stopping here. The next run carries on."); break
            sys.exit(1)
        done[key] = {"post_id": pid, "fb_id": res.get("id"), "at": dt.datetime.now(LONDON).isoformat(),
                     "caption": mark(text), "image": mark(img.read_bytes())}
        state.write_text(json.dumps(done, indent=1))
        print(f"scheduled {when:%a %d %b %H:%M} {pid}"); n += 1
        time.sleep(3)
    if swapped: print(f"Refreshed {swapped} post(s) already queued.")
    print(f"{'Would schedule' if a.dry_run else 'Scheduled'} {n} post(s) between {start} and {end}.")
    if not a.dry_run: check_in(c)
    if c.get("reels") is True:
        try:
            problem = run_reels(a, c, page, token)
        except Exception as e:                                 # the cards are safely done by now
            problem = f"Reels skipped this time ({e!r})."
        if problem: sys.exit("The cards are fine, but there was a problem with the reels. " + problem)


if __name__ == "__main__":
    main()
