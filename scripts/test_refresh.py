"""Checks the queue refresh in kit_autopost.py against a pretend Facebook. Run: python scripts/test_refresh.py"""
import contextlib, datetime as dt, io, json, os, pathlib, sys, tempfile
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import kit_autopost as k

IMP = "Promoted by Test Branch of 1 Test Street"
OLD = "2020-01-01T00:00:00+00:00"


class FB:
    def __init__(s): s.posts, s.n, s.fail_upload, s.sticky, s.no_read = {}, 1000, 0, False, False
    def graph(s, path, token, fields=None, files=None, method=None):
        if path == "me" or path == "1": return {"id": "1", "name": "Test"}
        if path.endswith("/scheduled_posts"):
            if s.no_read: raise RuntimeError("no permission (code 200)")
            items = sorted(s.posts.items()); i = int((fields or {}).get("after", 0)); page = items[i:i + 5]
            r = {"data": [{"id": f"1_{a}", "message": m, "scheduled_publish_time": t} for a, (t, m) in page], "paging": {"cursors": {"after": str(i + 5)}}}
            if i + 5 < len(items): r["paging"]["next"] = "x"
            return r
        if method == "DELETE":
            if not s.sticky: s.posts.pop(path)
            return {"success": True}
        if path in s.posts: return {"id": path}
        raise RuntimeError("Object does not exist (code 100)")
    def upload(s, page, token, img, text, when=None):
        if s.fail_upload == 1: s.fail_upload = 0; raise RuntimeError("limit (code 4)")
        if s.fail_upload: s.fail_upload -= 1
        assert int(when.timestamp()) not in [t for t, _ in s.posts.values()], "two posts in one slot"
        s.n += 1; s.posts[str(s.n)] = (int(when.timestamp()), text); return {"id": str(s.n)}


def world(refresh=True):
    d = pathlib.Path(tempfile.mkdtemp()); fb = FB(); k.graph, k.upload, k.time.sleep = fb.graph, fb.upload, lambda _: None
    os.environ.update(FB_PAGE_ID="1", FB_PAGE_TOKEN="t")
    c = {"enabled": True, "kit": 1, "hashtag": "Test", "imprint": IMP, "midday_time": "12:15", "evening_time": "17:45"}
    (d / "config.json").write_text(json.dumps(c)); run(d); first = json.loads((d / "state.json").read_text())
    for v in first.values(): v["at"] = OLD
    (d / "state.json").write_text(json.dumps(first))
    if refresh: (d / "config.json").write_text(json.dumps({**c, "refresh_queued_before": "2026-12-30 16:00"}))
    return d, fb, first


def run(d, *extra):
    sys.argv = ["x", "--kits", str(HERE.parent / "kits"), "--config", str(d / "config.json"), "--state", str(d / "state.json"), *extra]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try: k.main(); code = 0
        except SystemExit as e: code = e.code
    return code, out.getvalue(), json.loads((d / "state.json").read_text()) if (d / "state.json").exists() else {}


def far(first, d):
    c = {"midday": "12:15", "evening": "17:45"}; lim = dt.datetime.now(k.LONDON) + dt.timedelta(hours=24)
    return [x for x in sorted(first) if dt.datetime.fromisoformat(f"{x[:10]} {c[x[11:]]}").replace(tzinfo=k.LONDON) > lim]


def times(fb): return sorted(t for t, _ in fb.posts.values())


d, fb, a = world(refresh=False); before = dict(fb.posts); run(d); assert fb.posts == before; print("ok  off by default: nothing touched")
d, fb, a = world(); before = dict(fb.posts); _, o, s = run(d, "--dry-run"); assert fb.posts == before and s == a and "would refresh" in o; print("ok  preview changes nothing")
d, fb, a = world(); t = times(fb); f = far(a, d); _, o, s = run(d)
assert times(fb) == t and set(s) == set(a) and all((s[x]["fb_id"] != a[x]["fb_id"]) == (x in f) for x in a) and len(f) > 10
print(f"ok  swapped {len(f)}, kept {len(a) - len(f)} due within 24h, same times, no doubles")
now = dict(fb.posts); run(d); assert fb.posts == now; print("ok  second run does nothing more")
d, fb, a = world(); f = far(a, d); gone, moved, edited = f[0], f[1], f[2]
del fb.posts[a[gone]["fb_id"]]; i = a[moved]["fb_id"]; fb.posts[i] = (fb.posts[i][0] + 3600, fb.posts[i][1]); j = a[edited]["fb_id"]; fb.posts[j] = (fb.posts[j][0], "My own words")
_, o, s = run(d); assert all(s[x]["fb_id"] == a[x]["fb_id"] for x in (gone, moved, edited)) and fb.posts[j][1] == "My own words" and a[gone]["fb_id"] not in fb.posts and i in fb.posts
assert s[f[3]]["fb_id"] != a[f[3]]["fb_id"]; print("ok  deleted, moved and reworded posts left alone")
d, fb, a = world(); t = times(fb); fb.fail_upload = 4; _, o, s = run(d); assert len(fb.posts) == len(t) - 1 and len(s) == len(a) - 1; run(d); assert times(fb) == t; print("ok  Facebook limit part-way: next run fills the gap, no doubles")
d, fb, a = world(); fb.sticky = True; code, o, s = run(d); assert code == 1 and s == a and len(fb.posts) == len(a); print("ok  stops if Facebook won't delete")
d, fb, a = world(); fb.no_read = True; _, o, s = run(d); assert s == a and "Refresh skipped" in o; print("ok  can't read the queue: nothing touched")
