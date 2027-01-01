// What fresh agents found in the demo's pull requests.
import type { Finding, Pull, Review } from "../api";

const picture = (body: string) => `data:image/svg+xml,${encodeURIComponent(body)}`;
/** A phone's screen whose last button is cut off. */
const CUT = picture(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 176 208" width="352" height="416" font-family="sans-serif"><rect width="176" height="208" fill="#e6ebe8"/><text x="14" y="30" font-size="16" font-weight="700" fill="#14211f">Retries</text>${[
    ["First wait", "2 seconds"],
    ["At most", "10 minutes"],
  ]
    .map(
      ([a, b], i) =>
        `<rect x="12" y="${44 + i * 62}" width="152" height="52" rx="8" fill="#fafcfa"/><text x="22" y="${66 + i * 62}" font-size="12" fill="#14211f">${a}</text><text x="22" y="${84 + i * 62}" font-size="12" fill="#51615d">${b}</text>`,
    )
    .join(
      "",
    )}<rect x="12" y="186" width="152" height="40" rx="6" fill="#143a34"/><text x="88" y="206" text-anchor="middle" font-size="12" font-weight="600" fill="#f3f8f5">Save</text></svg>`,
);

/** One of each kind, as they stand in the end. */
export const reviewed = (): Finding[] => [
  {
    kind: "use",
    severity: "note",
    state: "left",
    text: "The next try is said in seconds, also when it is minutes away.",
    how: "Refused six times in a row.",
    why: "a change that words all times alike is on its way.",
  },
  {
    kind: "design",
    severity: "must",
    state: "fixed",
    text: "The Save button is cut off on an iPhone, and nothing says that there is more below.",
    how: "Retries, on a phone, by day. Before the fix.",
    picture: CUT,
  },
  {
    kind: "bug",
    severity: "must",
    state: "fixed",
    text: "A queue that refuses once is asked twice as often from then on.",
    file: "src/queue/backoff.rs",
    line: 31,
    how: "It answers 429 one time, then works. A test holds it now.",
  },
  {
    kind: "test",
    severity: "should",
    state: "fixed",
    text: "No test fails when the longest wait is left out.",
    file: "tests/backoff.rs",
  },
];

/** What is the owner's to decide. */
export const undecided = (): Finding[] => [
  {
    kind: "security",
    severity: "must",
    state: "open",
    text: "A shop with no zone set gets every order, also those of others.",
    file: "src/export.ts",
    line: 40,
    how: "Export with an empty zone.",
    why: "should it refuse, or take the zone of the server? That is yours to say.",
  },
  { kind: "docs", severity: "note", state: "fixed", text: "The guide still says that exports are in UTC.", file: "docs/export.md" },
];

export function said(p: Pull, says: Partial<Review>, findings: Finding[]): Review {
  return {
    is: findings.some((f) => f.state === "open") ? "open" : "done",
    commit: p.commit,
    current: true,
    agents: 2,
    agent: "Claude Code",
    did: "read the code, used it in 6 ways",
    summary: "",
    findings,
    at: p.updated,
    url: `${p.url}#review`,
    ...says,
  };
}
