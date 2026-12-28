"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  view: "radar",
  layout: localStorage.getItem("mechradar_layout") || "grid", // "grid" | "split"
  cloudMode: false,
  cloudSnapshot: null,
  jobs: [],
  allTrackedJobs: [],
  stats: {},
  lastRun: null,
  crawlHistory: [],
  selectedId: null,
  track: "",
  sort: "match",
  crawling: false,
};

const CLOUD_TRACKING_KEY = "mechradar_tracking_v1";
const CLOUD_MANUAL_KEY = "mechradar_manual_v1";

const STATUS_LABELS = {
  inbox: "未处理",
  saved: "收藏待投",
  applied: "已网申",
  assessment: "笔试/测评",
  interview: "面试中",
  offer: "Offer",
  archived: "已归档",
};

const WLB_LABELS = {
  confirmed_double: { text: "● 明确双休", cls: "badge-wlb-confirmed", key: "double" },
  unknown: { text: "未提及", cls: "plain-note", key: "unknown" },
  risk: { text: "■ 工作安排预警", cls: "badge-wlb-risk", key: "risk" },
};

// 休制细分：颜色 + 形状双编码，扫一眼可分。单休类=橙▲，倒班类=紫◆，其他风险=红■。
function wlbBadge(j) {
  if (j.wlb_status !== "risk") return WLB_LABELS[j.wlb_status] || WLB_LABELS.unknown;
  const hay = `${(j.risk_tags || []).join(" ")} ${j.description || ""}`;
  if (/单休|大小周|单双休|月休/.test(hay)) {
    const tag = (j.risk_tags || []).find((x) => /单休|大小周|单双休|月休/.test(x));
    return { text: `▲ ${tag || "单休/大小周"}`, cls: "badge-wlb-single", key: "single" };
  }
  if (/倒班|夜班|白夜班|两班倒|三班倒/.test(hay)) {
    return { text: "◆ 倒班/夜班", cls: "badge-wlb-shift", key: "shift" };
  }
  return WLB_LABELS.risk;
}

function salaryClass(j) {
  if (j.salary_min_k < 0) return "negotiable";
  if (j.salary_min_k >= 10) return "sal-ok";
  if (j.salary_min_k > 0) return "sal-low";
  return "negotiable";
}

// 学历用普通灰色文字写清楚，不做彩色/预警式徽章
function educationNote(edu) {
  return edu && edu !== "未注明" ? `学历：${edu}` : "";
}

const TRACK_SHORT = {
  "工艺工程师": "工艺",
  "结构工程师": "结构",
  "IE/智能制造/调度": "调度/IE",
  "机械综合": "机械",
};

const POS_HL_WORDS = [
  "周末双休", "双休", "五天八小时", "5天8小时", "做五休二", "六险二金", "五险一金",
  "车间调度", "排程", "排产", "APS", "MES", "工业工程", "精益生产", "智能制造",
  "数字化工厂", "数字孪生", "产线平衡", "生产计划", "PMC", "物料计划", "工艺优化",
  "工艺规划", "结构设计", "SolidWorks", "Creo", "CATIA", "ANSYS", "FlexSim",
  "Python", "MATLAB", "硕士", "研究生", "带薪年假", "企业年金", "补充医疗",
];

const RISK_HL_WORDS = [
  "单休", "大小周", "月休4天", "月休四天", "单双休", "两班倒", "三班倒",
  "倒班", "夜班", "白夜班", "长期驻厂", "常驻现场", "频繁出差", "无责底薪", "双休无保障",
];

const ICONS = {
  refresh: "M20 10a8 8 0 0 0-14-4L3 9m0-6v6h6M4 14a8 8 0 0 0 14 4l3-3m0 6v-6h-6",
  plus: "M12 5v14M5 12h14",
  search: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0m-2 6 6 6",
  pin: "M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  reset: "M3 5v6h6M3 11a9 9 0 1 1 3 8",
  download: "M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2",
  grid: "M4 4h7v7H4zm9 0h7v7h-7zM4 13h7v7H4zm9 0h7v7h-7z",
  split: "M3 4h18v16H3zM10 4v16",
};

function icon(name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${ICONS[name]}"/></svg>`;
}

document.querySelectorAll("[data-icon]").forEach((el) => {
  el.innerHTML = icon(el.dataset.icon);
});

const drafts = new Map();
let crawlPollTimer = null;
let searchDebounce = null;
let requestNumber = 0;

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2800);
}

async function api(url, method = "GET", body) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== undefined) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "请求失败");
  return data;
}

window.addEventListener("unhandledrejection", (e) => {
  showToast(e.reason?.message === "Failed to fetch" ? "连接失败，请检查本地服务" : (e.reason?.message || "操作失败"));
});

const SELECT_IDS = ["region", "company_type", "city", "education", "salary", "posted_within", "source", "experience", "recruit_type"];
const TOGGLE_IDS = ["direct", "only_campus", "only_double", "hide_risk", "active"];

function cleanTitle(j) {
  return (j.title || "").replace(/\s*[(（]J\d{4,}[)）]$/i, "");
}


// 城市清洗（前端兜底，防旧快照脏数据）：省份名/英文碎片永不进城市列表
const PROVINCE_SET = new Set(["北京","天津","上海","重庆","河北","山西","内蒙古","辽宁","吉林","黑龙江","江苏","浙江","安徽","福建","江西","山东","河南","湖北","湖南","广东","广西","海南","四川","贵州","云南","西藏","陕西","甘肃","青海","宁夏","新疆"]);
const NON_CITY_SET = new Set(["未注明","未标注","全国","全国各地","海外","国外","南美洲","北美洲","欧洲","亚洲","非洲","大洋洲","远程","异地","其他","新加坡"]);
const EN_CITY_MAP = { changsha:"长沙", hefei:"合肥", suzhou:"苏州", guangzhou:"广州", shenzhen:"深圳", wuhan:"武汉", nanjing:"南京", chengdu:"成都", xian:"西安", hangzhou:"杭州", zhengzhou:"郑州", jinan:"济南", shenyang:"沈阳", dalian:"大连", xiamen:"厦门", fuzhou:"福州", kunming:"昆明", harbin:"哈尔滨", changchun:"长春", shijiazhuang:"石家庄", taiyuan:"太原", nanchang:"南昌", guiyang:"贵阳", nanning:"南宁", lanzhou:"兰州", urumqi:"乌鲁木齐", hohhot:"呼和浩特", haikou:"海口", ningbo:"宁波", qingdao:"青岛", beijing:"北京", shanghai:"上海", tianjin:"天津", chongqing:"重庆", foshan:"佛山", dongguan:"东莞", zhuhai:"珠海", huizhou:"惠州", zhongshan:"中山", wuxi:"无锡", changzhou:"常州", nantong:"南通", kunshan:"昆山", yangzhou:"扬州", zhenjiang:"镇江", xuzhou:"徐州" };
function isRealCity(c) {
  const s = String(c || "").trim();
  if (["北京","天津","上海","重庆"].includes(s)) return true;
  return !!s && !PROVINCE_SET.has(s) && !NON_CITY_SET.has(s) && !/(区|县)$/.test(s) && /^[\u4e00-\u9fa5]{2,8}$/.test(s);
}
function cleanCityToken(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  const en = EN_CITY_MAP[s.toLowerCase().replace(/[\s'’\-]/g, "")];
  if (en) return en;
  const name = s.replace(/(省|市|自治区|自治州|地区|盟)$/, "");
  return isRealCity(name) ? name : "";
}
function cleanLocations(locs, fallbackCity) {
  const out = [];
  for (const raw of [...(locs || []), fallbackCity]) {
    if (!raw) continue;
    for (const part of String(raw).split(/[,，;/、]+/)) {
      const whole = cleanCityToken(part);
      const cands = whole ? [whole] : part.split(/[\-\s]+/).map(cleanCityToken);
      for (const c of cands) if (c && !out.includes(c)) out.push(c);
    }
  }
  return out;
}

function formatLocSummary(j) {
  const locs = cleanLocations(j.locations, j.city);
  const city = isRealCity(j.city) ? j.city : (locs[0] || j.city || "未注明");
  let base;
  if (isRealCity(city)) base = j.region && j.region !== "其他" && city !== j.region ? `${j.region}·${city}` : city;
  else if (city === "海外") base = "海外";
  else base = j.region && j.region !== "其他" ? j.region : "未注明";
  return locs.length > 1 ? `${base}等${locs.length}地` : base;
}

function companyBadgeClass(type) {
  if (type === "央国企") return "badge-soe";
  if (type === "外企") return "badge-mnc";
  return "badge-priv";
}

function formatSalaryPair(j) {
  if (j.salary_min_k < 0) {
    return { main: j.salary_text || "面议", sub: `画像匹配 ${j.match_score}%`, isNeg: true };
  }
  const fmtW = (k) => {
    const w = k / 10;
    return Number.isInteger(w) ? String(w) : w.toFixed(1).replace(/\.0$/, "");
  };
  const minW = fmtW(j.salary_min_k);
  const maxW = fmtW(j.salary_max_k);
  const main = j.salary_min_k > 0
    ? (minW === maxW ? `${minW}W/月` : `${minW}–${maxW}W/月`)
    : j.salary_text;

  let sub = `匹配 ${j.match_score}%`;
  const annualM = (j.salary_text || "").match(/约([\d.\-]+W\/年)/);
  if (annualM) {
    sub = `折合月薪下限 ${minW}W（${annualM[1]}）`;
  } else if (j.salary_min_k > 0) {
    sub = `月薪下限 ${minW}W · 匹配 ${j.match_score}%`;
  }
  return { main, sub, isNeg: false };
}

function deadlineInfo(j) {
  if (!j.deadline_at) return null;
  const now = new Date();
  const d = Math.round((Date.parse(j.deadline_at) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
  if (!Number.isFinite(d)) return null;
  return {
    expired: d < 0,
    urgent: d >= 0 && d <= 10,
    text: d < 0 ? "已截止" : d === 0 ? "今天截止" : d <= 14 ? `${j.deadline_at} 截止（剩 ${d} 天）` : `${j.deadline_at.slice(5)} 截止`,
  };
}

function formatDateText(j) {
  const dl = deadlineInfo(j);
  if (dl && (dl.urgent || dl.expired)) return { text: dl.text, urgent: dl.urgent };
  if (j.published_at) {
    const todayStr = new Date().toISOString().slice(0, 10);
    return { text: j.published_at === todayStr ? "今日入库" : `${j.published_at} 发布`, urgent: false };
  }
  return { text: dl ? dl.text : "近期在招", urgent: false };
}

function extractExperience(j) {
  if (j.experience) return j.experience;
  const text = (j.description || "").split("【补充说明】")[0];
  const m = text.match(/(?:至少|不少于)?\d{1,2}(?:\s*[-~至–]\s*\d{1,2})?\s*年(?:及以上|以上|左右|及以上的)?(?=[^。；\n]{0,18}(?:经验|从事|工作经历))/)
    || text.match(/\b\d{1,2}(?:[-–]\d{1,2})?\+?\s*years?(?=[^\n.]{0,30}experience)/i);
  if (m) return `${m[0]}经验`;
  if (/经验不限|无需经验|无经验要求/.test(text)) return "经验不限";
  return "";
}

// 经验分桶（学 BOSS/智联的经验筛选）：按 JD 明写的年限归类，未写明的单独一档不混入
function experienceBucket(j) {
  const exp = extractExperience(j);
  if (!exp) return (j.recruit_type || "").includes("校招") ? "fresh" : "unknown";
  if (/经验不限|应届/.test(exp)) return "fresh";
  const m = exp.match(/(\d{1,2})/);
  if (!m) return "unknown";
  const y = parseInt(m[1], 10);
  if (y <= 1) return "fresh";
  if (y <= 3) return "1-3";
  if (y <= 5) return "3-5";
  return "5+";
}

function extractSkills(j) {
  const terms = `${(j.description || "").split("【补充说明】")[0]} ${j.title}`;
  return [
    "车间调度", "排产", "排程", "生产计划", "物料计划", "工业工程", "智能制造", "精益生产",
    "数字孪生", "MES", "APS", "PLC", "结构设计", "工艺规划", "机械设计", "工艺设计",
    "三维建模", "有限元", "SolidWorks", "CATIA", "AutoCAD", "Creo", "UG", "NX",
    "ANSYS", "FlexSim", "MATLAB", "Python", "ERP", "PLM", "CNC", "仿真",
  ].filter((t) => (/^[A-Za-z]+$/.test(t) ? new RegExp(`(?<![a-z])${t}(?![a-z])`, "i").test(terms) : terms.includes(t)));
}

function highlightText(line) {
  let html = esc(line).replace(/^(\d{1,2})[.、．](?!\d)\s*/, "<em>$1.</em> ");
  for (const w of RISK_HL_WORDS) {
    const re = new RegExp(w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    html = html.replace(re, (m) => `<span class="hl-risk">${m}</span>`);
  }
  for (const w of POS_HL_WORDS) {
    const re = new RegExp(w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    html = html.replace(re, (m) => `<span class="hl-pos">${m}</span>`);
  }
  return html;
}

function renderJobSections(description) {
  const parts = [];
  const headers = /^(?:【|\[)?(工作职责|职位职责|岗位职责|职责描述|岗位描述|职位描述|工作内容|岗位内容|主要职责|任职资格|职位要求|任职要求|岗位要求|招聘要求|资格要求|任职条件|加分项|福利待遇|补充说明|其他信息|Qualifications|Responsibilities)(?:】|\])?\s*[：:]?\s*$/i;
  for (const line of (description || "").split("\n").map((s) => s.trim()).filter(Boolean)) {
    const m = line.match(headers);
    if (m) {
      if (!parts.length || parts.at(-1).lines.length) parts.push({ title: m[1], lines: [] });
      continue;
    }
    if (!parts.length) parts.push({ title: "职位描述", lines: [] });
    parts.at(-1).lines.push(line);
  }
  return parts.filter((p) => p.lines.length).map((p) => {
    const lines = p.lines.map((t) => `<p>${highlightText(t)}</p>`).join("");
    if (/补充说明|其他信息/.test(p.title)) {
      return `<details class="jd-details"><summary>${esc(p.title)}</summary>${lines}</details>`;
    }
    return `<section class="jd-block"><h4>${esc(p.title)}</h4>${lines}</section>`;
  }).join("") || '<section class="jd-block"><p>暂无详细职位描述，请点击上方按钮查看招聘原文。</p></section>';
}

function readJsonStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeJsonStorage(key, val) {
  localStorage.setItem(key, JSON.stringify(val));
}

function loadTrackingMap() {
  return readJsonStorage(CLOUD_TRACKING_KEY, {});
}

function loadManualJobs() {
  return readJsonStorage(CLOUD_MANUAL_KEY, []);
}

async function loadCloudSnapshot(forceReload = false) {
  if (state.cloudSnapshot && !forceReload) return state.cloudSnapshot;
  const bust = forceReload ? `?t=${Date.now()}` : "";
  const res = await fetch(`./data/snapshot.json${bust}`, { cache: forceReload ? "no-store" : "default" });
  if (!res.ok) throw new Error("无法加载岗位快照数据");
  state.cloudSnapshot = await res.json();
  return state.cloudSnapshot;
}

function normalizeCityToken(city) {
  return cleanCityToken(city) || "未注明";
}

const REGION_PATTERNS = [
  ["广东", /(广东|广州|深圳|佛山|东莞|珠海|惠州|中山|江门|肇庆|汕头|湛江|清远|顺德|guangdong|guangzhou|shenzhen|foshan|dongguan|zhuhai|huizhou|zhongshan)/],
  ["江苏", /(江苏|南京|苏州|无锡|常州|南通|昆山|太仓|张家港|常熟|吴江|江阴|宜兴|扬州|镇江|泰州|徐州|连云港|盐城|淮安|宿迁|jiangsu|nanjing|suzhou|wuxi|changzhou|nantong|kunshan|yangzhou|zhenjiang|xuzhou)/],
  ["湖北", /(湖北|武汉|光谷|宜昌|襄阳|荆州|黄冈|十堰|孝感|荆门|鄂州|黄石|咸宁|随州|wuhan)/],
  ["北京", /(北京|beijing)/], ["上海", /(上海|shanghai)/],
  ["天津", /(天津|tianjin)/], ["重庆", /(重庆|chongqing)/],
  ["浙江", /(浙江|杭州|宁波|温州|嘉兴|绍兴|金华|台州|hangzhou)/],
  ["安徽", /(安徽|合肥|芜湖|蚌埠|马鞍山|hefei)/],
  ["福建", /(福建|福州|厦门|泉州)/],
  ["江西", /(江西|南昌|九江|赣州)/],
  ["山东", /(山东|济南|青岛|烟台|潍坊|威海|淄博|qingdao)/],
  ["河南", /(河南|郑州|洛阳|新乡)/],
  ["湖南", /(湖南|长沙|株洲|湘潭|changsha)/],
  ["广西", /(广西|南宁|柳州|桂林)/],
  ["海南", /(海南|海口|三亚)/],
  ["四川", /(四川|成都|绵阳|德阳|乐山|chengdu)/],
  ["贵州", /(贵州|贵阳|遵义)/],
  ["云南", /(云南|昆明|曲靖)/],
  ["西藏", /(西藏|拉萨)/],
  ["陕西", /(陕西|西安|宝鸡|咸阳|xian)/],
  ["甘肃", /(甘肃|兰州)/],
  ["青海", /(青海|西宁)/],
  ["宁夏", /(宁夏|银川)/],
  ["新疆", /(新疆|乌鲁木齐)/],
  ["河北", /(河北|石家庄|唐山|保定|廊坊|秦皇岛)/],
  ["山西", /(山西|太原|大同)/],
  ["内蒙古", /(内蒙古|呼和浩特|包头|鄂尔多斯)/],
  ["辽宁", /(辽宁|沈阳|大连|鞍山)/],
  ["吉林", /(吉林|长春)/],
  ["黑龙江", /(黑龙江|哈尔滨|大庆|齐齐哈尔)/],
];

function regionOfCity(city) {
  const s = String(city || "").toLowerCase();
  for (const [region, re] of REGION_PATTERNS) {
    if (re.test(s)) return region;
  }
  return "其他";
}

function parsePastedJdClient(rawText) {
  const lines = rawText.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const urlM = rawText.match(/https?:\/\/[^\s<>\"']+/);
  const compM = rawText.match(/([\u4e00-\u9fa5A-Za-z0-9]{2,20}(?:有限公司|集团|研究院|研究所|科技|汽车|重工|电气|医疗|自动化))/);
  const salM = rawText.match(/(\d+(?:\.\d+)?\s*[-–—~至]\s*\d+(?:\.\d+)?\s*(?:[kK千]|[wW万](?:\/年)?)(?:\s*[·*×x]\s*\d{2}薪)?|\d{4,5}\s*[-–—~至]\s*\d{4,5}\s*元?)/);
  let city = "武汉";
  for (const cand of ["武汉", "广州", "深圳", "佛山", "东莞", "南京", "苏州", "无锡", "常州", "北京", "上海", "杭州", "成都", "重庆", "西安", "长沙", "合肥", "郑州", "济南", "青岛", "天津", "沈阳", "大连", "厦门", "福州", "昆明", "哈尔滨", "长春", "石家庄", "太原", "南昌", "贵阳", "南宁", "兰州", "乌鲁木齐", "呼和浩特", "海口", "宁波", "宜昌", "襄阳"]) {
    if (rawText.includes(cand)) { city = cand; break; }
  }
  const title = (lines[0] || "机械/工艺/结构工程师").replace(/^(岗位|职位|招聘岗位|岗位名称)[:：]\s*/, "").slice(0, 45);
  const company = compM ? compM[1] : (lines[1] || "手动录入企业").slice(0, 30);
  const education = /硕士|研究生/.test(rawText) ? "硕士" : /本科/.test(rawText) ? "本科及以上" : "未注明";
  const recruit_type = /校招|应届|2026|2027|秋招|春招/.test(rawText) ? "校招" : "全职";
  const role_track = /调度|排程|MES|APS|工业工程|智能制造|IE/.test(rawText)
    ? "IE/智能制造/调度"
    : /结构|SolidWorks|Creo|CATIA/.test(title) ? "结构工程师"
      : /工艺|制程|ME|PE/.test(title) ? "工艺工程师" : "机械综合";
  const company_type = /中船|航天|中车|中电|研究院|研究所|国企|央企/.test(rawText)
    ? "央国企"
    : /博世|西门子|大陆|外企|Bosch|Continental/i.test(rawText) ? "外企" : "私企";
  const wlb_status = /单休|大小周|倒班|夜班/.test(rawText) ? "risk"
    : /双休|做五休二/.test(rawText) ? "confirmed_double" : "unknown";
  return {
    title,
    company,
    city,
    salary_text: salM ? salM[1] : "面议",
    education,
    recruit_type,
    company_type,
    role_track,
    wlb_status,
    match_score: wlb_status === "risk" ? 55 : 88,
    apply_url: urlM ? urlM[0] : "",
  };
}

function buildManualCloudJob(payload) {
  const city = normalizeCityToken(payload.city || "武汉");
  const region = regionOfCity(city);
  const desc = payload.description || "";
  const wlb_status = /单休|大小周|倒班|夜班/.test(desc) ? "risk"
    : /双休|做五休二/.test(desc) ? "confirmed_double" : "unknown";
  const salaryText = payload.salary_text || "面议";
  let minK = -1;
  let maxK = -1;
  const km = salaryText.match(/(\d+(?:\.\d+)?)\s*[-–—~至]\s*(\d+(?:\.\d+)?)\s*[kK千]/);
  const wm = salaryText.match(/(\d+(?:\.\d+)?)\s*(?:[-–—~至]\s*(\d+(?:\.\d+)?))?\s*[wW万]/);
  if (km) {
    minK = parseFloat(km[1]);
    maxK = parseFloat(km[2]);
  } else if (wm) {
    const lo = parseFloat(wm[1]);
    const hi = parseFloat(wm[2] || wm[1]);
    if (/年/.test(salaryText) || lo >= 8) {
      minK = Math.round((lo * 10 / 12) * 10) / 10;
      maxK = Math.round((hi * 10 / 12) * 10) / 10;
    } else {
      minK = lo * 10;
      maxK = hi * 10;
    }
  }
  const salary_pass = (minK < 0 && salaryText === "面议") || minK >= 10 ? 1 : 0;
  const role_track = payload.role_track || "工艺工程师";
  const company_type = payload.company_type || "私企";
  const match_score = wlb_status === "risk" ? 55 : 88;
  const today = new Date().toISOString().slice(0, 10);

  return {
    id: "manual_" + Date.now().toString(36),
    source: "manual",
    source_label: "手动录入",
    title: payload.title,
    company: payload.company,
    company_type,
    region,
    city,
    locations: [city],
    role_track,
    recruit_type: payload.recruit_type || "校招",
    salary_text: salaryText,
    salary_min_k: minK,
    salary_max_k: maxK,
    salary_pass,
    wlb_status,
    risk_tags: wlb_status === "risk" ? ["单休/倒班预警"] : [],
    education: payload.education || "硕士",
    match_score,
    match_tags: [role_track === "IE/智能制造/调度" ? "智能制造" : role_track, wlb_status === "confirmed_double" ? "明确双休" : "手动收藏"].filter(Boolean),
    match_reasons: [
      { kind: "pos", text: `手动收藏关注（${city}）` },
      ...(salary_pass ? [{ kind: "pos", text: `薪资符合预期（${salaryText}）` }] : []),
    ],
    description: desc,
    apply_url: payload.apply_url || "",
    published_at: today,
    deadline_at: "",
    fetched_at: today + " 12:00:00",
    is_new: 1,
    app_status: payload.app_status || "saved",
    user_note: payload.user_note || "",
    updated_at: today + " 12:00:00",
  };
}

function getMergedCloudJobs() {
  const base = state.cloudSnapshot?.jobs || [];
  const manual = loadManualJobs();
  const tracking = loadTrackingMap();
  return [...manual, ...base].map((raw) => {
    const tr = tracking[raw.id];
    const j = { ...raw };
    const cleanedLocs = cleanLocations(j.locations, j.city);
    j.city = cleanCityToken(j.city) || cleanedLocs[0] || (j.city === "海外" ? "海外" : "未注明");
    j.locations = cleanedLocs.length ? cleanedLocs : [j.city];
    if (isRealCity(j.city)) j.region = regionOfCity(j.city) !== "其他" ? regionOfCity(j.city) : j.region;
    if (tr) {
      if (tr.app_status) j.app_status = tr.app_status;
      if (tr.user_note !== undefined) j.user_note = tr.user_note;
      if (tr.updated_at) j.updated_at = tr.updated_at;
    }
    return j;
  });
}

function queryCloudJobs(params) {
  const allJobs = getMergedCloudJobs();
  const todayStr = new Date().toISOString().slice(0, 10);
  const directOn = params.get("direct") === "1";
  const activeOn = params.get("active") === "1";

  const statPool = allJobs.filter((j) => (
    (!directOn || !j.directory_only)
    && (!activeOn || !j.deadline_at || j.deadline_at >= todayStr)
  ));
  const nationwidePool = statPool.filter((j) => j.app_status !== "archived");
  const stats = {
    total: nationwidePool.length,
    hubei: nationwidePool.filter((j) => (j.locations || [j.city]).some((c) => regionOfCity(c) === "湖北") || j.region === "湖北").length,
    guangdong: nationwidePool.filter((j) => (j.locations || [j.city]).some((c) => regionOfCity(c) === "广东") || j.region === "广东").length,
    jiangsu: nationwidePool.filter((j) => (j.locations || [j.city]).some((c) => regionOfCity(c) === "江苏") || j.region === "江苏").length,
    soe: nationwidePool.filter((j) => j.company_type === "央国企").length,
    mnc: nationwidePool.filter((j) => j.company_type === "外企").length,
    priv: nationwidePool.filter((j) => j.company_type === "私企").length,
    double_weekend: nationwidePool.filter((j) => j.wlb_status === "confirmed_double").length,
    saved: allJobs.filter((j) => j.app_status === "saved").length,
    applied: allJobs.filter((j) => j.app_status === "applied").length,
    interviewing: allJobs.filter((j) => ["assessment", "interview"].includes(j.app_status)).length,
    offers: allJobs.filter((j) => j.app_status === "offer").length,
  };

  let jobs = allJobs;
  if (params.get("include_archived") !== "1") {
    jobs = jobs.filter((j) => j.app_status !== "archived");
  }
  if (activeOn) {
    jobs = jobs.filter((j) => !j.deadline_at || j.deadline_at >= todayStr);
  }
  if (directOn) {
    jobs = jobs.filter((j) => !j.directory_only);
  }
  const ct = params.get("company_type");
  if (ct) jobs = jobs.filter((j) => j.company_type === ct);

  const reg = params.get("region");
  let regions = null;
  if (reg === "target") regions = new Set(["湖北", "广东", "江苏"]);
  else if (reg) regions = new Set([reg]);

  const cityFilter = params.get("city");
  const citiesSet = new Set();
  const visible = [];
  for (const orig of jobs) {
    const locs = orig.locations || [orig.city];
    let matching = locs.filter((c) => !regions || regions.has(regionOfCity(c)));
    if (!matching.length && regions && regions.has(orig.region)) matching = [...locs];
    if (!matching.length) continue;
    matching.forEach((c) => { if (isRealCity(c)) citiesSet.add(c); });
    if (cityFilter && !matching.includes(cityFilter)) continue;
    const j = { ...orig };
    j.city = cityFilter || (matching.includes(j.city) ? j.city : matching[0]);
    if (regionOfCity(j.city) !== "其他") j.region = regionOfCity(j.city);
    visible.push(j);
  }
  jobs = visible;

  const track = params.get("role_track");
  if (track) jobs = jobs.filter((j) => j.role_track === track);
  const edu = params.get("education");
  if (edu) jobs = jobs.filter((j) => j.education === edu || j.education === `${edu}及以上`);
  const q = (params.get("q") || "").trim().toLowerCase();
  if (q) {
    for (const term of q.split(/\s+/)) {
      jobs = jobs.filter((j) => {
        const hay = `${(j.locations || []).join(" ")} ${j.title} ${j.company} ${j.city} ${j.description} ${j.role_track} ${j.region} ${j.education}`.toLowerCase();
        return hay.includes(term);
      });
    }
  }
  if (params.get("only_campus") === "1") jobs = jobs.filter((j) => (j.recruit_type || "").includes("校招"));
  const sal = params.get("salary");
  if (sal === "target") jobs = jobs.filter((j) => j.salary_pass);
  else if (["10", "12", "15", "20"].includes(sal)) jobs = jobs.filter((j) => j.salary_min_k >= parseInt(sal, 10));
  else if (sal === "talk") jobs = jobs.filter((j) => j.salary_text === "面议");
  if (params.get("hide_risk") === "1") jobs = jobs.filter((j) => j.wlb_status !== "risk");
  if (params.get("only_double") === "1") jobs = jobs.filter((j) => j.wlb_status === "confirmed_double");
  const postedWithin = parseInt(params.get("posted_within") || "", 10);
  if (postedWithin > 0) {
    const cutoff = new Date(Date.now() - postedWithin * 86400000).toISOString().slice(0, 10);
    jobs = jobs.filter((j) => j.published_at && j.published_at.slice(0, 10) >= cutoff);
  }
  const expFilter = params.get("experience");
  if (expFilter) jobs = jobs.filter((j) => experienceBucket(j) === expFilter);
  const recruitFilter = params.get("recruit_type");
  if (recruitFilter) jobs = jobs.filter((j) => (j.recruit_type || "").includes(recruitFilter));
  const sourceFilter = params.get("source");
  if (sourceFilter) jobs = jobs.filter((j) => j.source === sourceFilter || (j.source_label || "").includes(sourceFilter));

  jobs.sort((a, b) => (b.published_at || "").localeCompare(a.published_at || ""));
  const sortBy = params.get("sort") || "match";
  if (sortBy === "salary") {
    jobs.sort((a, b) => (b.salary_min_k ?? -1) - (a.salary_min_k ?? -1));
  } else if (sortBy === "deadline") {
    jobs.sort((a, b) => {
      const aExp = !a.deadline_at || a.deadline_at < todayStr;
      const bExp = !b.deadline_at || b.deadline_at < todayStr;
      if (aExp !== bExp) return aExp ? 1 : -1;
      return (a.deadline_at || "9999-12-31").localeCompare(b.deadline_at || "9999-12-31");
    });
  } else if (sortBy === "match") {
    jobs.sort((a, b) => (b.match_score || 0) - (a.match_score || 0));
    const topScore = jobs[0]?.match_score || 0;
    const featured = [];
    const rest = [];
    const seen = new Set();
    for (const j of jobs) {
      if (featured.length < 5 && !seen.has(j.company) && (j.match_score || 0) >= topScore - 10) {
        featured.push(j);
        seen.add(j.company);
      } else {
        rest.push(j);
      }
    }
    jobs = featured.concat(rest);
  }

  return {
    jobs,
    cities: Array.from(citiesSet).sort((a, b) => a.localeCompare(b, "zh-CN")),
    stats,
    last_run: state.cloudSnapshot?.last_run || null,
    crawl_history: state.cloudSnapshot?.crawl_history || [],
    crawl_state: { running: false, progress: "" },
  };
}

async function fetchJobs() {
  const req = ++requestNumber;
  const params = new URLSearchParams({
    sort: state.sort,
    q: $("searchInput").value.trim(),
    role_track: state.track,
  });
  for (const key of SELECT_IDS) {
    if ($(key).value) params.set(key, $(key).value);
  }
  for (const key of TOGGLE_IDS) {
    if ($(key).checked) params.set(key, "1");
  }

  let data;
  const likelyStatic = location.hostname.endsWith("github.io") || location.protocol === "file:";
  if (likelyStatic || state.cloudMode) {
    state.cloudMode = true;
    await loadCloudSnapshot();
    data = queryCloudJobs(params);
  } else {
    try {
      data = await api(`./api/jobs?${params}`);
    } catch {
      state.cloudMode = true;
      await loadCloudSnapshot();
      data = queryCloudJobs(params);
    }
  }
  if (req !== requestNumber) return;

  state.jobs = data.jobs || [];
  state.stats = data.stats || {};
  state.lastRun = data.last_run || null;
  state.crawlHistory = data.crawl_history || [];

  // 二级城市筛选：选项随所选省份动态刷新（全国=全部城市，理想三省=鄂粤苏城市，单省=该省城市）
  const regionVal = $("region").value;
  const cityAllLabel = !regionVal ? "全部城市" : regionVal === "target" ? "三省全部城市" : `全省（${regionVal}）`;
  const cityOptions = Array.from(new Set(data.cities || [])).sort((a, b) => a.localeCompare(b, "zh-CN"));
  const prevCity = params.get("city") || "";
  $("city").replaceChildren(
    new Option(cityAllLabel, ""),
    ...cityOptions.map((c) => new Option(c, c)),
  );
  $("city").value = cityOptions.includes(prevCity) ? prevCity : "";
  document.querySelectorAll(".select-cluster select").forEach((s) => s.classList.toggle("chosen", !!s.value));

  if (!state.jobs.some((j) => j.id === state.selectedId)) {
    state.selectedId = state.jobs[0]?.id || null;
  }

  renderStats();
  applyLayoutMode();
  renderJobs();
  renderSourcesView();
  if (state.view === "kanban") await fetchKanbanJobs();

  if (data.crawl_state?.running && !crawlPollTimer) {
    setCrawlingUI(true, data.crawl_state.progress);
    startCrawlPolling();
  }
}

async function fetchKanbanJobs() {
  if (state.cloudMode) {
    await loadCloudSnapshot();
    const data = queryCloudJobs(new URLSearchParams({ include_archived: "1", sort: "latest" }));
    state.allTrackedJobs = data.jobs.filter((j) => j.app_status !== "inbox");
  } else {
    const data = await api("./api/jobs?include_archived=1&sort=latest");
    state.allTrackedJobs = (data.jobs || []).filter((j) => j.app_status !== "inbox");
  }
  renderKanban();
}

function renderStats() {
  const s = state.stats;
  $("statTotal").textContent = s.total ?? 0;
  $("statHubei").textContent = s.hubei ?? 0;
  $("statGuangdong").textContent = s.guangdong ?? 0;
  $("statJiangsu").textContent = s.jiangsu ?? 0;
  $("statSoe").textContent = s.soe ?? 0;
  $("statMnc").textContent = s.mnc ?? 0;
  $("statPriv").textContent = s.priv ?? 0;
  $("statDouble").textContent = s.double_weekend ?? 0;
  $("statSaved").textContent = s.saved ?? 0;
  $("statApplied").textContent = s.applied ?? 0;
  $("statInterview").textContent = s.interviewing ?? 0;
  $("statOffer").textContent = s.offers ?? 0;
  $("kanbanCount").textContent = (s.saved || 0) + (s.applied || 0) + (s.interviewing || 0) + (s.offers || 0);

  $("syncStatus").textContent = state.lastRun
    ? `${state.cloudMode ? "云端快照 " : "上次同步 "}${state.lastRun.finished_at.slice(5, 16)}`
    : "尚未同步";
  if (state.cloudMode) {
    $("crawlBtnText").textContent = "刷新云端";
    $("btnDeepCrawl").textContent = "打开 GitHub 定时爬虫 ↗";
  }

  // Highlight active KPI pills
  const reg = $("region").value;
  document.querySelectorAll("[data-kpi-region]").forEach((el) => {
    el.classList.toggle("active", el.dataset.kpiRegion === reg);
  });
  const ct = $("company_type").value;
  document.querySelectorAll("[data-kpi-type]").forEach((el) => {
    el.classList.toggle("active", el.dataset.kpiType === ct);
  });
  $("kpiDoubleBtn").classList.toggle("active", $("only_double").checked);
}

function applyLayoutMode() {
  const stage = $("jobStage");
  const isSplit = state.layout === "split" && window.innerWidth > 980;
  stage.className = isSplit ? "stage-split" : "stage-grid";
  $("preview").classList.toggle("hidden", !isSplit || !state.jobs.length);
  document.querySelectorAll("#layoutSwitch button").forEach((b) => {
    b.classList.toggle("active", b.dataset.layout === state.layout);
  });
}

function renderCard(j) {
  const wlb = wlbBadge(j);
  const sal = formatSalaryPair(j);
  const dateInfo = formatDateText(j);
  const isPriority = j.match_score >= 82 && !j.directory_only;
  const isStarred = j.app_status === "saved";
  const isSelected = j.id === state.selectedId && (state.layout === "split" || !$("detailDrawer").classList.contains("hidden"));
  const statusCls = j.app_status !== "inbox" ? "has-status" : "";
  const companyLabel = j.company_type === "央国企" ? "央企国企" : j.company_type;
  const recruitShort = (j.recruit_type || "").split("/")[0] || "全职";

  const shortTrack = TRACK_SHORT[j.role_track] || j.role_track;
  const skills = extractSkills(j).slice(0, 2);
  const exp = extractExperience(j);
  const bottomTags = [shortTrack, ...skills, exp].filter(Boolean).slice(0, 3);

  const statusOptions = Object.entries(STATUS_LABELS).map(
    ([k, v]) => `<option value="${k}" ${j.app_status === k ? "selected" : ""}>${v}</option>`
  ).join("");

  return `
    <article class="job-card wlb-${wlb.key} ${isPriority ? "is-priority" : ""} ${isSelected ? "selected" : ""}" data-id="${esc(j.id)}">
      <div class="card-row-1">
        <div class="card-head-left">
          <span class="card-title" title="${esc(j.title)}">${esc(cleanTitle(j))}</span>
        </div>
        <div class="card-head-right">
          <div class="card-status-badges">
            ${isPriority ? '<span class="badge badge-priority">★ 重点</span>' : ""}
            ${j.is_new ? '<span class="badge badge-new">NEW</span>' : ""}
            ${recruitShort !== "未注明" ? `<span class="badge badge-recruit">${esc(recruitShort)}</span>` : ""}
            ${(() => { const dl = deadlineInfo(j); return dl && !dl.expired && dl.urgent ? `<span class="badge badge-deadline">${esc(dl.text.replace(/^.*截止/, "⏳ 截止"))}</span>` : ""; })()}
          </div>
          <div class="salary-block">
            <span class="salary-text ${salaryClass(j)} num">${esc(sal.main)}</span>
            <span class="salary-sub num">${esc(sal.sub)}</span>
          </div>
        </div>
      </div>

      <div class="card-row-2">
        <span class="company-name">${esc(j.company)}</span>
        <span class="badge ${companyBadgeClass(j.company_type)}">${esc(companyLabel)}</span>
        <span class="city-label">${esc(formatLocSummary(j))}</span>
        ${wlb.key === "unknown" || j.directory_only ? `<span class="plain-note">${j.directory_only ? "旧链接待核实" : wlb.text}</span>` : `<span class="badge ${wlb.cls}">${wlb.text}</span>`}
        ${educationNote(j.education) ? `<span class="plain-note">${esc(educationNote(j.education))}</span>` : ""}
      </div>

      <div class="card-row-3">
        <div class="card-bottom-left">
          ${bottomTags.map((t, idx) => `<span class="badge ${idx === 0 ? "badge-tag" : "badge-neutral"}">${esc(t)}</span>`).join("")}
          ${j.risk_tags?.length ? `<span class="badge badge-risk-tag">⚠ ${esc(j.risk_tags[0])}</span>` : ""}
          <span class="card-date-text ${dateInfo.urgent ? "urgent" : ""} num">${esc(dateInfo.text)}</span>
        </div>
        <div class="card-controls-right">
          <select class="inline-status-select ${statusCls}" data-inline-status="${esc(j.id)}" aria-label="投递状态">
            ${statusOptions}
          </select>
          <button type="button" class="card-icon-btn star-btn ${isStarred ? "starred" : ""}" data-star="${esc(j.id)}" title="${isStarred ? "取消收藏" : "收藏待投"}">${isStarred ? "★" : "☆"}</button>
          <button type="button" class="card-icon-btn archive-btn" data-archive="${esc(j.id)}" title="归档/不感兴趣">×</button>
        </div>
      </div>
    </article>
  `;
}

function renderJobs() {
  $("resultCount").textContent = state.jobs.length;
  $("jobList").innerHTML = state.jobs.map(renderCard).join("");
  $("emptyState").classList.toggle("hidden", state.jobs.length > 0);
  $("emptyHint").textContent = $("only_double").checked
    ? "当前开启了「明确双休」，仅显示 JD 中明确写出双休或做五休二的岗位；可取消该勾选查看更多规范企业。"
    : "试试减少搜索关键词、放宽筛选条件，或点击右上角「同步职位」获取最新招聘信息。";
  renderSplitPreview();
}

// 相似岗位（学 BOSS/猎聘的详情页推荐）：同方向优先，其次同公司/同省，按匹配分取前4
function similarJobsHtml(j) {
  const pool = (state.jobs && state.jobs.length ? state.jobs : state.allTrackedJobs) || [];
  const scored = pool.filter((x) => x.id !== j.id).map((x) => {
    let s = 0;
    if (x.role_track === j.role_track) s += 3;
    if (x.company === j.company) s += 2;
    if (x.region === j.region) s += 1;
    return { x, s: s * 100 + (x.match_score || 0) };
  }).filter((o) => o.s >= 100).sort((a, b) => b.s - a.s).slice(0, 4);
  if (!scored.length) return "";
  return `<div class="similar-box"><div class="similar-head">相似岗位</div>${scored.map(({ x }) => `
    <button type="button" class="similar-item" data-similar="${esc(x.id)}">
      <span class="similar-title">${esc(cleanTitle(x))}</span>
      <span class="similar-meta">${esc(x.company)} · ${esc(formatLocSummary(x))} · ${esc(formatSalaryPair(x).main)}</span>
    </button>`).join("")}</div>`;
}

function buildDetailMarkup(j, isDrawer) {
  const sal = formatSalaryPair(j);
  const wlb = wlbBadge(j);
  const dl = deadlineInfo(j);
  const exp = extractExperience(j) || "经验不限/未注明";
  const href = /^https?:\/\//i.test(j.apply_url) ? j.apply_url : "";
  const note = drafts.get(j.id) ?? (j.user_note || "");
  const intelUrl = `https://www.baidu.com/s?wd=${encodeURIComponent(`${j.company} 双休 薪资 待遇 加班`)}`;
  const reasons = j.match_reasons || [];
  const flags = [...(j.risk_tags || [])];
  if (j.directory_only) flags.push("旧职位链接失效，请前往官方招聘页按职位名检索");
  if (dl?.expired) flags.unshift("已超过网申截止日期");

  return `
    <div class="detail-shell" data-detail="${esc(j.id)}">
      <div class="detail-header">
        <div>
          <div class="detail-badges">
            <span class="badge ${companyBadgeClass(j.company_type)}">${esc(j.company_type)}</span>
            ${wlb.key === "unknown" ? `<span class="plain-note">${wlb.text}</span>` : `<span class="badge ${wlb.cls}">${wlb.text}</span>`}
            <span class="badge badge-tag num">${j.match_score}% 契合</span>
            <span class="badge badge-neutral">${esc(j.role_track)}</span>
          </div>
          <h2 class="detail-title">${esc(cleanTitle(j))}</h2>
          <div class="detail-sub">
            <strong>${esc(j.company)}</strong>
            <span>·</span>
            <span>${esc((j.locations || [j.city]).join(" / "))}</span>
            <span>·</span>
            <span>${esc(j.source_label)}</span>
          </div>
        </div>
        <div class="detail-header-actions">
          <button type="button" class="icon-btn" data-nav="prev" title="上一岗位 (↑)">↑</button>
          <button type="button" class="icon-btn" data-nav="next" title="下一岗位 (↓)">↓</button>
          ${isDrawer ? '<button type="button" class="icon-btn" id="btnCloseDrawer" title="关闭 (Esc)">✕</button>' : ""}
        </div>
      </div>

      <div class="detail-body">
        <div class="detail-cta-row">
          ${href ? `<a class="btn btn-primary" target="_blank" rel="noopener noreferrer" href="${esc(href)}">${j.directory_only ? "前往官网查找 ↗" : dl?.expired ? "查看原链接 ↗" : "前往官网投递 ↗"}</a>` : ""}
          <a class="btn btn-secondary" target="_blank" rel="noopener noreferrer" href="${esc(intelUrl)}" title="检索该企业双休与硕士薪资真实评价">🔍 查双休/待遇评价</a>
          <button type="button" class="btn btn-secondary" data-copy-job="${esc(j.id)}">📋 复制摘要</button>
        </div>

        <div class="status-pills">
          ${Object.entries(STATUS_LABELS).map(([k, v]) => `
            <button type="button" class="status-pill ${j.app_status === k ? "active" : ""}" data-status-pill="${k}">${v}</button>
          `).join("")}
        </div>

        ${reasons.length ? `
          <div class="fit-card">
            <div class="fit-head">
              <span>为什么匹配你的「机械硕士 · 车间调度」画像</span>
              <span class="fit-score num">${j.match_score}%</span>
            </div>
            <div class="fit-reasons">
              ${reasons.map((r) => `<span class="fit-chip fit-${esc(r.kind)}">${r.kind === "pos" ? "✓ " : r.kind === "warn" ? "⚠ " : "• "}${esc(r.text)}</span>`).join("")}
            </div>
          </div>
        ` : ""}

        <div class="meta-grid">
          <div class="meta-cell">
            <div class="meta-label">薪资折算</div>
            <div class="meta-value num" style="color:var(--accent)">${esc(sal.main)} <span style="font-weight:400;color:var(--ink-muted);font-size:12px">(${esc(j.salary_text)})</span></div>
          </div>
          <div class="meta-cell">
            <div class="meta-label">学历 / 经验 / 类型</div>
            <div class="meta-value">${esc(j.education)} · ${esc(exp)} · ${esc(j.recruit_type)}</div>
          </div>
          <div class="meta-cell">
            <div class="meta-label">发布日期</div>
            <div class="meta-value num">${esc(j.published_at || "未注明")}</div>
          </div>
          <div class="meta-cell">
            <div class="meta-label">截止时间</div>
            <div class="meta-value num" style="${dl?.urgent ? "color:var(--amber-ink)" : ""}">${esc(dl ? dl.text : "招满即止 / 未注明")}</div>
          </div>
        </div>

        ${flags.length ? `<div class="callout-risk"><strong>排雷提示：</strong>${flags.map(esc).join(" · ")}</div>` : ""}

        ${similarJobsHtml(j)}
        <div class="detail-tabs">
          <button type="button" class="detail-tab active" data-pane="jd">职位详情（JD）</button>
          <button type="button" class="detail-tab" data-pane="log">个人备注${note ? " · 已记录" : ""}</button>
          <div class="legend-inline">
            <span class="hl-pos">利好/调度/双休</span>
            <span class="hl-risk">风险预警</span>
          </div>
        </div>

        <div class="jd-sections" data-pane-body="jd">
          ${renderJobSections(j.description)}
          <details class="jd-details">
            <summary>同步来源与数据说明</summary>
            <p>原始名称：${esc(j.title)} · 来源：${esc(j.source_label)} · 同步时间：${esc(j.fetched_at)}</p>
            <p>匹配分结合地区、方向、薪资下限、双休证据与校招属性计算；最终待遇和休制请以企业官网与 Offer 为准。</p>
          </details>
        </div>

        <div class="hidden" data-pane-body="log">
          <textarea class="note-textarea" rows="6" placeholder="记录内推码、网申账号、HR 沟通的薪资与双休确认、面试复盘...">${esc(note)}</textarea>
          <div class="drawer-footer-actions">
            <button type="button" class="btn btn-primary btn-sm save-note">保存备注</button>
            ${j.source === "manual" ? '<button type="button" class="btn btn-danger-ghost btn-sm delete-job">删除手动职位</button>' : ""}
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderSplitPreview() {
  const el = $("preview");
  const isSplit = state.layout === "split" && window.innerWidth > 980;
  const j = state.jobs.find((x) => x.id === state.selectedId);
  if (!isSplit || !j) {
    el.innerHTML = "";
    return;
  }
  const prevId = el.querySelector(".detail-shell")?.dataset.detail;
  const same = prevId === j.id;
  const inLog = same && !el.querySelector('[data-pane-body="log"]')?.classList.contains("hidden");
  const scroll = el.scrollTop;
  el.innerHTML = buildDetailMarkup(j, false);
  if (inLog) el.querySelector('[data-pane="log"]')?.click();
  el.scrollTop = same ? scroll : 0;
}

function openDetail(id) {
  const pool = state.view === "kanban" ? state.allTrackedJobs : state.jobs;
  const j = pool.find((x) => x.id === id);
  if (!j) return;
  state.selectedId = id;

  if (state.view === "radar" && state.layout === "split" && window.innerWidth > 980) {
    renderJobs();
    return;
  }

  const drawer = $("detailDrawer");
  const prevId = drawer.querySelector(".detail-shell")?.dataset.detail;
  const inLog = prevId === id && !drawer.querySelector('[data-pane-body="log"]')?.classList.contains("hidden");
  drawer.innerHTML = buildDetailMarkup(j, true);
  if (inLog) drawer.querySelector('[data-pane="log"]')?.click();
  $("drawerBackdrop").classList.remove("hidden");
  drawer.classList.remove("hidden");
  renderJobs();
}

function closeDrawer() {
  $("drawerBackdrop").classList.add("hidden");
  $("detailDrawer").classList.add("hidden");
  renderJobs();
}

function navigateJob(delta) {
  if (!state.jobs.length) return;
  const idx = state.jobs.findIndex((j) => j.id === state.selectedId);
  const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(state.jobs.length - 1, idx + delta));
  const next = state.jobs[nextIdx];
  if (next) {
    openDetail(next.id);
    document.querySelector(`.job-card[data-id="${CSS.escape(next.id)}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
}

async function patchJob(id, payload, toastMsg) {
  if (state.cloudMode) {
    const tracking = loadTrackingMap();
    const prev = tracking[id] || {};
    tracking[id] = {
      app_status: payload.app_status || prev.app_status || "inbox",
      user_note: payload.user_note !== undefined ? payload.user_note : (prev.user_note || ""),
      updated_at: new Date().toISOString().slice(0, 19).replace("T", " "),
    };
    writeJsonStorage(CLOUD_TRACKING_KEY, tracking);
  } else {
    await api(`./api/jobs/${encodeURIComponent(id)}`, "PATCH", payload);
  }
  if (payload.user_note !== undefined && drafts.get(id) === payload.user_note) {
    drafts.delete(id);
  }
  await fetchJobs();
  if (!$("detailDrawer").classList.contains("hidden") && $("detailDrawer").querySelector(".detail-shell")?.dataset.detail === id) {
    openDetail(id);
  }
  if (toastMsg) {
    showToast(toastMsg);
  } else if (payload.app_status) {
    showToast(`已更新为「${STATUS_LABELS[payload.app_status]}」`);
  } else if (payload.user_note !== undefined) {
    showToast("备注已保存");
  }
}

function renderKanban() {
  const cols = [
    { key: "saved", label: "收藏待投" },
    { key: "applied", label: "已网申" },
    { key: "assessment", label: "笔试 / 测评" },
    { key: "interview", label: "面试中" },
    { key: "offer", label: "Offer" },
    { key: "archived", label: "已归档" },
  ];
  $("kanbanBoard").innerHTML = cols.map((col) => {
    const items = state.allTrackedJobs.filter((j) => j.app_status === col.key);
    const cardsHtml = items.length
      ? items.map((j) => `
          <button type="button" class="kanban-card" data-id="${esc(j.id)}">
            <div class="kanban-card-title">${esc(cleanTitle(j))}</div>
            <div class="kanban-card-meta">${esc(j.company)} · ${esc(j.city)}</div>
            <div class="kanban-card-meta num"><strong>${esc(formatSalaryPair(j).main)}</strong> · ${esc(j.company_type)}</div>
            ${j.user_note ? `<div class="kanban-card-note">${esc(j.user_note)}</div>` : ""}
          </button>
        `).join("")
      : '<div style="font-size:12px;color:#94A3B8;padding:12px 4px;">暂无岗位</div>';

    return `
      <div class="kanban-col">
        <div class="kanban-col-head">
          <span>${col.label}</span>
          <span class="kanban-col-count num">${items.length}</span>
        </div>
        ${cardsHtml}
      </div>
    `;
  }).join("");
}

function renderSourcesView() {
  const summary = state.lastRun?.source_summary || {};
  const knownSources = [
    {
      key: "iguopin",
      name: "国聘网 · 央国企与重点企业",
      desc: "直连国聘网官方搜索接口，按湖北/广东/江苏等全国各省抓取工艺、结构、智能制造、机械研发等岗位。",
    },
    {
      key: "bosch",
      name: "博世集团 (Bosch China) 官网直招",
      desc: "通过 SmartRecruiters 同步，覆盖苏州、无锡、武汉、广州、东莞工厂与研发岗。",
    },
    {
      key: "continental",
      name: "大陆集团 (Continental) 官网直招",
      desc: "汽车零部件与制造外企，直连官方 ATS 接口，覆盖制造工程、工艺、结构与供应链排程岗。",
    },
    {
      key: "beisen",
      name: "汇川技术 & 迈瑞医疗 官网直招",
      desc: "迈瑞提供官网直投直链；汇川旧版历史记录默认隐藏（取消「隐藏待核实」可查看检索参考）。",
    },
    {
      key: "mnc_extra",
      name: "艾利丹尼森等制造外企官网",
      desc: "同步扫描 SmartRecruiters 平台上在华制造外企的工艺、设备与供应链排程岗位。",
    },
  ];

  $("sourceGrid").innerHTML = knownSources.map((src) => {
    const info = summary[src.key] || null;
    const statusBadge = !info
      ? '<span class="badge badge-recruit">待首次同步</span>'
      : info.error
        ? '<span class="badge badge-wlb-risk">部分异常</span>'
        : '<span class="badge badge-wlb-confirmed">同步成功</span>';
    const metricText = info
      ? `最近抓取：${info.kept ?? 0} 条职位（扫描 ${info.raw ?? 0} 条）${info.error ? " · " + info.error : ""}`
      : "点击右上角「同步职位」立即测试抓取";
    return `
      <div class="source-card">
        <div class="source-card-top">
          <span class="source-name">${src.name}</span>
          ${statusBadge}
        </div>
        <div class="source-desc">${src.desc}</div>
        <div class="source-metrics num">${esc(metricText)}</div>
      </div>
    `;
  }).join("");

  const histEl = $("crawlHistoryList");
  histEl.innerHTML = state.crawlHistory.length
    ? state.crawlHistory.map((r) => `
        <div class="history-row num">
          <span>${esc(r.finished_at)}</span>
          <span>扫描 ${r.total_fetched} 条 · <strong>新增 ${r.new_count}</strong> · 更新 ${r.updated_count}</span>
          <span class="badge ${r.status === "ok" ? "badge-wlb-confirmed" : "badge-neutral"}">${esc(r.status)}</span>
        </div>
      `).join("")
    : '<div style="font-size:12px;color:#94A3B8;">暂无同步记录</div>';
}

function setCrawlingUI(running, progressText = "") {
  state.crawling = running;
  $("btnCrawl").disabled = $("btnDeepCrawl").disabled = $("btnEmptyCrawl").disabled = running;
  $("crawlDot").classList.toggle("spinning", running);
  $("crawlBtnText").textContent = running ? "同步中…" : "同步职位";
  $("crawlBanner").classList.toggle("hidden", !running);
  if (running) $("crawlBannerText").textContent = progressText || "正在同步最新招聘信息...";
}

async function triggerCrawl(fullMode = false) {
  if (state.cloudMode) {
    if (fullMode) {
      const repoUrl = state.cloudSnapshot?.repo_url || "https://github.com/czhiyu26-cpu/mech-radar";
      window.open(`${repoUrl}/actions`, "_blank", "noopener,noreferrer");
      return;
    }
    setCrawlingUI(true, "正在拉取云端最新自动抓取快照...");
    try {
      await loadCloudSnapshot(true);
      await fetchJobs();
      showToast(`已加载云端最新快照（生成于 ${state.cloudSnapshot?.generated_at || "近期"} · 每日 08:30 自动更新）`);
    } catch {
      showToast("刷新快照失败，请稍后重试");
    } finally {
      setCrawlingUI(false);
    }
    return;
  }
  setCrawlingUI(true, fullMode ? "正在全量深度抓取国聘网与外企官网..." : "正在连接公开招聘接口...");
  try {
    const data = await api("./api/crawl", "POST", { full: fullMode });
    if (!data.started) showToast("抓取任务已在后台运行中");
    startCrawlPolling();
  } catch {
    setCrawlingUI(false);
    showToast("同步未启动，请检查本地服务");
  }
}

function startCrawlPolling() {
  clearInterval(crawlPollTimer);
  crawlPollTimer = setInterval(async () => {
    try {
      const st = await api("/api/crawl/status");
      if (st.running) {
        setCrawlingUI(true, st.progress);
      } else {
        clearInterval(crawlPollTimer);
        crawlPollTimer = null;
        setCrawlingUI(false);
        await fetchJobs();
        if (st.error) showToast(`抓取提示：${st.error}`);
        else if (st.last_result) showToast(`同步完成：新增 ${st.last_result.new_count} 条，更新 ${st.last_result.updated_count} 条`);
      }
    } catch {
      clearInterval(crawlPollTimer);
      crawlPollTimer = null;
      setCrawlingUI(false);
      showToast("暂时无法获取同步进度，请刷新页面");
    }
  }, 1400);
}

function switchView(view) {
  state.view = view;
  document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  for (const id of ["Radar", "Kanban", "Sources"]) {
    $(`view${id}`).classList.toggle("hidden", id.toLowerCase() !== view);
  }
  if (view === "kanban") fetchKanbanJobs();
  window.scrollTo(0, 0);
}

function search(text, delay = 0) {
  clearTimeout(searchDebounce);
  $("searchInput").value = text;
  $("searchClear").classList.toggle("hidden", !text);
  searchDebounce = setTimeout(fetchJobs, delay);
}

function clearAll() {
  for (const k of SELECT_IDS) $(k).value = "";
  $("region").value = "";
  $("salary").value = "";
  for (const k of TOGGLE_IDS) $(k).checked = false;
  $("direct").checked = true;
  $("active").checked = true;
  state.track = "";
  state.sort = "match";
  document.querySelectorAll("[data-track]").forEach((b) => b.classList.toggle("active", b.dataset.track === ""));
  document.querySelectorAll("[data-sort]").forEach((b) => b.classList.toggle("active", b.dataset.sort === "match"));
  search("");
}

function applyIdealPreset() {
  // 理想要求：理想三省（鄂/粤/苏） + 月薪10K起或面议 + 综合匹配排序；双休靠排序优先，不开硬过滤
  for (const k of SELECT_IDS) $(k).value = "";
  $("region").value = "target";
  $("salary").value = "target";
  for (const k of TOGGLE_IDS) $(k).checked = false;
  $("direct").checked = true;
  $("active").checked = true;
  state.track = "";
  state.sort = "match";
  document.querySelectorAll("[data-track]").forEach((b) => b.classList.toggle("active", b.dataset.track === ""));
  document.querySelectorAll("[data-sort]").forEach((b) => b.classList.toggle("active", b.dataset.sort === "match"));
  search("");
  showToast("已套用理想要求：鄂/粤/苏 + 10K起或面议，双休优先排序");
}

function clearEverythingCompletely() {
  for (const k of SELECT_IDS) $(k).value = "";
  for (const k of TOGGLE_IDS) $(k).checked = false;
  state.track = "";
  state.sort = "match";
  document.querySelectorAll("[data-track]").forEach((b) => b.classList.toggle("active", b.dataset.track === ""));
  document.querySelectorAll("[data-sort]").forEach((b) => b.classList.toggle("active", b.dataset.sort === "match"));
  search("");
}

function downloadTextFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function handleExport(kind) {
  let tracked = [];
  if (state.cloudMode) {
    await loadCloudSnapshot();
    tracked = getMergedCloudJobs().filter((j) => j.app_status !== "inbox");
  } else {
    const data = await api("./api/jobs?include_archived=1&sort=latest");
    tracked = (data.jobs || []).filter((j) => j.app_status !== "inbox");
  }

  if (kind === "csv") {
    const csvEsc = (v) => `"${String(v ?? "").replaceAll('"', '""')}"`;
    const rows = [
      ["投递状态", "岗位名称", "公司", "企业性质", "地区", "城市", "方向", "薪资", "双休评估", "匹配度", "投递链接", "个人备注", "更新时间"],
      ...tracked.map((j) => [
        STATUS_LABELS[j.app_status] || j.app_status,
        j.title,
        j.company,
        j.company_type,
        j.region,
        (j.locations || [j.city]).join(" / "),
        j.role_track,
        j.salary_text,
        WLB_LABELS[j.wlb_status]?.text || "未注明",
        `${j.match_score}%`,
        j.apply_url,
        j.user_note,
        j.updated_at || "",
      ]),
    ];
    downloadTextFile("机械硕士求职投递进度.csv", "\ufeff" + rows.map((r) => r.map(csvEsc).join(",")).join("\n"), "text/csv;charset=utf-8");
    showToast(`已导出 ${tracked.length} 条投递记录 (CSV)`);
  } else if (kind === "md") {
    const lines = [
      "# 机械硕士求职投递进度表",
      "",
      "| 状态 | 岗位 | 公司 | 性质 | 城市 | 薪资 | 备注 |",
      "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
      ...tracked.map((j) => {
        const titleMd = j.apply_url ? `[${j.title}](${j.apply_url})` : j.title;
        const note = (j.user_note || "").replace(/\n/g, " ").replace(/\|/g, "/");
        return `| ${STATUS_LABELS[j.app_status] || j.app_status} | ${titleMd} | ${j.company} | ${j.company_type} | ${(j.locations || [j.city]).join(" / ")} | ${j.salary_text} | ${note} |`;
      }),
    ];
    downloadTextFile("机械硕士求职投递进度.md", lines.join("\n"), "text/markdown;charset=utf-8");
    showToast(`已导出 ${tracked.length} 条投递记录 (Markdown)`);
  } else if (kind === "backup") {
    const backup = {
      exported_at: new Date().toISOString(),
      tracking: state.cloudMode
        ? loadTrackingMap()
        : Object.fromEntries(tracked.map((j) => [j.id, { app_status: j.app_status, user_note: j.user_note || "", updated_at: j.updated_at || "" }])),
      manual_jobs: state.cloudMode ? loadManualJobs() : tracked.filter((j) => j.source === "manual"),
    };
    downloadTextFile(`MechRadar_个人进度备份_${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify(backup, null, 2), "application/json;charset=utf-8");
    showToast("已导出跨电脑备份 JSON");
  }
}

function bindEvents() {
  $("searchForm").onsubmit = (e) => { e.preventDefault(); search($("searchInput").value); };
  $("searchInput").oninput = (e) => search(e.target.value, 220);
  $("searchClear").onclick = () => search("");
  $("keywords").onclick = (e) => { if (e.target.matches("button")) search(e.target.textContent); };
  $("clearAll").onclick = clearAll;
  $("btnIdealPreset").onclick = applyIdealPreset;
  $("btnResetFilters").onclick = clearEverythingCompletely;

  for (const k of SELECT_IDS.concat(TOGGLE_IDS)) {
    $(k).onchange = () => { if (k === "region") $("city").value = ""; fetchJobs(); };
  }

  document.querySelectorAll("[data-track]").forEach((b) => {
    b.onclick = () => {
      state.track = b.dataset.track;
      document.querySelectorAll("[data-track]").forEach((x) => x.classList.toggle("active", x.dataset.track === state.track));
      fetchJobs();
    };
  });

  document.querySelectorAll("[data-sort]").forEach((b) => {
    b.onclick = () => {
      state.sort = b.dataset.sort;
      document.querySelectorAll("[data-sort]").forEach((x) => x.classList.toggle("active", x.dataset.sort === state.sort));
      fetchJobs();
    };
  });

  document.querySelectorAll("[data-layout]").forEach((b) => {
    b.onclick = () => {
      state.layout = b.dataset.layout;
      localStorage.setItem("mechradar_layout", state.layout);
      if (state.layout === "split") closeDrawer();
      applyLayoutMode();
      renderJobs();
    };
  });

  document.querySelectorAll("[data-view]").forEach((b) => {
    b.onclick = () => switchView(b.dataset.view);
  });

  // KPI strip quick filters
  document.querySelectorAll("[data-kpi-region]").forEach((b) => {
    b.onclick = () => {
      switchView("radar");
      $("region").value = b.dataset.kpiRegion;
      $("city").value = "";
      fetchJobs();
    };
  });

  document.querySelectorAll("[data-kpi-type]").forEach((b) => {
    b.onclick = () => {
      switchView("radar");
      const val = b.dataset.kpiType;
      $("company_type").value = $("company_type").value === val ? "" : val;
      fetchJobs();
    };
  });

  $("kpiDoubleBtn").onclick = () => {
    switchView("radar");
    $("only_double").checked = !$("only_double").checked;
    fetchJobs();
  };

  $("kpiFunnelBtn").onclick = () => switchView("kanban");

  // Export popover & backup restore
  $("btnExportMenu").onclick = (e) => {
    e.stopPropagation();
    $("exportPopover").classList.toggle("hidden");
  };
  document.querySelectorAll("[data-export]").forEach((btn) => {
    btn.onclick = () => {
      $("exportPopover").classList.add("hidden");
      handleExport(btn.dataset.export);
    };
  });
  $("btnImportBackup").onclick = () => {
    $("exportPopover").classList.add("hidden");
    $("importJsonInput").click();
  };
  $("importJsonInput").onchange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      if (state.cloudMode) {
        const curTrack = loadTrackingMap();
        writeJsonStorage(CLOUD_TRACKING_KEY, { ...curTrack, ...(parsed.tracking || {}) });
        if (Array.isArray(parsed.manual_jobs) && parsed.manual_jobs.length) {
          const curMan = loadManualJobs();
          const seen = new Set(curMan.map((x) => x.id));
          const merged = [...curMan, ...parsed.manual_jobs.filter((x) => !seen.has(x.id))];
          writeJsonStorage(CLOUD_MANUAL_KEY, merged);
        }
      } else {
        for (const [jid, tr] of Object.entries(parsed.tracking || {})) {
          await api(`./api/jobs/${encodeURIComponent(jid)}`, "PATCH", tr).catch(() => {});
        }
      }
      await fetchJobs();
      showToast("已成功导入个人投递进度与备注");
    } catch {
      showToast("备份文件格式不正确");
    } finally {
      e.target.value = "";
    }
  };

  // Delegated clicks for cards, drawer, split preview, kanban
  document.addEventListener("click", async (e) => {
    if (!e.target.closest(".dropdown-wrap")) $("exportPopover").classList.add("hidden");

    if (e.target === $("drawerBackdrop") || e.target.closest("#btnCloseDrawer")) {
      closeDrawer();
      return;
    }

    const simBtn = e.target.closest("[data-similar]");
    if (simBtn) {
      e.stopPropagation();
      openDetail(simBtn.dataset.similar);
      return;
    }

    const starBtn = e.target.closest("[data-star]");
    if (starBtn) {
      e.stopPropagation();
      const id = starBtn.dataset.star;
      const next = starBtn.classList.contains("starred") ? "inbox" : "saved";
      await patchJob(id, { app_status: next });
      return;
    }

    const archBtn = e.target.closest("[data-archive]");
    if (archBtn) {
      e.stopPropagation();
      const id = archBtn.dataset.archive;
      await patchJob(id, { app_status: "archived" }, "已归档隐藏该职位");
      return;
    }

    const copyBtn = e.target.closest("[data-copy-job]");
    if (copyBtn) {
      const j = state.jobs.find((x) => x.id === copyBtn.dataset.copyJob) || state.allTrackedJobs.find((x) => x.id === copyBtn.dataset.copyJob);
      if (j) {
        const text = `【${cleanTitle(j)}】${j.company}（${formatLocSummary(j)} · ${j.salary_text}）\n投递链接：${j.apply_url || "无"}`;
        navigator.clipboard?.writeText(text).then(() => showToast("已复制岗位摘要与投递链接"));
      }
      return;
    }

    const detailPanel = e.target.closest(".detail-shell");
    if (detailPanel) {
      const id = detailPanel.dataset.detail;
      const navBtn = e.target.closest("[data-nav]");
      if (navBtn) {
        navigateJob(navBtn.dataset.nav === "prev" ? -1 : 1);
        return;
      }
      const pill = e.target.closest("[data-status-pill]");
      if (pill) {
        await patchJob(id, { app_status: pill.dataset.statusPill });
        return;
      }
      const tab = e.target.closest("[data-pane]");
      if (tab) {
        detailPanel.querySelectorAll("[data-pane]").forEach((t) => t.classList.toggle("active", t === tab));
        detailPanel.querySelector('[data-pane-body="jd"]').classList.toggle("hidden", tab.dataset.pane !== "jd");
        detailPanel.querySelector('[data-pane-body="log"]').classList.toggle("hidden", tab.dataset.pane !== "log");
        return;
      }
      if (e.target.closest(".save-note")) {
        const noteVal = detailPanel.querySelector(".note-textarea").value;
        await patchJob(id, { user_note: noteVal });
        return;
      }
      if (e.target.closest(".delete-job") && confirm("删除此手动职位及其备注？")) {
        if (state.cloudMode) {
          writeJsonStorage(CLOUD_MANUAL_KEY, loadManualJobs().filter((x) => x.id !== id));
          const tr = loadTrackingMap();
          delete tr[id];
          writeJsonStorage(CLOUD_TRACKING_KEY, tr);
        } else {
          await api(`./api/jobs/${encodeURIComponent(id)}`, "DELETE");
        }
        drafts.delete(id);
        closeDrawer();
        await fetchJobs();
        showToast("已删除职位");
        return;
      }
      return;
    }

    if (e.target.closest("select")) return;
    const card = e.target.closest(".job-card, .kanban-card");
    if (card) openDetail(card.dataset.id);
  });

  document.addEventListener("change", (e) => {
    const sel = e.target.closest("[data-inline-status]");
    if (sel) patchJob(sel.dataset.inlineStatus, { app_status: sel.value });
  });

  document.addEventListener("input", (e) => {
    if (e.target.matches(".note-textarea")) {
      const id = e.target.closest(".detail-shell")?.dataset.detail;
      if (id) drafts.set(id, e.target.value);
    }
  });

  // Keyboard shortcuts (Linear / Otta style)
  document.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    if (e.key === "Escape") {
      closeDrawer();
      $("manualModal").classList.add("hidden");
      $("exportPopover").classList.add("hidden");
      return;
    }
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "/") {
      e.preventDefault();
      $("searchInput").focus();
    } else if (e.key === "ArrowDown" || e.key === "j") {
      e.preventDefault();
      navigateJob(1);
    } else if (e.key === "ArrowUp" || e.key === "k") {
      e.preventDefault();
      navigateJob(-1);
    } else if (e.key.toLowerCase() === "s" && state.selectedId) {
      const j = state.jobs.find((x) => x.id === state.selectedId);
      if (j) patchJob(j.id, { app_status: j.app_status === "saved" ? "inbox" : "saved" });
    }
  });

  window.addEventListener("resize", () => {
    applyLayoutMode();
    renderJobs();
  });

  $("btnCrawl").onclick = $("btnEmptyCrawl").onclick = () => triggerCrawl(false);
  $("btnDeepCrawl").onclick = () => triggerCrawl(true);

  // Manual modal
  const openModal = () => $("manualModal").classList.remove("hidden");
  const closeModal = () => $("manualModal").classList.add("hidden");
  $("btnManualAdd").onclick = openModal;
  $("btnCloseModal").onclick = closeModal;
  $("btnCancelModal").onclick = closeModal;
  $("manualModal").onclick = (e) => { if (e.target === $("manualModal")) closeModal(); };

  $("btnParseJd").onclick = async () => {
    const raw = $("pasteJdInput").value.trim();
    if (!raw) {
      showToast("请先粘贴岗位 JD 文本");
      return;
    }
    let parsedJob;
    if (state.cloudMode) {
      parsedJob = parsePastedJdClient(raw);
    } else {
      const data = await api("./api/jobs/parse-jd", "POST", { raw_text: raw });
      parsedJob = data.job;
    }
    if (parsedJob) {
      $("mTitle").value = parsedJob.title || "";
      $("mCompany").value = parsedJob.company || "";
      $("mCity").value = parsedJob.city || "";
      $("mSalary").value = parsedJob.salary_text || "";
      $("mEducation").value = parsedJob.education || "";
      $("mRecruit").value = parsedJob.recruit_type || "未注明";
      $("mCompanyType").value = parsedJob.company_type || "";
      $("mRoleTrack").value = parsedJob.role_track || "";
      $("mUrl").value = parsedJob.apply_url || "";
      showToast(`已识别：匹配度 ${parsedJob.match_score}% · ${WLB_LABELS[parsedJob.wlb_status]?.text || ""}`);
    }
  };

  $("btnSubmitManual").onclick = async () => {
    const payload = {
      title: $("mTitle").value.trim(),
      company: $("mCompany").value.trim(),
      city: $("mCity").value.trim(),
      salary_text: $("mSalary").value.trim(),
      education: $("mEducation").value.trim(),
      recruit_type: $("mRecruit").value,
      company_type: $("mCompanyType").value,
      role_track: $("mRoleTrack").value,
      apply_url: $("mUrl").value.trim(),
      user_note: $("mNote").value.trim(),
      description: $("pasteJdInput").value.trim(),
      app_status: "saved",
    };
    if (payload.apply_url && !/^https?:\/\/[^\s]+$/i.test(payload.apply_url)) {
      showToast("请填写有效的 HTTP 或 HTTPS 链接");
      return;
    }
    if (!payload.title || !payload.company) {
      showToast("请填写岗位名称和公司名称");
      return;
    }
    let ok = false;
    if (state.cloudMode) {
      const job = buildManualCloudJob(payload);
      const list = loadManualJobs();
      list.unshift(job);
      writeJsonStorage(CLOUD_MANUAL_KEY, list);
      ok = true;
    } else {
      const data = await api("./api/jobs/manual", "POST", payload);
      ok = !!data.ok;
    }
    if (ok) {
      closeModal();
      $("mRecruit").selectedIndex = 0;
      ["pasteJdInput", "mTitle", "mCompany", "mCity", "mSalary", "mUrl", "mNote", "mEducation", "mRoleTrack", "mCompanyType"].forEach((id) => {
        $(id).value = "";
      });
      await fetchJobs();
      showToast("已保存到求职库并加入收藏待投");
    }
  };
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  fetchJobs();
});
