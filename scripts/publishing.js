// Loaded by the private reader only. Public site navigation never calls local APIs.
function setupPublishing(escape, toast, render) {
  const el = id => document.getElementById(id);
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/publishing.css";
  document.head.append(style);
  const dlg = document.createElement("dialog");
  dlg.id = "pubDialog";
  dlg.setAttribute("aria-labelledby","pubTitle");
  dlg.innerHTML = '<header><h2 tabindex="-1" id="pubTitle"></h2><button id="pubClose" aria-label="關閉">✕</button></header>' +
    '<section><div id="pubBody"></div><div id="pubProgress" aria-live="polite"></div><p id="pubError" role="alert" hidden></p></section><footer id="pubFoot"></footer>';
  document.body.append(dlg);
  const body = el("pubBody"), footer = el("pubFoot"), error = el("pubError"), close = el("pubClose");
  const labels = {add:"待發布", update:"待更新", remove:"待撤下", published:"已發布", private:"私人"};
  const badge = row => '<span class="pub-state ' + row.state + '">' + labels[row.state] + '</span>';
  const pending = row => ["add","update","remove"].includes(row.state);
  let state, busy = false;
  async function request(action, data={}, base="publishing") {
    const res = await fetch("/api/"+base+"/"+action, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)
    });
    const value = await res.json();
    if (!value.ok) throw Error(value.error || "操作未完成");
    return value;
  }
  function update(result) {
    state = result;
    const count = state.items.filter(pending).length;
    for (const id of ["publishBtn","visPendingBtn","publicLink","backupBtn"]) el(id).hidden = false;
    el("publishBtn").textContent = "發布變更" + (count ? " · " + count : "");
    el("visPendingBtn").textContent = "待發布變更 · " + count;
    el("heroSub").textContent = state.items.some(row => row.state==="remove")
      ? "待撤下的文章仍在線上。確認發布後，網站才會移除文章和附件。"
      : "切換公開或私人只會變更本機標記。使用「發布變更」更新網站。";
    const link = el("publicLink");
    link.href = state.siteUrl || "#";
    link.onclick = event => {
      if (!state.siteUrl) { event.preventDefault(); setup(true); }
    };
    render(state);
  }
  async function load() {
    try { update(await request("status")); }
    catch (err) {
      el("heroSub").textContent = "無法檢查發布狀態。" + err.message;
      el("backupBtn").hidden = el("publishBtn").hidden = false;
      el("publishBtn").textContent = "重新連接網站";
    }
  }
  function action(text, handler, primary=false) {
    const button = document.createElement("button");
    button.textContent = text;
    if (primary) button.className = "primary";
    button.onclick = handler;
    footer.append(button);
    return button;
  }
  function show(title, markup) {
    if (!dlg.open) dlg.showModal();
    el("pubTitle").textContent = title;
    body.innerHTML = markup;
    footer.replaceChildren();
    error.hidden = true;
    el("pubTitle").focus();
    body.parentElement.scrollTop = 0;
  }
  function cancel(label="取消") { action(label, () => dlg.close()); }
  close.onclick = () => dlg.close();
  dlg.oncancel = event => { if (busy) event.preventDefault(); };
  async function wait(message, task) {
    if (busy) return;
    busy = close.disabled = body.inert = footer.inert = true;
    error.hidden = true;
    el("pubProgress").textContent = message;
    try { await task(); }
    catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      error.scrollIntoView({block:"nearest"});
    } finally {
      busy = close.disabled = body.inert = footer.inert = false;
      el("pubProgress").replaceChildren();
    }
  }
  async function toggle(item, button) {
    button.disabled = true;
    const visibility = item.visibility === "public" ? "private" : "public";
    try {
      update(await request("visibility", {id:item.id,visibility}));
      toast(visibility==="public" ? "已標記公開。請在發布變更中確認上線。" :
        "已標記私人。如仍在線上，請確認發布撤下。");
    } catch (err) { toast(err.message); }
    finally { button.disabled = false; }
  }
  async function ensureLogin(next) {
    const call = action => request(action, {}, "knowrepo");
    const info = await call("status");
    if (info.account) return true;
    show("連接 GitHub", info.gh ? "登入時會將一次性代碼複製到剪貼簿，請到 GitHub 確認帳號。"
      : '請先<a href="https://cli.github.com/" target="_blank" rel="noopener">安裝 GitHub CLI</a>，再重新開啟面板。');
    cancel();
    if (info.gh) action("登入 GitHub", () => wait("正在準備授權…", async () => {
      await call("login");
      const progress = el("pubProgress");
      progress.innerHTML = '<a href="https://github.com/login/device" target="_blank" rel="noopener">開啟 GitHub 授權頁</a>　<button>取消登入</button>';
      let stop = false;
      progress.querySelector("button").onclick = () => { stop=true; };
      while (true) {
        await new Promise(resolve => setTimeout(resolve,1200));
        if (stop) { await call("cancel-login"); return; }
        if (!(await call("login-status")).waiting) { setTimeout(next,0); return; }
      }
    }), true);
    return false;
  }
  function setup(view=false, chosen) {
    show(state?.siteUrl ? "重新連接公開網站" : "啟用公開知識庫","");
    cancel("稍後再說");
    action("重新檢查", () => setup(view, chosen));
    wait("正在核對 GitHub 帳號與網站…", async () => {
      if (!await ensureLogin(() => setup(view, chosen))) return;
      const {plan,confirmation}=await request("setup-review");
      const review = () => {
        show(state?.siteUrl ? "重新連接公開網站" : "啟用公開知識庫",
          `<div class="target"><strong>${escape(plan.slug)}</strong><small>${escape(plan.siteUrl)}</small></div>
          <p>${plan.createFork ? "在你的帳號建立公開 Fork，保留原本的更新來源。" : "沿用你的公開 CapaRepo。"}
          啟用儲存庫的 GitHub Actions 和網站發布流程。</p>
          <p>${plan.existing ? (plan.mode==="workflow" ? "核對並讀取線上文章。如舊版網站尚未完成移轉，會用原線上版本重新部署。" : "將現有 Pages 來源切換為 GitHub Actions，使用目前線上的文章重新部署。") :
          "首次會部署空白首頁，驗證網站可以開啟。"}</p>
          <small>這一步不會發布本機筆記。之後只會上傳你勾選的公開變更。</small>
          <small><a href="https://github.com/${escape(plan.slug)}/actions" target="_blank" rel="noopener">在 GitHub 檢查 Actions 權限 ↗</a></small>`);
        cancel("稍後再說");
        action(plan.existing ? "確認設定" : "啟用公開知識庫", () => wait("設定並驗證網站，可能需要幾分鐘…", async () => {
          try {
            const result=await request("apply",{confirmation});
            update(result);
            if (result.warning) toast(result.warning);
            if (view) {
              show("公開知識庫已啟用", `<a target="_blank" rel="noopener" href="${escape(state.siteUrl)}">查看網站 ↗</a>`);
              cancel("完成");
            } else changes(chosen);
          } catch (err) {
            footer.replaceChildren(); cancel(); action("重新檢查", () => setup(view, chosen), true); throw err;
          }
        }), true);
      };
      review();
    });
  }
  function backup() {
    show("備份至 GitHub","");
    cancel();
    action("重新檢查",backup);
    wait("正在核對私人庫與推送位置…", async () => {
      if (!await ensureLogin(backup)) return;
      const {plan,confirmation}=await request("backup-review");
      show("備份至 GitHub", `<div class="target"><strong>${escape(plan.slug)}</strong> · Private</div>
        <p>目前有 ${plan.changed} 項變更及 ${plan.ahead} 筆未推送提交。</p>
        <small>將提交並推送這份 KnowRepo 的所有未忽略變更，含文章、便簽、私人 Skills 與設定。公開網站不會更新。</small>`);
      cancel();
      if (plan.changed || plan.ahead) action("確認備份", () => wait("正在備份並核對私人庫…", async () => {
        try {
          const result=await request("apply", {confirmation});
          dlg.close(); toast("已備份到 "+plan.slug+" · "+result.head.slice(0,7));
        } catch(err) {
          footer.replaceChildren(); cancel(); action("重新檢查", backup); throw err;
        }
      }), true);
    });
  }
  function changes(chosen) {
    const rows = state.items.filter(pending);
    const ready = state.siteUrl && !state.needsRefresh;
    const target = state.siteUrl || "尚未連接公開網站";
    show("發布變更", `<div class="target">${escape(target)}
      ${ready ? "" : "<small>可先在本機預覽。設定網站後，會再請你確認發布清單。</small>"}</div>
      <small>只套用勾選項目。未勾選的文章會保留線上版本。公開內容含網頁與支援的附件，便簽及原始筆記不會上傳。</small>` +
      (rows.length ? "" : "<p>目前沒有待發布的變更。</p>") +
      rows.map((row,i) => `<div class="choice">
        <label><input type="checkbox" value="${i}" ${row.problem?"disabled":(!chosen||chosen.includes(row.id))?"checked":""}>
          <span>${escape(row.title)}<small>${escape(row.problem || row.id)}</small></span></label>
        ${badge(row)}
        ${row.state!=="remove" && !row.problem ? '<button class="text" data-index="'+i+'">預覽</button>':""}</div>`).join("")+
      '<p id="pubCount" aria-live="polite"></p>');
    const selected = () => Array.from(body.querySelectorAll("input:checked"), b=>rows[Number(b.value)].id);
    const parameters = ids => ({selected:ids,revision:state.revision});
    const preview = row => {
      const tab = window.open("about:blank","_blank");
      if (!tab) { error.textContent="請允許開啟預覽分頁。"; error.hidden=false; return; }
      tab.opener=null;
      wait("正在產生預覽…",async () => {
        try {
          const ids=row ? [row.id]:selected();
          const {path}=await request("preview",parameters(ids));
          tab.location.replace(path+(row ? row.htmlPath.split("/").map(encodeURIComponent).join("/"):""));
        } catch(err) { tab.close(); throw err; }
      });
    };
    body.querySelectorAll("[data-index]").forEach(b=>b.onclick=()=>preview(rows[Number(b.dataset.index)]));
    if (ready) action("重新連接",()=>setup(false,selected()));
    action("預覽整個網站",()=>preview(null));
    cancel();
    const submit = action("確認發布", () => {
      const ids=selected();
      if (!ready) return setup(false, ids);
      wait("正在比對本機與線上版本，部署可能需要幾分鐘…",async () => {
        const checked=await request("review",parameters(ids));
        const result=await request("apply",{confirmation:checked.confirmation});
        update(result);
        show("已確認新版網站上線",`<p>已套用 ${ids.length} 項變更，網站共 ${state.published} 篇。</p>
          <a target="_blank" rel="noopener" href="${escape(state.siteUrl)}">查看網站 ↗</a><small>${escape(result.warning||"")}</small>`);
        cancel("完成");
      });
    },true);
    const counts = () => {
      const ids=selected();
      let total=state.published;
      rows.forEach(row=>{ if(ids.includes(row.id)) total+=row.state==="add"?1:row.state==="remove"?-1:0; });
      el("pubCount").textContent="發布後網站共 "+total+" 篇文章";
      submit.textContent=ready ? "確認發布 "+ids.length+" 項" : "設定網站並繼續";
      submit.disabled=!ids.length;
    };
    body.querySelectorAll("input").forEach(b=>b.onchange=counts);
    counts();
  }
  el("backupBtn").onclick=backup;
  el("publishBtn").onclick=async () => {
    if (!state) return setup(false);
    try {
      update(await request("status"));
      if (state.missingSnapshot || ((!state.siteUrl || state.needsRefresh) && !state.items.some(pending))) setup();
      else changes();
    } catch(err) { toast(err.message); }
  };
  return {toggle,badge,load};
}
