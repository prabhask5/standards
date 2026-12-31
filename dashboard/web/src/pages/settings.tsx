import type { ComponentChildren } from "preact";
import { ReviewSwitch } from "./review";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import {
  call,
  type Agent,
  type Device,
  type Entry as Done,
  type Hooks,
  type Notify,
  type Passkey,
  type Prefs,
  type Repo,
  type Ringing,
  signOut,
  type Token,
  useData,
} from "../api";
import { ICONS } from "../icons";
import { Reading, Waiting } from "../loading";
import { dropLock, keepLock, lockState, soonness, useLock } from "../lock";
import { enterDemo } from "../mode";
import { glide, showIt } from "../motion";
import { addPasskey, keys, waved } from "../passkey";
import { bell, hushHere, ringHere, type Way } from "../push";
import { back, go, Link } from "../router";
import { Act, Empty, Entries, Entry as Line, Late, Press, refused, Room, Rows, Status, Time, toast, useOff, useSaid } from "../ui";
import { Choose, Connect, useTries } from "./gate";
import { Keypad } from "../keypad";
import { AgentPage, Agents } from "./agents";
import { MacSettingsPage, useMac } from "./mac";
import { StandardPage, useStandard } from "./standard";
import { SourcePage, SourcesPage, useSources } from "./sources";

const RULES: [string, string, string][] = [
  [
    "iphone",
    "Your iPhone apps",
    "A new version can be installed, one opens for 30 days or less, an iPhone was added, or Apple wants something",
  ],
  [
    "needs",
    "Something needs you",
    "A pull request is ready to merge, main turned red or green again, a release is out or failed, a command you ran has ended, or a new device signed in",
  ],
  ["ci", "A pull request failed", "Agents see this by themselves"],
  ["merged", "An update merged by itself", "Dependabot’s, where you let them"],
  ["system", "standards or GitHub has a problem", "Runs are held up, the reconciler failed, or GitHub cannot be read"],
];

/** What holds for a kind that settings from before it say nothing about. */
const UNSAID: Record<string, "instant" | "batched"> = { iphone: "instant", merged: "batched" };

/** "Dependabot’s patch and minor updates" */
const byThemselves = (p: Prefs) => {
  const kinds = [p.auto_patch && "patch", p.auto_minor && "minor"].filter(Boolean).join(" and ");
  return kinds ? `Dependabot’s ${kinds} updates` : "Nothing";
};

const several = (n: number, one: string, more = `${one}s`) => `${n} ${n === 1 ? one : more}`;
const AFTER: [number, string][] = [
  [0, "At once"],
  [1, "One minute"],
  [5, "Five minutes"],
  [60, "One hour"],
];
const away = (after: number) =>
  after === 0
    ? "Asks for your passcode whenever you come back."
    : `Asks for your passcode after ${AFTER.find(([n]) => n === after)![1].toLowerCase()} away.`;

/** A page of Settings: a column, with its name on top. */
export function Part({ name, says, children }: { name: string; says?: ComponentChildren; children: ComponentChildren }) {
  return (
    <div class="column">
      <header class="head">
        <h1>{name}</h1>
        {says && <p class="quiet">{says}</p>}
      </header>
      {children}
    </div>
  );
}

/** A row of a list of them: what it is, one line about it, and what is at its right. */
export function Row({
  icon,
  name,
  says,
  to,
  on,
  flip,
  busy,
  local,
  children,
}: {
  icon?: ComponentChildren;
  name: string;
  says?: ComponentChildren;
  /** It opens a page. */
  to?: string;
  /** It is a switch. */
  on?: boolean;
  flip?: () => unknown;
  busy?: boolean;
  /** It is a switch of this device alone. */
  local?: boolean;
  children?: ComponentChildren;
}) {
  const off = useOff();
  // It turns at the press, moves until the server has it, and turns back where that fails.
  const [wish, setWish] = useState<boolean>();
  const waits = wish !== undefined || !!busy;
  // What it says can be a line longer when it is on.
  const at = useRef<HTMLLIElement>(null);
  const tall = useRef({ on, high: 0 });
  useLayoutEffect(() => {
    const el = at.current!;
    const { on: was, high } = tall.current;
    if (was !== on && high) glide(el, high);
    tall.current = { on, high: el.offsetHeight };
  });
  const turn = () => {
    const work = flip!();
    if (!(work instanceof Promise)) return;
    setWish(!on);
    void work.catch(() => undefined).then(() => setWish(undefined));
  };
  const inside = (
    <>
      {icon}
      <span class="what">
        <span class="title">{name}</span>
        {says && <span class="under">{says}</span>}
      </span>
      {to ? ICONS["after"] : flip ? <span class="switch" aria-hidden="true" /> : children}
    </>
  );
  return (
    <li ref={at}>
      {to ? (
        <Link to={to} class="setting plain">
          {inside}
        </Link>
      ) : flip ? (
        <button
          type="button"
          class="setting"
          role="switch"
          aria-checked={wish ?? !!on}
          aria-busy={waits}
          disabled={waits || (!local && !!off)}
          title={local ? undefined : off}
          onClick={turn}
        >
          {inside}
        </button>
      ) : (
        <div class="setting">{inside}</div>
      )}
    </li>
  );
}

/** The second line of a row, before it is known: it keeps its room. */
const SOON = <span class="bone soon" />;

function List({ github }: { github: boolean }) {
  const prefs = useData<Prefs>("settings", (w) => w === "settings");
  const devices = useData<Device[]>("devices", (w) => w === "devices").data;
  const tokens = useData<Token[]>("tokens", (w) => w === "tokens").data;
  const agents = useData<Agent[]>("agents", (w) => w === "agents").data;
  const version = useData<{ version: string }>("instance", () => false).data?.version;
  const sources = useSources().data;
  const standard = useStandard().data;
  const mac = useMac().data;
  const bells = useData<Ringing>("push", (w) => w === "push" || w === "devices").data;
  const lock = useLock();
  const p = prefs.data;
  if (!p) return <Waiting like="settings" error={prefs.error} again={prefs.again} />;
  const others = (devices?.length ?? 1) - 1;
  return (
    <div class="column">
      <header class="head">
        <h1>Settings</h1>
      </header>
      <Rows>
        <Row
          name="Notifications"
          says={
            !bells
              ? SOON
              : bells.on
                ? bells.devices.length
                  ? `On this device and ${several(bells.devices.length, "other")}`
                  : "On this device"
                : bells.devices.length
                  ? `On ${several(bells.devices.length, "other device")}`
                  : "Off on every device"
          }
          to="/settings/notifications"
        />
        <Row
          name="Lock"
          says={away(lock ?? 5)}
          on={lock !== undefined}
          local
          flip={() => {
            if (lock === undefined) return go("/settings/passcode/lock");
            dropLock();
            toast("The lock is off.");
          }}
        />
        <Row name="Passcode" says="Change it, passkeys, and how soon it asks" to="/settings/passcode" />
        <Row
          name="Devices"
          says={!devices ? SOON : others > 0 ? `This one and ${several(others, "other")}` : "Only this one"}
          to="/settings/devices"
        />
        <Row
          name="Connected agents"
          says={!agents ? SOON : agents.length ? agents.map((a) => a.name).join(", ") : "Claude or ChatGPT can read and do things here"}
          to="/settings/agents"
        />
        <Row name="API tokens" says={!tokens ? SOON : tokens.length ? `${tokens.length} in use` : "None yet"} to="/settings/tokens" />
        <Row
          name="GitHub"
          says={p.app ? `Connected as ${p.app}` : github ? "Connected with a token of the server" : undefined}
          to="/settings/github"
        />
        <Row
          name="Your repositories"
          says={
            !standard
              ? SOON
              : `${standard.repos.filter((r) => r.held).length} are held to the standard${standard.newer && standard.updates !== "by itself" ? ". A new version is out" : ""}`
          }
          to="/settings/repositories"
        />
        <Row
          name="Free machines"
          says={["GitHub", ...(sources ?? []).filter((x) => x.ready).map((x) => x.title)].join(", ")}
          to="/settings/machines"
        />
        <Row name="Your Mac" says={mac?.connected ? `${mac.name}, connected` : "Agents can try things on its iPhones"} to="/settings/mac" />
        <Row
          name="Merging by itself"
          says={`${byThemselves(p)}${p.merge_anyway ? ", and Merge anyway is on" : ""}`}
          to="/settings/merging"
        />
        <Row name="What was done here" says="Every merge, rerun, release and change of a setting" to="/settings/log" />
        <Row name="Demo mode" says="Invented things, to show somebody.">
          <Press kind="small" doing="Opening…" go={enterDemo}>
            Open
          </Press>
        </Row>
        <Row name="About" says={version ? `Version ${version}, API` : SOON} to="/settings/about" />
      </Rows>
    </div>
  );
}

// ---- the passcode ------------------------------------------------------------------------------------

function PasscodePage() {
  const lock = useLock();
  const { data, error, put } = useData<Passkey[]>("passkeys", (w) => w === "passkeys");
  return (
    <Part name="Passcode" says="It opens standards on every device.">
      <Rows>
        <Row name="Change it" says="6 to 12 digits. It asks for the one you have first." to="/settings/passcode/change" />
        <Row name="Ask for it" says="When you come back after">
          <select
            aria-label="Ask for it"
            value={lock ?? "never"}
            onChange={(e) => {
              const to = e.currentTarget.value;
              if (to === "never") return dropLock();
              if (lock !== undefined) return soonness(Number(to));
              e.currentTarget.value = "never"; // (until the passcode is there)
              go(`/settings/passcode/lock?after=${to}`);
            }}
          >
            <option value="never">Never</option>
            {AFTER.map(([n, name]) => (
              <option key={n} value={n}>
                {name}
              </option>
            ))}
          </select>
        </Row>
      </Rows>
      <section>
        <h2>Passkeys</h2>
        {error && !data ? (
          <Empty title="The passkeys cannot be read">{error}</Empty>
        ) : !data ? (
          <Reading rows={1} />
        ) : (
          <Rows>
            {data.map((k) => (
              <Row
                key={k.id}
                name={k.name}
                says={
                  <>
                    Added <Time at={k.made} />,{" "}
                    {k.seen ? (
                      <>
                        used <Time at={k.seen} />
                      </>
                    ) : (
                      "never used"
                    )}
                  </>
                }
              >
                <Act
                  path={`passkeys/${k.id}`}
                  method="DELETE"
                  doing="Removing…"
                  done={`The passkey of ${k.name} is removed.`}
                  after={(now: Passkey[]) => put(() => now)}
                  title={`Remove the passkey of ${k.name}?`}
                  ask="It opens standards no more. Your passcode goes on working."
                  small
                >
                  Remove
                </Act>
              </Row>
            ))}
          </Rows>
        )}
        {keys.can() && (
          <Press
            kind="wide"
            doing="Waiting for your device…"
            go={async () => {
              try {
                const now = await addPasskey();
                put(() => now);
                toast("The passkey is added.");
              } catch (e) {
                if (!waved(e)) throw e;
              }
            }}
          >
            {ICONS["plus"]}
            Add a passkey
          </Press>
        )}
        <p class="small quiet">Face ID, Touch ID or a security key. A passkey is optional: the passcode always works too.</p>
        <p class="small quiet">
          Forgotten your passcode? Start the container once with <code>RESET_PASSCODE=1</code>.
        </p>
      </section>
    </Part>
  );
}

function ChangePasscode() {
  const digits = useData<{ digits: number }>("session", () => false).data?.digits ?? 0;
  return (
    <Choose
      now
      framed
      digits={digits}
      send={async ({ now, passcode }) => {
        await call("PUT", "passcode", { now, passcode });
        const lock = lockState();
        if (lock) await keepLock(lock.after, passcode);
        back();
        toast("The passcode is changed.");
      }}
    />
  );
}

/** The lock is switched on: what opens it with no signal is made of the passcode, so that has to be typed once. */
function LockPage({ at }: { at: URL }) {
  const after = Number(at.searchParams.get("after") ?? 5);
  const digits = useData<{ digits: number }>("session", () => false).data?.digits ?? 0;
  const { tried, busy, send } = useTries();
  return (
    <div class="chooses">
      <h1>Your passcode, once</h1>
      <p class="quiet">Then this device can ask for it, with no signal too.</p>
      <Keypad
        {...{ digits, tried, busy }}
        send={(passcode) =>
          void send(async () => {
            await call("POST", "passcode/check", { passcode });
            await keepLock(after, passcode);
            back();
            toast("The lock is on.");
          })
        }
      />
    </div>
  );
}

// ---- who is let in -----------------------------------------------------------------------------------

function Devices() {
  const { data, error, again, put } = useData<Device[]>("devices", (w) => w === "devices");
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  const out = () => void window.dispatchEvent(new Event("left"));
  return (
    <Part name="Devices">
      <Rows>
        {data.map((d) => (
          <Row
            key={d.id}
            name={d.name}
            says={
              d.this ? (
                "Here now"
              ) : (
                <>
                  Last seen <Time at={d.seen} />
                </>
              )
            }
          >
            {d.this ? (
              <span class="this-one">This one</span>
            ) : (
              <Act
                path={`devices/${d.id}`}
                method="DELETE"
                doing="Signing out…"
                done={`${d.name} is signed out.`}
                after={(now: Device[]) => put(() => now)}
                title={`Sign out ${d.name}?`}
                ask="It has to sign in again to come back."
                small
              >
                Sign out
              </Act>
            )}
          </Row>
        ))}
      </Rows>
      <div class="two">
        <Act path="session" by={signOut} doing="Signing out…" done="" after={out}>
          Sign out here
        </Act>
        <Act
          path="devices"
          method="DELETE"
          doing="Signing out…"
          done=""
          after={out}
          ask="Every device has to sign in again, this one too. Tokens go on working."
          yes="Sign out"
        >
          Sign out everywhere
        </Act>
      </div>
      <p class="small quiet">Tokens go on working. Stop them under API tokens.</p>
    </Part>
  );
}

/** Something to type elsewhere, with a button that copies it. */
export function Copied({ name, text }: { name: string; text: string }) {
  return (
    <div class="field copies">
      {name}
      <div>
        <code>{text}</code>
        <button
          type="button"
          aria-label={`Copy the ${name.toLowerCase()}`}
          onClick={() =>
            navigator.clipboard.writeText(text).then(
              () => toast("Copied."),
              () => toast("This browser does not let the page copy."),
            )
          }
        >
          {ICONS["copy"]}
        </button>
      </div>
    </div>
  );
}

function Tokens() {
  const { data, error, again, put } = useData<Token[]>("tokens", (w) => w === "tokens");
  const [name, setName] = useState("");
  const [made, setMade] = useState<{ name: string; token: string; address: string }>();
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  return (
    <Part name="API tokens" says="For your iPhone app or a script. Whoever has one can merge and release.">
      {made && (
        <div class="plate pad shown-once" ref={showIt}>
          <p class="title">For {made.name}</p>
          <p class="small quiet">Type both into it once. The token is shown only now.</p>
          <Copied name="Address" text={made.address} />
          <Copied name="Token" text={made.token} />
        </div>
      )}
      <Rows>
        {data.map((t) => (
          <Row
            key={t.id}
            name={t.name}
            says={
              <>
                {t.begin}…,{" "}
                {t.seen ? (
                  <>
                    used <Time at={t.seen} />
                  </>
                ) : (
                  "never used"
                )}
              </>
            }
          >
            <Act
              path={`tokens/${t.id}`}
              method="DELETE"
              doing="Stopping…"
              done={`${t.name} is stopped.`}
              after={(now: Token[]) => {
                put(() => now);
                setMade((m) => (m?.token.startsWith(t.begin) ? undefined : m));
              }}
              title={`Stop “${t.name}”?`}
              ask="Whatever uses it is signed out at once. It cannot be started again; you can make another."
              small
            >
              Stop it
            </Act>
          </Row>
        ))}
      </Rows>
      <form
        class="stack"
        onSubmit={(e) => {
          e.preventDefault();
        }}
      >
        <label class="field">
          What is the new one for?
          <input placeholder="iPhone app" maxLength={60} value={name} onInput={(e) => setName(e.currentTarget.value)} />
        </label>
        <Press
          kind="main"
          doing="Making it…"
          go={async () => {
            const { token, address, ...line } = await call<Token & { token: string; address: string }>("POST", "tokens", {
              name: name.trim() || "iPhone app",
            });
            put((now) => [line, ...now.filter((t) => t.id !== line.id)]);
            setMade({ name: line.name === "iPhone app" ? "the iPhone app" : line.name, token, address });
            setName("");
          }}
        >
          Make a token
        </Press>
      </form>
    </Part>
  );
}

// ---- what is the dashboard's own ---------------------------------------------------------------------

/** The settings with what was changed in them. They are read again whenever the page connects anew: that must not undo
 *  what is being typed. */
function usePrefs() {
  const { data, error, again } = useData<Prefs>("settings", (w) => w === "settings");
  const [prefs, keepPrefs] = useState<Prefs | undefined>(data);
  const typing = useRef(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (data && !typing.current) keepPrefs(data);
  }, [data]);
  const change = (now: Prefs) => {
    typing.current = true;
    keepPrefs(now);
  };
  /** Only what was changed here: the rest may be another by now, from another device. */
  const save = async (now: Partial<Pick<Prefs, "notify" | "auto_patch" | "auto_minor">>) => {
    setBusy(true);
    try {
      const zone = now.notify?.zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
      keepPrefs(await call<Prefs>("PUT", "settings", now.notify ? { ...now, notify: { ...now.notify, zone } } : now));
      typing.current = false;
      toast("Saved.");
    } catch (x) {
      refused(x, () => void save(now));
    } finally {
      setBusy(false);
    }
  };
  return { prefs, error, again, busy, change, save, keepPrefs };
}

/** What stands in the way of notifications here, and how it goes away. */
function InTheWay({ way }: { way: Way }) {
  if (way === "home")
    return (
      <div class="plate pad stack how-to">
        <h3>First put standards on the Home Screen</h3>
        <p>An iPhone lets only an app that was opened from there send notifications.</p>
        <ol>
          <li>
            Press <b>Share</b> in Safari’s bar.
          </li>
          <li>
            Choose <b>Add to Home Screen</b>, then <b>Add</b>.
          </li>
          <li>Open standards from the Home Screen, and come back to this page.</li>
        </ol>
      </div>
    );
  if (way === "refused")
    return (
      <div class="plate pad stack how-to">
        <h3>This device was told to say no</h3>
        <p>
          {bell.home()
            ? "Open the iPhone’s Settings, then Notifications, then standards, and allow them there. Then switch it on here."
            : "Press the sign in front of the address, allow notifications for this page, and load it again. Then switch it on here."}
        </p>
      </div>
    );
  return (
    <div class="plate pad stack how-to">
      <h3>This browser cannot do it</h3>
      <p>It has no notifications for web pages. Chrome, Edge, Firefox and Safari have.</p>
    </div>
  );
}

function Notifications() {
  const bells = useData<Ringing>("push", (w) => w === "push" || w === "devices");
  const [way, setWay] = useState(bell.way);
  const [turning, setTurning] = useState(false);
  // Whoever was in the system's settings comes back with another answer.
  useEffect(() => {
    const look = () => setWay(bell.way());
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, []);
  const now = bells.data;
  if (!now) return <Waiting like="settings" error={bells.error} again={bells.again} />;
  const here = now.on && way === "ready";
  const turn = async () => {
    setTurning(true);
    try {
      const then = here ? await hushHere() : await ringHere(now.key);
      if (then) {
        bells.put(() => then);
        toast(here ? "Notifications are off here." : "Notifications are on here.");
      }
    } catch (e) {
      refused(e, () => void turn());
    }
    setWay(bell.way());
    setTurning(false);
  };
  return (
    <Part name="Notifications">
      {way === "ready" ? (
        <Rows>
          <Row
            name="On this device"
            says={
              now.gone && !here
                ? "They ended: the push service no longer knows this browser. Switch it on again."
                : "Also while standards is closed"
            }
            on={here}
            busy={turning}
            flip={turn}
          />
        </Rows>
      ) : (
        <InTheWay way={way} />
      )}
      <Room when={here}>
        <div class="acts after-list">
          <Act path="push/test" doing="Sending…" done="The push service took it. It is here in a moment.">
            Send a test
          </Act>
        </div>
      </Room>
      {now.devices.length > 0 && (
        <section>
          <h2>Other devices that ring</h2>
          <Rows>
            {now.devices.map((d) => (
              <Row key={d.id} name={d.name}>
                <Act
                  path={`push/${d.id}`}
                  method="DELETE"
                  doing="Turning off…"
                  done={`${d.name} is quiet.`}
                  after={(now: Ringing) => bells.put(() => now)}
                  title={`Turn off ${d.name}?`}
                  ask="Only the device itself can turn them on again."
                  yes="Turn off"
                  small
                >
                  Turn off
                </Act>
              </Row>
            ))}
          </Rows>
        </section>
      )}
      <WhatRings />
    </Part>
  );
}

/** For every device: what is told, how soon, and when not. */
function WhatRings() {
  const { prefs, busy, change, save } = usePrefs();
  const said = useSaid(busy);
  const off = useOff();
  if (!prefs) return null;
  const n = prefs.notify;
  const set = (some: Partial<Notify>) => change({ ...prefs, notify: { ...n, ...some } });
  return (
    <section>
      <h2>What is told</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void save({ notify: prefs.notify });
        }}
      >
        <div class="plate pad stack">
          {RULES.map(([id, name, says]) => (
            <label class="field" key={id}>
              {name}
              <select
                value={n.rules[id] ?? UNSAID[id] ?? "off"}
                onChange={(e) => set({ rules: { ...n.rules, [id]: e.currentTarget.value as "instant" } })}
              >
                <option value="instant">At once</option>
                <option value="batched">Collected into one</option>
                <option value="off">Never</option>
              </select>
              <small>{says}</small>
            </label>
          ))}
          <label class="field">
            Minutes a collected one waits for more
            <input type="number" min="1" max="240" value={n.minutes} onInput={(e) => set({ minutes: Number(e.currentTarget.value) })} />
          </label>
          <label class="check">
            <input type="checkbox" checked={n.quiet} onChange={(e) => set({ quiet: e.currentTarget.checked })} />
            Hold them at night, and send them together in the morning
          </label>
          <Room when={n.quiet}>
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
          </Room>
        </div>
        <div class="acts" style={{ marginTop: "1.5rem" }}>
          <button class={`button main ${said ? "busy" : ""}`} disabled={busy || said || !!off} title={off} aria-busy={busy || said}>
            {said ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </section>
  );
}

function GitHubPage({ github }: { github: boolean }) {
  const { data: prefs, error, again } = useData<Prefs>("settings", (w) => w === "settings");
  const refused = new URLSearchParams(location.search).get("error");
  if (!prefs) return <Waiting like="settings" error={error} again={again} />;
  return (
    <Part name="GitHub">
      {refused && <p class="note bad">{refused}</p>}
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
    </Part>
  );
}

function Merging() {
  const { prefs, error, again, save, keepPrefs } = usePrefs();
  if (!prefs) return <Waiting like="settings" error={error} again={again} />;
  return (
    <Part name="Merging by itself">
      <Rows>
        <Row
          name="Patch updates"
          says="Dependabot’s, from 1.4.2 to 1.4.3, once everything passed."
          on={prefs.auto_patch}
          flip={() => save({ auto_patch: !prefs.auto_patch })}
        />
        <Row
          name="Minor updates"
          says="From 1.4.2 to 1.5.0. One below 1.0 or a major one always waits for you."
          on={prefs.auto_minor}
          flip={() => save({ auto_minor: !prefs.auto_minor })}
        />
      </Rows>
      <ReviewSwitch prefs={prefs} put={(now) => keepPrefs((p) => ({ ...p!, review: now.review }))} />
      {prefs.app && <Anyway prefs={prefs} put={(now) => keepPrefs((p) => ({ ...p!, merge_anyway: now.merge_anyway }))} />}
    </Part>
  );
}

function Log() {
  const { data, error } = useData<Done[]>("audit", (w) => w === "log");
  return (
    <Part name="What was done here" says="Every merge, rerun, release and change of a setting.">
      {!data ? (
        error ? (
          <Empty title="The log cannot be read">{error}</Empty>
        ) : (
          <Reading rows={4} />
        )
      ) : (
        data.length > 0 && (
          <Entries>
            {data.map((e) => (
              <Line
                key={e.at + e.action}
                title={`${e.action[0]!.toUpperCase()}${e.action.slice(1).replace(/-/g, " ")}`}
                lines={[e.target, e.by && `with ${e.by}`]}
                state={<Status of={e.error ? "failed" : "passed"} text={e.error ?? "Done"} />}
                when={<Time at={e.at} />}
              />
            ))}
          </Entries>
        )
      )}
    </Part>
  );
}

function About() {
  const version = useData<{ version: string }>("instance", () => false).data?.version;
  const source = useData<{ repository: string }>("standards", (w) => w === "standards").data?.repository;
  return (
    <Part name="About">
      <Rows>
        <Row name="Version" says={version ?? "…"} />
        <li>
          <a class="setting plain" href="/api/v1/openapi.json" target="_blank" rel="noreferrer">
            <span class="what">
              <span class="title">The API's description</span>
              <span class="under">Everything an app or a script can read and do here.</span>
            </span>
            {ICONS["after"]}
          </a>
        </li>
        {source && (
          <li>
            <a class="setting plain" href={`https://github.com/${source}`} target="_blank" rel="noreferrer">
              <span class="what">
                <span class="title">The source</span>
                <span class="under">{source}</span>
              </span>
              {ICONS["after"]}
            </a>
          </li>
        )}
      </Rows>
    </Part>
  );
}

export function SettingsPage({ at, github }: { at: URL; github: boolean }) {
  if (at.pathname.startsWith("/settings/agents/")) return <AgentPage />;
  switch (at.pathname.replace("/settings", "")) {
    case "/notifications":
      return <Notifications />;
    case "/passcode":
      return <PasscodePage />;
    case "/passcode/change":
      return <ChangePasscode />;
    case "/passcode/lock":
      return <LockPage at={at} />;
    case "/devices":
      return <Devices />;
    case "/agents":
      return <Agents />;
    case "/tokens":
      return <Tokens />;
    case "/github":
      return <GitHubPage github={github} />;
    case "/merging":
      return <Merging />;
    case "/repositories":
      return <StandardPage />;
    case "/machines":
      return <SourcesPage />;
    case "/machines/freestyle":
      return <SourcePage name="freestyle" />;
    case "/machines/instabox":
      return <SourcePage name="instabox" />;
    case "/mac":
      return <MacSettingsPage />;
    case "/log":
      return <Log />;
    case "/about":
      return <About />;
  }
  return <List github={github} />;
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
  return (
    <Late there={!!data?.app && !data.checks} class="deck">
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
    </Late>
  );
}

/** Whether what standards or GitHub could not finish may be merged. standards has GitHub allow it, repository by repository. */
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
            path="settings/merge-anyway"
            method="PUT"
            body={{ on: !on }}
            doing={on ? "Turning it off…" : "Turning it on…"}
            done={`It is ${on ? "off" : "on"}. standards changes the rule of every repository now, which takes a minute or two.`}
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
