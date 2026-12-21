// Shared by every page: remembers a branch's answers in this browser only (localStorage).
const RB = {
  API: "https://script.google.com/macros/s/AKfycbyWtHj0e0ZYxenpnUdsigDLkJDoXi7Efs5kEkH14ZtsJe_VtvZeilkpxdTPRVDTuFKj/exec",
  KEY: "rbkits.branch",
  HQ_ADDRESS: "Suite 4, Millennium House, Gapton Hall Road, Great Yarmouth, NR31 0NL",
  DRIVE: "https://drive.google.com/drive/folders/1mO4THKJy_zmqes2NllE10SGD1xP_mxa4?usp=sharing",
  load() { try { return JSON.parse(localStorage.getItem(RB.KEY)) || null; } catch (e) { return null; } },
  save(o) { try { localStorage.setItem(RB.KEY, JSON.stringify(o)); } catch (e) {} },
  forget() { try { localStorage.removeItem(RB.KEY); } catch (e) {} },
  esc: s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])),
  copyBtn(text, label) {
    const b = document.createElement("button"); b.type = "button"; b.className = "ghost"; b.textContent = label || "Copy";
    b.onclick = () => { navigator.clipboard.writeText(text); b.textContent = "Copied"; setTimeout(() => b.textContent = label || "Copy", 1500); };
    return b;
  }
};
