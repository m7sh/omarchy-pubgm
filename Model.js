var TIER_RANK = { "S": 0, "A": 1, "B": 2, "C": 3, "D": 4 }
var PHASE_RANK = { "ongoing": 0, "upcoming": 1, "completed": 2 }
var SLUG_RE = /^[A-Za-z0-9_./%()-]{1,180}$/
var ICON_URL_RE = /^https:\/\/liquipedia\.net\/commons\/images\/[A-Za-z0-9_./%()-]{1,220}\.(?:png|jpe?g|webp)$/i
var MAX_FOLLOWED = 20

function isValidIconUrl(url) {
  var s = String(url || "").replace(/^\s+|\s+$/g, "")
  if (!s || s.indexOf("..") !== -1 || s.indexOf("?") !== -1 || s.indexOf("#") !== -1) return false
  return ICON_URL_RE.test(s)
}

function pickIconUrl(item, isDarkBg) {
  if (!item || typeof item !== "object") return ""
  var order = isDarkBg
    ? [item.iconDark, item.icon, item.iconLight]
    : [item.iconLight, item.icon, item.iconDark]
  for (var i = 0; i < order.length; ++i) {
    if (isValidIconUrl(order[i])) return String(order[i])
  }
  return ""
}

function sanitizePlain(value, maxLen) {
  if (value === undefined || value === null) return ""
  var s = String(value)
  s = s.replace(/<[^>]*>/g, "")
  s = s.replace(/[\x00-\x1f\x7f<>]/g, "")
  s = s.replace(/\s+/g, " ").replace(/^\s+|\s+$/g, "")
  var limit = maxLen > 0 ? maxLen : 120
  if (s.length > limit) s = s.slice(0, limit - 1).replace(/\s+$/, "") + "…"
  return s
}

function isValidWikiPage(page) {
  var s = String(page || "").replace(/^\s+|\s+$/g, "")
  if (!s || s.charAt(0) === "/" || s.indexOf("..") !== -1) return false
  return SLUG_RE.test(s)
}

function parseFollowsFile(raw) {
  try {
    var data = JSON.parse(String(raw || "[]"))
    if (!Array.isArray(data)) return []
    var seen = {}
    var out = []
    for (var i = 0; i < data.length && out.length < MAX_FOLLOWED; ++i) {
      var slug = String(data[i] || "").replace(/^\s+|\s+$/g, "")
      if (!isValidWikiPage(slug) || seen[slug]) continue
      seen[slug] = true
      out.push(slug)
    }
    return out
  } catch (e) {
    return []
  }
}

function isFollowed(followedList, page) {
  var arr = Array.isArray(followedList) ? followedList : []
  var target = String(page || "")
  for (var i = 0; i < arr.length; ++i) {
    if (arr[i] === target) return true
  }
  return false
}

function toggleFollowPage(followedList, page) {
  if (!isValidWikiPage(page)) return Array.isArray(followedList) ? followedList.slice() : []
  var arr = Array.isArray(followedList) ? followedList : []
  var out = []
  var removed = false
  for (var i = 0; i < arr.length; ++i) {
    if (arr[i] === page) {
      removed = true
    } else if (isValidWikiPage(arr[i]) && out.length < MAX_FOLLOWED) {
      out.push(arr[i])
    }
  }
  if (!removed && out.length < MAX_FOLLOWED) {
    out.push(page)
  }
  return out
}

function tierRank(tier) {
  var key = String(tier || "").toUpperCase()
  return TIER_RANK.hasOwnProperty(key) ? TIER_RANK[key] : 9
}

function passesTierFilter(tier, minTierSetting) {
  var r = tierRank(tier)
  var mode = String(minTierSetting || "All Tiers")
  if (mode === "S-Tier Only") return r === 0
  if (mode === "A-Tier & Above") return r <= 1
  if (mode === "B-Tier & Above") return r <= 2
  return true
}

function filterTournaments(list, phaseFilter, minTierSetting, includeBgmi, followedList) {
  var items = Array.isArray(list) ? list : []
  var phase = String(phaseFilter || "all")
  var allowBgmi = includeBgmi !== false
  var out = []
  for (var i = 0; i < items.length && out.length < 30; ++i) {
    var t = items[i]
    if (!t || !isValidWikiPage(t.page)) continue
    if (!allowBgmi && String(t.game || "").toLowerCase() === "bgmi") continue
    if (!passesTierFilter(t.tier, minTierSetting)) continue
    if (phase === "followed") {
      if (!isFollowed(followedList, t.page)) continue
    } else if (phase !== "all" && String(t.phase || "") !== phase) {
      continue
    }
    out.push({
      phase: sanitizePlain(t.phase, 16),
      game: sanitizePlain(t.game, 16).toLowerCase(),
      tier: sanitizePlain(t.tier, 2).toUpperCase(),
      page: String(t.page),
      name: sanitizePlain(t.name, 80),
      prize: sanitizePlain(t.prize, 32),
      date: sanitizePlain(t.date, 32)
    })
  }
  out.sort(function(a, b) {
    var fa = isFollowed(followedList, a.page) ? 0 : 1
    var fb = isFollowed(followedList, b.page) ? 0 : 1
    if (fa !== fb) return fa - fb
    var pa = PHASE_RANK.hasOwnProperty(a.phase) ? PHASE_RANK[a.phase] : 9
    var pb = PHASE_RANK.hasOwnProperty(b.phase) ? PHASE_RANK[b.phase] : 9
    if (pa !== pb) return pa - pb
    return tierRank(a.tier) - tierRank(b.tier)
  })
  return out
}

function countOngoing(list) {
  var items = Array.isArray(list) ? list : []
  var n = 0
  for (var i = 0; i < items.length; ++i) {
    if (items[i] && items[i].phase === "ongoing") n++
  }
  return n
}

function countFollowedOngoing(list, followedList) {
  var items = Array.isArray(list) ? list : []
  var n = 0
  for (var i = 0; i < items.length; ++i) {
    if (items[i] && items[i].phase === "ongoing" && isFollowed(followedList, items[i].page)) n++
  }
  return n
}

function pickDefaultTournamentPage(list, followedList) {
  var items = Array.isArray(list) ? list : []
  for (var f = 0; f < items.length; ++f) {
    if (items[f] && items[f].phase === "ongoing" && isFollowed(followedList, items[f].page)) return items[f].page
  }
  for (var i = 0; i < items.length; ++i) {
    if (items[i] && items[i].phase === "ongoing") return items[i].page
  }
  for (var j = 0; j < items.length; ++j) {
    if (items[j] && items[j].phase === "completed") return items[j].page
  }
  return items.length > 0 ? items[0].page : ""
}

function pickDefaultStageIndex(stages, fallbackIndex) {
  var arr = Array.isArray(stages) ? stages : []
  if (arr.length === 0) return 0
  if (typeof fallbackIndex === "number" && fallbackIndex >= 0 && fallbackIndex < arr.length) {
    return fallbackIndex
  }
  for (var i = arr.length - 1; i >= 0; --i) {
    var rows = arr[i] && Array.isArray(arr[i].rows) ? arr[i].rows : []
    for (var r = 0; r < rows.length; ++r) {
      if (rows[r] && rows[r].team !== "TBD" && typeof rows[r].total === "number" && rows[r].total > 0) {
        return i
      }
    }
  }
  return arr.length - 1
}

function sanitizeStageRows(rows, maxRows) {
  var arr = Array.isArray(rows) ? rows : []
  var cap = Math.max(1, Math.min(32, parseInt(maxRows, 10) || 16))
  var out = []
  for (var i = 0; i < arr.length && out.length < cap; ++i) {
    var row = arr[i]
    if (!row || typeof row !== "object") continue
    out.push({
      rank: typeof row.rank === "number" ? row.rank : (i + 1),
      team: sanitizePlain(row.team || "TBD", 48) || "TBD",
      tag: sanitizePlain(row.tag || "", 12),
      icon: isValidIconUrl(row.icon) ? String(row.icon) : "",
      iconDark: isValidIconUrl(row.iconDark) ? String(row.iconDark) : "",
      iconLight: isValidIconUrl(row.iconLight) ? String(row.iconLight) : "",
      total: typeof row.total === "number" ? row.total : null,
      matches: typeof row.matches === "number" ? row.matches : null,
      wwcd: typeof row.wwcd === "number" ? row.wwcd : null,
      place: typeof row.place === "number" ? row.place : null,
      elim: typeof row.elim === "number" ? row.elim : null,
      status: (row.status === "up" || row.status === "stay" || row.status === "down") ? row.status : ""
    })
  }
  return out
}

function sanitizeRoster(roster) {
  var arr = Array.isArray(roster) ? roster : []
  var out = []
  for (var i = 0; i < arr.length && out.length < 10; ++i) {
    var m = arr[i]
    if (!m || typeof m !== "object") continue
    var name = sanitizePlain(m.name || "", 32)
    if (!name) continue
    out.push({
      name: name,
      flag: isValidIconUrl(m.flag) ? String(m.flag) : "",
      country: sanitizePlain(m.country || "", 32),
      group: (m.group === "sub" || m.group === "staff") ? m.group : "main",
      role: sanitizePlain(m.role || "Player", 24) || "Player"
    })
  }
  return out
}

function sanitizeParticipants(participants, maxRows) {
  var arr = Array.isArray(participants) ? participants : []
  var cap = Math.max(1, Math.min(48, parseInt(maxRows, 10) || 48))
  var out = []
  for (var i = 0; i < arr.length && out.length < cap; ++i) {
    var p = arr[i]
    if (!p || typeof p !== "object") continue
    var name = sanitizePlain(p.team || "", 48)
    if (!name || name.toUpperCase() === "TBD") continue
    out.push({
      team: name,
      wikiPage: isValidWikiPage(p.wikiPage) ? String(p.wikiPage) : "",
      qualifier: sanitizePlain(p.qualifier || "", 48),
      icon: isValidIconUrl(p.icon) ? String(p.icon) : "",
      iconDark: isValidIconUrl(p.iconDark) ? String(p.iconDark) : "",
      iconLight: isValidIconUrl(p.iconLight) ? String(p.iconLight) : "",
      roster: sanitizeRoster(p.roster)
    })
  }
  return out
}

function findByTeamName(list, teamName) {
  var arr = Array.isArray(list) ? list : []
  var target = String(teamName || "").toLowerCase()
  if (!target) return null
  for (var i = 0; i < arr.length; ++i) {
    if (arr[i] && String(arr[i].team || "").toLowerCase() === target) return arr[i]
  }
  return null
}

function hasScoredRows(rows) {
  var arr = Array.isArray(rows) ? rows : []
  for (var i = 0; i < arr.length; ++i) {
    var r = arr[i]
    if (r && r.team !== "TBD" && typeof r.total === "number" && r.total > 0) return true
  }
  return false
}

function formatStat(val, fmt) {
  if (val === undefined || val === null || val === "") return "-"
  if (typeof fmt === "function") return String(fmt(val, 0))
  return String(val)
}

function updatedAgeMinutes(fetchedAtSec, nowMs) {
  var ts = Number(fetchedAtSec)
  if (!isFinite(ts) || ts <= 0) return -1
  var diffSec = Math.max(0, Math.floor((nowMs / 1000) - ts))
  return Math.floor(diffSec / 60)
}

function tournamentOptionLabel(t, followedList) {
  if (!t) return ""
  var prefixParts = []
  if (isFollowed(followedList, t.page)) prefixParts.push("★")
  if (t.tier) prefixParts.push(t.tier)
  if (t.phase === "ongoing") prefixParts.push("Live")
  var prefix = prefixParts.length > 0 ? (prefixParts.join(" ") + " · ") : ""
  var suffix = t.prize ? (" (" + t.prize + ")") : ""
  return sanitizePlain(prefix + t.name + suffix, 72)
}

function stageOptionLabel(stage, index) {
  if (!stage || !stage.name) return "Stage " + (index + 1)
  return sanitizePlain(String(stage.name).replace(/\s*-\s*Standings Overview$/i, ""), 42)
}

function buildTournamentOptions(list, followedList) {
  var items = Array.isArray(list) ? list : []
  var out = []
  for (var i = 0; i < items.length; ++i) {
    if (!items[i] || !items[i].page) continue
    out.push({
      value: String(items[i].page),
      label: tournamentOptionLabel(items[i], followedList)
    })
  }
  return out
}

function buildStageOptions(stages) {
  var arr = Array.isArray(stages) ? stages : []
  var out = []
  for (var i = 0; i < arr.length; ++i) {
    out.push({
      value: String(i),
      label: stageOptionLabel(arr[i], i)
    })
  }
  return out
}

if (typeof module !== "undefined") {
  module.exports = {
    sanitizePlain: sanitizePlain,
    isValidWikiPage: isValidWikiPage,
    isValidIconUrl: isValidIconUrl,
    pickIconUrl: pickIconUrl,
    parseFollowsFile: parseFollowsFile,
    isFollowed: isFollowed,
    toggleFollowPage: toggleFollowPage,
    tierRank: tierRank,
    passesTierFilter: passesTierFilter,
    filterTournaments: filterTournaments,
    countOngoing: countOngoing,
    countFollowedOngoing: countFollowedOngoing,
    pickDefaultTournamentPage: pickDefaultTournamentPage,
    pickDefaultStageIndex: pickDefaultStageIndex,
    sanitizeStageRows: sanitizeStageRows,
    sanitizeRoster: sanitizeRoster,
    sanitizeParticipants: sanitizeParticipants,
    findByTeamName: findByTeamName,
    hasScoredRows: hasScoredRows,
    formatStat: formatStat,
    updatedAgeMinutes: updatedAgeMinutes,
    tournamentOptionLabel: tournamentOptionLabel,
    stageOptionLabel: stageOptionLabel,
    buildTournamentOptions: buildTournamentOptions,
    buildStageOptions: buildStageOptions
  }
}
