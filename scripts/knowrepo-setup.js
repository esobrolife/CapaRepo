// Keep GitHub requests behind an explicit action, including on an already connected machine.
function setupKnowRepo(api, escape) {
  const byId = id => document.getElementById(id);
  const dialog = byId("knowDialog"), title = byId("knowTitle"), body = byId("knowPanel");
  const foot = byId("knowActions"), progress = byId("knowProgress"), error = byId("knowError");
  const close = byId("knowClose"), entry = byId("knowBtn");
  const dismissKey = "capa-knowrepo-later";
  const request = (action, data = {}) => api("/api/knowrepo/" + action, "POST", data);
  const labels = { create: "建立全新 KnowRepo", restore: "從 GitHub 還原", connect: "連接本機 KnowRepo" };
  const button = (id, text, primary = false) =>
    `<button type="button" class="btn${primary ? " btn-primary" : ""}" id="${id}">${text}</button>`;
  const details = rows => "<dl>" + rows.filter(([,value]) => value).map(([name,value]) =>
    `<dt>${name}</dt><dd>${escape(value)}</dd>`).join("") + "</dl>";
  const destinations = {knowledge: "/knowrepo/", board: "/knowrepo/00-inbox/board/"};
  let target = "", state, pending = false, initialized = false;
  function display(heading, content, actions) {
    title.textContent = heading;
    body.innerHTML = content;
    foot.innerHTML = actions;
    error.hidden = true;
    title.focus();
    body.parentElement.scrollTop = 0;
  }
  async function wait(message, task) {
    if (pending) return;
    pending = body.inert = foot.inert = close.disabled = true;
    progress.textContent = message;
    progress.hidden = false;
    error.hidden = true;
    try {
      await task();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      error.scrollIntoView({block: "nearest"});
    } finally {
      pending = body.inert = foot.inert = close.disabled = false;
      progress.hidden = true;
    }
  }
  function option(id, icon, description) {
    return `<button type="button" data-mode="${id}">
      <svg viewBox="0 0 24 24" aria-hidden="true" stroke-linecap="round" stroke-linejoin="round"><path d="${icon}"/></svg>
      <span><strong>${labels[id]}</strong><small>${description}</small></span></button>`;
  }
  function home(info) {
    state = info;
    if (info.path && !target) {
      const visibility = { private:"已確認為私人庫", public:"公開庫，請先檢查可見度", internal:"組織內部可見" };
      display("管理 KnowRepo 連接", details([
        ["本機位置", info.path], ["GitHub 帳號", info.account], ["遠端", info.remote || "未辨識到 GitHub 遠端"],
        ["可見度", info.remote && (visibility[info.visibility] || "尚未確認")]
      ]) + "<p>私人庫已連接。切換資料夾只會變更本機設定，不會搬移原有資料。</p>",
        button("knowSwitch","切換本機資料夾") + button("knowOpen","開啟資料夾") +
        '<a class="btn btn-primary" href="/knowrepo/">開啟知識庫</a>');
      byId("knowSwitch").onclick = () => form("connect");
      byId("knowOpen").onclick = () => wait("正在開啟…", () => request("open"));
      return;
    }
    if (info.path && target) return form("connect");
    const tools = [
      !info.git && '<a href="https://git-scm.com/downloads" target="_blank" rel="noopener">安裝 Git</a>',
      !info.gh && '<a href="https://cli.github.com/" target="_blank" rel="noopener">安裝 GitHub CLI</a>'
    ].filter(Boolean);
    const account = info.account ? "GitHub · " + escape(info.account) : info.gh ? "尚未登入或無法連線" : "本機連接不需要 GitHub CLI";
    display("設定私人知識庫", `
      <div class="know-row"><strong>${account}</strong>
        ${info.gh && !info.account ? button("knowLogin","登入 GitHub") : ""}
      </div>
      ${info.gh && !info.account ? "<small>登入時，GitHub CLI 會開啟瀏覽器並將一次性代碼複製到剪貼簿。</small>" : ""}
      ${tools.length ? "<p>" + tools.join("　") + "</p>" : ""}
      ${info.configured ? "<p>原本的私人庫無法存取。請先確認磁碟與路徑。</p>" : ""}
      ${info.occupied ? "<p>同層已經有 KnowRepo。可直接連接本機資料夾，不會覆蓋檔案。</p>" : ""}
      <div class="know-options">
        ${option("create","M4 20V5a2 2 0 0 1 2-2h13v14H7a3 3 0 0 0-3 3 2 2 0 0 0 2 2h13M12 7v6M9 10h6","在自己的 GitHub 建立私人儲存庫，從空白筆記和便簽板開始。")}
        ${option("restore","M6 17a5 5 0 0 1 0-10 7 7 0 0 1 13 2 4 4 0 0 1 0 8M12 11v10m-4-4 4 4 4-4","已經有私人庫？將筆記、私人 Skills 和設定下載到這台電腦。")}
        ${option("connect","M3 19V5h6l2 3h10v3M3 19h16l3-8H6z","選取電腦上的 KnowRepo，離線也能使用。")}
      </div>`, button("knowReload","重新檢查") + button("knowSkip","返回"));
    byId("knowReload").onclick = refresh;
    byId("knowSkip").onclick = welcome;
    if (byId("knowLogin")) byId("knowLogin").onclick = () => wait(
      "正在向 GitHub 要求一次性代碼…", async () => {
        await request("login");
        progress.innerHTML = '一次性代碼已複製。請在 <a href="https://github.com/login/device" target="_blank" rel="noopener noreferrer">GitHub 授權頁</a> 貼上代碼並確認帳號。 ' +
          button("knowCancelLogin","取消登入");
        let cancelled = false;
        byId("knowCancelLogin").onclick = () => { cancelled = true; };
        while (true) {
          await new Promise(resolve => setTimeout(resolve, 1200));
          if (cancelled) {
            await request("cancel-login");
            return;
          }
          const result = await request("login-status");
          if (!result.waiting) {
            home(result);
            return;
          }
        }
      });
    body.querySelectorAll("[data-mode]").forEach(row => {
      const action = row.dataset.mode;
      row.onclick = () => {
        if (!info.git || (action !== "connect" && (!info.account || info.occupied))) {
          error.textContent = !info.git ? "請先安裝 Git。" : info.occupied ? "同層已有 KnowRepo，請選擇連接本機。" :
            info.gh ? "請先登入 GitHub，再重新檢查連線。" : "請先安裝 GitHub CLI，再重新開啟面板。";
          error.hidden = false;
          return;
        }
        form(action);
      };
    });
  }
  function form(action, value) {
    const local = action === "connect";
    const initial = value ?? (local ? (state.occupied ? state.target : "") : "KnowRepo");
    display(labels[action], `
      <label for="knowInput">${local ? "本機 KnowRepo 資料夾" : "GitHub 儲存庫名稱"}</label>
      <div class="know-row">
        <input id="knowInput" class="input" type="text" value="${escape(initial)}" autocomplete="off" required>
        ${local ? button("knowPick", "選擇資料夾") : ""}
      </div>
      <p>${local ? "選擇包含 index.html 和 scripts 的 Git 根目錄。" :
        action === "create" ? "只會建立 Private 儲存庫，並推送空白架構。" : "請輸入這個帳號下既有的私人儲存庫名稱。"}</p>
      ${local ? "" : details([["帳號", state.account],["本機位置",state.target]])}`,
      button("knowBack","返回") + button("knowReview","核對連接資訊",true));
    const input = byId("knowInput");
    byId("knowBack").onclick = () => state.path && target ? welcome() : home(state);
    if (local) byId("knowPick").onclick = () => wait("請選擇資料夾…", async () => {
      const result = await api("/api/pick-folder", "POST", {});
      if (result.path) input.value = result.path;
    });
    byId("knowReview").onclick = () => {
      if (!input.reportValidity()) return;
      const value = input.value.trim();
      wait("正在檢查目的地…", async () => {
        const result = await request("review", {action, [local ? "path" : "name"]: value});
        confirmPlan(result, value);
      });
    };
    input.onkeydown = e => { if (e.key === "Enter" && !e.isComposing) byId("knowReview").click(); };
    if (!pending) input.focus();
  }
  function confirmPlan({plan,confirmation}, value) {
    const {action} = plan;
    const desc = {
      create: "只會推送空白知識庫。現有筆記、私人 Skills 和本機設定不會隨初始提交上傳。",
      restore: "將下載這個私人庫，不會推送變更。請在還原後核對專案路徑與 Plugin 設定。",
      connect: "不會推送變更，也不會重新初始化原有的資料夾。"
    };
    const submit = {create: "建立並推送空白庫", restore:"還原並連接", connect:"確認連接"};
    display({create:"確認建立私人庫",restore:"確認還原私人庫",connect:"確認本機連接"}[action], details([
      ["GitHub 帳號", plan.account], ["儲存庫", plan.remote], ["可見度", plan.remote && "Private · 私人"],
      ["原本位置",plan.current],["本機位置",plan.path]
    ]) + `<p>${desc[action]}</p>
      <small>接上後會更新 .local.env，並合併本機專案清單、分組和外部來源。
      ${action !== "create" ? "面板會使用所選庫的程式，請只連接你信任的來源。" : ""}</small>`,
      button("knowBack","返回") + button("knowApply",submit[action],true));
    byId("knowBack").onclick = () => form(action, value);
    byId("knowApply").onclick = () => wait("正在" + submit[action] + "，請保留此頁…", async () => {
      try {
        await request("apply", {confirmation});
        location.replace(target ? destinations[target] : "/");
      } catch (err) {
        form(action, value);
        throw err;
      }
    });
  }
  function refresh() {
    display("設定 KnowRepo","",button("knowReload","重新檢查"));
    byId("knowReload").onclick = refresh;
    return wait("正在確認本機位置和 GitHub 帳號…", async () => home(await request("status")));
  }
  let missing = false;
  function welcome() {
    display(missing ? "重新連接 KnowRepo" : "啟用個人知識庫與便簽板", `
      <p>${missing ? "找不到原本的知識庫。請先接回磁碟，或重新選擇資料夾，原有設定會保留。" :
        "建立或連接自己的 KnowRepo，就能在這台電腦使用以下功能。"}</p>
      <div class="know-benefits">
        <div><svg viewBox="0 0 24 24" stroke-width="1.7" aria-hidden="true"><path d="M4 20V5a2 2 0 012-2h14v14H7a3 3 0 000 6h13M8 7h8M8 11h5"/></svg>
          <strong>知識庫</strong><small>整理文章、搜尋標籤，日後也能選擇要分享的內容。</small></div>
        <div><svg viewBox="0 0 24 24" stroke-width="1.7" aria-hidden="true"><path d="M3 4h18v10l-7 7H3zM14 21v-7h7M7 9h10M7 13h4"/></svg>
          <strong>便簽板</strong><small>隨手記錄靈感、想法與待辦事項，內容保存在私人庫。</small></div>
      </div><small>可以稍後再從上方的知識庫或便簽板啟用，不影響掛載管理。</small>`,
      button("knowLater", "稍後再說") + button("knowStart", missing ? "重新連接" : "啟用 KnowRepo", true));
    byId("knowLater").onclick = () => dialog.close();
    byId("knowStart").onclick = refresh;
  }
  function promptFor(page) {
    target = page;
    localStorage.setItem(dismissKey, "1");
    dialog.showModal();
    welcome();
  }
  document.querySelectorAll('#siteNav a[href^="/?enable="]').forEach(link => {
    link.onclick = e => {
      if (e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      promptFor(new URL(link.href).searchParams.get("enable"));
    };
  });
  entry.onclick = () => { target = ""; dialog.showModal(); refresh(); };
  close.onclick = () => dialog.close();
  dialog.oncancel = e => { if (pending) e.preventDefault(); };
  return (connected, lost) => {
    missing = lost;
    byId("knowManage").hidden = !connected;
    if (initialized || dialog.open) return;
    initialized = true;
    const requested = new URL(location.href).searchParams.get("enable");
    if (requested === "knowledge" || requested === "board") {
      history.replaceState(null, "", "/");
      promptFor(requested);
    } else if (!connected && !localStorage.getItem(dismissKey)) {
      promptFor("");
    }
  };
}
