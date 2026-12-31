"""Refresh this repo's kits/ from the build (Restore_Britain/output/kits). Run after tools/build_kits.py."""
import csv, datetime as dt, shutil, pathlib
HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE.parents[1] / "output" / "kits"
dst = HERE / "kits"
if dst.exists(): shutil.rmtree(dst)
shutil.copytree(SRC / "Images", dst / "Images")
for kd in sorted(SRC.glob("Kit_*")):
    out = dst / kd.name; (out / "captions").mkdir(parents=True)
    rows = list(csv.DictReader(open(kd / "calendar.csv", encoding="utf-8")))
    for r in rows:
        if "kit_day" in r:                       # kits without dates: day 1 is stored as 1 Jan 2027 (the robot moves it)
            d = dt.date(2026, 12, 31) + dt.timedelta(days=int(r["kit_day"])); r["date"], r["day"] = d.isoformat(), d.strftime("%a")
        shutil.copy(kd / r["caption"], out / "captions" / f"{r['post_id']}.txt")
    with open(out / "calendar.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n"); w.writerow(["date", "day", "slot", "post_id", "weight", "repeat", "notes"])
        for r in rows: w.writerow([r["date"], r["day"], r["slot"], r["post_id"], r["weight"], r["repeat"], r["notes"]])
    print(kd.name, len(rows), "rows")
