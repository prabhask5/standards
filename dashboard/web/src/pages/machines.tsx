// The machines of GitHub's that agents have (../../../machines.go): whose each is, what it does, and an end to it.
import { type Machine, type Places, type Room, useData } from "../api";
import { Waiting } from "../loading";
import { Act, Dotted, Empty, Entries, Entry, Status, Time } from "../ui";
import { dayOf } from "./iphone";

const STANDS: Record<Machine["state"], [lamp: string, text: string]> = {
  waits: ["queued", "Waiting for GitHub"],
  preparing: ["running", "Getting ready"],
  works: ["running", "At work"],
  idle: ["none", "Idle"],
  elsewhere: ["running", "In use"],
  stopping: ["cancelled", "Ending"],
};
const SINCE: Record<Machine["state"], string> = {
  waits: "Requested",
  preparing: "Requested",
  works: "Began",
  idle: "Last used",
  elsewhere: "Requested",
  stopping: "Requested",
};

const MachineRow = ({ of: m, after }: { of: Machine; after: () => void }) => (
  <Entry
    href={m.url}
    title={m.repo}
    lines={[
      <Dotted>
        {m.system === "macos" ? "Mac" : "Linux"}
        {m.branch && <code>{m.branch}</code>}
      </Dotted>,
      m.what && (m.state === "preparing" ? m.what : <code>{m.what}</code>),
    ]}
    when={
      <>
        {SINCE[m.state]} <Time at={m.since} />
      </>
    }
    state={<Status of={STANDS[m.state][0]} text={STANDS[m.state][1]} />}
    act={
      <Act
        path={`machines/${m.repo}/${m.run}/stop`}
        kind="danger"
        doing="Ending…"
        done="It is ending. Whoever used it knows."
        after={after}
        off={m.state === "stopping" ? "It is ending already" : undefined}
        ask="What runs on it ends now, and files that are only there are gone. The agent is told that you ended it, and may ask for another."
      >
        Stop
      </Act>
    }
  />
);

const PlaceRow = ({ name, of: p }: { name: string; of: Places }) => (
  <div class="row">
    <div>
      <p class="title">{name}</p>
      <p class="under">
        <span>{`${p.going.length} of ${p.most} in use`}</span>
      </p>
    </div>
    {p.kept ? (
      <Status of="passed" text="One, though CI is waiting" />
    ) : p.room ? (
      <Status of="passed" text="Available" />
    ) : p.waits ? (
      <Status of="queued" text={p.waits === 1 ? "A CI job goes first" : `${p.waits} CI jobs go first`} />
    ) : (
      <Status of="none" text="All in use" />
    )}
  </div>
);

export function MachinesPage() {
  const { data, error, again } = useData<Room>("machines", (what) => what === "machines");
  if (!data) return <Waiting like="machines" error={error} again={again} />;
  const going = [...data.linux.going, ...data.macos.going].sort((a, b) => b.created.localeCompare(a.created));
  const { left, included, again: anew } = data.minutes;
  return (
    <>
      <header class="head">
        <div>
          <h1>Machines</h1>
          <p>GitHub's machines that your agents borrowed, for work their own is too small for. CI's machines are not shown here.</p>
        </div>
      </header>
      <section>
        {going.length === 0 ? (
          <Empty title="No machine is in use">
            An agent gets one with <code>standards machine run</code>. It shows here until it ends, by itself ten minutes after its last
            command.
          </Empty>
        ) : (
          <Entries>
            {going.map((m) => (
              <MachineRow of={m} after={again} key={`${m.repo}/${m.run}`} />
            ))}
          </Entries>
        )}
      </section>
      <section>
        <h2>Available now</h2>
        <div class="plate">
          <PlaceRow name="Linux" of={data.linux} />
          <PlaceRow name="Mac" of={data.macos} />
          <div class="row">
            <div>
              <p class="title">Private repositories</p>
              <p class="under">
                <span>{`Free minutes start over on ${dayOf(anew)}. A Mac uses ten a minute, and public repositories use none.`}</span>
              </p>
            </div>
            {left ? (
              <Status of="passed" text={`${left.toLocaleString("en")} of ${included.toLocaleString("en")} free minutes left`} />
            ) : (
              <Status of="failed" text="No free minutes left" />
            )}
          </div>
        </div>
      </section>
    </>
  );
}
