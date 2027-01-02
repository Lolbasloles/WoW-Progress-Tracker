/* WoW Progress Tracker - Armory Desktop UI */

const CLASS_COLORS = {
  DEATHKNIGHT: "#C41E3A",
  DEMONHUNTER: "#A330C9",
  DRUID: "#FF7C0A",
  EVOKER: "#33937F",
  HUNTER: "#AAD372",
  MAGE: "#3FC7EB",
  MONK: "#00FF98",
  PALADIN: "#F48CBA",
  PRIEST: "#FFFFFF",
  ROGUE: "#FFF468",
  SHAMAN: "#0070DD",
  WARLOCK: "#8788EE",
  WARRIOR: "#C69B6D",
};

const QUALITY_NAMES = {
  0: "Pobre",
  1: "Común",
  2: "Poco común",
  3: "Raro",
  4: "Épico",
  5: "Legendario",
  6: "Artefacto",
  7: "Reliquia",
};

const QUALITY_COLORS = {
  0: "#9d9d9d",
  1: "#ffffff",
  2: "#1eff00",
  3: "#4ea3ff",
  4: "#c678ff",
  5: "#ff8000",
  6: "#e6cc80",
  7: "#00ccff",
};

const REACTION_NAMES = {
  1: "Odiado",
  2: "Hostil",
  3: "Adverso",
  4: "Neutral",
  5: "Amistoso",
  6: "Honorable",
  7: "Venerado",
  8: "Exaltado",
};

const REACTION_COLORS = {
  1: "#cc2222",
  2: "#e04040",
  3: "#e07030",
  4: "#d29922",
  5: "#4caf50",
  6: "#3fb950",
  7: "#2ea043",
  8: "#00d4aa",
};

const state = {
  db: { account: {}, characters: {} },
  config: {},
  detectedFiles: [],
  mediaSummary: {},
  mediaCache: {},
  armorySummary: {},
  armoryCache: {},
  market: { has_blizzard_credentials: false, tokenGold: 0, tokenUpdatedAt: "", ahUpdatedAt: "", prices: {} },
  armorySyncingKeys: new Set(),
  tokenRefreshing: false,
  selectedKey: null,
  factionFilter: "all",
  searchQuery: "",
  sortBy: "level",
  repQuery: "",
  personalBankQuery: "",
  globalBankQuery: "",
  globalBankOwner: "all",
  globalBankSort: "ah_total",
  viewMode: "render", // "render" | "avatar"
  syncPollTimer: null,
  artifactsData: null,
  selectedArtifactId: null,
  artCatFilter: "all",
  artStatusFilter: "all",
  artScopeFilter: "all",
  artSearch: "",
  selectedTints: {},
  modalCtx: null, // { artId, cat, idx }
  modalZoomed: false,
};

const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtGold(amount) {
  const num = Number(amount) || 0;
  if (num > 0 && num < 1) {
    return `${num.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} g`;
  }
  return `${Math.round(num).toLocaleString("es-ES")} g`;
}

function fmtInt(amount) {
  const num = Number(amount) || 0;
  return Math.round(num).toLocaleString("es-ES");
}

function parseCsvSet(raw) {
  const out = new Set();
  if (typeof raw !== "string" || !raw) return out;
  for (const part of raw.split(",")) {
    const trimmed = part.trim();
    if (trimmed) out.add(trimmed);
  }
  return out;
}

function toList(val) {
  if (Array.isArray(val)) return val;
  if (val && typeof val === "object") {
    const keys = Object.keys(val);
    if (keys.length === 0) return [];
  }
  return [];
}

function hexToRgba(hex, alpha) {
  const clean = (hex || "#58a6ff").replace("#", "");
  if (clean.length !== 6) return `rgba(88, 166, 255, ${alpha})`;
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function getInitials(name) {
  const clean = String(name || "?").trim();
  return clean ? clean.slice(0, 2).toUpperCase() : "?";
}

function getFactionLabel(faction) {
  return faction === "Alliance" ? "Alianza" : faction === "Horde" ? "Horda" : faction || "—";
}

function setStatus(text) {
  $("statusText").textContent = text;
}

let toastTimer = null;
function showToast(text, durationMs = 3400, variant = "info") {
  const el = $("toast");
  el.textContent = text;
  el.classList.remove("hidden", "toast-ok", "toast-err");
  if (variant === "ok") el.classList.add("toast-ok");
  if (variant === "err") el.classList.add("toast-err");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.add("hidden");
  }, durationMs);
}

function showModalAlert(text, ok = true) {
  const box = $("modalInlineStatus");
  if (!box) return;
  box.textContent = text;
  box.classList.remove("hidden", "ok", "err");
  box.classList.add(ok ? "ok" : "err");
}

function switchMainTab(tabName) {
  document.querySelectorAll(".nav-pill").forEach((b) => {
    const active = b.dataset.tab === tabName;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll(".main-content").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let payload = {};
  try {
    payload = await res.json();
  } catch (_) {
    payload = {};
  }
  if (!res.ok) {
    throw new Error(payload.error || `Error HTTP ${res.status}`);
  }
  return payload;
}

/* ---------------- Data Loading & Rendering ---------------- */

async function loadInitialData() {
  setStatus("Cargando datos de WoWProgressTracker...");
  try {
    const data = await apiJson("/api/data");
    applyServerPayload(data);
  } catch (err) {
    setStatus(`Error cargando datos: ${err.message}`);
    showToast(`No se pudo cargar SavedVariables: ${err.message}`, 5000);
  }
}

function applyServerPayload(data) {
  state.db = data.db || { account: {}, characters: {} };
  state.config = data.config || {};
  state.detectedFiles = toList(data.detected_files);
  state.mediaSummary = data.media_summary || {};
  state.armorySummary = data.armory_summary || {};
  state.market = data.market || state.market;
  for (const [k, info] of Object.entries(state.mediaSummary)) {
    state.mediaCache[k] = info;
  }

  $("filePathText").textContent = data.lua_path || "Sin archivo SavedVariables";
  if (data.error) {
    setStatus(data.error);
    showToast(data.error, 4500);
  } else {
    const count = Object.keys(state.db.characters || {}).length;
    setStatus(`${count} personajes cargados · Último guardado: ${state.db.account?.lastUpdated || "—"}`);
  }

  renderKpis();
  renderCharList();
  renderBanksTab();
  renderGoalsTab();
  loadArtifactsData();

  const chars = state.db.characters || {};
  const keys = Object.keys(chars);
  if (keys.length === 0) {
    state.selectedKey = null;
    clearHeroPanel();
    return;
  }

  if (state.selectedKey && chars[state.selectedKey]) {
    selectCharacter(state.selectedKey);
    return;
  }

  const lastChar = state.db.account?.lastCharacter;
  if (lastChar && chars[lastChar]) {
    selectCharacter(lastChar);
    return;
  }

  const sorted = getFilteredSortedChars();
  if (sorted.length > 0) {
    selectCharacter(sorted[0][0]);
  } else {
    selectCharacter(keys[0]);
  }
}

function renderKpis() {
  const acc = state.db.account || {};
  const chars = state.db.characters || {};

  const gv = acc.gameVersion || "";
  const gb = acc.gameBuild || "";
  $("versionBadge").textContent = gv ? `WoW ${gv} (${gb})` : "WoW Retail";

  const wbGold = Number(acc.warbandGold || 0);
  let charsGold = 0;
  let lv80Count = 0;
  let lv90Count = 0;
  let totalBadges = 0;

  for (const v of Object.values(chars)) {
    const b = v.basic || {};
    charsGold += Number(b.gold || 0);
    const lvl = Number(b.level || 0);
    if (lvl >= 80) lv80Count += 1;
    if (lvl >= 90) lv90Count += 1;
    for (const c of toList(v.currencies)) {
      if (c && Number(c.currencyID) === 1166) {
        totalBadges += Number(c.quantity || 0);
      }
    }
  }

  const totalGold = wbGold + charsGold;
  $("kpiTotalGold").textContent = fmtGold(totalGold);
  $("kpiWbGold").textContent = fmtGold(wbGold);
  $("kpiCharsGold").textContent = fmtGold(charsGold);
  $("kpiMounts").textContent = fmtInt(acc.mountsCollected || 0);
  $("kpiAch").textContent = fmtInt(acc.completedAchievementsCount || 0);
  $("kpiMentors").textContent = `${Math.min(lv80Count, 5)}/5 · ${Math.min(lv90Count, 5)}/5`;
  $("kpiBadges").textContent = fmtInt(totalBadges);

  const tokenGold = Number(state.market?.tokenGold || 0);
  if (tokenGold > 0) {
    $("kpiToken").textContent = fmtGold(tokenGold);
    const ratio = totalGold / tokenGold;
    $("kpiTokenSub").textContent = ratio >= 1 ? `${ratio.toFixed(2)} Fichas cubiertas` : `${Math.round(ratio * 100)}% de 1 Ficha`;
  } else {
    $("kpiToken").textContent = state.market?.has_blizzard_credentials ? "Click ↻" : "Sin API";
    $("kpiTokenSub").textContent = state.market?.has_blizzard_credentials ? "Cargar precio EU" : "Configurar API";
  }
}

function getEffectiveCharStats(charKey, b) {
  const arm = state.armorySummary?.[charKey];
  const luaLvl = Number(b.level || 0);
  const armLvl = Number(arm?.level || 0);
  const luaIlvl = Number(b.ilvlAvg || 0);
  const armIlvl = Number(arm?.ilvlAvg || 0);
  const useApiIlvl = Boolean(arm && armIlvl > 0 && (luaIlvl === 0 || armLvl > luaLvl || armIlvl > luaIlvl));
  return {
    level: Math.max(luaLvl, armLvl),
    ilvlAvg: useApiIlvl ? armIlvl : luaIlvl,
    ilvlEquipped: useApiIlvl ? Number(arm?.ilvlEquipped || 0) : Number(b.ilvlEquipped || 0),
    activeSpec: arm?.activeSpec || "",
    guild: arm?.guild || "",
    mplusRating: Number(arm?.mplusRating || 0),
    mplusColor: arm?.mplusColor || "",
    fromApi: useApiIlvl,
  };
}

function getFilteredSortedChars() {
  const chars = state.db.characters || {};
  const q = state.searchQuery.trim().toLowerCase();
  const entries = [];

  for (const [k, v] of Object.entries(chars)) {
    const b = v.basic || {};
    if (state.factionFilter !== "all" && b.faction !== state.factionFilter) continue;
    const hay = `${k} ${b.name || ""} ${b.realm || ""} ${b.class || ""} ${b.race || ""} ${b.zone || ""}`.toLowerCase();
    if (q && !hay.includes(q)) continue;
    entries.push([k, v]);
  }

  entries.sort(([kA, a], [kB, b]) => {
    const ba = a.basic || {};
    const bb = b.basic || {};
    const ea = getEffectiveCharStats(kA, ba);
    const eb = getEffectiveCharStats(kB, bb);
    if (state.sortBy === "gold") {
      return (Number(bb.gold || 0) - Number(ba.gold || 0)) || (eb.level - ea.level);
    }
    if (state.sortBy === "ilvl") {
      return (eb.ilvlAvg - ea.ilvlAvg) || (eb.level - ea.level);
    }
    if (state.sortBy === "name") {
      return kA.localeCompare(kB, "es");
    }
    if (state.sortBy === "realm") {
      return (
        String(ba.realm || "").localeCompare(String(bb.realm || ""), "es") ||
        (eb.level - ea.level) ||
        kA.localeCompare(kB, "es")
      );
    }
    // default: level desc, ilvl desc, gold desc
    return (
      (eb.level - ea.level) ||
      (eb.ilvlAvg - ea.ilvlAvg) ||
      (Number(bb.gold || 0) - Number(ba.gold || 0)) ||
      kA.localeCompare(kB, "es")
    );
  });

  return entries;
}

function renderCharList() {
  const listEl = $("charList");
  const entries = getFilteredSortedChars();

  if (entries.length === 0) {
    listEl.innerHTML = `<div class="muted" style="padding:18px;text-align:center;">No hay personajes que coincidan con el filtro.</div>`;
    return;
  }

  const html = entries
    .map(([key, cdata]) => {
      const b = cdata.basic || {};
      const eff = getEffectiveCharStats(key, b);
      const clsColor = CLASS_COLORS[b.classFile] || "#8b95a5";
      const isActive = key === state.selectedKey ? "active" : "";
      const ilvl = eff.ilvlAvg;
      const lvl = eff.level;
      const media = state.mediaCache[key];
      const thumbSrc = media?.has_avatar
        ? media.avatar_url
        : media?.has_render
          ? media.render_url
          : "";

      const thumbHtml = thumbSrc
        ? `<img class="char-thumb" src="${esc(thumbSrc)}" alt="${esc(b.name || key)}" style="--cls-color:${clsColor}" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';" />
           <div class="char-thumb-fallback" style="display:none;--cls-color:${clsColor}">${esc(getInitials(b.name || key))}</div>`
        : `<div class="char-thumb-fallback" style="--cls-color:${clsColor}">${esc(getInitials(b.name || key))}</div>`;

      return `
        <div class="char-item ${isActive}" data-key="${esc(key)}">
          <div class="char-thumb-wrap">
            ${thumbHtml}
            <span class="char-lvl-badge">${lvl}</span>
          </div>
          <div class="char-item-main">
            <div class="char-item-top">
              <span class="char-item-name" style="color:${clsColor}">${esc(b.name || key)}</span>
              <span class="char-item-ilvl">${ilvl > 0 ? `${ilvl} ilvl` : "—"}${eff.mplusRating > 0 ? ` · ${Math.round(eff.mplusRating)}` : ""}</span>
            </div>
            <div class="char-item-bot">
              <span>${esc(b.realm || "")} · ${esc(eff.activeSpec || b.class || "")}</span>
              <span class="gold-text">${fmtGold(b.gold || 0)}</span>
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  listEl.innerHTML = html;
  listEl.querySelectorAll(".char-item").forEach((el) => {
    el.addEventListener("click", () => selectCharacter(el.dataset.key));
  });
}

function clearHeroPanel() {
  state.selectedKey = null;
  $("heroName").textContent = "Sin personaje";
  $("heroSub").textContent = "Carga un archivo WoWProgressTracker.lua en Configuración";
  $("pillSpec").classList.add("hidden");
  $("pillMplus").classList.add("hidden");
  $("pillFaction").textContent = "—";
  $("pillWarMode").textContent = "—";
  $("mediaSourcePill").textContent = "—";
  $("statIlvl").textContent = "—";
  $("statGold").textContent = "—";
  $("statZone").textContent = "—";
  $("statZone").title = "";
  $("statQuests").textContent = "—";
  $("xpLabel").textContent = "Experiencia";
  $("xpText").textContent = "—";
  $("xpBar").style.width = "0%";
  $("statUpdated").textContent = "Último escaneo: —";
  $("heroRenderImg").classList.add("hidden");
  $("heroPlaceholder").classList.remove("hidden");
  $("heroAvatarImg").classList.add("hidden");
  $("heroAvatarInitials").classList.remove("hidden");
  $("sub-gear").innerHTML = "";
  $("sub-profs").innerHTML = "";
  $("repsContainer").innerHTML = "";
  $("sub-quests").innerHTML = "";
  $("sub-bank").innerHTML = "";
}

function updateArmorySyncButton(charKey) {
  const btn = $("btnSyncCharArmory");
  if (!btn) return;
  const syncing = Boolean(charKey && state.armorySyncingKeys.has(charKey));
  btn.disabled = syncing || !charKey;
  btn.textContent = syncing ? "↻ ..." : "↻ Armory";
}

function selectCharacter(charKey) {
  const cdata = (state.db.characters || {})[charKey];
  if (!cdata) return;

  state.selectedKey = charKey;
  updateArmorySyncButton(charKey);
  document.querySelectorAll(".char-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.key === charKey);
  });

  const b = cdata.basic || {};
  const eff = getEffectiveCharStats(charKey, b);
  const clsColor = CLASS_COLORS[b.classFile] || "#58a6ff";
  const clsGlow = hexToRgba(clsColor, 0.28);

  const stageEl = $("heroStage");
  stageEl.style.setProperty("--cls-color", clsColor);
  stageEl.style.setProperty("--cls-glow", clsGlow);

  const avatarWrap = $("heroAvatarWrap");
  avatarWrap.style.setProperty("--cls-color", clsColor);

  $("heroName").textContent = charKey;
  $("heroName").style.color = clsColor;

  const factionLbl = getFactionLabel(b.faction);
  $("heroSub").textContent = `Nivel ${eff.level} · ${b.race || ""} · ${b.class || ""}${eff.guild ? ` · <${eff.guild}>` : ""}`;

  const pillSpec = $("pillSpec");
  if (eff.activeSpec) {
    pillSpec.textContent = eff.activeSpec;
    pillSpec.style.color = clsColor;
    pillSpec.style.borderColor = hexToRgba(clsColor, 0.45);
    pillSpec.classList.remove("hidden");
  } else {
    pillSpec.classList.add("hidden");
  }

  const pillMp = $("pillMplus");
  if (eff.mplusRating > 0) {
    pillMp.textContent = `M+ ${Math.round(eff.mplusRating)}`;
    pillMp.style.color = eff.mplusColor || "#79c0ff";
    pillMp.style.borderColor = "rgba(88,166,255,0.45)";
    pillMp.classList.remove("hidden");
  } else {
    pillMp.classList.add("hidden");
  }

  const pillFaction = $("pillFaction");
  pillFaction.textContent = factionLbl;
  pillFaction.style.borderColor = b.faction === "Alliance" ? "rgba(88,166,255,0.5)" : "rgba(248,81,73,0.5)";
  pillFaction.style.color = b.faction === "Alliance" ? "#79c0ff" : "#ff7b72";

  const pillWarMode = $("pillWarMode");
  const wm = Boolean(b.warMode);
  pillWarMode.textContent = wm ? "Modo Guerra +15%" : "Modo Guerra OFF";
  pillWarMode.style.color = wm ? "#f0b90b" : "#8b95a5";
  pillWarMode.style.borderColor = wm ? "rgba(240,185,11,0.45)" : "var(--border)";

  const ilvlAvg = eff.ilvlAvg;
  const ilvlEq = eff.ilvlEquipped;
  const eqSuffix = ilvlEq > 0 ? ` (eq. ${ilvlEq})` : "";
  $("statIlvl").textContent = ilvlAvg > 0 ? `${ilvlAvg}${eqSuffix}${eff.fromApi ? " · API" : ""}` : "—";
  $("statGold").textContent = fmtGold(b.gold || 0);

  const zone = b.zone || "—";
  const subZone = b.subZone ? ` · ${b.subZone}` : "";
  $("statZone").textContent = `${zone}${subZone}`;
  $("statZone").title = `${zone}${subZone}`;

  const quests = cdata.quests || {};
  $("statQuests").textContent = fmtInt(quests.completedCount || 0);

  const xp = Number(b.xp || 0);
  const xpMax = Number(b.xpMax || 0);
  const rested = Number(b.restedXP || 0);
  const lvl = eff.level;
  if (xpMax > 0) {
    const pct = Math.max(0, Math.min(100, Math.round((xp / xpMax) * 100)));
    $("xpLabel").textContent = `Experiencia (${pct}%)`;
    $("xpText").textContent = `${fmtInt(xp)} / ${fmtInt(xpMax)} · Descanso: ${fmtInt(rested)}`;
    $("xpBar").style.width = `${pct}%`;
  } else {
    $("xpLabel").textContent = lvl >= 90 ? "Nivel máximo (90)" : "Experiencia";
    $("xpText").textContent = lvl >= 90 ? "Completado" : "Sin XP registrada";
    $("xpBar").style.width = lvl >= 90 ? "100%" : "0%";
  }

  $("statUpdated").textContent = `Escaneo addon: ${b.lastUpdated || "—"}${state.armorySummary?.[charKey]?.fetchedAt ? ` · Armory API: ${state.armorySummary[charKey].fetchedAt}` : ""}`;
  $("placeholderCrest").textContent = getInitials(b.name || charKey);

  // Render hero avatar fallback immediately while media loads
  renderHeroAvatar(charKey, b.name || charKey, clsColor);

  // Render detail subtabs
  renderSubGear(charKey, state.armoryCache[charKey] || null);
  renderSubProfs(cdata);
  renderSubReps(cdata);
  renderSubQuests(cdata, state.armoryCache[charKey] || null);
  renderSubBank(cdata);

  // Fetch / show full-body Armory render & Armory profile/gear/M+
  loadCharacterMedia(charKey, b.realm || "", b.name || "", clsColor, false);
  if (b.realm && b.name) {
    loadCharacterArmory(charKey, b.realm, b.name, false);
  } else {
    renderSubGear(charKey, { error: "Faltan reino o nombre del personaje." });
  }
}

function renderHeroAvatar(charKey, name, clsColor) {
  const media = state.mediaCache[charKey];
  const img = $("heroAvatarImg");
  const fb = $("heroAvatarInitials");
  fb.textContent = getInitials(name);
  fb.style.setProperty("--cls-color", clsColor);

  const src = media?.has_avatar ? media.avatar_url : media?.has_render ? media.render_url : "";
  if (src) {
    img.src = src;
    img.classList.remove("hidden");
    fb.classList.add("hidden");
    img.onerror = () => {
      img.classList.add("hidden");
      fb.classList.remove("hidden");
    };
  } else {
    img.classList.add("hidden");
    fb.classList.remove("hidden");
  }
}

async function loadCharacterMedia(charKey, realm, name, clsColor, forceRefresh) {
  const renderImg = $("heroRenderImg");
  const placeholder = $("heroPlaceholder");
  const placeholderText = $("placeholderText");
  const sourcePill = $("mediaSourcePill");

  const cached = state.mediaCache[charKey];
  if (!forceRefresh && cached && (cached.has_render || cached.has_avatar)) {
    applyHeroMediaVisual(charKey, cached, name, clsColor);
    return;
  }

  renderImg.classList.add("hidden");
  placeholder.classList.remove("hidden");
  placeholderText.textContent = forceRefresh ? "Actualizando retrato..." : "Cargando modelo Armory...";
  sourcePill.textContent = "Conectando...";

  try {
    const qs = new URLSearchParams({
      realm,
      name,
      refresh: forceRefresh ? "1" : "0",
    });
    const info = await apiJson(`/api/media-info?${qs.toString()}`);
    state.mediaCache[charKey] = info;

    if (state.selectedKey !== charKey) {
      renderCharList();
      return;
    }

    applyHeroMediaVisual(charKey, info, name, clsColor);
    renderCharList();
    if (forceRefresh && (info.has_render || info.has_avatar)) {
      showToast(`Imagen actualizada (${info.source || "Blizzard"})`);
    } else if (forceRefresh && info.error) {
      showToast(info.error, 4500);
    }
  } catch (err) {
    if (state.selectedKey !== charKey) return;
    placeholder.classList.remove("hidden");
    placeholderText.textContent = err.message;
    sourcePill.textContent = "Sin imagen";
  }
}

function applyHeroMediaVisual(charKey, info, name, clsColor) {
  const renderImg = $("heroRenderImg");
  const placeholder = $("heroPlaceholder");
  const placeholderText = $("placeholderText");
  const sourcePill = $("mediaSourcePill");
  const toggleBtn = $("btnToggleView");

  renderHeroAvatar(charKey, name, clsColor);

  const wantRender = state.viewMode === "render";
  let url = "";
  let isAvatarMode = false;

  if (wantRender && info.has_render) {
    url = info.render_url;
    isAvatarMode = false;
  } else if (!wantRender && info.has_avatar) {
    url = info.avatar_url;
    isAvatarMode = true;
  } else if (info.has_render) {
    url = info.render_url;
    isAvatarMode = false;
  } else if (info.has_avatar) {
    url = info.avatar_url;
    isAvatarMode = true;
  }

  toggleBtn.textContent = isAvatarMode ? "Cuerpo" : "Retrato";
  toggleBtn.disabled = !(info.has_render && info.has_avatar);

  if (url) {
    renderImg.classList.toggle("avatar-mode", isAvatarMode);
    renderImg.src = url;
    renderImg.onload = () => {
      if (state.selectedKey !== charKey) return;
      renderImg.classList.remove("hidden");
      placeholder.classList.add("hidden");
    };
    renderImg.onerror = () => {
      if (state.selectedKey !== charKey) return;
      renderImg.classList.add("hidden");
      placeholder.classList.remove("hidden");
      placeholderText.textContent = "Error al decodificar la imagen.";
    };
    sourcePill.textContent = info.source ? `Fuente: ${info.source}` : "Armory";
  } else {
    renderImg.classList.add("hidden");
    placeholder.classList.remove("hidden");
    placeholderText.textContent = info.error || "Sin retrato disponible. Configura tu API de Blizzard o entra al juego.";
    sourcePill.textContent = "Sin imagen";
  }
}

/* ---------------- Subtabs ---------------- */

function renderSubProfs(cdata) {
  const container = $("sub-profs");
  const profs = cdata.professions || {};
  const primary = toList(profs.primary);
  const lines = toList(profs.skillLines);

  let html = `<div class="section-title">Profesiones principales</div>`;
  if (primary.length === 0) {
    html += `<div class="muted mb-12">Sin profesiones principales registradas.</div>`;
  } else {
    html += `<div class="cards-grid">`;
    for (const p of primary) {
      const cur = Number(p.skillLevel || 0);
      const max = Math.max(1, Number(p.maxSkillLevel || 1));
      const pct = Math.min(100, Math.round((cur / max) * 100));
      html += `
        <div class="info-card">
          <div class="info-card-head">
            <span>${esc(p.name || "Profesión")}</span>
            <span class="gold-text">${cur} / ${p.maxSkillLevel || 0}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct}%;background:linear-gradient(90deg,#b78103,#f0b90b);"></div>
          </div>
          <div class="rep-sub">
            <span>SkillLine ID: ${esc(p.skillLineID || "—")}</span>
            <span>${pct}%</span>
          </div>
        </div>
      `;
    }
    html += `</div>`;
  }

  html += `<div class="section-title">Especializaciones por expansión y Concentración</div>`;
  if (lines.length === 0) {
    html += `<div class="muted">Abre las ventanas de profesión en el juego con este personaje para registrar sus expansiones y concentración.</div>`;
  } else {
    html += `<div class="cards-grid">`;
    for (const sl of lines) {
      const cur = Number(sl.skillLevel || 0);
      const max = Math.max(1, Number(sl.maxSkillLevel || 1));
      const pct = Math.min(100, Math.round((cur / max) * 100));
      const concMax = Number(sl.concentrationMax || 0);
      const conc = Number(sl.concentration || 0);
      const concPct = concMax > 0 ? Math.min(100, Math.round((conc / concMax) * 100)) : 0;

      html += `
        <div class="info-card">
          <div class="info-card-head">
            <span>${esc(sl.professionName || "Especialización")}</span>
            <span class="blue-text">${cur} / ${sl.maxSkillLevel || 0}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct}%;background:linear-gradient(90deg,#1f6feb,#58a6ff);"></div>
          </div>
          ${
            concMax > 0
              ? `
            <div class="rep-sub mt-8">
              <span class="cyan-text">Concentración</span>
              <span class="cyan-text">${conc} / ${concMax}</span>
            </div>
            <div class="progress-track" style="margin-top:4px;">
              <div class="progress-fill" style="width:${concPct}%;background:linear-gradient(90deg,#00a6b2,#39c5cf);"></div>
            </div>`
              : `<div class="rep-sub"><span>Sin concentración</span><span>${pct}%</span></div>`
          }
        </div>
      `;
    }
    html += `</div>`;
  }

  container.innerHTML = html;
}

function renderSubReps(cdata) {
  const container = $("repsContainer");
  const reps = toList(cdata.reputations);
  const q = state.repQuery.trim().toLowerCase();
  const priorityIds = new Set([1900, 1948, 1859]);

  const filtered = reps
    .filter((r) => r && (!q || String(r.name || "").toLowerCase().includes(q)))
    .sort((a, b) => {
      const pa = priorityIds.has(Number(a.factionID)) ? 0 : 1;
      const pb = priorityIds.has(Number(b.factionID)) ? 0 : 1;
      if (pa !== pb) return pa - pb;
      const ra = Number(a.renownLevel || 0);
      const rb = Number(b.renownLevel || 0);
      if (ra !== rb) return rb - ra;
      return String(a.name || "").localeCompare(String(b.name || ""), "es");
    });

  if (filtered.length === 0) {
    container.innerHTML = `<div class="muted">No hay reputaciones registradas o coincidentes.</div>`;
    return;
  }

  container.innerHTML = filtered
    .map((r) => {
      const isPin = priorityIds.has(Number(r.factionID));
      const renown = Number(r.renownLevel || 0);
      let standing = "";
      let progLabel = "";
      let pct = 0;
      let barColor = "#58a6ff";

      if (renown > 0) {
        standing = `Renombre ${renown}`;
        const cur = Number(r.currentStanding || 0);
        const nxt = Number(r.nextThreshold || 0);
        progLabel = nxt > 0 ? `${fmtInt(cur)} / ${fmtInt(nxt)}` : "Máximo";
        pct = nxt > 0 ? Math.min(100, Math.round((cur / nxt) * 100)) : 100;
        barColor = "#a371f7";
      } else {
        const react = Number(r.reaction || 4);
        standing = REACTION_NAMES[react] || String(react);
        barColor = REACTION_COLORS[react] || "#58a6ff";
        const bottom = Number(r.atBottom || 0);
        const cur = Math.max(0, Number(r.currentStanding || 0) - bottom);
        const nxt = Math.max(0, Number(r.nextThreshold || 0) - bottom);
        progLabel = nxt > 0 ? `${fmtInt(cur)} / ${fmtInt(nxt)}` : "Máximo";
        pct = nxt > 0 ? Math.min(100, Math.round((cur / nxt) * 100)) : 100;
      }

      return `
        <div class="rep-card ${isPin ? "pin" : ""}">
          <div class="rep-top">
            <span>${isPin ? "★ " : ""}${esc(r.name || "Facción")}</span>
            <span style="color:${barColor}">${esc(standing)}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${pct}%;background:${barColor};"></div>
          </div>
          <div class="rep-sub">
            <span>ID ${esc(r.factionID || "—")}</span>
            <span>${esc(progLabel)} (${pct}%)</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function getAhPriceInfo(itemId) {
  const prices = state.market?.prices || {};
  return prices[String(itemId || "")] || null;
}

async function loadCharacterArmory(charKey, realm, name, forceRefresh) {
  if (!realm || !name) {
    renderSubGear(charKey, { error: "Faltan reino o nombre del personaje." });
    return;
  }
  const cached = state.armoryCache[charKey];
  if (!forceRefresh && cached && !cached.error) {
    renderSubGear(charKey, cached);
    renderSubQuests((state.db.characters || {})[charKey] || {}, cached);
    return;
  }

  if (forceRefresh) {
    state.armorySyncingKeys.add(charKey);
    updateArmorySyncButton(state.selectedKey);
  }

  try {
    const qs = new URLSearchParams({ realm, name, refresh: forceRefresh ? "1" : "0" });
    const data = await apiJson(`/api/armory?${qs.toString()}`);
    state.armoryCache[charKey] = data;

    if (!data.error && data.profile) {
      state.armorySummary[charKey] = {
        level: Number(data.profile.level || 0),
        ilvlAvg: Number(data.profile.ilvlAvg || 0),
        ilvlEquipped: Number(data.profile.ilvlEquipped || 0),
        activeSpec: data.profile.activeSpec || "",
        guild: data.profile.guild || "",
        lastLogin: data.profile.lastLogin || "",
        mplusRating: Number(data.mythicPlus?.rating || 0),
        mplusColor: data.mythicPlus?.color || "",
        fetchedAt: data.fetchedAt || "",
      };
    }

    if (state.selectedKey !== charKey) {
      renderCharList();
      return;
    }

    renderCharList();
    // Refresh Hero summary pills if API returned live data
    const cdata = (state.db.characters || {})[charKey] || {};
    const b = cdata.basic || {};
    const eff = getEffectiveCharStats(charKey, b);
    const clsColor = CLASS_COLORS[b.classFile] || "#58a6ff";
    if (eff.activeSpec) {
      $("pillSpec").textContent = eff.activeSpec;
      $("pillSpec").style.color = clsColor;
      $("pillSpec").style.borderColor = hexToRgba(clsColor, 0.45);
      $("pillSpec").classList.remove("hidden");
    } else {
      $("pillSpec").classList.add("hidden");
    }
    if (eff.mplusRating > 0) {
      $("pillMplus").textContent = `M+ ${Math.round(eff.mplusRating)}`;
      $("pillMplus").style.color = eff.mplusColor || "#79c0ff";
      $("pillMplus").classList.remove("hidden");
    } else {
      $("pillMplus").classList.add("hidden");
    }
    if (eff.ilvlAvg > 0) {
      const eqSuf = eff.ilvlEquipped > 0 ? ` (eq. ${eff.ilvlEquipped})` : "";
      $("statIlvl").textContent = `${eff.ilvlAvg}${eqSuf}${eff.fromApi ? " · API" : ""}`;
    }
    $("heroSub").textContent = `Nivel ${eff.level} · ${b.race || ""} · ${b.class || ""}${eff.guild ? ` · <${eff.guild}>` : ""}`;
    $("statUpdated").textContent = `Escaneo addon: ${b.lastUpdated || "—"}${data.fetchedAt ? ` · Armory API: ${data.fetchedAt}` : ""}`;

    renderSubGear(charKey, data);
    renderSubQuests(cdata, data);
    if (forceRefresh && !data.error) {
      showToast(`Armory actualizado para ${charKey}`, 3000, "ok");
    } else if (forceRefresh && data.error) {
      showToast(data.error, 4500, "err");
    }
  } catch (err) {
    if (state.selectedKey === charKey) {
      renderSubGear(charKey, { error: err.message });
    }
  } finally {
    state.armorySyncingKeys.delete(charKey);
    updateArmorySyncButton(state.selectedKey);
  }
}

function renderSubGear(charKey, armory) {
  const container = $("sub-gear");
  if (!armory) {
    container.innerHTML = `<div class="info-card muted">Cargando equipo oficial de Battle.net para ${esc(charKey)}...</div>`;
    return;
  }
  if (armory.error) {
    container.innerHTML = `
      <div class="info-card">
        <div class="info-card-head">
          <span>Equipo (Armory API)</span>
          <span class="tag warn">No disponible</span>
        </div>
        <div class="muted">${esc(armory.error)}</div>
      </div>`;
    return;
  }

  const eq = toList(armory.equipment);
  if (eq.length === 0) {
    container.innerHTML = `<div class="info-card muted">No hay piezas equipadas registradas en la API de Blizzard para este personaje.</div>`;
    return;
  }

  const prof = armory.profile || {};
  const setsCount = {};
  for (const it of eq) {
    if (it.setName) setsCount[it.setName] = (setsCount[it.setName] || 0) + 1;
  }
  const setPills = Object.entries(setsCount)
    .map(([sname, cnt]) => `<span class="tag ok">${esc(sname)} (${cnt})</span>`)
    .join(" ");

  const leftSlots = new Set(["HEAD", "NECK", "SHOULDER", "BACK", "CHEST", "WRIST", "HANDS", "WAIST", "LEGS", "FEET"]);
  const orderedLeft = eq.filter((i) => leftSlots.has(i.slotType));
  const orderedRight = eq.filter((i) => !leftSlots.has(i.slotType));
  const sorted = [...orderedLeft, ...orderedRight];

  const cardsHtml = sorted
    .map((it) => {
      const qColor = QUALITY_COLORS[Number(it.quality ?? 1)] || "#ffffff";
      const enchants = toList(it.enchantments);
      const sockets = toList(it.sockets);
      const iconUrl = it.mediaId > 0 ? `/api/item-icon?id=${encodeURIComponent(it.mediaId)}` : "";
      return `
        <div class="gear-slot-card" style="--q-color:${qColor}">
          <div class="gear-icon-wrap" style="--q-color:${qColor}">
            ${
              iconUrl
                ? `<img src="${esc(iconUrl)}" decoding="async" alt="${esc(it.name)}" onerror="this.style.display='none';this.nextElementSibling.style.display='inline';" /><span style="display:none">?</span>`
                : `<span>?</span>`
            }
          </div>
          <div class="gear-slot-main">
            <div class="gear-slot-top">
              <span class="gear-slot-lbl">${esc(it.slotName || it.slotType || "")}</span>
              <span class="gear-ilvl-pill">${it.ilvl > 0 ? `ilvl ${it.ilvl}` : "—"}</span>
            </div>
            <div class="gear-item-name" style="color:${qColor}" title="${esc(it.name)}">${esc(it.name || "Objeto")}</div>
            ${
              enchants.length > 0 || sockets.length > 0 || it.setName
                ? `<div class="gear-extras">
                    ${enchants.map((e) => `<span class="gear-enchant">✦ ${esc(e)}</span>`).join("")}
                    ${sockets.map((s) => `<span class="gear-gem">◆ ${esc(s)}</span>`).join("")}
                    ${it.setName ? `<span class="gear-set">★ ${esc(it.setName)}</span>` : ""}
                  </div>`
                : ""
            }
          </div>
        </div>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="subpanel-toolbar" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
      <div>
        <span class="section-title" style="margin:0;">Equipo equipado (${eq.length} ranuras)</span>
        <span class="muted" style="margin-left:8px;">ilvl medio ${prof.ilvlAvg || "—"} (eq. ${prof.ilvlEquipped || "—"})${prof.lastLogin ? ` · Última conexión: ${esc(prof.lastLogin)}` : ""}</span>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">${setPills}</div>
    </div>
    <div class="gear-grid">${cardsHtml}</div>
  `;
}

function renderSubQuests(cdata, armory) {
  const container = $("sub-quests");
  const quests = cdata.quests || {};
  const bop = quests.balanceOfPower || {};
  const compIds = parseCsvSet(quests.completedIDs || "");

  const azDone = compIds.has("42756");
  const pwDone = Boolean(bop.powerWithinCompleted);
  const finDone = Boolean(bop.finalQuestCompleted);

  const insts = toList(cdata.savedInstances);
  const active = toList(quests.active);

  const mp = armory?.mythicPlus || null;
  const mpRuns = toList(mp?.bestRuns);
  let html = "";

  if (mp) {
    html += `
      <div class="section-title">Míticas+ (${esc(mp.seasonLabel || "Temporada")})</div>
      <div class="mplus-summary-bar">
        <div>
          <strong style="font-size:15px;color:${esc(mp.color || "#79c0ff")}">Puntuación M+: ${mp.rating > 0 ? Math.round(mp.rating) : "0"}</strong>
          <div class="muted">${mpRuns.length > 0 ? `${mpRuns.length} mejores mazmorras registradas` : "Sin piedras angulares completadas en esta temporada"}</div>
        </div>
        <span class="tag ${mp.rating >= 2000 ? "ok" : ""}">${mp.rating >= 2000 ? "2000+ KSM" : mp.rating > 0 ? "En progreso" : "Sin rating"}</span>
      </div>
    `;
    if (mpRuns.length > 0) {
      html += `<div class="mplus-runs-grid">`;
      for (const r of mpRuns) {
        const timedCls = r.timed ? "ok" : "warn";
        html += `
          <div class="info-card">
            <div class="info-card-head">
              <span>${esc(r.dungeon || "Mazmorra")}</span>
              <span class="tag ${timedCls}">+${r.level} ${r.timed ? "En tiempo" : "Fuera"}</span>
            </div>
            <div class="rep-sub">
              <span>⏱ ${esc(r.duration || "—")} · ${esc(toList(r.affixes).join(", ") || "—")}</span>
              <span class="blue-text">${Math.round(Number(r.score || 0))} pts</span>
            </div>
          </div>
        `;
      }
      html += `</div>`;
    }
  }

  html += `
    <div class="section-title">Equilibrio de Poder (Balance of Power)</div>
    <div class="cards-grid">
      <div class="info-card">
        <div class="info-card-head">
          <span>Azsuna · Desde dentro (42756)</span>
          <span class="tag ${azDone ? "ok" : "warn"}">${azDone ? "Completada" : "Pendiente"}</span>
        </div>
        <div class="muted" style="font-size:12px;">Cadena previa obligatoria con Kalecgos en Azsuna.</div>
      </div>
      <div class="info-card">
        <div class="info-card-head">
          <span>El poder interior (43496)</span>
          <span class="tag ${pwDone ? "ok" : "warn"}">${pwDone ? "Completada" : "Pendiente"}</span>
        </div>
        <div class="muted" style="font-size:12px;">Inicio de la cadena en la Sede de Clase.</div>
      </div>
      <div class="info-card">
        <div class="info-card-head">
          <span>Misión final BoP (43533)</span>
          <span class="tag ${finDone ? "ok" : "warn"}">${finDone ? "Completada" : "Pendiente"}</span>
        </div>
        <div class="muted" style="font-size:12px;">Desbloquea la apariencia de artefacto en toda la cuenta.</div>
      </div>
    </div>

    <div class="section-title">Estancias y bandas guardadas (${insts.length})</div>
    <div class="table-list mb-12">
  `;

  if (insts.length === 0) {
    html += `<div class="muted mb-12">Sin bloqueos de banda o mazmorra activos.</div>`;
  } else {
    for (const inst of insts) {
      const stateText = inst.extended ? "Ampliada" : inst.locked ? "Bloqueada" : "Libre";
      const cls = inst.locked ? "warn" : "ok";
      html += `
        <div class="row-card">
          <div>
            <strong>${esc(inst.name || "Estancia")}</strong>
            <span class="muted" style="margin-left:8px;">${esc(inst.difficultyName || "")}</span>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            <span class="blue-text">${esc(inst.progress || "")}</span>
            <span class="tag ${cls}">${stateText}</span>
          </div>
        </div>
      `;
    }
  }

  html += `</div><div class="section-title">Misiones activas en registro (${active.length})</div><div class="table-list">`;
  if (active.length === 0) {
    html += `<div class="muted">Sin misiones activas guardadas.</div>`;
  } else {
    for (const q of active) {
      const done = Boolean(q.isComplete);
      html += `
        <div class="row-card">
          <div>
            <span class="muted" style="margin-right:8px;">#${esc(q.questID || "")}</span>
            <strong>${esc(q.title || "Misión")}</strong>
          </div>
          <span class="tag ${done ? "ok" : "warn"}">${done ? "Lista para entregar" : "En curso"}</span>
        </div>
      `;
    }
  }
  html += `</div>`;
  container.innerHTML = html;
}

function renderPersonalBankRows(items) {
  const listEl = $("personalBankList");
  if (!listEl) return;
  const pq = state.personalBankQuery.trim().toLowerCase();
  const sortedBank = [...items].sort((a, b) => (Number(b.quality ?? 1) - Number(a.quality ?? 1)) || (Number(b.count || 1) - Number(a.count || 1)));
  const visibleBank = pq ? sortedBank.filter((it) => `${it.name || ""} ${it.itemID || ""}`.toLowerCase().includes(pq)) : sortedBank;

  if (items.length === 0) {
    listEl.innerHTML = `<div class="info-card muted">Abre tu banco en el juego con el addon activo para guardar los objetos de este personaje.</div>`;
    return;
  }
  if (visibleBank.length === 0) {
    listEl.innerHTML = `<div class="muted">Ningún objeto del banco personal coincide con "${esc(state.personalBankQuery)}".</div>`;
    return;
  }
  listEl.innerHTML = visibleBank
    .map((it) => {
      const q = Number(it.quality ?? 1);
      const qColor = QUALITY_COLORS[q] || "#ffffff";
      const qName = QUALITY_NAMES[q] || String(q);
      const ah = getAhPriceInfo(it.itemID);
      const stackGold = ah ? ah.unitGold * Number(it.count || 1) : 0;
      return `
        <div class="row-card" style="--row-accent:${qColor}">
          <div>
            <strong style="color:${qColor}">${esc(it.name || "Objeto")}</strong>
            <span class="muted" style="margin-left:8px;">ID ${esc(it.itemID || "—")}</span>
          </div>
          <div style="display:flex;align-items:center;gap:10px;">
            ${ah ? `<span class="tag ok" title="${esc(ah.source)} · ${fmtGold(ah.unitGold)}/u">${fmtGold(stackGold)}</span>` : ""}
            <span class="tag" style="color:${qColor}">${esc(qName)}</span>
            <span class="gold-text">x${fmtInt(it.count || 1)}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderSubBank(cdata) {
  const container = $("sub-bank");
  const currs = [...toList(cdata.currencies)];
  currs.sort((a, b) => Number(b.quantity || 0) - Number(a.quantity || 0));

  const bank = cdata.bank || {};
  const items = toList(bank.items);

  let html = `<div class="section-title">Monedas (${currs.length})</div>`;
  if (currs.length === 0) {
    html += `<div class="muted mb-12">Sin monedas registradas.</div>`;
  } else {
    html += `<div class="cards-grid">`;
    for (const c of currs) {
      const mx = Number(c.maxQuantity || 0);
      html += `
        <div class="info-card">
          <div class="info-card-head">
            <span>${esc(c.name || "Moneda")}</span>
            <span class="gold-text">${fmtInt(c.quantity || 0)}${mx > 0 ? ` / ${fmtInt(mx)}` : ""}</span>
          </div>
          <div class="rep-sub">
            <span>ID ${esc(c.currencyID || "—")}</span>
            <span>${c.isAccountWide ? "Warbound" : "Personaje"}</span>
          </div>
        </div>
      `;
    }
    html += `</div>`;
  }

  html += `
    <div class="subpanel-toolbar" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-top:6px;">
      <div class="section-title" style="margin:0;">Banco personal (${items.length} objetos) · ${esc(bank.lastUpdated || "Sin escanear aún")}</div>
      ${items.length > 0 ? `<input type="text" id="personalBankSearch" class="input" style="max-width:260px;" value="${esc(state.personalBankQuery)}" placeholder="Filtrar banco personal..." />` : ""}
    </div>
    <div class="table-list" id="personalBankList"></div>
  `;
  container.innerHTML = html;
  renderPersonalBankRows(items);

  const pbInput = $("personalBankSearch");
  if (pbInput) {
    pbInput.addEventListener("input", (e) => {
      state.personalBankQuery = e.target.value;
      renderPersonalBankRows(items);
    });
  }
}

/* ---------------- Tab 2: Gold & Global Banks ---------------- */

function renderBanksTab() {
  const acc = state.db.account || {};
  const chars = state.db.characters || {};
  const wbGold = Number(acc.warbandGold || 0);

  const rows = [
    {
      charKey: null,
      label: "Banco de Banda Guerrera",
      sub: "Compartido entre toda la cuenta",
      gold: wbGold,
      color: "#f0b90b",
    },
  ];

  let totalAccountGold = wbGold;
  const ownersWithItems = [];
  for (const [key, cdata] of Object.entries(chars)) {
    const b = cdata.basic || {};
    const g = Number(b.gold || 0);
    totalAccountGold += g;
    rows.push({
      charKey: key,
      label: key,
      sub: `${b.class || ""} · ${getFactionLabel(b.faction)}`,
      gold: g,
      color: CLASS_COLORS[b.classFile] || "#58a6ff",
    });
    if (toList(cdata.bank?.items).length > 0) {
      ownersWithItems.push(key);
    }
  }

  $("banksTotalGold").textContent = `Total: ${fmtGold(totalAccountGold)}`;

  // Populate owner dropdown cleanly
  const ownerSel = $("globalBankOwner");
  if (ownerSel) {
    const prev = state.globalBankOwner;
    let optHtml = `<option value="all">Todos los bancos</option><option value="warband">Solo Banda Guerrera</option>`;
    for (const ok of ownersWithItems.sort((a, b) => a.localeCompare(b, "es"))) {
      optHtml += `<option value="${esc(ok)}">${esc(ok)}</option>`;
    }
    ownerSel.innerHTML = optHtml;
    ownerSel.value = [...ownerSel.options].some((o) => o.value === prev) ? prev : "all";
    state.globalBankOwner = ownerSel.value;
  }

  const maxGold = Math.max(1, ...rows.map((r) => r.gold));
  const denomTotal = Math.max(1, totalAccountGold);
  rows.sort((a, b) => b.gold - a.gold);

  $("goldBreakdown").innerHTML = rows
    .map((r) => {
      const barPct = Math.max(r.gold > 0 ? 3 : 0, Math.round((r.gold / maxGold) * 100));
      const sharePct = ((r.gold / denomTotal) * 100).toFixed(1);
      return `
        <div class="gold-row ${r.charKey ? "clickable" : ""}" data-charkey="${esc(r.charKey || "")}" title="${r.charKey ? "Click para ver este personaje" : ""}">
          <div class="gold-row-top">
            <span style="color:${r.color}">${esc(r.label)}</span>
            <span class="gold-text">${fmtGold(r.gold)} <span class="muted">(${sharePct}%)</span></span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${barPct}%;background:${r.color};"></div>
          </div>
          <div class="rep-sub"><span>${esc(r.sub)}</span></div>
        </div>
      `;
    })
    .join("");

  $("goldBreakdown").querySelectorAll(".gold-row.clickable").forEach((el) => {
    el.addEventListener("click", () => {
      const ck = el.dataset.charkey;
      if (ck) {
        switchMainTab("chars");
        selectCharacter(ck);
      }
    });
  });

  renderGlobalBank();
}

function renderGlobalBank() {
  const acc = state.db.account || {};
  const chars = state.db.characters || {};
  const q = state.globalBankQuery.trim().toLowerCase();
  const ownerFilter = state.globalBankOwner || "all";
  const sortMode = state.globalBankSort || "ah_total";

  const items = [];
  let totalBankAhGold = 0;
  let pricedItemsCount = 0;

  const pushItem = (it, ownerLabel, ownerKey) => {
    if (!it) return;
    const count = Number(it.count || 1);
    const ah = getAhPriceInfo(it.itemID);
    const ahUnit = ah ? Number(ah.unitGold || 0) : 0;
    const ahTotal = ah ? ahUnit * count : 0;
    if (ah) {
      totalBankAhGold += ahTotal;
      pricedItemsCount += 1;
    }
    items.push({ ...it, owner: ownerLabel, ownerKey, ahUnit, ahTotal, ahSource: ah?.source || "" });
  };

  for (const it of toList(acc.warbandBank?.items)) {
    pushItem(it, "Banco Banda Guerrera", "warband");
  }
  for (const [key, cdata] of Object.entries(chars)) {
    for (const it of toList(cdata.bank?.items)) {
      pushItem(it, key, key);
    }
  }

  // Update Market & Net Worth Strip
  let liquidGold = Number(acc.warbandGold || 0);
  for (const cdata of Object.values(chars)) {
    liquidGold += Number((cdata.basic || {}).gold || 0);
  }
  const tokenGold = Number(state.market?.tokenGold || 0);
  const netWorth = liquidGold + totalBankAhGold;
  const ahUpdatedAt = state.market?.ahUpdatedAt || "";

  $("ahMarketBadge").textContent = ahUpdatedAt ? `AH: ${ahUpdatedAt}` : "AH sin escanear";
  $("ahMarketBadge").className = `tag ${ahUpdatedAt ? "ok" : "warn"}`;

  $("banksNetWorthStrip").innerHTML = `
    <div class="market-kpi">
      <span>Oro líquido total</span>
      <strong class="gold-text">${fmtGold(liquidGold)}</strong>
    </div>
    <div class="market-kpi">
      <span>Valor estimado Bancos (${pricedItemsCount} con precio)</span>
      <strong class="green-text">${ahUpdatedAt ? fmtGold(totalBankAhGold) : "Pulsa Actualizar AH"}</strong>
    </div>
    <div class="market-kpi">
      <span>Patrimonio neto estimado</span>
      <strong class="cyan-text">${fmtGold(netWorth)}${tokenGold > 0 ? ` (${(netWorth / tokenGold).toFixed(2)} Fichas)` : ""}</strong>
    </div>
  `;

  items.sort((a, b) => {
    if (sortMode === "ah_total") {
      return (
        (b.ahTotal - a.ahTotal) ||
        (Number(b.count || 1) - Number(a.count || 1)) ||
        (Number(b.quality ?? 1) - Number(a.quality ?? 1)) ||
        String(a.name || "").localeCompare(String(b.name || ""), "es")
      );
    }
    if (sortMode === "count") {
      return (
        (Number(b.count || 1) - Number(a.count || 1)) ||
        (Number(b.quality ?? 1) - Number(a.quality ?? 1)) ||
        String(a.name || "").localeCompare(String(b.name || ""), "es")
      );
    }
    if (sortMode === "quality") {
      return (
        (Number(b.quality ?? 1) - Number(a.quality ?? 1)) ||
        (b.ahTotal - a.ahTotal) ||
        (Number(b.count || 1) - Number(a.count || 1)) ||
        String(a.name || "").localeCompare(String(b.name || ""), "es")
      );
    }
    return String(a.name || "").localeCompare(String(b.name || ""), "es");
  });

  const filtered = items.filter((it) => {
    if (ownerFilter !== "all" && it.ownerKey !== ownerFilter) return false;
    if (q && !`${it.name || ""} ${it.owner} ${it.itemID || ""}`.toLowerCase().includes(q)) return false;
    return true;
  });

  const filteredAhGold = filtered.reduce((sum, it) => sum + (it.ahTotal || 0), 0);
  const filteredPriced = filtered.filter((it) => it.ahTotal > 0).length;
  const ahScopeLbl = (ownerFilter !== "all" || q) ? "en filtro" : "en bancos";
  const showAhGold = (ownerFilter !== "all" || q) ? filteredAhGold : totalBankAhGold;
  const showPriced = (ownerFilter !== "all" || q) ? filteredPriced : pricedItemsCount;

  $("banksNetWorthStrip").innerHTML = `
    <div class="market-kpi">
      <span>Oro líquido total</span>
      <strong class="gold-text">${fmtGold(liquidGold)}</strong>
    </div>
    <div class="market-kpi">
      <span>Valor estimado ${ahScopeLbl} (${showPriced} con precio)</span>
      <strong class="green-text">${ahUpdatedAt ? fmtGold(showAhGold) : "Pulsa Actualizar AH"}</strong>
    </div>
    <div class="market-kpi">
      <span>Patrimonio neto estimado</span>
      <strong class="cyan-text">${fmtGold(liquidGold + showAhGold)}${tokenGold > 0 ? ` (${((liquidGold + showAhGold) / tokenGold).toFixed(2)} Fichas)` : ""}</strong>
    </div>
  `;

  $("globalBankCount").textContent =
    filtered.length > 400
      ? `Mostrando 400 de ${filtered.length} objetos (afina la búsqueda)`
      : `${filtered.length} objetos`;

  if (items.length === 0) {
    $("globalBankTable").innerHTML = `<div class="info-card muted">Todavía no has escaneado ningún banco. Abre el banco o Banco de Banda Guerrera en el juego con el addon activo.</div>`;
    return;
  }

  if (filtered.length === 0) {
    $("globalBankTable").innerHTML = `<div class="muted">No hay objetos guardados que coincidan con el filtro actual.</div>`;
    return;
  }

  $("globalBankTable").innerHTML = filtered
    .slice(0, 400)
    .map((it) => {
      const qual = Number(it.quality ?? 1);
      const qColor = QUALITY_COLORS[qual] || "#ffffff";
      return `
        <div class="row-card" style="--row-accent:${qColor}">
          <div>
            <strong style="color:${qColor}">${esc(it.name || "Objeto")}</strong>
            <span class="muted" style="margin-left:8px;">ID ${esc(it.itemID || "—")}</span>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end;">
            ${
              it.ahTotal > 0
                ? `<span class="tag ok" title="${esc(it.ahSource)} · ${fmtGold(it.ahUnit)}/u">${fmtGold(it.ahTotal)}</span>`
                : ""
            }
            <span class="pill">${esc(it.owner)}</span>
            <span class="gold-text">x${fmtInt(it.count || 1)}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

/* ---------------- Tab 3: Progress & Goals ---------------- */

function renderGoalsTab() {
  const acc = state.db.account || {};
  const chars = state.db.characters || {};
  const achIds = parseCsvSet(acc.completedAchievementsIDs || "");

  const allEntries = Object.entries(chars);
  const lv80 = allEntries.filter(([, v]) => Number(v.basic?.level || 0) >= 80);
  const lv90 = allEntries.filter(([, v]) => Number(v.basic?.level || 0) >= 90);
  const staleChars = allEntries.filter(
    ([, v]) => Number(v.basic?.gold || 0) === 0 && Number(v.quests?.completedCount || 0) === 0
  );

  // Card 1: Warband Mentors
  const mPct80 = Math.min(100, Math.round((lv80.length / 5) * 100));
  const mPct90 = Math.min(100, Math.round((lv90.length / 5) * 100));
  const mentorsCard = `
    <div class="goal-card">
      <div class="info-card-head">
        <h3>1. Mentores de Banda Guerrera (+25% XP)</h3>
        <span class="tag ${lv80.length >= 5 ? "ok" : "warn"}">${Math.min(lv80.length, 5)} / 5 al 80+</span>
      </div>
      <div class="rep-sub"><span>Personajes al 80+</span><span>${lv80.length} / 5</span></div>
      <div class="progress-track">
        <div class="progress-fill" style="width:${mPct80}%;background:#3fb950;"></div>
      </div>
      <div class="rep-sub mt-8"><span>Personajes al 90 (Midnight)</span><span>${lv90.length} / 5</span></div>
      <div class="progress-track">
        <div class="progress-fill" style="width:${mPct90}%;background:#a371f7;"></div>
      </div>
      <div class="table-list mt-8">
        ${allEntries
          .sort((a, b) => Number(b[1].basic?.level || 0) - Number(a[1].basic?.level || 0))
          .slice(0, 6)
          .map(([k, v]) => {
            const lvl = Number(v.basic?.level || 0);
            const clsColor = CLASS_COLORS[v.basic?.classFile] || "#e6edf3";
            return `
              <div class="row-card" style="--row-accent:${lvl >= 80 ? "#3fb950" : clsColor}">
                <span style="color:${clsColor};font-weight:600;">${esc(k)}</span>
                <span class="tag ${lvl >= 80 ? "ok" : ""}">Nv. ${lvl}</span>
              </div>
            `;
          })
          .join("")}
        ${allEntries.length > 6 ? `<div class="muted" style="text-align:right;font-size:11px;">+ ${allEntries.length - 6} personajes más</div>` : ""}
      </div>
    </div>
  `;

  // Card 2: Balance of Power & Account Tints
  const bopChecks = [
    ["10994 · Una campaña gloriosa (Sede de Clase)", achIds.has("10994")],
    ["11162 · Maestro piedra angular M+ (tinte M+)", achIds.has("11162")],
    ["11160 · Monstruosidades desatadas (Jefes Mundo)", achIds.has("11160")],
    ["11163 · Gloria del héroe de Legion (Mazmorras)", achIds.has("11163")],
    ["10459 · Mejorar la historia (BoP cuenta)", Boolean(acc.improvingOnHistory) || achIds.has("10459") || achIds.has("40016")],
  ];

  const bopReps = [
    { id: 1900, name: "Corte de Farondis", req: 6, reqLbl: "Honorable" },
    { id: 1859, name: "Los Caídos de la Noche", req: 7, reqLbl: "Venerado" },
    { id: 1948, name: "Valarjar", req: 7, reqLbl: "Venerado" },
  ].map((spec) => {
    let best = null;
    let bestChar = "";
    for (const [ck, v] of Object.entries(chars)) {
      for (const r of toList(v.reputations)) {
        if (r && Number(r.factionID) === spec.id) {
          if (!best || Number(r.reaction || 0) > Number(best.reaction || 0)) {
            best = r;
            bestChar = ck;
          }
        }
      }
    }
    return { ...spec, entry: best, bestChar };
  });

  const bopCard = `
    <div class="goal-card">
      <div class="info-card-head">
        <h3>2. Equilibrio de Poder y Tintes de Artefacto</h3>
        <span class="tag ${bopChecks.filter((c) => c[1]).length === bopChecks.length ? "ok" : "warn"}">
          ${bopChecks.filter((c) => c[1]).length}/${bopChecks.length} logros
        </span>
      </div>
      <div class="table-list">
        ${bopChecks
          .map(
            ([lbl, done]) => `
            <div class="row-card" style="--row-accent:${done ? "#3fb950" : "#d29922"}">
              <span>${esc(lbl)}</span>
              <span class="tag ${done ? "ok" : "warn"}">${done ? "LISTO" : "PENDIENTE"}</span>
            </div>`
          )
          .join("")}
      </div>
      <div class="section-title mt-8">Reputaciones de Legion requeridas</div>
      <div class="table-list">
        ${bopReps
          .map((item) => {
            if (!item.entry) {
              return `<div class="row-card" style="--row-accent:#d29922"><span>${esc(item.name)} (pide ${item.reqLbl})</span><span class="tag warn">Sin datos</span></div>`;
            }
            const react = Number(item.entry.reaction || 4);
            const ok = react >= item.req;
            const ownerSub = item.bestChar ? ` · <span class="muted">${esc(item.bestChar)}</span>` : "";
            return `
              <div class="row-card" style="--row-accent:${ok ? "#3fb950" : "#d29922"}">
                <span>${esc(item.name)} · pide ${item.reqLbl}${ownerSub}</span>
                <span class="tag ${ok ? "ok" : "warn"}">${esc(REACTION_NAMES[react] || react)} (${ok ? "Cumple" : "Falta"})</span>
              </div>
            `;
          })
          .join("")}
      </div>
    </div>
  `;

  // Card 3: Timewalking Badges
  const badgeRows = [];
  let badgeSum = 0;
  for (const [k, v] of allEntries) {
    for (const c of toList(v.currencies)) {
      if (c && Number(c.currencyID) === 1166 && Number(c.quantity || 0) > 0) {
        const q = Number(c.quantity);
        badgeSum += q;
        badgeRows.push([k, q, CLASS_COLORS[v.basic?.classFile] || "#e6edf3"]);
      }
    }
  }
  badgeRows.sort((a, b) => b[1] - a[1]);

  const badgesCard = `
    <div class="goal-card">
      <div class="info-card-head">
        <h3>3. Distintivos del Tiempo (Warbound)</h3>
        <span class="tag ok">${fmtInt(badgeSum)} totales</span>
      </div>
      <div class="table-list">
        ${
          badgeRows.length === 0
            ? `<div class="muted">Ningún personaje tiene Distintivos del Tiempo escaneados.</div>`
            : badgeRows
                .map(
                  ([k, qty, color]) => `
                  <div class="row-card">
                    <span style="color:${color};font-weight:600;">${esc(k)}</span>
                    <span class="cyan-text" style="font-weight:700;">${fmtInt(qty)}</span>
                  </div>`
                )
                .join("")
        }
      </div>
    </div>
  `;

  // Card 4: Addon Scan Health
  const scanCard = `
    <div class="goal-card">
      <div class="info-card-head">
        <h3>4. Estado de Escaneo del Addon</h3>
        <span class="tag ${staleChars.length === 0 ? "ok" : "warn"}">
          ${allEntries.length - staleChars.length}/${allEntries.length} actualizados
        </span>
      </div>
      <div class="muted" style="font-size:12.5px;">
        ${
          staleChars.length === 0
            ? "Todos tus personajes tienen oro, misiones y datos completos sincronizados."
            : `${staleChars.length} personajes tienen 0 g y 0 misiones porque desconectaron antes de actualizar el addon. Entra 5 segundos en ellos y usa /wpt o recarga UI para actualizarlos.`
        }
      </div>
      ${
        staleChars.length > 0
          ? `<div class="table-list mt-8">${staleChars
              .map(([k, v]) => {
                const clsColor = CLASS_COLORS[v.basic?.classFile] || "#e6edf3";
                return `<div class="row-card"><span style="color:${clsColor}">${esc(k)}</span><span class="tag warn">Requiere re-login</span></div>`;
              })
              .join("")}</div>`
          : ""
      }
    </div>
  `;

  $("goalsContainer").innerHTML = mentorsCard + bopCard + badgesCard + scanCard;
}

/* ---------------- Legion Artifacts Master-Detail Showcase ---------------- */

const SHORT_SCOPE_LABEL = {
  class: "Por clase",
  account: "100% Cuenta",
  mixed: "1-3 Clase · 4 Cuenta",
};

async function loadArtifactsData() {
  try {
    const data = await apiJson("/api/artifacts");
    state.artifactsData = data;
    if (!state.selectedArtifactId && toList(data.artifacts).length > 0) {
      state.selectedArtifactId = data.artifacts[0].id;
    }
    renderArtifactsSection();
  } catch (err) {
    const stack = $("artSetsStack");
    if (stack) stack.innerHTML = `<div class="info-card muted">No se pudo cargar el catálogo de artefactos: ${esc(err.message)}</div>`;
  }
}

function getStatusBadgeGlyph(status) {
  if (status === "unlocked") return "✓";
  if (status === "partial") return "◐";
  if (status === "locked") return "✕";
  return "?";
}

function getVisibleArtifacts() {
  const data = state.artifactsData;
  if (!data) return [];
  const arts = toList(data.artifacts);
  const q = state.artSearch.trim().toLowerCase();
  const catFilter = state.artCatFilter;
  const stFilter = state.artStatusFilter;
  const scFilter = state.artScopeFilter;

  const matching = [];
  for (const a of arts) {
    const sets = getVisibleSetsForArtifact(a, catFilter, stFilter, scFilter, q);
    if (sets.length > 0) {
      matching.push({ art: a, sets });
    }
  }
  return matching;
}

function getVisibleSetsForArtifact(a, catFilter, stFilter, scFilter, q) {
  const out = [];
  const artMatchesQuery = q
    ? `${a.name} ${a.className} ${a.specName}`.toLowerCase().includes(q)
    : false;

  for (const s of toList(a.sets)) {
    if (catFilter !== "all" && s.category !== catFilter) continue;
    if (scFilter === "account" && s.scope === "class") continue;
    if (scFilter === "class" && s.scope === "account") continue;

    const tints = toList(s.tints);
    const anyUnlocked = tints.some((t) => t.status === "unlocked");
    const allUnlocked = tints.length > 0 && tints.every((t) => t.status === "unlocked");
    if (stFilter === "unlocked" && !anyUnlocked) continue;
    if (stFilter === "pending" && allUnlocked) continue;

    if (q && !artMatchesQuery) {
      const setHay = `${s.name} ${s.categoryLabel} ${tints.map((t) => t.unlockText).join(" ")}`.toLowerCase();
      if (!setHay.includes(q)) continue;
    }
    out.push(s);
  }
  return out;
}

function renderArtifactsSection() {
  const data = state.artifactsData;
  if (!data) return;

  const userClasses = data.user_classes || {};
  const exact = Boolean(data.has_exact_transmog_scan);

  // Header Progress & Legend Pills
  const globalBadge = $("artGlobalProgressBadge");
  globalBadge.textContent = exact ? `${data.unlocked_tints}/${data.total_tints}` : "Parcial";
  globalBadge.className = `tag ${exact ? "ok" : "warn"}`;

  $("artifactsSummaryText").textContent = exact
    ? `Escaneo en vivo activo (${data.unlocked_tints}/${data.total_tints} tintes) · Torre de Magos omitida`
    : "Progreso por logros de cuenta · Entra 1 vez con /wpt para verificar los 720 tintes exactos";

  const honorLbl = data.honor_level > 0 ? `Honor Nv. ${data.honor_level}` : "Honor sin escanear";
  $("artifactsStatsPills").innerHTML = `
    <span class="tag ${data.bop_done ? "ok" : "warn"}">BoP: ${data.bop_done ? "LISTO" : "Pendiente"}</span>
    <span class="tag ${data.has_mplus ? "ok" : ""}">M+: ${data.has_mplus ? "Logro listo" : "Pendiente"}</span>
    <span class="tag ${data.has_archeo ? "ok" : ""}">Arqueología: ${data.has_archeo ? "LISTO" : "Pendiente"}</span>
    <span class="tag ${data.honor_level >= 10 ? "ok" : ""}">${esc(honorLbl)}</span>
  `;

  // Visible artifacts grouped neatly by Class
  const visible = getVisibleArtifacts();
  const sidebarEl = $("artSidebarList");

  if (visible.length === 0) {
    sidebarEl.innerHTML = `<div class="muted" style="padding:14px;">Sin coincidencias.</div>`;
    $("artHeroTitle").textContent = "Sin resultados";
    $("artHeroSub").textContent = "Prueba limpiando los filtros o el buscador";
    $("artSetsStack").innerHTML = `
      <div class="info-card">
        <div class="muted mb-12">Ningún artefacto o aspecto coincide con ese filtro.</div>
        <button class="btn btn-gold" id="btnResetArtFilters">Limpiar filtros</button>
      </div>`;
    const rst = $("btnResetArtFilters");
    if (rst) {
      rst.addEventListener("click", () => {
        state.artSearch = "";
        state.artCatFilter = "all";
        state.artStatusFilter = "all";
        state.artScopeFilter = "all";
        $("artSearch").value = "";
        $("artStatusFilter").value = "all";
        $("artScopeFilter").value = "all";
        document.querySelectorAll("#artCategoryFilter .seg").forEach((b) => b.classList.toggle("active", b.dataset.cat === "all"));
        renderArtifactsSection();
      });
    }
    return;
  }

  // Keep active selection valid
  let currentEntry = visible.find((x) => x.art.id === state.selectedArtifactId);
  if (!currentEntry) {
    currentEntry = visible[0];
    state.selectedArtifactId = currentEntry.art.id;
  }

  // Group sidebar by classFile in catalog order
  const groups = [];
  const gMap = new Map();
  for (const item of visible) {
    if (!gMap.has(item.art.classFile)) {
      const grp = { classFile: item.art.classFile, className: item.art.className, items: [] };
      gMap.set(item.art.classFile, grp);
      groups.push(grp);
    }
    gMap.get(item.art.classFile).items.push(item);
  }

  sidebarEl.innerHTML = groups
    .map((g) => {
      const color = CLASS_COLORS[g.classFile] || "#e6edf3";
      const myChars = toList(userClasses[g.classFile]);
      const charTag = myChars.length > 0 ? `${myChars[0].name} (${myChars[0].level})` : "Sin PJ";
      const rowsHtml = g.items
        .map(({ art }) => {
          const allSets = toList(art.sets);
          let unlocked = 0;
          let total = 0;
          for (const s of allSets) {
            for (const t of toList(s.tints)) {
              if (!t.isExtraVariant && Number(t.tintIndex) <= 4) {
                total += 1;
                if (t.status === "unlocked") unlocked += 1;
              }
            }
          }
          const isActive = art.id === state.selectedArtifactId ? "active" : "";
          return `
            <button class="art-nav-item ${isActive}" data-artid="${art.id}" style="--cls-color:${color}">
              <div class="art-nav-main">
                <div class="art-nav-spec">${esc(art.specName)}</div>
                <div class="art-nav-weapon">${esc(art.name)}</div>
              </div>
              <span class="tag ${unlocked > 0 ? "ok" : ""}">${unlocked}/${total}</span>
            </button>
          `;
        })
        .join("");

      return `
        <div class="art-class-group" style="--cls-color:${color}">
          <div class="art-class-header">
            <span><span class="art-class-dot"></span>${esc(g.className)}</span>
            <span class="muted" style="text-transform:none;font-weight:600;">${esc(charTag)}</span>
          </div>
          ${rowsHtml}
        </div>
      `;
    })
    .join("");

  sidebarEl.querySelectorAll(".art-nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedArtifactId = Number(btn.dataset.artid);
      renderArtifactsSection();
      $("artShowcase").scrollTop = 0;
    });
  });

  // Render Right Armory Showcase for the Selected Artifact
  renderSelectedArtifactShowcase(currentEntry, visible, userClasses);
}

function renderSelectedArtifactShowcase(entry, visibleList, userClasses) {
  const { art, sets } = entry;
  const clsColor = CLASS_COLORS[art.classFile] || "#58a6ff";
  const clsGlow = hexToRgba(clsColor, 0.24);
  const banner = $("artShowcaseBanner");
  banner.style.setProperty("--cls-color", clsColor);
  banner.style.setProperty("--cls-glow", clsGlow);

  $("artHeroTitle").textContent = art.name;
  $("artHeroSub").textContent = `${art.className} · Especialización ${art.specName}`;

  const myChars = toList(userClasses[art.classFile]);
  $("artHeroOwner").textContent =
    myChars.length > 0
      ? `Tus PJs: ${myChars.slice(0, 3).map((c) => `${c.name} (${c.level})`).join(", ")}`
      : "Sin PJ de esta clase registrado";

  let unlockedCount = 0;
  let totalCount = 0;
  for (const s of toList(art.sets)) {
    for (const t of toList(s.tints)) {
      if (!t.isExtraVariant && Number(t.tintIndex) <= 4) {
        totalCount += 1;
        if (t.status === "unlocked") unlockedCount += 1;
      }
    }
  }
  const cntEl = $("artHeroCount");
  cntEl.textContent = `${unlockedCount} / ${totalCount} aspectos`;
  cntEl.className = `tag ${unlockedCount === totalCount ? "ok" : ""}`;

  // Prev / Next Artifact Buttons
  const idxCur = visibleList.findIndex((x) => x.art.id === art.id);
  $("btnPrevArtifact").disabled = visibleList.length <= 1;
  $("btnNextArtifact").disabled = visibleList.length <= 1;
  $("btnPrevArtifact").onclick = () => {
    const prevIdx = (idxCur - 1 + visibleList.length) % visibleList.length;
    state.selectedArtifactId = visibleList[prevIdx].art.id;
    renderArtifactsSection();
    $("artShowcase").scrollTop = 0;
  };
  $("btnNextArtifact").onclick = () => {
    const nextIdx = (idxCur + 1) % visibleList.length;
    state.selectedArtifactId = visibleList[nextIdx].art.id;
    renderArtifactsSection();
    $("artShowcase").scrollTop = 0;
  };

  // Render the 5 clean set rows
  const stackEl = $("artSetsStack");
  stackEl.style.setProperty("--cls-color", clsColor);
  stackEl.style.setProperty("--cls-glow", clsGlow);

  stackEl.innerHTML = sets
    .map((s) => {
      const tints = toList(s.tints);
      const selKey = `${art.id}:${s.category}`;
      const defaultIdx = Math.max(0, tints.findIndex((t) => t.status !== "unlocked"));
      const selIdx = Math.min(tints.length - 1, state.selectedTints[selKey] ?? defaultIdx);
      const activeTint = tints[selIdx] || tints[0] || {};
      const scopeCls = s.scope === "account" ? "scope-account" : s.scope === "class" ? "scope-class" : "scope-mixed";
      const shortScope = SHORT_SCOPE_LABEL[s.scope] || s.scopeLabel;
      const setUnlocked = tints.filter((t) => !t.isExtraVariant && t.status === "unlocked").length;
      const setTotal = tints.filter((t) => !t.isExtraVariant).length;

      const tintsHtml = tints
        .map((t, idx) => {
          const st = t.status || "unknown";
          const imgSrc = t.imageFile ? `/api/artifact-img?file=${encodeURIComponent(t.imageFile)}` : "";
          const isSel = idx === selIdx ? "selected" : "";
          const footLbl = t.note ? t.note : `Tinte ${t.tintIndex}`;
          return `
            <button class="art-tint-btn st-${st} ${isSel}" data-art="${art.id}" data-cat="${esc(s.category)}" data-idx="${idx}" title="${esc(t.statusLabel || "")} — Click para seleccionar · Doble click o 🔍 para ampliar">
              ${imgSrc ? `<img src="${esc(imgSrc)}" decoding="async" alt="${esc(s.name)}" />` : `<span class="muted">Sin img</span>`}
              <span class="art-tint-badge">${getStatusBadgeGlyph(st)}</span>
              <span class="art-tint-footer">
                <span class="art-tint-swatch" style="background:${esc(t.swatchColor || "#888")}"></span>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(footLbl)}</span>
              </span>
            </button>
          `;
        })
        .join("");

      const activeLbl = activeTint.note ? `${activeTint.note} (Tinte 1)` : `Tinte ${activeTint.tintIndex || 1}`;
      return `
        <div class="art-set-row" data-setkey="${esc(selKey)}">
          <div class="art-set-top">
            <div class="art-set-title-group">
              <span class="art-cat-pill">${esc(s.categoryLabel)}</span>
              <span class="art-set-name">${esc(s.name)}</span>
              <span class="scope-chip ${scopeCls}" title="${esc(s.scopeLabel)}">${esc(shortScope)}</span>
            </div>
            <span class="tag ${setUnlocked === setTotal ? "ok" : ""}">${setUnlocked} / ${setTotal}</span>
          </div>
          <div class="art-tints-strip">${tintsHtml}</div>
          <div class="art-tint-unlock">
            <div>
              <strong>${esc(activeLbl)} (${esc(activeTint.statusLabel || "")}):</strong>
              ${esc(activeTint.unlockText || "Consulta la Sede de Clase.")}
            </div>
            <button class="mini-btn btn-open-zoom" data-art="${art.id}" data-cat="${esc(s.category)}" data-idx="${selIdx}">🔍 Ampliar en HD</button>
          </div>
        </div>
      `;
    })
    .join("");

  // Click card selects tint cleanly (and double click opens HD Lightbox)
  stackEl.querySelectorAll(".art-tint-btn").forEach((btn) => {
    const cat = btn.dataset.cat;
    const idx = Number(btn.dataset.idx);
    const setObj = sets.find((x) => x.category === cat);
    const tint = setObj?.tints?.[idx];
    if (!setObj || !tint) return;

    btn.addEventListener("click", () => {
      state.selectedTints[`${art.id}:${cat}`] = idx;
      const row = btn.closest(".art-set-row");
      if (row) {
        row.querySelectorAll(".art-tint-btn").forEach((b) => b.classList.toggle("selected", b === btn));
        const activeLbl = tint.note ? `${tint.note} (Tinte 1)` : `Tinte ${tint.tintIndex || idx + 1}`;
        const unlockDiv = row.querySelector(".art-tint-unlock > div");
        if (unlockDiv) {
          unlockDiv.innerHTML = `<strong>${esc(activeLbl)} (${esc(tint.statusLabel || "")}):</strong> ${esc(tint.unlockText || "Consulta la Sede de Clase.")}`;
        }
        const zoomBtn = row.querySelector(".btn-open-zoom");
        if (zoomBtn) zoomBtn.dataset.idx = String(idx);
      }
    });

    btn.addEventListener("dblclick", () => {
      openArtifactModal(art.id, cat, idx);
    });
  });

  stackEl.querySelectorAll(".btn-open-zoom").forEach((zBtn) => {
    zBtn.addEventListener("click", () => {
      openArtifactModal(Number(zBtn.dataset.art), zBtn.dataset.cat, Number(zBtn.dataset.idx));
    });
  });
}

function openArtifactModal(artId, cat, idx) {
  const art = toList(state.artifactsData?.artifacts).find((a) => a.id === artId);
  const setObj = toList(art?.sets).find((s) => s.category === cat);
  const tints = toList(setObj?.tints);
  if (!art || !setObj || tints.length === 0) return;

  const safeIdx = Math.max(0, Math.min(tints.length - 1, idx));
  const tint = tints[safeIdx];
  state.modalCtx = { artId, cat, idx: safeIdx };
  state.modalZoomed = false;

  const clsColor = CLASS_COLORS[art.classFile] || "#58a6ff";
  $("artModalStage").style.setProperty("--cls-glow", hexToRgba(clsColor, 0.28));

  const titleSuffix = tint.note ? `${tint.note} (Tinte 1)` : `Tinte ${tint.tintIndex}`;
  $("artModalTitle").textContent = `${art.name} · ${setObj.name}`;
  $("artModalCounter").textContent = `${setObj.categoryLabel} · ${titleSuffix} (${safeIdx + 1} de ${tints.length})`;

  const img = $("artModalImg");
  img.classList.remove("zoomed");
  if (tint.imageFile) {
    img.src = `/api/artifact-img?file=${encodeURIComponent(tint.imageFile)}`;
    img.classList.remove("hidden");
  } else {
    img.removeAttribute("src");
    img.classList.add("hidden");
  }
  $("btnModalZoom").textContent = "🔍 Zoom 1.5×";

  const stCls = tint.status === "unlocked" ? "ok" : "warn";
  $("artModalBadges").innerHTML = `
    <span class="pill" style="color:${clsColor}">${esc(art.className)} · ${esc(art.specName)}</span>
    <span class="pill">${esc(setObj.categoryLabel)}</span>
    <span class="tag ${stCls}">${esc(tint.statusLabel || "")}</span>
  `;

  $("artModalTints").innerHTML = tints
    .map((t, i) => {
      const mSrc = t.imageFile ? `/api/artifact-img?file=${encodeURIComponent(t.imageFile)}` : "";
      return `
        <button class="art-modal-tint-mini st-${t.status || "unknown"} ${i === safeIdx ? "active" : ""}" data-midx="${i}" title="${esc(t.note || `Tinte ${t.tintIndex}`)}">
          ${mSrc ? `<img src="${esc(mSrc)}" alt="" />` : ""}
        </button>
      `;
    })
    .join("");

  $("artModalTints").querySelectorAll(".art-modal-tint-mini").forEach((b) => {
    b.addEventListener("click", () => {
      openArtifactModal(artId, cat, Number(b.dataset.midx));
    });
  });

  $("artModalUnlock").textContent = tint.unlockText || "Consulta la Sede de Clase.";
  $("artModalScope").textContent = setObj.scopeLabel || "";
  $("artifactModal").classList.remove("hidden");
}

function stepModalTint(delta) {
  if (!state.modalCtx) return;
  const { artId, cat, idx } = state.modalCtx;
  const art = toList(state.artifactsData?.artifacts).find((a) => a.id === artId);
  const setObj = toList(art?.sets).find((s) => s.category === cat);
  const tints = toList(setObj?.tints);
  if (tints.length === 0) return;
  const nextIdx = (idx + delta + tints.length) % tints.length;
  openArtifactModal(artId, cat, nextIdx);
}

function closeArtifactModal() {
  state.modalCtx = null;
  state.modalZoomed = false;
  $("artifactModal").classList.add("hidden");
}

/* ---------------- Sync All & Settings Modal ---------------- */

async function startFetchAllMedia() {
  $("btnSyncAll").disabled = true;
  try {
    await apiJson("/api/fetch-all", { method: "POST" });
    showToast("Sincronizando fotos y Armory de todos los personajes...");
    pollSyncStatus(0);
  } catch (err) {
    $("btnSyncAll").disabled = false;
    showToast(`Error iniciando descarga: ${err.message}`, 4500, "err");
  }
}

function pollSyncStatus(errCount = 0) {
  if (state.syncPollTimer) clearTimeout(state.syncPollTimer);
  state.syncPollTimer = setTimeout(async () => {
    try {
      const st = await apiJson("/api/fetch-all-status");
      setStatus(`Sincronizando Fotos y Armory (${st.done}/${st.total}): ${st.current || ""}`);
      if (!st.running) {
        state.syncPollTimer = null;
        $("btnSyncAll").disabled = false;
        state.armoryCache = {};
        showToast(`Sincronizados ${st.ok} de ${st.total} personajes (fotos y Armory).`, 3800, "ok");
        const fresh = await apiJson("/api/data");
        applyServerPayload(fresh);
        return;
      }
      pollSyncStatus(0);
    } catch (_) {
      if (errCount < 3) {
        pollSyncStatus(errCount + 1);
      } else {
        state.syncPollTimer = null;
        $("btnSyncAll").disabled = false;
        setStatus("Error consultando estado de sincronización.");
      }
    }
  }, 900);
}

function openSettingsModal() {
  $("cfgLuaPath").value = state.config.saved_vars_path || $("filePathText").textContent || "";
  $("cfgRegion").value = state.config.region || "eu";
  $("cfgClientId").value = state.config.blizzard_client_id || "";
  $("cfgClientSecret").value = "";
  $("cfgClientSecret").placeholder = state.config.has_secret
    ? "•••••••• (guardado — déjalo vacío para mantenerlo)"
    : "Tu Client Secret";
  $("modalInlineStatus").classList.add("hidden");

  const detEl = $("cfgDetectedList");
  if (state.detectedFiles.length > 0) {
    detEl.innerHTML = `<span class="muted" style="align-self:center;">Detectados:</span>` +
      state.detectedFiles
        .map((fp) => `<button type="button" class="mini-btn cfg-pick-lua" data-path="${esc(fp)}" title="${esc(fp)}">${esc(fp.split("\\").slice(-3, -2)[0] || fp)}</button>`)
        .join("");
    detEl.classList.remove("hidden");
    detEl.querySelectorAll(".cfg-pick-lua").forEach((b) => {
      b.addEventListener("click", () => {
        $("cfgLuaPath").value = b.dataset.path;
      });
    });
  } else {
    detEl.classList.add("hidden");
  }
  $("settingsModal").classList.remove("hidden");
}

function closeSettingsModal() {
  $("settingsModal").classList.add("hidden");
}

/* ---------------- Event Listeners ---------------- */

function bindEvents() {
  // Main Navigation Tabs
  document.querySelectorAll(".nav-pill").forEach((btn) => {
    btn.addEventListener("click", () => switchMainTab(btn.dataset.tab));
  });

  // Character Subtabs
  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sub = btn.dataset.sub;
      document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".subpanel").forEach((panel) => {
        panel.classList.toggle("active", panel.id === `sub-${sub}`);
      });
    });
  });

  // Filters & Sorting
  $("charSearch").addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderCharList();
  });

  document.querySelectorAll("#factionFilter .seg").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.factionFilter = btn.dataset.faction;
      document.querySelectorAll("#factionFilter .seg").forEach((b) => b.classList.toggle("active", b === btn));
      renderCharList();
    });
  });

  $("charSort").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    renderCharList();
  });

  $("repSearch").addEventListener("input", (e) => {
    state.repQuery = e.target.value;
    const cdata = (state.db.characters || {})[state.selectedKey];
    if (cdata) renderSubReps(cdata);
  });

  $("globalBankSearch").addEventListener("input", (e) => {
    state.globalBankQuery = e.target.value;
    renderGlobalBank();
  });

  $("globalBankOwner").addEventListener("change", (e) => {
    state.globalBankOwner = e.target.value;
    renderGlobalBank();
  });

  $("globalBankSort").addEventListener("change", (e) => {
    state.globalBankSort = e.target.value;
    renderGlobalBank();
  });

  const refreshTokenAction = async () => {
    if (state.tokenRefreshing) return;
    state.tokenRefreshing = true;
    $("kpiTokenSub").textContent = "Actualizando...";
    try {
      const m = await apiJson("/api/market/refresh", { method: "POST", body: JSON.stringify({ kind: "token" }) });
      state.market = m;
      renderGlobalBank();
      if (m.error) {
        showToast(m.error, 4500, "err");
      } else {
        showToast(
          m.tokenGold > 0 ? `Ficha WoW actualizada: ${fmtGold(m.tokenGold)}` : "Configura tu API Blizzard para ver la Ficha.",
          3000,
          m.tokenGold > 0 ? "ok" : "err"
        );
      }
    } catch (err) {
      showToast(err.message, 4000, "err");
    } finally {
      state.tokenRefreshing = false;
      renderKpis();
    }
  };

  $("kpiTokenCard").addEventListener("click", refreshTokenAction);
  $("kpiTokenCard").addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      refreshTokenAction();
    }
  });

  $("btnRefreshAh").addEventListener("click", async () => {
    $("btnRefreshAh").disabled = true;
    $("btnRefreshAh").textContent = "Descargando subasta...";
    try {
      const m = await apiJson("/api/market/refresh", { method: "POST", body: JSON.stringify({ kind: "all" }) });
      state.market = m;
      renderKpis();
      renderGlobalBank();
      const selC = (state.db.characters || {})[state.selectedKey];
      if (selC) renderSubBank(selC);
      if (m.error) {
        showToast(m.error, 5000, "err");
      } else {
        showToast(`Subasta actualizada (${fmtInt(m.commoditiesCount)} commodities + ${m.realmsTracked} reinos).`, 3500, "ok");
      }
    } catch (err) {
      showToast(`Error actualizando subasta: ${err.message}`, 4500, "err");
    } finally {
      $("btnRefreshAh").disabled = false;
      $("btnRefreshAh").textContent = "↻ Actualizar Subasta (AH)";
    }
  });

  $("btnSyncCharArmory").addEventListener("click", () => {
    const cdata = (state.db.characters || {})[state.selectedKey];
    if (!cdata) return;
    const b = cdata.basic || {};
    loadCharacterArmory(state.selectedKey, b.realm || "", b.name || "", true);
  });

  // Stage Controls
  $("btnToggleView").addEventListener("click", () => {
    state.viewMode = state.viewMode === "render" ? "avatar" : "render";
    const cdata = (state.db.characters || {})[state.selectedKey];
    const info = state.mediaCache[state.selectedKey];
    if (cdata && info) {
      const b = cdata.basic || {};
      applyHeroMediaVisual(state.selectedKey, info, b.name || state.selectedKey, CLASS_COLORS[b.classFile] || "#58a6ff");
    }
  });

  $("btnRefreshPhoto").addEventListener("click", () => {
    const cdata = (state.db.characters || {})[state.selectedKey];
    if (!cdata) return;
    const b = cdata.basic || {};
    loadCharacterMedia(state.selectedKey, b.realm || "", b.name || "", CLASS_COLORS[b.classFile] || "#58a6ff", true);
  });

  // Header Actions
  $("btnReload").addEventListener("click", async () => {
    $("btnReload").disabled = true;
    setStatus("Recargando archivo SavedVariables...");
    try {
      const data = await apiJson("/api/reload", { method: "POST" });
      applyServerPayload(data);
      showToast("Datos recargados desde el juego.", 3000, "ok");
    } catch (err) {
      showToast(`Error al recargar: ${err.message}`, 4500, "err");
    } finally {
      $("btnReload").disabled = false;
    }
  });

  // Artifacts Filters & Lightbox
  document.querySelectorAll("#artCategoryFilter .seg").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.artCatFilter = btn.dataset.cat;
      document.querySelectorAll("#artCategoryFilter .seg").forEach((b) => b.classList.toggle("active", b === btn));
      renderArtifactsSection();
    });
  });

  $("artStatusFilter").addEventListener("change", (e) => {
    state.artStatusFilter = e.target.value;
    renderArtifactsSection();
  });

  $("artScopeFilter").addEventListener("change", (e) => {
    state.artScopeFilter = e.target.value;
    renderArtifactsSection();
  });

  $("artSearch").addEventListener("input", (e) => {
    state.artSearch = e.target.value;
    renderArtifactsSection();
  });

  $("btnCloseArtModal").addEventListener("click", closeArtifactModal);
  $("artifactModal").addEventListener("click", (e) => {
    if (e.target.id === "artifactModal") closeArtifactModal();
  });
  $("btnModalPrevTint").addEventListener("click", () => stepModalTint(-1));
  $("btnModalNextTint").addEventListener("click", () => stepModalTint(1));
  const toggleZoom = () => {
    state.modalZoomed = !state.modalZoomed;
    $("artModalImg").classList.toggle("zoomed", state.modalZoomed);
    $("btnModalZoom").textContent = state.modalZoomed ? "🔍 Ajustar 1×" : "🔍 Zoom 1.5×";
  };
  $("btnModalZoom").addEventListener("click", toggleZoom);
  $("artModalImg").addEventListener("click", toggleZoom);

  // Global keyboard shortcuts (Escape, Arrows, Space zoom)
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!$("artifactModal").classList.contains("hidden")) {
        closeArtifactModal();
        return;
      }
      if (!$("settingsModal").classList.contains("hidden")) {
        closeSettingsModal();
        return;
      }
    }
    if (!$("artifactModal").classList.contains("hidden")) {
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepModalTint(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        stepModalTint(1);
      } else if (e.key === " ") {
        e.preventDefault();
        toggleZoom();
      }
    }
  });

  $("btnSyncAll").addEventListener("click", startFetchAllMedia);
  $("btnSettings").addEventListener("click", openSettingsModal);

  // Modal Controls
  $("btnCloseModal").addEventListener("click", closeSettingsModal);
  $("btnCancelSettings").addEventListener("click", closeSettingsModal);
  $("settingsModal").addEventListener("click", (e) => {
    if (e.target.id === "settingsModal") closeSettingsModal();
  });

  $("btnAutoDetect").addEventListener("click", async () => {
    $("btnAutoDetect").disabled = true;
    try {
      const res = await apiJson("/api/autodetect", { method: "POST" });
      if (res.path) {
        $("cfgLuaPath").value = res.path;
        showModalAlert(`Detectado: ${res.path}`, true);
      } else {
        showModalAlert("No se detectó WoWProgressTracker.lua automáticamente.", false);
      }
    } catch (err) {
      showModalAlert(err.message, false);
    } finally {
      $("btnAutoDetect").disabled = false;
    }
  });

  $("btnBrowseLua").addEventListener("click", async () => {
    $("btnBrowseLua").disabled = true;
    try {
      const res = await apiJson("/api/browse-lua", { method: "POST" });
      if (res.path) $("cfgLuaPath").value = res.path;
    } catch (err) {
      showModalAlert(`No se pudo abrir el selector: ${err.message}`, false);
    } finally {
      $("btnBrowseLua").disabled = false;
    }
  });

  $("btnTestApi").addEventListener("click", async () => {
    $("btnTestApi").disabled = true;
    $("btnTestApi").textContent = "Probando...";
    try {
      const res = await apiJson("/api/test-api", {
        method: "POST",
        body: JSON.stringify({
          region: $("cfgRegion").value,
          blizzard_client_id: $("cfgClientId").value.trim(),
          blizzard_client_secret: $("cfgClientSecret").value.trim(),
        }),
      });
      showModalAlert(res.message, res.ok);
      showToast(res.message, res.ok ? 3500 : 5000, res.ok ? "ok" : "err");
    } catch (err) {
      showModalAlert(`Error probando API: ${err.message}`, false);
    } finally {
      $("btnTestApi").disabled = false;
      $("btnTestApi").textContent = "Probar API Blizzard";
    }
  });

  $("btnSaveSettings").addEventListener("click", async () => {
    $("btnSaveSettings").disabled = true;
    $("btnSaveSettings").textContent = "Guardando...";
    try {
      const data = await apiJson("/api/config", {
        method: "POST",
        body: JSON.stringify({
          saved_vars_path: $("cfgLuaPath").value.trim(),
          region: $("cfgRegion").value,
          blizzard_client_id: $("cfgClientId").value.trim(),
          blizzard_client_secret: $("cfgClientSecret").value.trim(),
        }),
      });
      closeSettingsModal();
      state.armoryCache = {};
      for (const [mk, mv] of Object.entries(state.mediaCache)) {
        if (mv && !mv.has_render && !mv.has_avatar) delete state.mediaCache[mk];
      }
      applyServerPayload(data);
      showToast("Configuración guardada y datos recargados.", 3500, "ok");
    } catch (err) {
      showModalAlert(`Error guardando: ${err.message}`, false);
    } finally {
      $("btnSaveSettings").disabled = false;
      $("btnSaveSettings").textContent = "Guardar y recargar";
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  loadInitialData();
});
