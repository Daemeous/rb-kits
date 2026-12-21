# Restore Britain branch kits: images, captions and automatic posting

Ready-made infographics for Restore Britain branches, plus the posting robot that schedules them on a branch's Facebook Page.

**Branches: start here: https://daemeous.github.io/rb-kits/** (sign-up form, posting by hand, automatic posting)

- `kits/Images/`: every finished image (1080×1350)
- `kits/Kit_1` to `Kit_5`: each kit's calendar and its own caption wording
- `scripts/kit_autopost.py`: the posting script your branch's copy of
  [rb-kit-autopost-template](https://github.com/Daemeous/rb-kit-autopost-template) runs each day
- `docs/`: the website: `index.html` (start here + sign-up form), `posting.html` (posting by hand), `autopost.html` (automatic posting), `ai-pack.html` (the AI assistant pack, with where people get stuck), `privacy.html`; `docs/downloads/RB_Branch_AI_Pack.zip` is the pack (source: Restore_Britain/output/packs/RB_Branch_AI_Pack)
- `apps-script/`: source of the sign-up form's backend (a Google Apps Script bound to the private sign-ups Sheet; deploy with clasp from a non-symlinked copy)

Every figure on the graphics has been checked against its original source, printed on the image.
Made by Restore Britain Stafford. Questions or a figure that looks wrong: message Restore Britain Stafford.

Maintainers: rebuild with `tools/build_kits.py`, then `python publish_kits.py` here, commit and push.
