import { useEffect, useState } from "preact/hooks";
import { type Agent, type AgentAsking, call, type Entry as Done, useData } from "../api";
import { Waiting } from "../loading";
import { address, back, go, usePlace } from "../router";
import { Act, Empty, Entries, Entry, Press, Rows, Status, Time } from "../ui";
import { Copied, Part, Row } from "./settings";

const EVERYDAY = "Run again, stop, try an app, start a machine, let a test out of quarantine";
const LASTING = "Merge, release, withdraw, share an app, change a setting";

const may = (a: Agent) =>
  a.daily && a.lasting
    ? "May do everything"
    : a.lasting
      ? "May read, and do what lasts"
      : a.daily
        ? "May read, and do everyday things"
        : "May only read";

/** What it may do beside reading. */
function May({ daily, lasting, turn }: { daily: boolean; lasting: boolean; turn: (to: { daily: boolean; lasting: boolean }) => unknown }) {
  return (
    <Rows>
      <Row name="Read everything" says="Pull requests, runs, logs, tests, metrics, machines, apps, settings">
        <span class="quiet small">Always</span>
      </Row>
      <Row name="Everyday actions" says={EVERYDAY} on={daily} flip={() => turn({ daily: !daily, lasting })} />
      <Row name="Actions that last" says={LASTING} on={lasting} flip={() => turn({ daily, lasting: !lasting })} />
    </Rows>
  );
}

/** A program sent the browser here: it wants to be connected (agents.go). */
export function Authorize({ at }: { at: URL }) {
  const [ask, setAsk] = useState<AgentAsking>();
  const [no, setNo] = useState("");
  const [to, setTo] = useState({ daily: true, lasting: true });
  useEffect(() => {
    call<AgentAsking>(
      "POST",
      "agents/asks",
      Object.fromEntries(WANTS.flatMap((k) => (at.searchParams.get(k) ? [[k, at.searchParams.get(k)!]] : []))),
    ).then(setAsk, (e: Error) => setNo(e.message));
  }, []);
  const answer = async (yes: boolean) => {
    const { to: next } = await call<{ to: string }>("POST", `agents/asks/${ask!.id}`, { yes, ...to });
    // (it goes on where the program is; a page of this dashboard needs no other load)
    const own = location.origin + address("/");
    if (next.startsWith(own)) go(`/${next.slice(own.length)}`, false, "over");
    else {
      location.assign(next);
      await new Promise((done) => window.setTimeout(done, 10_000));
    }
  };
  return (
    <main class="gate asks">
      {no ? (
        <div class="column">
          <header class="head">
            <h1>It was not connected</h1>
            <p class="quiet">{no}</p>
          </header>
          <button type="button" class="button wide" onClick={() => go("/", false, "over")}>
            Go to the start
          </button>
        </div>
      ) : !ask ? (
        <Waiting like="settings" error="" again={() => undefined} />
      ) : (
        <div class="column">
          <header class="head">
            <h1>Connect {ask.name} to standards</h1>
            <p class="quiet">{ask.host}, asked for just now</p>
          </header>
          <May {...to} turn={setTo} />
          <p class="quiet">It never sees or changes your passcode, passkeys, devices or tokens.</p>
          <div class="acts">
            <Press kind="main" doing="Connecting…" go={() => answer(true)}>
              Connect
            </Press>
            <Press doing="Cancelling…" go={() => answer(false)}>
              Cancel
            </Press>
          </div>
        </div>
      )}
    </main>
  );
}
const WANTS = ["client_id", "redirect_uri", "response_type", "code_challenge", "code_challenge_method", "state", "resource"];

const useAgents = () => useData<Agent[]>("agents", (w) => w === "agents");

/** What was done by those that are connected, or by one of them. */
function Did({ by }: { by: string[] }) {
  const { data } = useData<Done[]>("audit", (w) => w === "log");
  const did = data?.filter((e) => e.by && by.includes(e.by)).slice(0, 20) ?? [];
  if (!did.length) return null;
  return (
    <section>
      <h2>{by.length === 1 ? "What it did" : "What they did"}</h2>
      <Entries>
        {did.map((e) => (
          <Entry
            key={e.at + e.action}
            title={`${e.action[0]!.toUpperCase()}${e.action.slice(1).replace(/-/g, " ")}`}
            lines={[e.target, by.length > 1 && e.by]}
            state={<Status of={e.error ? "failed" : "passed"} text={e.error ?? "Done"} />}
            when={<Time at={e.at} />}
          />
        ))}
      </Entries>
    </section>
  );
}

export function Agents() {
  const { data, error, again } = useAgents();
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  return (
    <Part name="Connected agents">
      {data.length > 0 && (
        <Rows>
          {data.map((a) => (
            <Row
              key={a.id}
              name={a.name}
              says={
                <>
                  Used <Time at={a.seen} />. {may(a)}
                </>
              }
              to={`/settings/agents/${a.id}`}
            />
          ))}
        </Rows>
      )}
      <section>
        <h2>{data.length ? "Connect another" : "Connect one"}</h2>
        <Copied name="Address" text={`${location.origin}/mcp`} />
        <p class="small quiet">Paste it into Claude or ChatGPT as a custom connector. A page here asks you before anything is allowed.</p>
      </section>
      <Did by={data.map((a) => a.name)} />
    </Part>
  );
}

export function AgentPage() {
  const id = usePlace().pathname.split("/")[3];
  const { data, error, again, put } = useAgents();
  if (!data) return <Waiting like="settings" error={error} again={again} />;
  const a = data.find((x) => x.id === id);
  if (!a) return <Empty title="It is not connected any more" />;
  return (
    <Part
      name={a.name}
      says={
        <>
          {a.host}, connected <Time at={a.made} />
        </>
      }
    >
      <May {...a} turn={async (to) => put(await call<Agent[]>("PUT", `agents/${a.id}`, to).then((now) => () => now))} />
      <Did by={[a.name]} />
      <Act
        path={`agents/${a.id}`}
        method="DELETE"
        doing="Disconnecting…"
        done={`${a.name} is disconnected.`}
        after={(now: Agent[]) => {
          back();
          put(() => now);
        }}
        title={`Disconnect ${a.name}?`}
        ask="It reads and does nothing here from then on. It can ask to be connected again."
        kind="danger"
      >
        Disconnect
      </Act>
    </Part>
  );
}
