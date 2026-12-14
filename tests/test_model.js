const assert = require("assert");
const path = require("path");
const Model = require(path.join(__dirname, "..", "Model.js"));

// 1. Markup neutralization for shared tooltip / text sinks
const dirty = '<img src="https://example.invalid/tracker">PMGC <script>evil</script>\x00';
const clean = Model.sanitizePlain(dirty, 80);
assert.strictEqual(clean.includes("<"), false);
assert.strictEqual(clean.includes(">"), false);
assert.strictEqual(clean.includes("\x00"), false);
assert.strictEqual(clean, "PMGC evil");
assert.strictEqual(Model.sanitizePlain("Team <img src=x", 40), "Team img src=x");

// 2. Slug validation
assert.strictEqual(Model.isValidWikiPage("PUBG_Mobile_Global_Championship/2026"), true);
assert.strictEqual(Model.isValidWikiPage("../etc/passwd"), false);
assert.strictEqual(Model.isValidWikiPage("/abs/path"), false);
assert.strictEqual(Model.isValidWikiPage("Bad?query=1"), false);

// 3. Follow/star state helpers
const parsedFollows = Model.parseFollowsFile('["PMGC/2026","../bad","PMGC/2026","GPA/2026"]');
assert.deepStrictEqual(parsedFollows, ["PMGC/2026", "GPA/2026"]);
assert.strictEqual(Model.isFollowed(parsedFollows, "GPA/2026"), true);
assert.strictEqual(Model.isFollowed(parsedFollows, "OTHER/2026"), false);

const afterUnfollow = Model.toggleFollowPage(parsedFollows, "GPA/2026");
assert.deepStrictEqual(afterUnfollow, ["PMGC/2026"]);
const afterFollow = Model.toggleFollowPage(afterUnfollow, "IESF/2026");
assert.deepStrictEqual(afterFollow, ["PMGC/2026", "IESF/2026"]);

// 4. Tournament filtering, sorting (starred first), and followed-ongoing count
const sample = [
  { phase: "completed", game: "pubgm", tier: "S", page: "PMGC/2026", name: "PMGC 2026", prize: "$3M", date: "Dec" },
  { phase: "ongoing", game: "bgmi", tier: "B", page: "GPA/2026", name: "GPA BGMI", prize: "$30k", date: "Dec 14" },
  { phase: "upcoming", game: "pubgm", tier: "B", page: "IESF/2026", name: "IESF WEC", prize: "$120k", date: "Dec 17" },
  { phase: "completed", game: "pubgm", tier: "C", page: "RS/2026", name: "Rising Star", prize: "", date: "Dec" },
];

const allFollowedPmgc = Model.filterTournaments(sample, "all", "All Tiers", true, ["PMGC/2026"]);
assert.strictEqual(allFollowedPmgc.length, 4);
assert.strictEqual(allFollowedPmgc[0].page, "PMGC/2026"); // starred appears first

const onlyFollowed = Model.filterTournaments(sample, "followed", "All Tiers", true, ["PMGC/2026", "GPA/2026"]);
assert.strictEqual(onlyFollowed.length, 2);

assert.strictEqual(Model.countFollowedOngoing(sample, ["PMGC/2026"]), 0);
assert.strictEqual(Model.countFollowedOngoing(sample, ["GPA/2026"]), 1);

const sOnly = Model.filterTournaments(sample, "all", "S-Tier Only", true, []);
assert.strictEqual(sOnly.length, 1);
assert.strictEqual(sOnly[0].page, "PMGC/2026");

const noBgmi = Model.filterTournaments(sample, "all", "All Tiers", false, []);
assert.strictEqual(noBgmi.some((t) => t.game === "bgmi"), false);

// 5. Stage selection & row bounding
const stages = [
  { name: "Group", rows: [{ team: "TBD", total: 0 }] },
  { name: "Finals", rows: [{ rank: 1, team: "Dplus", total: 172, status: "up" }] },
  { name: "Extra", rows: [{ rank: 1, team: "TBD", total: 0 }] },
];
assert.strictEqual(Model.pickDefaultStageIndex(stages), 1);

const manyRows = Array.from({ length: 40 }, (_, i) => ({
  rank: i + 1,
  team: `<img src=x>Team ${i}`,
  total: 100 - i,
  status: "up",
}));
const bounded = Model.sanitizeStageRows(manyRows, 16);
assert.strictEqual(bounded.length, 16);
assert.strictEqual(bounded[0].team, "Team 0");

// 6. Dropdown option builders (star prefix, no noisy [LIVE] tag)
const tOpts = Model.buildTournamentOptions(
  [
    { phase: "ongoing", tier: "B", page: "GPA/2026", name: "<img src=x>GPA BGMI", prize: "$30k" },
    { phase: "completed", tier: "S", page: "PMGC/2026", name: "PMGC 2026", prize: "$3M" },
  ],
  ["GPA/2026"]
);
assert.strictEqual(tOpts.length, 2);
assert.strictEqual(tOpts[0].label, "★ B Live · GPA BGMI ($30k)");
assert.strictEqual(tOpts[1].label, "S · PMGC 2026 ($3M)");

const sOpts = Model.buildStageOptions([
  { name: "Grand Finals - Standings Overview" },
  { name: "" },
]);
assert.strictEqual(sOpts[0].label, "Grand Finals");
assert.strictEqual(sOpts[1].label, "Stage 2");

// 7. Icon URL validation & theme-aware selection
const validDark = "https://liquipedia.net/commons/images/thumb/2/23/Dplus_darkmode.png/100px-Dplus_darkmode.png";
const validLight = "https://liquipedia.net/commons/images/thumb/b/ba/Dplus_lightmode.png/100px-Dplus_lightmode.png";
assert.strictEqual(Model.isValidIconUrl(validDark), true);
assert.strictEqual(Model.isValidIconUrl("https://example.invalid/tracker.png"), false);
assert.strictEqual(Model.isValidIconUrl("https://liquipedia.net/commons/images/evil.svg"), false);

assert.strictEqual(Model.pickIconUrl({ iconDark: validDark, iconLight: validLight }, true), validDark);
assert.strictEqual(Model.pickIconUrl({ iconDark: validDark, iconLight: validLight }, false), validLight);

const parts = Model.sanitizeParticipants([
  {
    team: "<img src=x>Team SouL",
    wikiPage: "Team_SouL",
    qualifier: "Invited",
    icon: validDark,
    roster: [
      { name: "<img src=x>Manya", flag: validLight, country: "India", group: "main", role: "Player" },
      { name: "Neyoo", flag: validLight, country: "India", group: "staff", role: "Coach" },
    ],
  },
  { team: "TBD", icon: validDark },
], 48);
assert.strictEqual(parts.length, 1);
assert.strictEqual(parts[0].team, "Team SouL");
assert.strictEqual(parts[0].wikiPage, "Team_SouL");
assert.strictEqual(parts[0].roster.length, 2);
assert.strictEqual(parts[0].roster[0].name, "Manya");
assert.strictEqual(Model.findByTeamName(parts, "team soul").qualifier, "Invited");

console.log("Model.js tests passed");
