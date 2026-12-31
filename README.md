# Restore Britain branch kits: images, captions and automatic posting

Ready-made infographics for Restore Britain branches, plus the posting robot that schedules them on a branch's Facebook Page.

**Branches: start here: https://daemeous.github.io/rb-kits/** (sign-up form, posting by hand, automatic posting)

- `kits/Images/`: every finished image (1080×1350)
- `kits/Kit_1` to `Kit_10`: each kit's calendar and its own caption wording. Kits 6 to 10 have no real dates: day 1 is stored as 1 January 2027, and `day_one` in a branch's settings moves the whole kit
- `scripts/kit_autopost.py`: the posting script your branch's copy of
  [rb-kit-autopost-template](https://github.com/Daemeous/rb-kit-autopost-template) runs each day
- `docs/`: the website: `index.html` (start here + sign-up form), `posting.html` (posting by hand), `autopost.html` (automatic posting), `ai-pack.html` (the AI assistant pack, with where people get stuck), `privacy.html`; `docs/downloads/RB_Branch_AI_Pack.zip` is the pack (source: Restore_Britain/output/packs/RB_Branch_AI_Pack)
- `apps-script/`: source of the sign-up form's backend (a Google Apps Script bound to the private sign-ups Sheet; deploy with clasp from a non-symlinked copy)

Every figure on the graphics has been checked against its original source, printed on the image.
Made by Restore Britain Stafford. Questions or a figure that looks wrong: message Restore Britain Stafford.

Reels: the site lists the reel packs from `docs/reels.json`, written by `tools/share_reels.py publish`, which also copies the packs to Google Drive.
It writes `reels.json` too, for the posting robot (opt-in per branch with `"reels": true`), and uploads the videos to this repo's
"reels" release. To pull a reel, put `Automatic posting: off` under it in the pack's Captions.txt and publish again: branches stop
queueing it on their next run (anything already queued, up to 7 days ahead, stays). Test with `python scripts/test_reels.py`.

Maintainers: rebuild with `tools/build_kits.py`, then `python publish_kits.py` here, commit and push.

## Central refresh: updating posts branches have already queued

New images, captions and robot changes here reach every branch on its next daily run (about 06:17 UTC), but only for
posts not yet queued. To replace posts already waiting on Facebook, add an entry to `central.json`:

```json
{"why": "Shown in the branch's log", "queued_before": "2026-12-30 16:00", "branches": ["Sutton Coldfield"], "posts": ["P01-02"]}
```

- `queued_before`: just after the corrected cards were pushed. Anything queued earlier counts as old.
- `branches`: names to match against each branch's `config.json`, or `"all"`. Try one branch first.
- `posts` (optional): only these cards. Leave it out for every card.

Each post is swapped once, in the same slot (new one queued first, then the old one deleted). Left alone: posts due within 30 minutes, branches' own cards, and anything a
person has deleted, moved or reworded. A branch opts out with `"central_refresh": false`. Entries can stay in the file.
After changing the robot, run `python scripts/test_refresh.py`.

## X posting for branches without a computer

`apps-script/x-connect.gs.txt` is a standalone Apps Script web app: a branch opens it on a phone, authorises
Restore Britain Stafford's X app, and it holds the resulting login until `scripts/x_central.py` on Stafford's
PC collects it. `x_central.py` then posts each approved branch's kit on X (same calendar and caption rules as
`kit_autopost.py --x`). Its data and keys live outside the repo (`F:\Leaflets\Restore_Britain\x_central`).
