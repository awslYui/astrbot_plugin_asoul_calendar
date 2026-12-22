"use strict";

// AstrBot 在加载页面时注入 Bridge，所有读写均使用当前面板会话。
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = id => document.getElementById(id);
const days = "一二三四五六日";
const colors = {solo:"#f6acc4", group:"#c9b6f5", interaction:"#ffab3d",
  mint:"#97d5c3", grid:"#f6b4c1", ticket:"#cfbafb", yellow:"#f4cf61"};
let plan, revision, today, defaults, selected, enabled, applied, dirty = false;
let version = 0, rendered = null, rendering = false, timer, toastTimer;

function toast(message) {
  clearTimeout(toastTimer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 3600);
}

for (const button of $("confirm").querySelectorAll("button")) {
  button.onclick = () => $("confirm").close(button.value);
}

function confirmAction(question, description) {
  const dialog = $("confirm");
  $("question").textContent = question;
  $("description").textContent = description;
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener("close",
    () => resolve(dialog.returnValue === "ok"), {once:true}));
}

function shift(date, delta) {
  const d = new Date(date + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + delta);
  return d.toISOString().slice(0, 10);
}

function dateText(date) {
  return date.slice(5).replace("-", ".");
}

function setMode() {
  $("reset").hidden = !enabled;
  const mode = enabled ? "该周已启用手动日程" : "机器人使用自动日程";
  $("mode").textContent = mode + (dirty ? " · 未保存" : enabled && !applied ? " · 新草稿未应用" : "");
}

function showStatus(message, state = "") {
  $("dot").className = state;
  $("status").textContent = message;
}

function problem(message) {
  showStatus("预览未更新", "error");
  $("info").hidden = false;
  $("info").textContent = message;
  $("preview").hidden = true;
  $("download").disabled = $("zoom").disabled = true;
  $("size").textContent = "";
}

function invalid() {
  for (const [i, day] of plan.days.entries()) {
    for (const ev of day.events) {
      if (!ev.time || !ev.title.trim()) return "请补全周" + days[i] + "的时间和标题";
    }
    if (day.note.split("\n").length > 3) return "周" + days[i] + "的便签最多三行";
  }
  return "";
}

function changed(edit = true) {
  if (edit) dirty = true;
  setMode();
  version++;
  rendered = null;
  clearTimeout(timer);
  $("download").disabled = $("zoom").disabled = true;
  const error = invalid();
  if (error) return problem(error);
  showStatus("正在更新", "busy");
  timer = setTimeout(refreshPreview, edit ? 420 : 0);
}

async function refreshPreview() {
  if (rendering || invalid()) return;
  const stamp = version;
  rendering = true;
  try {
    const data = await bridge.apiPost("editor/preview", {plan});
    if (stamp !== version) return;
    $("preview").src = "data:image/jpeg;base64," + data.image;
    await $("preview").decode();
    if (stamp !== version) return;
    rendered = {token:data.token, created:Date.now()};
    $("preview").hidden = false;
    $("info").hidden = true;
    $("size").textContent = data.width + " × " + data.height + " px";
    $("download").disabled = $("zoom").disabled = false;
    showStatus("实时预览");
  } catch (err) {
    if (stamp === version) problem(err.message || "预览失败，请重新编辑或刷新");
  } finally {
    rendering = false;
    if (stamp !== version && !invalid()) {
      clearTimeout(timer);
      timer = setTimeout(refreshPreview, 120);
    }
  }
}

function renderDays() {
  $("days").replaceChildren();
  plan.days.forEach((day, i) => {
    const date = shift(plan.week, i);
    const button = document.createElement("button");
    button.classList.toggle("selected", i === selected);
    button.setAttribute("aria-pressed", String(i === selected));
    button.setAttribute("aria-label", "周" + days[i] + " " + dateText(date) + " " + day.events.length + "场");
    button.textContent = "周" + days[i];
    const num = document.createElement("strong");
    num.textContent = date.slice(8);
    const dot = document.createElement("i");
    dot.style.setProperty("--color", colors[day.events[0]?.kind || day.style || defaults[i][0]]);
    button.append(num, dot);
    button.onclick = () => { selected = i; renderDay(); };
    $("days").append(button);
  });
}

function renderEvent(ev, index) {
  const card = $("card").content.firstElementChild.cloneNode(true);
  const field = key => card.querySelector('[data-key="' + key + '"]');
  function summary() {
    card.querySelector("b").textContent = ev.time || "--:--";
    card.querySelector("strong").textContent = ev.title || "新场次";
    card.querySelector(".summary").dataset.kind = ev.kind;
  }
  for (const input of card.querySelectorAll("[data-key]")) {
    const key = input.dataset.key;
    input.value = ev[key];
    input.oninput = () => {
      const old = ev[key];
      ev[key] = input.value;
      if (key === "kind") {
        const tags = {solo:"日常", group:"团播", interaction:"翻牌"};
        const rooms = {solo:"嘉然直播", group:"多人联播", interaction:""};
        if (ev.tag === tags[old] || ev.kind === "interaction" || old === "interaction") {
          ev.tag = field("tag").value = tags[ev.kind];
        }
        if (ev.room === rooms[old] || ev.kind === "interaction") {
          ev.room = field("room").value = rooms[ev.kind];
        }
        renderDays();
      }
      summary();
      changed();
    };
  }
  card.querySelector(".delete").onclick = async () => {
    if (ev.title && !await confirmAction("删除这场日程？", ev.time + "  " + ev.title)) return;
    plan.days[selected].events.splice(index, 1);
    renderDay();
    changed();
  };
  summary();
  return card;
}

function renderDay() {
  renderDays();
  const day = plan.days[selected];
  $("events").replaceChildren(...day.events.map(renderEvent));
  $("empty").hidden = day.events.length > 0;
  $("bannerRow").hidden = !day.events.length;
  $("add").disabled = day.events.length >= 8;
  for (const key of ["style", "label", "note", "banner"]) {
    $(key).value = day[key];
    $(key).oninput = () => {
      day[key] = $(key).value;
      if (key === "style") renderDays();
      changed();
    };
  }
  $("label").placeholder = shift(plan.week, selected) < today ? "暂无记录" : "暂无日程";
  $("note").placeholder = defaults[selected][1];
  $("notice").value = plan.notice;
}

function openPlan(data, editing = false) {
  plan = data;
  selected = plan.days.findIndex((day, i) => day.events.length && shift(plan.week, i) >= today);
  if (selected < 0) selected = Math.max(0, plan.days.findIndex(day => day.events.length));
  $("range").textContent = dateText(plan.week) + " – " + dateText(shift(plan.week, 6));
  $("range").title = plan.week + " – " + shift(plan.week, 6);
  dirty = editing;
  renderDay();
  changed(editing);
}

async function load(week) {
  if (dirty && !await confirmAction("切换周次？", "当前修改尚未保存，切换后将丢失这些修改。")) return;
  const data = await bridge.apiGet("editor/state", week ? {week} : {});
  today = data.today;
  defaults = data.notes;
  revision = data.revision;
  enabled = data.active;
  applied = data.applied;
  openPlan(data.plan);
}

async function update(action) {
  if (action !== "automatic" && invalid()) return toast(invalid());
  const range = $("range").textContent;
  if (action === "apply" && !await confirmAction("应用到机器人？",
    range + " 的 /日程表 将使用当前手动稿，自动更新仍会保留在缓存中。不会立即向群聊发送消息。")) return;
  if (action === "automatic" && !await confirmAction("恢复自动日程？",
    range + " 的 /日程表 将切回自动日历，已保存的草稿会保留。")) return;
  const result = await bridge.apiPost("editor/update",
    {action, revision, week:plan.week, plan:action === "automatic" ? null : plan});
  revision = result.revision;
  enabled = result.active;
  applied = result.applied;
  if (action !== "automatic") dirty = false;
  setMode();
  toast({apply:"已启用手动日程", save:"草稿已保存，机器人设置不变", automatic:"已恢复自动日程"}[action]);
}

async function importCalendar() {
  if (!await confirmAction("导入这周的自动日程？", "导入将替换编辑区的内容。已保存的草稿和机器人暂时不变。")) return;
  const data = await bridge.apiPost("editor/refresh", {week:plan.week});
  if (!data.plan.days.some(day => day.events.length) &&
      !await confirmAction("未找到该周日程", "是否用空白周表替换编辑区？")) return;
  openPlan(data.plan, true);
  toast("已导入，可继续编辑");
}

async function download() {
  if (!rendered || Date.now() - rendered.created > 540000) await refreshPreview();
  if (!rendered) return toast("请等待预览更新");
  try {
    await bridge.download("editor/download", {token:rendered.token}, "嘉然日程-" + plan.week + ".png");
  } catch (error) {
    rendered = null;
    throw error;
  }
}

function lock(busy) {
  document.querySelector("main").inert = busy;
  document.querySelector("nav").inert = busy;
}

function bind(id, action) {
  $(id).onclick = async () => {
    lock(true);
    try { await action(); }
    catch (err) { toast(err.message || "操作失败，请重试"); }
    finally { lock(false); }
  };
}

$("add").onclick = () => {
  const items = plan.days[selected].events;
  if (items.length >= 8) return;
  items.push({time:"19:00", title:"", kind:"solo", tag:"日常", room:"嘉然直播"});
  renderDay();
  changed();
  $("events").lastElementChild.querySelector('[data-key="title"]').focus();
};
$("notice").oninput = () => { plan.notice = $("notice").value; changed(); };
$("zoom").onclick = $("preview").onclick = () => {
  if (!rendered) return;
  $("large").querySelector("img").src = $("preview").src;
  $("large").showModal();
};
$("closeZoom").onclick = () => $("large").close();
bind("prev", () => load(shift(plan.week, -7)));
bind("next", () => load(shift(plan.week, 7)));
bind("today", () => load());
bind("refresh", importCalendar);
bind("save", () => update("save"));
bind("apply", () => update("apply"));
bind("reset", () => update("automatic"));
bind("download", download);

async function start() {
  lock(true);
  try {
    if (!bridge) throw new Error("请从 AstrBot 管理面板的扩展功能打开嘉然日程编辑器");
    await Promise.race([bridge.ready(), new Promise((_, reject) =>
      setTimeout(() => reject(new Error("连接面板超时，请刷新页面")), 10000))]);
    await load();
    lock(false);
  } catch (err) {
    problem(err.message);
    showStatus("连接失败", "error");
  }
}
start();
