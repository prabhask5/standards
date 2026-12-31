import type { Finding, Prefs, Pull, Review } from "../api";
import { Link } from "../router";
import { Act, short, Status, Time } from "../ui";

/** How many findings are open, as a lamp says it. */
export const openOnes = (n = 1) => (n > 1 ? `${n} findings are open` : undefined);

/** How a pull request stands: whether it can merge, and what its review says of that. */
export function Stands({ p, all }: { p: Pull; all?: boolean }) {
  const held = p.merge === "review" || p.merge === "finding";
  return (
    <>
      <Status of={p.merge} text={p.merge === "finding" ? openOnes(p.findings) : undefined} />
      {!held && p.review === "due" && <Status of="due" />}
      {!held && p.review === "open" && <Status of="finding" text={openOnes(p.findings)} />}
      {all && p.review === "reviewed" && <Status of="reviewed" />}
    </>
  );
}

/** What the owner alone can do: merge it as it is. */
export function MergeUnreviewed({ p, again }: { p: Pull; again: (now: Pull) => void }) {
  const n = p.findings ?? 1;
  const open = p.merge === "finding";
  return (
    <Act
      path={`pulls/${p.repo}/${p.number}/merge-unreviewed`}
      body={{ commit: p.commit }}
      doing="Merging…"
      done={`Merged ${short(p.repo)} #${p.number}.`}
      after={again}
      ask={
        open
          ? `CI passed, but ${n > 1 ? "what is open is" : "the finding is"} not mended. The merge is written into the log.`
          : "CI passed, but no fresh agent has read it as it is now. The merge is written into the log."
      }
    >
      {open ? `Merge with ${n} ${n > 1 ? "findings" : "finding"} open` : "Merge without a review"}
    </Act>
  );
}

const KIND: Record<string, string> = {
  bug: "Bug",
  test: "Missing test",
  security: "Security",
  use: "Found by using it",
  design: "Design",
  docs: "Documents",
};
const STATE: Record<Finding["state"], [string, string]> = {
  open: ["finding", "Open"],
  left: ["left", "Left as is"],
  fixed: ["fixed", "Fixed"],
};

function Found({ f }: { f: Finding }) {
  const [lamp, word] = STATE[f.state];
  return (
    <li class="finding">
      <div>
        <Status of={lamp} text={word} />
        {f.kind && KIND[f.kind] && <p class="under">{KIND[f.kind]}</p>}
      </div>
      <div class={f.picture ? "with-picture" : undefined}>
        <div>
          <p>{f.text}</p>
          {f.why && <p>The agent: {f.why}</p>}
          {(f.file || f.how) && (
            <p class="under">
              {f.file && <code>{f.file + (f.line ? `:${f.line}` : "")}</code>} {f.how}
            </p>
          )}
        </div>
        {f.picture && (
          <a href={f.picture} target="_blank" rel="noreferrer">
            <img
              src={f.picture}
              alt={f.text}
              loading="lazy"
              onLoad={({ currentTarget: i }) => i.classList.toggle("tall", i.naturalHeight > 1.6 * i.naturalWidth)}
              onError={(e) => (e.currentTarget.parentElement!.hidden = true)}
            />
          </a>
        )}
      </div>
    </li>
  );
}

/** What fresh agents found, and what became of it. Nothing where nobody asks for a review and none was made. */
export function ReviewPart({ p, review, passed }: { p: Pull; review?: Review; passed?: string }) {
  if (!review) {
    if (p.state !== "open" || p.review !== "due") return null;
    return (
      <section class="first">
        <h2>Review</h2>
        <div class="plate pad">
          <p>No fresh agent has read this change yet.</p>
          <p class="small quiet">
            Whoever wrote it starts the review, and it shows here by itself.
            {p.ci === "passed" && passed && (
              <>
                {" "}
                CI passed <Time at={passed} />.
              </>
            )}
          </p>
        </div>
      </section>
    );
  }
  const count = (s: Finding["state"]) => review.findings.filter((f) => f.state === s).length;
  const all = review.findings.length + (review.more ?? 0);
  const parts = [
    count("open") && `${count("open")} open`,
    count("fixed") && `${count("fixed")} fixed`,
    count("left") && `${count("left")} left as is`,
  ].filter(Boolean);
  return (
    <section class="first">
      <h2>
        Review <span class="quiet">{all ? [`${all} found`, ...parts].join(", ") : "nothing found"}</span>
      </h2>
      <ul class="plate">
        <li>
          <p>{review.summary}</p>
          <p class="small quiet">
            {review.agents > 1 ? `${review.agents} fresh agents` : "A fresh agent"}, <Time at={review.at} />
            {review.did && `: ${review.did}`}
          </p>
          {p.state === "open" && !review.current && <p class="small">It is of an earlier commit. What came since was not reviewed.</p>}
          {p.state === "open" && review.current && review.is === "due" && <p class="small">It is not complete yet.</p>}
        </li>
        {review.findings.map((f, i) => (
          <Found key={i} f={f} />
        ))}
        {!!review.more && (
          <li>
            <a href={review.url} target="_blank" rel="noreferrer">
              {review.more} more on GitHub
            </a>
          </li>
        )}
      </ul>
    </section>
  );
}

/** To what is open, from a list. */
export const SeeFinding = ({ p }: { p: Pull }) => (
  <Link class="button" to={`/pulls/${p.repo}/${p.number}`}>
    {(p.findings ?? 1) > 1 ? "See the findings" : "See the finding"}
  </Link>
);

/** Whether a pull request waits for its review. */
export function ReviewSwitch({ prefs, put }: { prefs: Prefs; put: (now: Prefs) => void }) {
  const on = prefs.review;
  return (
    <section>
      <h2>Review before merging</h2>
      <div class="plate">
        <div class="deck">
          <div>
            <Status of={on ? "passed" : "skipped"} text={on ? "On" : "Off"} />
            <p class="under">
              {on ? "No change" : "Turned on, no change"} of more than 10 lines of code is merged before fresh agents have looked at it.
              Dependabot’s need none.
            </p>
          </div>
          <Act
            path="settings/review"
            method="PUT"
            body={{ on: !on }}
            doing={on ? "Turning it off…" : "Turning it on…"}
            done={`It is ${on ? "off" : "on"}. standards changes the rule of every repository now, which takes a minute or two.`}
            after={put}
            ask={on ? "Agents can then merge a change that nobody but they has looked at." : undefined}
          >
            {on ? "Turn off" : "Turn on"}
          </Act>
        </div>
      </div>
    </section>
  );
}
