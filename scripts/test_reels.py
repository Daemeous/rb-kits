"""Checks reel scheduling in kit_autopost.py against a pretend Facebook. Run: python scripts/test_reels.py"""
import contextlib, datetime as dt, io, json, os, pathlib, sys, tempfile, urllib.error, urllib.parse
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import kit_autopost as k
IMP = "Promoted by Restore Britain Testford of 1 Test Street"
REAL = json.loads((HERE.parent / "reels.json").read_text(encoding="utf-8"))["reels"]
k.time.sleep = lambda _: None
class Reply(io.BytesIO):
    def __enter__(s): return s
    def __exit__(s, *a): pass
class FB:
    def __init__(s): s.reels, s.cards, s.n, s.bad, s.lost, s.checks, s.sheet_down = [], 0, 0, None, False, [], False
    def open(s, req, timeout=0):
        if isinstance(req, str): return Reply(b"video")
        u = req.full_url
        if "script.google" in u:
            s.checks.append(json.loads(req.data))
            if s.sheet_down: raise TimeoutError("sheet down")
            return Reply(b'{"ok":true}')
        if "upload" in u.split("/")[2]: return Reply(b'{"success":true}')
        if "graph-video" in u:
            d = req.data; g = lambda f: d.split(f'name="{f}"\r\n\r\n'.encode())[1].split(b"\r\n--")[0].decode()
            s.n += 1; s.reels.append((int(g("scheduled_publish_time")), g("description"), "long")); return Reply(json.dumps({"id": str(s.n)}).encode())
        q = {a: b[0] for a, b in urllib.parse.parse_qs(req.data.decode()).items()}
        if q["upload_phase"] == "start": s.n += 1; return Reply(json.dumps({"video_id": str(s.n), "upload_url": "https://upload.x/1"}).encode())
        if s.bad: raise urllib.error.HTTPError(u, s.bad, "no", {}, io.BytesIO(b'{"error":{"message":"nope","code":100}}'))
        s.reels.append((int(q["scheduled_publish_time"]), q["description"], "reel"))
        if s.lost: raise TimeoutError("lost")
        return Reply(b'{"success":true}')
def run(d, fb, *x):
    k.urllib.request.urlopen = fb.open
    k.graph = lambda path, token, fields=None, files=None, method=None: {"id": "1", "name": "T"}
    def up(*a): fb.cards += 1; return {"id": "9"}
    k.upload = up; os.environ.update(FB_PAGE_ID="1", FB_PAGE_TOKEN="t")
    sys.argv = ["x", "--kits", str(HERE.parent / "kits"), "--config", str(d / "config.json"), "--state", str(d / "state" / "scheduled.json"), *x]
    o = io.StringIO(); code = 0
    with contextlib.redirect_stdout(o):
        try: k.main()
        except SystemExit as e: code = e.code
    f = d / "state" / "reels.json"; return code, o.getvalue(), json.loads(f.read_text()) if f.exists() else {}
def world(name="Restore Britain Testford", **extra):
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "config.json").write_text(json.dumps({"enabled": True, "kit": 1, "branch_name": name, "hashtag": "Testford", "imprint": IMP, "midday_time": "12:15", "evening_time": "17:45", **extra}))
    return d, FB()
k.reel_file = lambda r: b"video"
d, fb = world(); c, o, s = run(d, fb); assert c == 0 and fb.cards > 10 and not fb.reels and not s; print("ok  off by default")
assert fb.checks == [{"action": "checkin", "branch": "Restore Britain Testford", "kit": 1}]; print("ok  check-in sends the branch name and kit number only")
d, fb = world(check_in=False); run(d, fb); assert not fb.checks; d, fb = world(); run(d, fb, "--dry-run"); assert not fb.checks; print("ok  no check-in when switched off or previewing")
d, fb = world(reels=True); fb.sheet_down = True; c, o, s = run(d, fb); assert c == 0 and fb.cards > 10 and s; print("ok  sheet down: posting carries on")
d, fb = world(reels=True); c, o, s = run(d, fb, "--dry-run"); assert not fb.reels and not s and "would schedule reel" in o; print("ok  preview changes nothing")
c, o, s = run(d, fb); assert c == 0, (c, o)
assert len(s) in (7, 8) and len({v["reel"] for v in s.values()}) == len(s) == len(fb.reels); assert all(IMP in m and "#Testford" in m and "YOURTOWN" not in m and "[Promoted" not in m for _, m, _ in fb.reels)
assert all(dt.datetime.fromtimestamp(t, k.LONDON).strftime("%H:%M") == "19:00" for t, _, _ in fb.reels); print("ok  one a day for a week at 19:00, no repeats, imprint and hashtag in")
n = len(fb.reels); run(d, fb); assert len(fb.reels) == n; print("ok  second run adds nothing")
off = {r["id"] for r in REAL if not r["auto"]}; assert not off & {v["reel"] for v in s.values()}
d2, fb2 = world("Restore Britain Elsewhere", reels=True); s2 = run(d2, fb2)[2]; assert [v["reel"] for v in s2.values()] != [v["reel"] for v in s.values()]; print("ok  branches get different orders")
real_dt = k.dt.datetime
class Clock(real_dt):
    shift = dt.timedelta(0)
    @classmethod
    def now(cls, tz=None): return real_dt.now(tz) + cls.shift
class M: datetime, timedelta, date = Clock, dt.timedelta, dt.date
k.dt = M; seen = []
d, fb = world(reels=True)
for day in range(0, 40): Clock.shift = dt.timedelta(days=day); c, o, s = run(d, fb); assert c == 0, c
Clock.shift = dt.timedelta(0); ids = [v["reel"] for v in s.values()]
assert len(ids) == len(set(ids)) and not off & set(ids); assert all(dy <= r["use_by"] for r in REAL if r["use_by"] for dy, v in s.items() if v["reel"] == r["id"])
late = {r["id"] for r in REAL if r["use_by"] and r["use_by"] < dt.date.today().isoformat()}
assert set(ids) == {r["id"] for r in REAL if r["auto"]} - late and any(x[2] == "long" for x in fb.reels); print(f"ok  40 days: all {len(ids)} reels used once, out-of-date and check-first ones left out, then stops")
d, fb = world(reels=True, skip_posts=ids[:3], skip_dates=[(dt.date.today() + dt.timedelta(days=2)).isoformat()]); s = run(d, fb)[2]
assert not set(ids[:3]) & {v["reel"] for v in s.values()} and (dt.date.today() + dt.timedelta(days=2)).isoformat() not in s; print("ok  skipped reels and dates respected")
d, fb = world(reels=True); fb.bad = 400; c, o, s = run(d, fb); assert fb.cards > 10 and "cards are fine" in str(c) and not s and not fb.reels; fb.bad = None; assert run(d, fb)[2]; print("ok  Facebook refuses: cards still go, next run retries")
for how in ("lost", 500):
    d, fb = world(reels=True)
    if how == "lost": fb.lost = True
    else: fb.bad = 500
    c, o, s = run(d, fb); assert "Check the Planner" in str(c) and len(s) == 1; fb.lost = False; fb.bad = None; day = next(iter(s)); run(d, fb); ts = [dt.datetime.fromtimestamp(t, k.LONDON).date().isoformat() for t, _, _ in fb.reels]; assert len(ts) == len(set(ts))
print("ok  no clear answer from Facebook: warned, never doubled")
d, fb = world(reels=True, reels_time="7pm"); c, o, s = run(d, fb); assert fb.cards > 10 and "reels_time" in str(c); print("ok  a bad setting only stops the reels")
