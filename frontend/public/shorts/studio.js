const $ = (id) => document.getElementById(id);
const value = (id) => $(id).value;
const e = encodeURIComponent;
const put = (id, text) => {
  $(id).textContent = text;
};
const node = (tag, text) => {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
};
function say(text, bad = false) {
  put("notice", text);
  $("notice").className = bad ? "error" : "";
}
const fail = (err) => say(err.message || String(err), true);
function handle(id, fn) {
  $(id).onclick = async () => {
    $(id).disabled = true;
    try {
      await fn();
    } catch (err) {
      fail(err);
    } finally {
      $(id).disabled = false;
    }
  };
}
function options(id, entries, blank = "") {
  const sel = $(id);
  sel.replaceChildren();
  if (blank) sel.add(new Option(blank, ""));
  for (const item of entries) {
    const [key, text] = Array.isArray(item) ? item : [item, item];
    sel.add(new Option(text, key));
  }
}
let project,
  desk,
  shot,
  selected,
  all = [],
  draft,
  mediaEpoch = 0;
const api = () => "/api/v1/shorts/" + e(project);
const unitAPI = () =>
  "/api/v1/projects/" + e(project) + "/reference-videos/episodes/" + value("episode") + "/units";
const ref = $("ref"),
  take = $("take");
const current = () => (ref.getAttribute("src") ? ref : take);
async function request(url, method = "GET", data, blob = false) {
  const token = localStorage.getItem("arcreel_auth_token");
  const headers = token ? { Authorization: "Bearer " + token } : {};
  const form = data instanceof FormData;
  if (data && !form) headers["Content-Type"] = "application/json";
  const r = await fetch(url, { method, headers, body: form ? data : JSON.stringify(data) });
  if (r.status === 401) {
    location.href = "/login?from=/app/shorts";
    throw Error("需要登录");
  }
  if (!r.ok) {
    const error = await r.json().catch(() => ({ detail: "服务异常 " + r.status }));
    throw Error(typeof error.detail === "string" ? error.detail : JSON.stringify(error).slice(0, 400));
  }
  return blob ? r.blob() : r.json();
}
const post = (url, data) => request(url, "POST", data);
async function load(id, path) {
  const el = $(id),
    stamp = ++mediaEpoch;
  el.dataset.loading = stamp;
  if (el.src.startsWith("blob:")) URL.revokeObjectURL(el.src);
  el.removeAttribute("src");
  if (el.load) el.load();
  if (!path) return;
  const file = await request(api() + "/media?path=" + e(path), "GET", undefined, true);
  if (el.dataset.loading == stamp) el.src = URL.createObjectURL(file);
}
function setMedia() {
  for (const [id, rx] of Object.entries({
    motion: /\.(mp4|webm|mov)$/i,
    voice: /\.(wav|mp3|m4a)$/i,
    body: /\.(png|jpe?g|webp)$/i,
    face: /\.(png|jpe?g|webp)$/i,
    outfit: /\.(png|jpe?g|webp)$/i,
  })) {
    const old = value(id);
    options(
      id,
      desk.media.filter((p) => rx.test(p)),
      "不使用",
    );
    if (desk.media.includes(old)) $(id).value = old;
  }
}
function actor() {
  const a = desk.actors[value("actor")] || {};
  put("bio", [a.description, a.voice_style].filter(Boolean).join("\n"));
  $("body").value = Object.values(a.derivatives || {})[0]?.character_sheet || "";
  $("face").value = a.character_sheet || "";
  $("voice").value = value("scene") === "口播" ? a.reference_audio || "" : "";
  load("listen", a.reference_audio).catch(fail);
  pictures();
}
function pictures() {
  for (const id of ["body", "face", "outfit"]) load(id + "Pic", value(id)).catch(fail);
  $("outfitPic").hidden = !value("outfit");
}
function buttons() {
  if (shot) sessionStorage.setItem("shorts.unit." + project, shot.unit_id);
  $("shots").replaceChildren();
  for (const s of desk.shots.filter((s) => s.episode == value("episode"))) {
    const b = node(
      "button",
      s.unit_id + "  ·  " + s.duration_seconds + " s\n" + (s.note || s.text).slice(0, 34),
    );
    b.className = "card" + (shot?.unit_id === s.unit_id ? " active" : "");
    b.onclick = () => choose(s);
    $("shots").append(b);
  }
  $("edit").href = "/app/shorts/" + e(project) + "/episodes/" + value("episode") + "?view=edit";
}
function assetLinks(base) {
  for (const key of ["products", "scenes", "props"]) $(key).href = base + "/" + key;
  $("products").hidden = !desk.single;
}
function applyPlan(plan) {
  if (plan.actor !== undefined) {
    $("actor").value = plan.actor;
    actor();
  }
  for (const id of [
    "engine",
    "scene",
    "prompt",
    "markers",
    "seed",
    "steps",
    "cfg",
    "audio",
    "voice",
    "size",
    "frames",
    "source",
    "motion",
  ]) {
    $(id).value = plan[id] ?? "";
  }
  if (plan.slots) for (const id of ["body", "face", "outfit"]) $(id).value = plan.slots[id] || "";
  pictures();
  motion();
  beats();
}
function choose(s) {
  shot = s;
  selected = null;
  stop();
  $("publishBox").hidden = true;
  $("approved").checked = false;
  buttons();
  $("motion").value = "";
  $("markers").value = "";
  $("outfit").value = "";
  $("source").value = "";
  $("scene").value = "自由创作";
  $("size").value = desk.aspect === "16:9" ? "1280x736" : "736x1280";
  $("audio").value = "generate";
  $("frames").value = Math.ceil(((s?.duration_seconds || 5) * 24 - 1) / 8) * 8 + 1;
  $("prompt").value = (s?.text || "").replace(/^@\[.*?\] 的身形，面部参照 @\[.*?\]。/, "");
  actor();
  motion();
  beats();
  const last = desk.drafts?.[s?.unit_id] || all.find((x) => x.plan.unit === s?.unit_id);
  if (last && last.text === s?.text) applyPlan(last.plan);
  load("take", s?.generated_assets?.video_clip).catch(fail);
  put("takeTitle", s ? "当前镜头 " + s.unit_id : "新镜头");
  versions();
  say(s ? "已载入镜头 " + s.unit_id : "新镜头 · 可手写指令或插入场景提纲");
}
let projectRevision = 0;
async function openProject() {
  const revision = ++projectRevision;
  project = value("project");
  stop();
  document.querySelector("main").hidden = true;
  document.querySelector("nav").hidden = true;
  if (!project) return say("点击「＋ 新作品」开始创作。");
  history.replaceState(null, "", location.pathname + "?project=" + e(project));
  say("正在打开作品…");
  localStorage.setItem("shorts.last", project);
  const [work, records] = await Promise.all([request(api()), request(api() + "/versions")]);
  if (revision !== projectRevision) return;
  desk = work;
  all = records;
  const base = "/app/shorts/" + e(project);
  $("chat").href = base + "/assistant";
  $("roles").href = base + "/characters";
  $("usage").href = base + "/usage";
  assetLinks(base);
  options("actor", Object.keys(desk.actors), "不使用角色");
  if ($("actor").length > 1) $("actor").selectedIndex = 1;
  options(
    "episode",
    desk.episodes.map((n) => [n, "片段组 " + n]),
  );
  $("episode").hidden = desk.episodes.length < 2;
  $("initialize").hidden = !desk.single || desk.episodes.length > 0;
  for (const id of ["add", "save", "review"]) $(id).disabled = !desk.episodes.length;
  $("edit").hidden = !desk.episodes.length;
  for (const id of ["motion", "body", "face", "voice", "outfit"]) $(id).value = "";
  setMedia();
  const previous = desk.shots.find((s) => s.unit_id === sessionStorage.getItem("shorts.unit." + project));
  if (previous) $("episode").value = previous.episode;
  choose(previous || desk.shots.find((s) => s.episode == value("episode")));
  document.querySelector("main").hidden = false;
  document.querySelector("nav").hidden = false;
  if (!desk.episodes.length)
    say(desk.single ? "点击「开始第一个镜头」初始化作品。" : "当前作品暂无可用镜头，请选择其他作品。");
}
handle("newWork", () => {
  $("workTitle").value = "";
  $("workDialog").showModal();
  $("workTitle").focus();
});
handle("closeWork", () => $("workDialog").close());
async function startWork() {
  await post("/api/v1/projects/" + e(project) + "/episodes/1/blank-script");
  await openProject();
}
handle("initialize", startWork);
handle("createWork", async () => {
  const title = value("workTitle").trim();
  if (!title) {
    $("workTitle").focus();
    return;
  }
  $("workDialog").close();
  const result = await post("/api/v1/projects", {
    title,
    content_mode: "ad",
    generation_mode: "reference_video",
    aspect_ratio: value("ratio"),
  });
  $("project").add(new Option(title, result.name));
  $("project").value = result.name;
  await openProject();
  if (!desk.episodes.length) await startWork();
});
function motion() {
  stop();
  $("reference").open = value("scene") === "参考跟拍" || !!value("motion");
  $("dialogue").open = value("scene") === "口播" || !!value("voice");
  $("ref").parentElement.hidden = !value("motion");
  load("ref", value("motion")).catch(fail);
  put("refTitle", value("motion") ? "动作参考" : "自由创作");
}
function beats() {
  $("beats").replaceChildren();
  for (const m of value("markers").split(/[,，\n]/)) {
    const t = parseFloat(m);
    if (!Number.isFinite(t) || t < 0) continue;
    const b = node("button", m.trim());
    b.onclick = () => seek(t);
    $("beats").append(b);
  }
}
function scene() {
  const follow = value("scene") === "参考跟拍";
  if (!follow) {
    $("motion").value = "";
  }
  $("audio").value = follow ? "forced" : "generate";
  $("voice").value = value("scene") === "口播" ? desk.actors[value("actor")]?.reference_audio || "" : "";
  motion();
}
const topics = [
  "与 <Video 1> 的动作、重心和节奏同步，保留表情变化和原曲。",
  "用生活细节开场，边整理物品边看向镜头。",
  "从窗边走到房间中央，展示自然采光和室内陈设。",
  "跟随人物沿街行走，抬头看向远处，保留环境声。",
  "全身入镜，缓慢转身，展示衣料垂坠和配饰。",
  "面向镜子轻微侧身，保持手机与反射位置一致。",
  "直视镜头，按参考声线自然说出以下台词，保留呼吸和停顿。",
  "先交代情境，短暂停顿后用表情完成反转。",
  "动作随音乐起伏，长镜头，保留情绪停顿。",
  "展示外观、细节和实际使用过程，保持包装与文字一致。",
  "",
];
handle("template", () => {
  const names = [
    value("body") && "身形比例",
    value("face") && "面部身份",
    value("outfit") && "服装或商品",
  ].filter(Boolean);
  $("prompt").value =
    names.map((x, i) => "<Picture " + (i + 1) + "> 参考" + x + "。").join("") +
    topics[$("scene").selectedIndex] +
    "\n" +
    value("prompt");
});
function plan() {
  const slots = Object.fromEntries(["body", "face", "outfit"].map((id) => [id, value(id)]));
  const p = {
    episode: Number(value("episode")),
    unit: shot?.unit_id,
    actor: value("actor"),
    slots,
    images: Object.values(slots).filter(Boolean),
  };
  for (const id of ["prompt", "scene", "audio", "voice", "motion", "markers", "engine", "size", "source"])
    p[id] = value(id).trim();
  for (const id of ["seed", "cfg", "steps", "frames"]) p[id] = Number(value(id));
  if (!p.prompt || !p.episode) throw Error("请先选择作品并填写镜头指令");
  return p;
}
function unitText(p) {
  const name = value("actor"),
    a = desk.actors[name];
  const deriv = Object.entries(a?.derivatives || {}).find(
    ([, x]) => x.character_sheet === value("body"),
  )?.[0];
  return (
    (deriv && a.character_sheet === value("face")
      ? "@[" + name + "/" + deriv + "] 的身形，面部参照 @[" + name + "]。"
      : a?.character_sheet && a.character_sheet === value("face")
        ? "@[" + name + "]。"
        : "") + p.prompt
  );
}
async function save(p) {
  const data = {
    prompt: unitText(p),
    duration_seconds: Math.round(p.frames / 24) || 1,
    note: shot?.note || p.scene,
  };
  const result = await request(unitAPI() + (shot ? "/" + shot.unit_id : ""), shot ? "PATCH" : "POST", data);
  const key = shot?.unit_id || result.unit.unit_id;
  desk = await request(api());
  shot = desk.shots.find((s) => s.unit_id === key);
  if (!shot) throw Error("保存后未找到镜头，请刷新");
  if (desk.drafts) desk.drafts[key] = await post(api() + "/draft", { ...p, unit: key });
  buttons();
  say("镜头已保存 · " + key);
  return key;
}
handle("save", () => save(plan()));
async function health() {
  if (!value("engine")) return put("online", "未配置引擎");
  put("online", "连接中…");
  const status = await request("/api/v1/shorts/engine/" + e(value("engine")) + "/status");
  put("online", (status.ready ? "可连接" : "未就绪或不支持模型列表") + " · " + status.adapter);
}
handle("health", health);
$("engine").onchange = () => health().catch(fail);
handle("review", () => {
  draft = plan();
  if (!draft.engine) throw Error("未配置本机引擎");
  if (draft.audio === "forced" && (!draft.motion || draft.voice))
    throw Error("原声锁定需要动作片，且不能启用独立声线");
  if (draft.scene === "参考跟拍" && !draft.motion) throw Error("请选择动作片");
  if (draft.frames < 9 || draft.frames > 721 || draft.frames % 8 !== 1)
    throw Error("帧数应为 8 的倍数加 1，范围 9 到 721");
  if (!/^\d{3,4}x\d{3,4}$/.test(draft.size)) throw Error("请使用宽x高，例如 736x1280");
  put("payload", unitText(draft) + "\n\n" + JSON.stringify(draft, null, 2));
  $("check").showModal();
});
handle("back", () => $("check").close());
handle("run", async () => {
  $("check").close();
  const launch = draft;
  $("review").disabled = true;
  say("正在保存镜头并核验素材…");
  const host = api();
  document.querySelector("main").inert = true;
  $("newWork").disabled = true;
  $("project").disabled = true;
  try {
    launch.unit = await save(launch);
    const r = await post(host + "/render", launch);
    say("已入队 · " + r.task);
    await refresh();
  } finally {
    document.querySelector("main").inert = false;
    $("newWork").disabled = false;
    $("project").disabled = false;
    $("review").disabled = false;
  }
});
function stop() {
  ref.pause();
  take.pause();
  put("play", "▶ 同步播放");
}
function seek(t) {
  stop();
  for (const v of [ref, take])
    if (v.src && Number.isFinite(v.duration)) v.currentTime = Math.max(0, Math.min(t, v.duration));
  clock();
}
function clock() {
  const v = current();
  $("seek").max = v.duration || 1;
  $("seek").value = v.currentTime;
  put("clock", v.currentTime.toFixed(3) + " / " + (v.duration || 0).toFixed(3) + " s");
}
function volume() {
  ref.muted = $("sound").selectedIndex !== 0;
  take.muted = ($("sound").selectedIndex !== 1 && !!ref.src) || $("sound").selectedIndex === 2;
  for (const v of [ref, take]) v.playbackRate = Number(value("speed"));
}
handle("play", async () => {
  const master = current();
  if (!master.src) throw Error("请先加载视频");
  if (!master.paused) return stop();
  seek(master.ended ? 0 : master.currentTime);
  volume();
  await Promise.all([ref, take].filter((v) => v.src).map((v) => v.play()));
  put("play", "Ⅱ 暂停");
});
for (const v of [ref, take]) {
  v.onloadedmetadata = clock;
  v.ontimeupdate = () => {
    if (v === current()) clock();
  };
  v.onended = () => {
    if (v === current()) stop();
  };
}
$("seek").oninput = () => seek(Number(value("seek")));
$("sound").onchange = $("speed").onchange = volume;
handle("prev", () => seek(current().currentTime - 1 / 24));
handle("next", () => seek(current().currentTime + 1 / 24));
handle("mark", () => {
  $("markers").value += (value("markers") ? ", " : "") + current().currentTime.toFixed(3);
  beats();
});
handle("analyse", async () => {
  if (!value("motion")) throw Error("请先选择动作视频");
  say("正在分析音轨…");
  const r = await post(api() + "/motion?path=" + e(value("motion")));
  desk = await request(api());
  setMedia();
  $("motion").value = r.motion;
  motion();
  $("frames").value = r.frames;
  $("audio").value = r.audio ? "forced" : "none";
  $("markers").value = r.beats.join(", ");
  beats();
  say("已准备 " + r.seconds.toFixed(3) + " 秒动作片 · " + r.beats.length + " 个低频峰值，请试听校正");
});
function versions() {
  const records = all.filter((x) => x.plan.unit === shot?.unit_id);
  const list = $("versions");
  list.replaceChildren();
  if (!records.length) put("versions", "这个镜头还没有本地渲染版本。");
  records.forEach((r, i) => {
    const running = !r.finished && !["failed", "cancelled", "succeeded"].includes(r.status);
    const b = node(
      "div",
      "V" +
        (records.length - i) +
        "　" +
        r.phase +
        " · " +
        Math.round((r.finished || Date.now() / 1000) - (r.started || r.created)) +
        " s　" +
        r.plan.size +
        "　" +
        (r.progress || 0) +
        "%\n" +
        (r.error || ""),
    );
    b.className = "card" + (selected?.id === r.id ? " active" : "");
    if (running) {
      const bar = node("progress", "");
      bar.max = 100;
      bar.value = r.progress || 0;
      b.append(bar);
      const cancel = node("button", r.started ? "请求停止接收" : "取消排队");
      cancel.onclick = () =>
        post(api() + "/stop/" + r.id)
          .then(refresh)
          .catch(fail);
      b.append(cancel);
    }
    if (r.file) {
      const open = node("button", "并排审片");
      open.onclick = () => review(r).catch(fail);
      b.append(open);
    }
    const restore = node("button", "载入参数");
    restore.onclick = () => applyPlan(r.plan);
    b.append(restore);
    const detail = node("details", "");
    detail.append(node("summary", "任务与素材记录"), node("pre", JSON.stringify(r, null, 2)));
    b.append(detail);
    list.append(b);
  });
}
async function review(r) {
  selected = r;
  stop();
  versions();
  $("markers").value = r.plan.markers;
  beats();
  $("publishBox").hidden = false;
  $("approved").checked = false;
  $("original").checked = r.plan.audio === "forced";
  $("original").disabled = !r.plan.motion;
  $("trim").checked = false;
  $("trimRow").hidden = !!r.plan.motion || r.frames <= r.plan.frames;
  $("crop").checked = false;
  $("ref").parentElement.hidden = !r.plan.motion;
  await Promise.all([load("ref", r.plan.motion), load("take", r.file)]);
  put("takeTitle", "候选版本 · " + r.id.slice(0, 6));
  const dims = r.plan.size.split("x").map(Number);
  const output = () =>
    put(
      "meta",
      (r.frames !== r.plan.frames ? "请求 " + r.plan.frames + " 帧 · 实际 " : "") +
        r.frames +
        " 帧 · " +
        r.duration.toFixed(3) +
        " s · 生成 " +
        r.plan.size +
        " → 导出 " +
        ($("crop").checked
          ? [
              Math.floor(Math.min(dims[0], (dims[1] * 9) / 16) / 2) * 2,
              Math.floor(Math.min(dims[1], (dims[0] * 16) / 9) / 2) * 2,
            ].join("x")
          : r.plan.size),
    );
  $("crop").onchange = output;
  output();
  $("exports").replaceChildren();
  for (const item of r.exports || []) {
    const b = node("button", "下载成片 " + new Date(item.at * 1000).toLocaleString());
    b.onclick = () => download(item.file).catch(fail);
    $("exports").append(b);
  }
}
async function download(path) {
  const data = await request(api() + "/media?path=" + e(path), "GET", undefined, true);
  const a = node("a", "");
  a.href = URL.createObjectURL(data);
  a.download = path.split("/").pop();
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
handle("publish", async () => {
  if (!$("approved").checked) throw Error("请先审片并确认");
  say("正在导出并写入镜头版本…");
  const id = selected.id;
  await post(
    api() +
      "/publish/" +
      id +
      "?crop=" +
      $("crop").checked +
      "&original=" +
      $("original").checked +
      "&trim=" +
      $("trim").checked,
  );
  desk = await request(api());
  await refresh();
  await review(all.find((x) => x.id === id));
  say("已采用 · 在成片按钮下载，或前往时间线继续剪辑");
});
async function refresh() {
  const active = project,
    records = await request(api() + "/versions");
  if (active === project) {
    all = records;
    versions();
  }
}
$("upload").onchange = async () => {
  try {
    const file = $("upload").files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const r = await post(api() + "/import", form);
    desk = await request(api());
    setMedia();
    if (file.type.startsWith("video")) {
      $("motion").value = r.path;
      motion();
    } else if (file.type.startsWith("audio")) {
      $("voice").value = r.path;
      $("dialogue").open = true;
    } else {
      $("outfit").value = r.path;
      pictures();
    }
    say("已导入 " + file.name + " · " + r.path);
  } catch (err) {
    fail(err);
  }
};
$("scene").onchange = scene;
$("actor").onchange = actor;
$("body").onchange = $("face").onchange = $("outfit").onchange = pictures;
$("motion").onchange = motion;
$("markers").oninput = beats;
$("project").onchange = () => openProject().catch(fail);
$("episode").onchange = () => choose(desk.shots.find((s) => s.episode == value("episode")));
handle("refresh", refresh);
handle("restore", () => choose(shot));
handle("add", () => choose(null));
async function init() {
  const info = await request("/api/v1/shorts");
  options(
    "project",
    info.projects.map((p) => [p.name, p.title]),
  );
  options("engine", Object.entries(info.engines));
  const last = new URLSearchParams(location.search).get("project") || localStorage.getItem("shorts.last");
  if (info.projects.some((p) => p.name === last)) $("project").value = last;
  await openProject();
  health().catch(fail);
  setInterval(() => {
    if (all.some((r) => !r.finished && !["cancelled", "failed", "succeeded"].includes(r.status)))
      refresh().catch(fail);
  }, 3000);
}
init().catch(fail);
