import { useState } from "preact/hooks";
import { call, useData } from "../api";
import { ICONS } from "../icons";
import { Waiting } from "../loading";
import { useTries } from "./gate";
import { go } from "../router";
import { Act, Press, refused, Status } from "../ui";
import { Part, Row } from "./settings";

export interface HeldTo {
  name: string;
  private: boolean;
  held: boolean;
  nightly: boolean;
  /** Steps of the reconciler that are left out there, beside the night. */
  skips: string[];
}
export interface Standard {
  repo: string;
  version?: string;
  newer?: string;
  updates: "by itself" | "when I say so";
  may_write: string[];
  repos: HeldTo[];
}

export const useStandard = () => useData<Standard>("standard", (w) => w === "standard" || w === "standards");
const short = (name: string) => name.split("/")[1]!;

/** What the owner chose for all their repositories: the same as `standards settings` in a terminal. */
export function StandardPage() {
  const { data, error, again, put } = useStandard();
  const [busy, setBusy] = useState("");
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  const change = async (what: string, body: object) => {
    setBusy(what);
    try {
      const now = await call<Standard>("PUT", "standard", body);
      put(() => now);
    } catch (e) {
      refused(e);
    } finally {
      setBusy("");
    }
  };
  const itself = data.updates === "by itself";
  const held = data.repos.filter((r) => r.held);
  return (
    <Part
      name="Your repositories"
      says={
        <>
          What standards does in them. It is written in{" "}
          <a href={`https://github.com/${data.repo}/blob/main/standard.toml`} target="_blank" rel="noreferrer">
            {data.repo}
          </a>
          , and <code>standards settings</code> in a terminal changes the same.
        </>
      }
    >
      <ul class="plate settings">
        <Row
          name="New versions come by themselves"
          says={
            itself
              ? "Each is tried on all of these first, and only then do they use it."
              : "One that is out waits until you say so. It is then tried on all of these first."
          }
          on={itself}
          busy={busy === "updates"}
          flip={() => void change("updates", { updates: itself ? "when I say so" : "by itself" })}
        />
        {data.version && (
          <Row
            name="Version"
            says={
              data.newer ? (
                <Status
                  of={itself ? "running" : "waiting"}
                  text={itself ? `${data.version}. ${data.newer} is on its way` : `${data.version}. ${data.newer} is out`}
                />
              ) : (
                `${data.version}, the newest`
              )
            }
          >
            {data.newer && !itself && (
              <Act
                path="standard/take"
                doing="Asking…"
                done={`Version ${data.newer} is tried on your repositories now.`}
                after={again}
                small
              >
                Take it
              </Act>
            )}
          </Row>
        )}
      </ul>
      <section>
        <h2>Which ones</h2>
        <p class="quiet">
          One that is off keeps its code and its tests. The CI, the branch rule and the checklist it had from standards go, and its runs
          leave these pages.
        </p>
        <ul class="plate settings">
          {data.repos.map((r) => (
            <Row
              key={r.name}
              name={short(r.name)}
              says={r.skips.length ? `Without ${r.skips.join(", ")}` : r.private ? "Private" : undefined}
              on={r.held}
              busy={busy === r.name}
              flip={() => void change(r.name, { repo: r.name, held: !r.held })}
            />
          ))}
        </ul>
      </section>
      {held.length > 0 && (
        <section>
          <h2>Every night</h2>
          <p class="quiet">
            All of its tests run, the long ones too, on every system. In a private one that takes some of your free minutes.
          </p>
          <ul class="plate settings">
            {held.map((r) => (
              <Row
                key={r.name}
                name={short(r.name)}
                says={r.private ? "Private" : undefined}
                on={r.nightly}
                busy={busy === `night ${r.name}`}
                flip={() => void change(`night ${r.name}`, { repo: r.name, nightly: !r.nightly })}
              />
            ))}
          </ul>
        </section>
      )}
      <Others
        now={data.may_write}
        keep={async (may_write) => {
          const now = await call<Standard>("PUT", "standard", { may_write });
          put(() => now);
        }}
      />
    </Part>
  );
}

/** Who else may open, close and merge pull requests. */
function Others({ now, keep }: { now: string[]; keep: (names: string[]) => Promise<void> }) {
  const [names, setNames] = useState(now.join(" "));
  const { tried, busy, send } = useTries();
  const as = names
    .trim()
    .split(/[\s,]+/)
    .filter(Boolean);
  const same = as.join(" ") === now.join(" ");
  return (
    <section>
      <h2>Who else may write</h2>
      <p class="quiet">
        You and your App may open, close and merge pull requests. Anybody else who can is told to you, unless they are named here.
      </p>
      <form
        class="plate pad stack"
        onSubmit={(e) => {
          e.preventDefault();
          void send(() => keep(as));
        }}
      >
        <label class="field">
          Their names at GitHub
          <input
            autocomplete="off"
            autocapitalize="off"
            spellcheck={false}
            value={names}
            onInput={(e) => setNames(e.currentTarget.value)}
          />
        </label>
        <div role="alert">{tried.text && !same && <p class="refusal">{tried.text}</p>}</div>
        <div class="acts">
          <button class={`button ${busy ? "busy" : ""}`} disabled={busy || same} aria-busy={busy}>
            {busy ? "Keeping…" : "Keep"}
          </button>
        </div>
      </form>
    </section>
  );
}

interface Giving {
  app: string;
  from: string;
  said: "" | "yes" | "no";
  now: string;
}

/** A terminal wants to give this dashboard an App (`standards setup dashboard`): its owner says yes here, or no. */
export function GivenPage({ code }: { code: string }) {
  const { data, error, again, put } = useData<Giving>(`github/given/${code}`, () => false);
  if (!data)
    return error ? (
      <Part name="Your App" says={error}>
        <div class="acts">
          <Press go={async () => go("/")} doing="…">
            Home
          </Press>
        </div>
      </Part>
    ) : (
      <Waiting like="settings" error={error} again={again} />
    );
  const say = (yes: boolean) => async () => {
    const now = await call<Giving>("POST", `github/given/${code}`, { yes });
    put(() => now);
  };
  if (data.said)
    return (
      <Part
        name={data.said === "yes" ? "The terminal goes on" : "Nothing changed"}
        says={
          data.said === "yes"
            ? `${data.app} is on its way here. The terminal says when it is done; this page can be closed.`
            : "The terminal was told no."
        }
      >
        <div class="acts">
          <Press go={async () => go("/")} doing="…">
            Home
          </Press>
        </div>
      </Part>
    );
  return (
    <Part name="Take your App from the terminal?">
      <div class="plate pad stack">
        <span class="big">{ICONS["/standards"]}</span>
        <p>
          <code>standards setup dashboard</code> on <b>{data.from}</b> wants to give this dashboard your GitHub App <b>{data.app}</b>
          {data.now && (
            <>
              , in the place of <b>{data.now}</b>
            </>
          )}
          . Say yes only if you started that just now.
        </p>
        <div class="acts">
          <Press kind="main" go={say(true)} doing="Saying yes…">
            Let it
          </Press>
          <Press go={say(false)} doing="Saying no…">
            No
          </Press>
        </div>
      </div>
    </Part>
  );
}
