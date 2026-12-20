/* 端口监控 WebUI 前端逻辑 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const tbody = $("#items-tbody");
  let itemsCache = [];

  // ---------- 工具 ----------
  function toast(msg, type) {
    const el = $("#toast");
    el.textContent = msg;
    el.className = "toast " + (type || "");
    el.hidden = false;
    clearTimeout(el._timer);
    el._timer = setTimeout(() => { el.hidden = true; }, 2600);
  }

  async function api(path, opts) {
    const resp = await fetch(path, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `HTTP ${resp.status}`);
    }
    return data;
  }

  function fmtTs(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  // ---------- 列表 ----------
  async function loadItems() {
    try {
      const data = await api("/api/items");
      renderItems(data.items || []);
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty">加载失败: ${e.message}</td></tr>`;
    }
  }

  function statusBadge(item) {
    if (!item.enabled) return `<span class="badge paused">已暂停</span>`;
    if (item.status === "up") return `<span class="badge up">● 正常</span>`;
    if (item.status === "down") {
      const below = (item.fail_count || 0) < item.alert_threshold;
      return below
        ? `<span class="badge warn">◐ 确认中 ${item.fail_count}/${item.alert_threshold}</span>`
        : `<span class="badge down">● 异常</span>`;
    }
    return `<span class="badge unknown">待检测</span>`;
  }

  function renderItems(items) {
    itemsCache = items;
    let up = 0, down = 0, paused = 0;
    for (const it of items) {
      if (!it.enabled) paused++;
      else if (it.status === "up") up++;
      else if (it.status === "down") down++;
    }
    $("#stat-total").textContent = items.length;
    $("#stat-up").textContent = up;
    $("#stat-down").textContent = down;
    $("#stat-paused").textContent = paused;
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty">暂无监听项，点击右上角「新增监听」添加</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map((it) => {
      const target = `<span class="mono">${escapeHtml(it.host)}</span><span class="dim">:</span><span class="mono">${it.port}</span>`;
      const lat = it.status === "up" && it.last_latency_ms != null
        ? `<span class="mono ${it.last_latency_ms > 500 ? "lat-slow" : "lat-ok"}">${it.last_latency_ms} ms</span>`
        : `<span class="dim">—</span>`;
      const fails = it.enabled ? (it.fail_count || 0) : 0;
      const below = fails < it.alert_threshold;
      const toggleLabel = it.enabled ? "暂停" : "恢复";
      return `<tr data-id="${it.id}">
        <td class="name-cell">${escapeHtml(it.name)}</td>
        <td>${target}</td>
        <td class="mono">${it.interval_seconds}s</td>
        <td>${statusBadge(it)}</td>
        <td>${lat}</td>
        <td class="dim mono">${fmtTs(it.last_checked_at)}</td>
        <td>${fails ? `<span style="color:${below ? "var(--warn)" : "var(--bad)"}">${fails}/${it.alert_threshold}</span>` : `<span class="dim">0/${it.alert_threshold}</span>`}</td>
        <td class="col-actions-cell">
          <button class="btn btn-sm" data-act="probe">立即检测</button>
          <button class="btn btn-sm" data-act="edit">编辑</button>
          <button class="btn btn-sm" data-act="copy">复制</button>
          <button class="btn btn-sm" data-act="toggle">${toggleLabel}</button>
          <button class="btn btn-sm btn-danger" data-act="delete">删除</button>
        </td>
      </tr>`;
    }).join("");
  }

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  // ---------- 弹窗开关 ----------
  function openModal(id) { $(`#${id}`).hidden = false; }
  function closeModal(id) { $(`#${id}`).hidden = true; }
  document.querySelectorAll("[data-close]").forEach((el) => {
    el.addEventListener("click", () => closeModal(el.dataset.close));
  });
  document.querySelectorAll(".modal-mask").forEach((mask) => {
    mask.addEventListener("click", (e) => { if (e.target === mask) mask.hidden = true; });
  });

  // ---------- 新增 / 编辑 ----------
  $("#btn-add").addEventListener("click", () => {
    $("#item-modal-title").textContent = "新增监听";
    $("#item-form").reset();
    $("#f-id").value = "";
    $("#f-interval").value = 30;
    $("#f-threshold").value = 3;
    openModal("modal-item");
  });

  $("#item-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("#f-id").value;
    const body = {
      name: $("#f-name").value.trim(),
      host: $("#f-host").value.trim(),
      port: Number($("#f-port").value),
      interval_seconds: Number($("#f-interval").value),
      alert_threshold: Number($("#f-threshold").value),
    };
    try {
      if (id) {
        await api(`/api/items/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        toast("已保存");
      } else {
        await api("/api/items", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        toast("已新增监听");
      }
      closeModal("modal-item");
      loadItems();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // ---------- 表格操作（事件委托） ----------
  tbody.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const tr = btn.closest("tr");
    const id = tr.dataset.id;
    const act = btn.dataset.act;

    if (act === "probe") {
      btn.disabled = true; btn.textContent = "检测中…";
      try {
        await api(`/api/items/${id}/probe`, { method: "POST" });
        toast("检测完成");
      } catch (err) { toast(err.message, "err"); }
      loadItems();
    } else if (act === "toggle") {
      try {
        const data = await api(`/api/items/${id}/toggle`, { method: "POST" });
        toast(data.item.enabled ? "已恢复监听" : "已暂停监听");
      } catch (err) { toast(err.message, "err"); }
      loadItems();
    } else if (act === "delete") {
      if (!confirm("确定删除该监听项？其历史记录将一并删除。")) return;
      try {
        await api(`/api/items/${id}`, { method: "DELETE" });
        toast("已删除");
      } catch (err) { toast(err.message, "err"); }
      loadItems();
    } else if (act === "edit" || act === "copy") {
      const item = itemsCache.find((x) => String(x.id) === id);
      if (!item) { toast("监听项不存在", "err"); return; }
      const isCopy = act === "copy";
      $("#item-modal-title").textContent = isCopy ? "新增监听" : "编辑监听";
      $("#f-id").value = isCopy ? "" : item.id;
      // 复制：内容原样带入，别名追加“(复制)”，截到 64 字上限内
      $("#f-name").value = isCopy ? (item.name + "(复制)").slice(0, 64) : item.name;
      $("#f-host").value = item.host;
      $("#f-port").value = item.port;
      $("#f-interval").value = item.interval_seconds;
      $("#f-threshold").value = item.alert_threshold;
      openModal("modal-item");
    }
  });

  // ---------- 飞书配置 ----------
  // Secret 回显只以打码形式出现在 placeholder；输入框保持为空 = 不修改
  const fsSecretInput = $("#fs-secret");
  const fsDefaultPlaceholder = fsSecretInput.placeholder;

  function applyFeishuState(data) {
    $("#fs-url").value = data.webhook_url || "";
    fsSecretInput.value = "";
    $("#fs-clear").checked = false;
    fsSecretInput.placeholder = data.has_secret
      ? `已配置：${data.masked_secret}（留空保持不变）`
      : fsDefaultPlaceholder;
    $("#fs-clear-row").hidden = !data.has_secret;
  }

  function feishuBody() {
    return {
      webhook_url: $("#fs-url").value.trim(),
      webhook_secret: fsSecretInput.value.trim(),
      clear_secret: $("#fs-clear").checked,
    };
  }

  $("#btn-feishu").addEventListener("click", async () => {
    try {
      applyFeishuState(await api("/api/feishu"));
    } catch (err) { toast(err.message, "err"); }
    openModal("modal-feishu");
  });

  $("#feishu-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/feishu", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(feishuBody()),
      });
      toast("飞书配置已保存");
      closeModal("modal-feishu");
    } catch (err) { toast(err.message, "err"); }
  });

  $("#fs-test").addEventListener("click", async () => {
    // 先按当前表单状态保存，再发测试，保证测的就是将生效的配置
    try {
      await api("/api/feishu", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(feishuBody()),
      });
      applyFeishuState(await api("/api/feishu"));
      const data = await api("/api/feishu/test", { method: "POST" });
      if (data.ok) toast("测试消息已发送，请到飞书群查看");
      else toast(`发送失败: ${data.error || "未知错误"}`, "err");
    } catch (err) { toast(err.message, "err"); }
  });

  // ---------- 轮询刷新 ----------
  loadItems();
  setInterval(loadItems, 5000);
})();
