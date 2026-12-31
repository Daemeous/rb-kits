// Shared by every page: remembers a branch's answers in this browser only (localStorage).
const RB = {
  API: "https://script.google.com/macros/s/AKfycbyWtHj0e0ZYxenpnUdsigDLkJDoXi7Efs5kEkH14ZtsJe_VtvZeilkpxdTPRVDTuFKj/exec",
  KEY: "rbkits.branch",
  HQ_ADDRESS: "Suite 4, Millennium House, Gapton Hall Road, Great Yarmouth, NR31 0NL",
  DRIVE: "https://drive.google.com/drive/folders/1mO4THKJy_zmqes2NllE10SGD1xP_mxa4?usp=sharing",
  REELS: "https://drive.google.com/drive/folders/1mqQz-vBeZcxc46KVyH7PnJNU5MOMQ5Tx?usp=sharing",
  // Every branch's imprint is "Promoted by Restore Britain <Town> of <party address>".
  branchName(raw) {
    const t = String(raw || "").trim().replace(/\s+/g, " ");
    if (!t) return "";
    let n = "Restore Britain " + t;
    if (/^restore britain\b/i.test(t)) n = "Restore Britain" + t.slice(15);
    else if (/^restore\b/i.test(t)) n = "Restore Britain" + t.slice(7);
    return n.trim() === "Restore Britain" ? "" : n.trim();   // a town is required
  },
  imprint(raw) { return `Promoted by ${RB.branchName(raw) || "Restore Britain Yourtown"} of ${RB.HQ_ADDRESS}`; },
  load() { try { return JSON.parse(localStorage.getItem(RB.KEY)) || null; } catch (e) { return null; } },
  save(o) { try { localStorage.setItem(RB.KEY, JSON.stringify(o)); } catch (e) {} },
  forget() { try { localStorage.removeItem(RB.KEY); } catch (e) {} },
  esc: s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])),
  // Reel packs have no dates: say how long they last at one a day from tomorrow. Counts come from reels.json (tools/share_reels.py).
  reels(box) {
    fetch("reels.json", { cache: "no-cache" }).then(r => r.json()).then(({ packs }) => {
      const total = packs.reduce((n, p) => n + p.reels, 0), end = new Date();
      end.setDate(end.getDate() + total);
      const day = end.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
      box.innerHTML = `<p><b>${total} reels ready now.</b> Post one a day from tomorrow and they'll last until <b>${day}</b>.</p><ul>` +
        packs.map(p => `<li><b>${RB.esc(p.title)}</b> (${p.reels} reels): ${RB.esc(p.about)}</li>`).join("") + "</ul>";
    }).catch(() => {});
  },
  copyBtn(text, label) {
    const b = document.createElement("button"); b.type = "button"; b.className = "ghost"; b.textContent = label || "Copy";
    b.onclick = () => { navigator.clipboard.writeText(text); b.textContent = "Copied"; setTimeout(() => b.textContent = label || "Copy", 1500); };
    return b;
  }
};
