import { useEffect, useState } from "preact/hooks";
import { call, type Notify, type Prefs, useData } from "../api";
import { Act, Time, toast, Waiting } from "../ui";
import { Connect } from "./gate";

const RULES: [string, string, string][] = [
  ["needs", "Something needs you", "A pull request is ready to merge, main turned red, a release failed"],
  ["ci", "A pull request failed", "Agents see this by themselves"],
  ["system", "Standards or GitHub has a problem", "Runs are held up, or GitHub cannot be read"],
];

interface Entry {
  at: string;
  action: string;
  target: string;
  from?: string;
  error?: string;
}

export function SettingsPage({ github }: { github: boolean }) {
  const { data, error, again } = useData<Prefs>("settings", () => false);
  const log = useData<Entry[]>("audit");
  const [prefs, setPrefs] = useState<Prefs>();
  const [busy, setBusy] = useState(false);
  useEffect(() => data && setPrefs(data), [data]);
  const refused = new URLSearchParams(location.search).get("error");
  if (!prefs) return <Waiting error={error} again={again} />;
  const n = prefs.notify;
  const set = (change: Partial<Notify>) => setPrefs({ ...prefs, notify: { ...n, ...change } });
  const save = async (e: Event) => {
    e.preventDefault();
    setBusy(true);
    try {
      setPrefs(
        await call<Prefs>("PUT", "settings", {
          ...prefs,
          notify: { ...n, zone: n.zone || Intl.DateTimeFormat().resolvedOptions().timeZone },
        }),
      );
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
          <div class="plate row">
            <div>
              <p class="title">Connected as {prefs.app}</p>
              <p class="under">
                It reads the repositories it is installed on, and does what is pressed here. Its number is {prefs.app_id}.
              </p>
            </div>
            <a class="button" href={`https://github.com/apps/${prefs.app}/installations/new`}>
              Choose repositories
            </a>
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
                  value={n.rules[id] ?? "off"}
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
          <button class="button main" disabled={busy}>
            Save settings
          </button>
          <Act path="settings/test-push" done="A test push is on its way.">
            Send a test push
          </Act>
        </div>
      </form>
      <section>
        <h2>What was done here</h2>
        {!log.data?.length ? (
          <p class="quiet">Nothing yet. Every merge, rerun, release and change of a setting is written down here.</p>
        ) : (
          <ul class="plate">
            {log.data.map((e) => (
              <li class="row" key={e.at + e.action}>
                <div>
                  <p class="title">{`${e.action[0]!.toUpperCase()}${e.action.slice(1).replace(/-/g, " ")}`}</p>
                  <p class="under">
                    <span>{e.target}</span>
                    {e.error && <span class="is-failed state">{e.error}</span>}
                  </p>
                </div>
                <span class="small quiet">
                  <Time at={e.at} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
