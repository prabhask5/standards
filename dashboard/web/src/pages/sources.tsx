// Settings → Free machines (../../../sources.go): the services other than GitHub that have machines for nothing. Each has a
// page that says what one gets, what to do for it, and, once there is a key, what was tried there and how it went.
import type { ComponentChildren } from "preact";
import { useState } from "preact/hooks";
import { call, type Room, type Source, type SourceState, useData } from "../api";
import { Waiting } from "../loading";
import { Act, Press, Status, toast } from "../ui";
import { dayOf } from "./iphone";
import { hoursLeft } from "./machines";
import { Part, Row } from "./settings";

export const useSources = () => useData<Source[]>("sources", (w) => w === "machines");

const Out = ({ to, children }: { to: string; children: string }) => (
  <a href={to} target="_blank" rel="noreferrer">
    {children}
  </a>
);

/** What one gets there, what it costs, and how to come to a key. */
const ABOUT: Record<Source["name"], { short: string; gives: string[]; costs: ComponentChildren; steps: ComponentChildren[] }> = {
  freestyle: {
    short: "50 hours a month at full speed. No card",
    gives: [
      "50 hours a month of a Linux machine with 4 cores and 8 GB, at full speed",
      "A job can run for as long as it takes, not only for GitHub's 6 hours",
      "The machine sleeps between two jobs. That uses no hours, and everything built on it stays",
    ],
    costs: "It asks for no card. Leave it like that: without one nothing can be charged, and when the hours are used up it stops.",
    steps: [
      <>
        Open <Out to="https://dash.freestyle.sh">dash.freestyle.sh</Out> and sign up. Skip whatever asks for a card.
      </>,
      <>
        Make an API key there and call it <code>standards</code>. If you find no place for it, these two lines make one in a terminal:{" "}
        <code>npx freestyle@latest login</code>, then <code>npx freestyle@latest tokens create standards</code>
      </>,
      <>Copy the key and paste it here.</>,
    ],
  },
  instabox: {
    short: "No limit of hours, slower after one. Wants a card",
    gives: [
      "One Linux machine with 4 cores and 8 GB, and no limit of hours",
      "After about an hour at full load it can be slowed down, to one core at the least",
      "After 8 hours of work it has to rest for some minutes. Your job waits, and goes on where it was",
    ],
    costs:
      "It wants a card before the first machine, to know that you are somebody. It says that the card is not charged and the plan stays free. Before each machine the dashboard asks whether you are still on the free plan, and uses it on no other.",
    steps: [
      <>
        Open <Out to="https://dashboard.instabox.sh">dashboard.instabox.sh</Out> and sign up. Stay on the free plan.
      </>,
      <>
        Add a card at <Out to="https://dashboard.instabox.sh/card">dashboard.instabox.sh/card</Out>. If you would rather not, use Freestyle
        alone.
      </>,
      <>
        Make a key at <Out to="https://dashboard.instabox.sh/api-keys">dashboard.instabox.sh/api-keys</Out>, with full access.
      </>,
      <>Copy the key, which begins with ibk_, and paste it here.</>,
    ],
  },
};

const LAMP: Record<SourceState, string> = {
  waits: "queued",
  running: "running",
  passed: "passed",
  failed: "failed",
  without: "skipped",
  skipped: "skipped",
};
/** What each check is called, and where it says something else: when it went another way. */
const CHECK: Record<Source["checks"][number]["name"], [name: string, without?: string]> = {
  key: ["The key works"],
  start: ["A machine starts"],
  reach: ["It reaches this dashboard"],
  tools: ["It has what a build needs"],
  kvm: ["Android's emulator and virtual machines run on it", "No Android emulator or virtual machines. Those stay on GitHub"],
  sleep: ["It sleeps, and wakes up where it was"],
  remove: ["It is gone again"],
};

const stands = (x: Source): [lamp: string, text: string] =>
  x.trying
    ? ["running", "Being checked"]
    : x.ready
      ? ["passed", "Connected"]
      : x.connected
        ? ["failed", "Not in use"]
        : ["none", "Not connected"];

export function SourcesPage() {
  const { data, error, again } = useSources();
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  return (
    <Part name="Free machines" says="Where machines for big jobs come from. GitHub's are used first, and none of them costs anything.">
      <ul class="plate settings">
        <Row name="GitHub" says="Linux and Mac, for up to 5 h 50 min each">
          <Status of="passed" text="Connected" />
        </Row>
        {data.map((x) => {
          const [lamp, text] = stands(x);
          return (
            <Row
              key={x.name}
              name={x.title}
              to={`/settings/machines/${x.name}`}
              says={
                <>
                  {ABOUT[x.name].short}
                  <br />
                  <Status of={lamp} text={text} />
                </>
              }
            />
          );
        })}
      </ul>
      <Chats />
    </Part>
  );
}

/** For a session that may go to GitHub and nowhere else, as a chat on claude.ai until it is let. */
function Chats() {
  const { data, again } = useData<Room>("machines", (w) => w === "machines");
  const [owner = ""] = (useData<{ repository: string }>("standards").data?.repository ?? "").split("/");
  if (!data) return null;
  const name = `${owner}/standards-line`;
  return (
    <section>
      <h2>Chats that reach only GitHub</h2>
      <p class="quiet">
        A chat on claude.ai goes only where you let it. Let it come here: on claude.ai under Settings, Capabilities, Allow network egress,
        add <b>{location.host}</b> to the allowed domains, and begin a new chat.
      </p>
      <ul class="plate settings">
        <Row
          name="Until then, over GitHub"
          says={
            data.post === "private" ? (
              <Status of="passed" text={`Through ${name}, some seconds slower`} />
            ) : data.post === "public" ? (
              <Status of="failed" text={`${name} is public, so it is not used. Make it private`} />
            ) : (
              "A private repository of yours carries what is asked for, some seconds slower. Nothing is ever read from it but that"
            )
          }
        >
          {data.post !== "private" && (
            <a
              class="button small"
              target="_blank"
              rel="noreferrer"
              onClick={() => setTimeout(again, 20_000)}
              href={
                data.post === "public"
                  ? `https://github.com/${name}/settings`
                  : `https://github.com/new?name=standards-line&visibility=private&description=${encodeURIComponent("what sessions ask of standards")}`
              }
            >
              {data.post === "public" ? "Its settings" : "Make it"}
            </a>
          )}
        </Row>
      </ul>
    </section>
  );
}

function Checks({ of: x }: { of: Source }) {
  return (
    <section>
      <h2>What was checked</h2>
      <ul class="plate checks">
        {x.checks.map((c) => {
          const [name, without] = CHECK[c.name];
          return (
            <li key={c.name}>
              <Status
                of={LAMP[c.state]}
                text={
                  c.name === "key" && x.name === "instabox"
                    ? "The key works, and the plan is free"
                    : (c.state === "without" && without) || name
                }
              />
              {c.says && <p class="under">{c.says}</p>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function SourcePage({ name }: { name: Source["name"] }) {
  const { data, error, again, put } = useSources();
  const [key, setKey] = useState("");
  const [anew, setAnew] = useState(false);
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  const x = data.find((s) => s.name === name)!;
  const about = ABOUT[name];
  const now = (all: Source[]) => put(() => all);
  const [lamp, text] = stands(x);
  return (
    <Part name={x.title} says={<Status of={lamp} text={text} />}>
      {(!x.connected || anew) && (
        <>
          <section>
            <h2>What you get</h2>
            <ul class="gives">
              {about.gives.map((g) => (
                <li key={g}>{g}</li>
              ))}
            </ul>
            <p class="note">{about.costs}</p>
          </section>
          <section>
            <h2>What to do</h2>
            <ol class="plate steps">
              {about.steps.map((s, i) => (
                <li key={i}>
                  <div>{s}</div>
                </li>
              ))}
            </ol>
            <form class="stack" onSubmit={(e) => e.preventDefault()}>
              <label class="field">
                {`The key from ${x.title}`}
                <input
                  type="password"
                  class="mono"
                  autocomplete="off"
                  autocapitalize="off"
                  spellcheck={false}
                  value={key}
                  onInput={(e) => setKey(e.currentTarget.value)}
                />
                <small>It stays on this server. No agent, no machine and no page is ever shown it.</small>
              </label>
              <Press
                kind="main"
                doing="Connecting…"
                go={async () => {
                  now(await call<Source[]>("POST", `sources/${name}`, { key }));
                  setKey("");
                  setAnew(false);
                  window.scrollTo(0, 0);
                }}
              >
                Connect
              </Press>
              <p class="small quiet">
                Then everything a job needs is tried there once: a machine starts, sleeps, wakes up and is removed. It takes a minute or
                two.
              </p>
            </form>
          </section>
        </>
      )}
      {x.connected && !anew && (
        <>
          {x.ready && x.hours && (
            <section>
              <h2>This month</h2>
              <div class="plate pad">
                <p class="title strong">{hoursLeft(x.hours)}</p>
                <p class="under">{`They start over on ${dayOf(x.hours.again)}. The last ones are kept back, so that no job is cut off.`}</p>
                <div class={`fuel ${x.hours.left < x.hours.of / 5 ? "low" : ""}`}>
                  <i style={{ width: `${(100 * x.hours.left) / x.hours.of}%` }} />
                </div>
              </div>
            </section>
          )}
          <Checks of={x} />
          <section>
            <h2>What may go there</h2>
            <ul class="plate settings">
              <Row
                name="Private repositories too"
                says={
                  x.private
                    ? `Their code goes to machines of ${x.title} while a job runs, and is deleted with the machine.`
                    : `Off. Only the code of public repositories goes to ${x.title}.`
                }
                on={x.private}
                flip={() => {
                  now(data.map((s) => (s === x ? { ...x, private: !x.private } : s))); // (it is turned at once, and back where that fails)
                  call<Source[]>("POST", `sources/${name}`, { private: !x.private }).then(now, (e: Error) => {
                    toast(e.message);
                    void again();
                  });
                }}
              />
            </ul>
          </section>
          <div class="acts last">
            <Act path={`sources/${name}/check`} doing="Checking…" done="" after={now} off={x.trying ? "It is being checked" : undefined}>
              Check again
            </Act>
            <button type="button" class="button" onClick={() => setAnew(true)}>
              Use another key
            </button>
            <Act
              path={`sources/${name}`}
              method="DELETE"
              kind="danger"
              doing="Disconnecting…"
              done={`${x.title} is not used any more.`}
              after={now}
              ask={`Its machines end now, with what runs on them, and then the key is forgotten here. Delete it at ${x.title} after that.`}
            >
              Disconnect
            </Act>
          </div>
        </>
      )}
    </Part>
  );
}
