import { useEffect, useRef, useState } from "preact/hooks";
import { call, type Device, type Hooks, type Notify, type Prefs, type Repo, useData } from "../api";
import { Act, Command, Empty, Entries, Entry, Press, Status, Time, toast } from "../ui";
import { BASE, enterDemo } from "../mode";
import { Connect } from "./gate";
import { Reading, Waiting } from "../loading";
import { showIt } from "../motion";

const RULES: [string, string, string][] = [
  [
    "iphone",
    "Your iPhone apps",
    "A new version can be installed, one opens for 30 days or less, an iPhone was added, or Apple wants something",
  ],
  ["needs", "Something needs you", "A pull request is ready to merge, main turned red or green again, a release is out or failed"],
  ["ci", "A pull request failed", "Agents see this by themselves"],
  ["system", "Standards or GitHub has a problem", "Runs are held up, or GitHub cannot be read"],
];

interface Entry {
  at: string;
  action: string;
  target: string;
  from?: string;
  /** The app it was done in; nothing for this page. */
  by?: string;
  error?: string;
}

/** Whether GitHub's webhooks reach the dashboard, and what to do where they do not. */
function Webhooks({ app }: { app: string }) {
  const { data, error } = useData<Hooks>("settings/hooks", (w) => w === "github");
  if (!data)
    return (
      <div class="deck">
        <div>
          <Status
            of="queued"
            text={error ? "Whether GitHub's webhooks arrive is not known" : "Asking GitHub whether its webhooks arrive…"}
          />
          {error && <p class="under">{error}</p>}
        </div>
      </div>
    );
  return (
    <div class="deck">
      <div>
        <Status
          of={data.trouble ? "standards" : "passed"}
          text={data.trouble ? "GitHub's webhooks need a look" : "GitHub says what changes as it does"}
        />
        <p class="under">
          {data.trouble ? `${data.trouble} Meanwhile GitHub is asked every ${data.every} seconds.` : ""}
          {data.heard && (
            <>
              {data.trouble && " "}The last webhook came <Time at={data.heard} />.
            </>
          )}
        </p>
      </div>
      {data.trouble && (
        <a class="button" href={`https://github.com/settings/apps/${app}/advanced`}>
          What GitHub sent
        </a>
      )}
    </div>
  );
}

/** What the owner can allow the dashboard's App, so that nobody waits for a machine that only adds up what the others did. */
function LastJob({ app }: { app: string }) {
  const { data } = useData<Hooks>("settings/hooks", (w) => w === "github");
  if (!data?.app || data.checks) return null;
  return (
    <div class="deck">
      <div>
        <Status of="queued" text="Green pull requests wait for one more machine" />
        <p class="under">
          The last job of a run only adds up what the others did, and waits for a machine like any test. Allow the App to write checks, and
          the dashboard says it at once: under Repository permissions, set Checks to Read and write and save. GitHub then asks you to accept
          it, under Settings, Applications.
        </p>
      </div>
      <a class="button" href={`https://github.com/settings/apps/${app}/permissions`}>
        Open the App's permissions
      </a>
    </div>
  );
}

/** Whether what standards or GitHub could not finish may be merged. Standards has GitHub allow it, repository by repository. */
function Anyway({ prefs, put }: { prefs: Prefs; put: (now: Prefs) => void }) {
  const { data } = useData<Repo[]>("repos", (w) => w.startsWith("repo:"));
  const on = prefs.merge_anyway;
  const rules = (data ?? []).flatMap((r) => r.standard.filter((x) => x.apps).map((x) => x.apps!.includes(prefs.app_id)));
  const left = rules.filter((has) => has !== on).length || (on && !rules.length && !!data?.length);
  return (
    <section>
      <h2>Merge anyway</h2>
      <div class="plate">
        <div class="deck">
          <div>
            <Status
              of={left ? "running" : on ? "passed" : "skipped"}
              text={
                left
                  ? `Being turned ${on ? "on" : "off"}${rules.length ? `: ${rules.length - Number(left)} of ${rules.length} repositories` : ""}`
                  : on
                    ? "On"
                    : "Off"
              }
            />
            <p class="under">
              For a pull request that standards or GitHub could not finish checking. It never merges a change that failed.
            </p>
          </div>
          <Act
            path="/auth/merge-anyway"
            method="PUT"
            body={{ on: !on }}
            doing={on ? "Turning it off…" : "Turning it on…"}
            done={`It is ${on ? "off" : "on"}. Standards changes the rule of every repository now, which takes a minute or two.`}
            after={put}
            ask={
              on
                ? undefined
                : "GitHub then lets the dashboard merge a pull request into main before its checks are green. The dashboard does so only when you press Merge anyway."
            }
          >
            {on ? "Turn off" : "Turn on"}
          </Act>
        </div>
      </div>
    </section>
  );
}

/** The apps that were let in, and a code for one that no browser can come back to. */
function Apps() {
  const { data, error, put } = useData<Device[]>("/auth/devices", (w) => w === "devices");
  const [code, setCode] = useState("");
  const known = data?.length;
  useEffect(() => setCode(""), [known]); // it has been used
  return (
    <section>
      <h2>Apps</h2>
      {!data ? (
        error ? (
          <Empty title="The apps cannot be read">{error}</Empty>
        ) : (
          <Reading rows={1} />
        )
      ) : data.length === 0 ? (
        <Empty title="No app has been let in">
          Give an app this dashboard's address and it opens a page here that asks you. An app does what this page does, and you can remove
          it here.
        </Empty>
      ) : (
        <Entries>
          {data.map((d) => (
            <Entry
              key={d.id}
              title={d.name}
              lines={[
                <>
                  Let in <Time at={d.made} />
                </>,
              ]}
              state={
                <p class="small quiet">
                  Last here <Time at={d.seen} />
                </p>
              }
              act={
                <Act
                  path={`/auth/devices/${d.id}`}
                  method="DELETE"
                  doing="Removing…"
                  done={`${d.name} is removed.`}
                  after={(now: Device[]) => put(() => now)}
                  ask={`${d.name} is signed out at once. It can be let in again.`}
                  kind="danger"
                >
                  Remove
                </Act>
              }
            />
          ))}
        </Entries>
      )}
      {code ? (
        <div class="plate pad stack comes-below" style={{ marginTop: "0.75rem" }} ref={showIt}>
          <p>Enter this in the app. It works once, for ten minutes.</p>
          <Command text={code} />
        </div>
      ) : (
        <p style={{ marginTop: "0.75rem" }}>
          <Press doing="Making one…" go={async () => setCode((await call<{ code: string }>("POST", "/auth/pair/code")).code)}>
            Make a code for an app
          </Press>
        </p>
      )}
    </section>
  );
}

export function SettingsPage({ github }: { github: boolean }) {
  const { data, error, again } = useData<Prefs>("settings", (w) => w === "settings");
  const log = useData<Entry[]>("audit", (w) => w === "log");
  const [prefs, keepPrefs] = useState<Prefs>();
  // The settings are read again whenever the page connects anew. That must not undo what is being typed.
  const typing = useRef(false);
  const setPrefs = (now: Prefs) => {
    typing.current = true;
    keepPrefs(now);
  };
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (data && !typing.current) keepPrefs(data);
  }, [data]);
  const refused = new URLSearchParams(location.search).get("error");
  if (!prefs) return <Waiting like="settings" error={error} again={again} />;
  const n = prefs.notify;
  const set = (change: Partial<Notify>) => setPrefs({ ...prefs, notify: { ...n, ...change } });
  const save = async (e: Event) => {
    e.preventDefault();
    setBusy(true);
    try {
      const zone = n.zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
      keepPrefs(await call<Prefs>("PUT", "settings", { ...prefs, notify: { ...n, zone } }));
      typing.current = false;
      toast("Saved.");
    } catch (x) {
      toast((x as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <header class="head">
        <h1>Settings</h1>
      </header>
      {refused && <p class="note bad">{refused}</p>}
      <section>
        <h2>GitHub</h2>
        {prefs.app ? (
          <div class="plate">
            <div class="deck">
              <div>
                <p class="title">Connected as {prefs.app}</p>
                <p class="under">It reads the repositories it is installed on, and does what is pressed here.</p>
              </div>
              <a class="button" href={`https://github.com/apps/${prefs.app}/installations/new`}>
                Choose repositories
              </a>
            </div>
            <Webhooks app={prefs.app} />
            <LastJob app={prefs.app} />
          </div>
        ) : github ? (
          <p class="quiet">Connected with the token the server was started with.</p>
        ) : (
          <Connect />
        )}
      </section>
      <form onSubmit={save}>
        <section>
          <h2>Pushes to your phone</h2>
          <div class="plate pad stack">
            <label class="field">
              The ntfy topic's address
              <input
                type="url"
                placeholder="https://ntfy.sh/a-name-nobody-guesses"
                value={n.url}
                onInput={(e) => set({ url: e.currentTarget.value })}
              />
              <small>Subscribe to the same topic in the ntfy app. Without an address nothing is pushed.</small>
            </label>
            <label class="field">
              Its access token
              <input
                type="password"
                autocomplete="off"
                placeholder={prefs.has_token ? "One is kept. Type to replace it." : "Only if the topic needs one"}
                value={n.token}
                onInput={(e) => set({ token: e.currentTarget.value })}
              />
            </label>
            {RULES.map(([id, name, says]) => (
              <label class="field" key={id}>
                {name}
                <select
                  value={n.rules[id] ?? (id === "iphone" ? "instant" : "off")}
                  onChange={(e) => set({ rules: { ...n.rules, [id]: e.currentTarget.value as "instant" } })}
                >
                  <option value="instant">At once</option>
                  <option value="batched">Collected into one push</option>
                  <option value="off">Never</option>
                </select>
                <small>{says}</small>
              </label>
            ))}
            <label class="field">
              Minutes a collected push waits for more
              <input type="number" min="1" max="240" value={n.minutes} onInput={(e) => set({ minutes: Number(e.currentTarget.value) })} />
            </label>
            <label class="check">
              <input type="checkbox" checked={n.quiet} onChange={(e) => set({ quiet: e.currentTarget.checked })} />
              Hold pushes at night, and send them together in the morning
            </label>
            {n.quiet && (
              <div class="pair">
                <label class="field">
                  From
                  <input type="time" value={n.from} onInput={(e) => set({ from: e.currentTarget.value })} />
                </label>
                <label class="field">
                  To
                  <input type="time" value={n.to} onInput={(e) => set({ to: e.currentTarget.value })} />
                </label>
              </div>
            )}
          </div>
        </section>
        <section>
          <h2>Merging by itself</h2>
          <div class="plate pad">
            <label class="check">
              <input
                type="checkbox"
                checked={prefs.auto_patch}
                onChange={(e) => setPrefs({ ...prefs, auto_patch: e.currentTarget.checked })}
              />
              Merge Dependabot's patch updates once everything passed
            </label>
          </div>
        </section>
        <div class="acts" style={{ marginTop: "1.5rem" }}>
          <button class={`button main ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy}>
            {busy ? "Saving…" : "Save settings"}
          </button>
          <Act path="settings/test-push" doing="Sending…" done="A test push is on its way.">
            Send a test push
          </Act>
        </div>
      </form>
      {prefs.app && <Anyway prefs={prefs} put={(now) => keepPrefs((p) => ({ ...p!, merge_anyway: now.merge_anyway }))} />}
      <Apps />
      {!BASE && (
        <section>
          <h2>Demo</h2>
          <div class="plate">
            <div class="deck">
              <div>
                <p class="title">Everything here, with made-up data</p>
                <p class="under">
                  To show it to somebody, or to look at how a page, an animation or a push appears that is rarely seen. It is at /demo, and
                  nothing in it reaches GitHub or your server. While it is on, every page opens there.
                </p>
              </div>
              <button type="button" class="button" onClick={enterDemo}>
                Open the demo
              </button>
            </div>
          </div>
        </section>
      )}
      <section>
        <h2>What was done here</h2>
        {!log.data ? (
          log.error ? (
            <Empty title="The log cannot be read">{log.error}</Empty>
          ) : (
            <Reading rows={4} />
          )
        ) : log.data.length === 0 ? (
          <Empty title="Nothing yet">Every merge, rerun, release and change of a setting is written down here.</Empty>
        ) : (
          <Entries>
            {log.data.map((e) => (
              <Entry
                key={e.at + e.action}
                title={`${e.action[0]!.toUpperCase()}${e.action.slice(1).replace(/-/g, " ")}`}
                lines={[e.target, e.by && `in ${e.by}`]}
                state={<Status of={e.error ? "failed" : "passed"} text={e.error ?? "Done"} />}
                when={<Time at={e.at} />}
              />
            ))}
          </Entries>
        )}
      </section>
    </>
  );
}
