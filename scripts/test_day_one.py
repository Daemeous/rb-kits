"""Checks "day_one" in kit_autopost.py against a pretend Facebook. Run: python scripts/test_day_one.py"""
import contextlib, csv, datetime as dt, io, json, os, pathlib, sys, tempfile
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import kit_autopost as k
KITS = HERE.parent / "kits"
k.check_in = lambda c: None                                  # never tell the real sheet about test branches
k.time.sleep = lambda _: None
sent = []
k.graph = lambda path, *a, **x: {"data": []} if "scheduled_posts" in path else {"id": "1", "name": "T"}
k.upload = lambda page, token, img, text, when=None: (img.read_bytes()[:4], sent.append((when.date(), when.hour, img.stem)), {"id": str(len(sent))})[2]
os.environ.update(FB_PAGE_ID="1", FB_PAGE_TOKEN="t")
real, today = dt.datetime, None


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None): return cls(today.year, today.month, today.day, 6, 0, tzinfo=tz)


k.dt = type("D", (), {"datetime": Clock, "date": dt.date, "timedelta": dt.timedelta})
cal = lambda n: list(csv.DictReader(open(KITS / f"Kit_{n}" / "calendar.csv", encoding="utf-8")))


def go(d, on, *extra, **conf):
    global today
    today = dt.date.fromisoformat(on); sent.clear()
    base = dict(enabled=True, kit=6, branch_name="Restore Britain Testford", hashtag="T", imprint="Promoted by T of X", midday_time="12:15", evening_time="17:45")
    (d / "config.json").write_text(json.dumps({**base, **conf}))
    sys.argv = ["x", "--kits", str(KITS), "--config", str(d / "config.json"), "--state", str(d / "state" / "s.json"), *extra]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try: k.main()
        except SystemExit as e: out.write(str(e.code))
    return list(sent), out.getvalue()


new = lambda: pathlib.Path(tempfile.mkdtemp())
first = lambda n: [r["post_id"] for r in cal(n)]

d = new(); got, _ = go(d, "2027-02-03", day_one="2027-02-03")
assert [g[2] for g in got] == first(6)[:len(got)] and got[0][0] == dt.date(2027, 2, 3) and len(got) > 15; print("ok  the kit runs from its first post on day one")
got, _ = go(d, "2027-02-04", day_one="2027-02-03"); assert {g[0] for g in got} == {dt.date(2027, 2, 18)}; print("ok  the next day adds just the next day")
got, out = go(d, "2027-02-05", day_one="2027-02-05"); assert {g[0] for g in got} == {dt.date(2027, 2, 19)} and "ignored" in out
want = [r["post_id"] for r in cal(6) if r["date"] == "2027-01-17"]; assert [g[2] for g in got] == want; print("ok  changing it later is ignored, and the kit doesn't jump")
got, _ = go(d, "2027-02-06"); assert [g[2] for g in got] == [r["post_id"] for r in cal(6) if r["date"] == "2027-01-18"]; print("ok  losing the setting doesn't matter either")

d2 = new(); other, _ = go(d2, "2027-02-06", day_one="2027-02-06"); a = {}
for day, h, p in other: a[day, h] = p
d3 = new(); mine, _ = go(d3, "2027-02-06", day_one="2027-01-20")
assert not any(a.get((x, h)) == p for x, h, p in mine) and mine[0][2] == next(r["post_id"] for r in cal(6) if r["date"] == "2027-01-18"); print("ok  same kit, different start: no shared slots, and a by-hand branch carries on mid-kit")

d = new(); old, _ = go(d, "2027-01-04", kit=1); w = [r["post_id"] for r in cal(1) if "2027-01-04" <= r["date"] <= "2027-01-18"]
assert [g[2] for g in old] == w; print("ok  without it, the kit's own dates are used as before")
got, out = go(d, "2027-01-05", kit=1, day_one="2027-01-05"); assert [g[2] for g in got] == [r["post_id"] for r in cal(1) if r["date"] == "2027-01-19"] and "ignored" in out; print("ok  a running branch that adds it by mistake carries on unchanged")

for n in range(1, 11):
    got, _ = go(new(), "2027-01-08", "--days", "150", kit=n, day_one="2027-01-08")
    assert max(g[0] for g in got) == dt.date(2027, 5, 5) and not any(g[2] in k.RETIRED for g in got), n
    got, _ = go(new(), "2026-12-31", "--days", "150", kit=n, day_one="2026-12-31"); assert max(g[0] for g in got) <= dt.date(2027, 5, 5)
print("ok  every kit stops the day before polling day and leaves out the retired post")
d = new(); got, _ = go(d, "2027-01-08", "--dry-run", day_one="2027-01-08"); assert not got and not (d / "state" / "day_one.json").exists()
got, out = go(d, "2027-01-08", day_one="8 January"); assert not got and "day_one" in out; print("ok  a preview fixes nothing, and a bad date is explained")
