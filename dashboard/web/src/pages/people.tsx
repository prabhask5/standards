// Apps for chosen people (../../../people.go): who has a link, what is on their iPhone, and what is shared with them.
import type { ComponentChildren } from "preact";
import { useRef, useState } from "preact/hooks";
import { call, type Person, type PersonApp, type PhoneApp, type Phones } from "../api";
import { Waiting } from "../loading";
import { lower, raise } from "../motion";
import { back, go, Link } from "../router";
import { Act, Empty, Entries, Entry, Press, refused, Rows, Sheet, Status, Time, toast } from "../ui";
import { usePhones } from "./apps";
import { AppIcon, dayOf } from "./iphone";
import { Row } from "./settings";

const both = (all: string[]) => (all.length < 2 ? (all[0] ?? "Nothing") : `${all.slice(0, -1).join(", ")} and ${all.at(-1)}`);
const on = (phone: string) => `${/^iPhone/.test(phone) ? "an" : "a"} ${phone}`;

function stands(p: Person): [lamp: string, text: string] {
  switch (p.state) {
    case "waiting":
      return ["none", "Has not opened the link"];
    case "ended":
      return ["none", "The link has ended"];
    case "checking":
      return ["running", "Apple is checking the iPhone"];
    case "asks":
      return ["due", "Has a new iPhone"];
    case "left":
      return ["none", "Took the iPhone off"];
  }
  if (p.apps.some((a) => a.state === "over")) return ["failed", "An app has stopped opening"];
  if (p.apps.some((a) => a.state === "old")) return ["due", "An update is waiting"];
  if (p.apps.some((a) => a.state === "signing")) return ["running", "Is being signed"];
  if (p.apps.every((a) => a.state === "none")) return ["none", "Nothing installed yet"];
  return ["passed", "Has the newest"];
}

/** Below the owner's own iPhones: whom something is shared with. */
export function People({ all }: { all: Phones }) {
  if (!all.apps.length && !all.people.length) return null;
  return (
    <section>
      <h2>People</h2>
      {all.people.length > 0 && (
        <Entries>
          {all.people.map((p) => (
            <Entry
              key={p.id}
              to={`/apps/people/${p.id}`}
              title={p.name}
              lines={[p.state === "left" ? false : both(p.apps.map((a) => a.name)) + (p.phone ? `, on ${on(p.phone)}` : "")]}
              state={<Status of={stands(p)[0]} text={stands(p)[1]} />}
            />
          ))}
        </Entries>
      )}
      <Link to="/apps/share" class="button wide">
        Share with someone
      </Link>
      <p class="quiet below">
        {all.used} of the {all.most} iPhones Apple allows you this year.
      </p>
    </section>
  );
}

/** The apps with a switch each. */
function Which({
  all,
  has,
  turn,
  says,
}: {
  all: PhoneApp[];
  has: string[];
  turn: (id: string) => unknown;
  says: (a: PhoneApp) => ComponentChildren;
}) {
  return (
    <Rows>
      {all.map((a) => (
        <Row key={a.id} icon={<AppIcon of={a} />} name={a.name} says={says(a)} on={has.includes(a.id)} flip={() => turn(a.id)} />
      ))}
    </Rows>
  );
}
const newest = (a: PhoneApp) => a.newest?.version ?? "No version yet";

export function SharePage() {
  const { data: all, error, again, put } = usePhones();
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  const [has, setHas] = useState<string[]>();
  if (!all) return <Waiting like="hire" error={error} again={again} />;
  const chosen = has ?? (all.apps.length === 1 ? [all.apps[0]!.id] : []);
  const who = name.trim() || "They";
  return (
    <div class="column">
      <header class="head">
        <h1>Share with someone</h1>
      </header>
      <form class="stack form" onSubmit={(e) => e.preventDefault()}>
        <label class="field">
          Name
          <input type="text" value={name} maxLength={40} autocomplete="off" onInput={(e) => setName(e.currentTarget.value)} />
        </label>
        <div class="field">
          Apps
          <Which
            all={all.apps}
            has={chosen}
            says={newest}
            turn={(id) => setHas(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id])}
          />
        </div>
        <label class="field">
          A note, if you like
          <textarea rows={2} value={note} maxLength={300} onInput={(e) => setNote(e.currentTarget.value)} />
        </label>
        <Press
          kind="main"
          doing="Making the link…"
          off={!name.trim() ? "Say who it is for" : !chosen.length ? "Choose an app" : undefined}
          go={async () => {
            const p = await call<Person>("POST", "people", { name: name.trim(), note, apps: chosen });
            put((now) => ({ ...now!, people: [...(now?.people ?? []).filter((x) => x.id !== p.id), p] }));
            go(`/apps/people/${p.id}`, true, "over");
          }}
        >
          Make the link
        </Press>
        <p class="quiet">
          {who} {who === "They" ? "get" : "gets"} the app without any of your data. What GitHub says of its repository and what is new in it
          are on their page.
        </p>
      </form>
    </div>
  );
}

const line = (a: PersonApp | undefined, app: PhoneApp, p: Person): ComponentChildren => {
  if (!a || !p.phone) return newest(app);
  switch (a.state) {
    case "none":
      return "Not installed";
    case "signing":
      return "Is being signed for this iPhone";
    case "taken":
      return `${a.version}, not opened yet`;
    case "old":
      return `${a.version}, has not updated to ${a.newest}`;
    case "over":
      return `${a.version}, stopped opening on ${dayOf(a.ends!)}`;
    default:
      return (
        <>
          {a.version}, opened <Time at={a.seen!} />
        </>
      );
  }
};

/** What is said below the name. */
function How({ of: p }: { of: Person }) {
  if (p.state === "waiting") return <>Has not opened the link yet</>;
  if (p.state === "ended") return <>Did not open the link within a week</>;
  if (p.state === "left")
    return (
      <>
        Took the iPhone off <Time at={p.since!} />
      </>
    );
  return (
    <>
      {p.phone}, {p.state === "checking" ? "Apple is checking it" : `added ${dayOf(p.since!)}`}
    </>
  );
}

export function PersonPage({ id }: { id: string }) {
  const { data: all, error, again, put } = usePhones();
  const edit = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState("");
  if (!all) return <Waiting like="settings" error={error} again={again} />;
  const p = all.people.find((x) => x.id === id);
  if (!p)
    return (
      <Empty title="Nothing is shared here any more">
        The link opens nothing, and the apps close when they are next opened online. Whoever has apps now is listed under iPhone apps.
      </Empty>
    );
  const now = (to: Person) => put((was) => ({ ...was!, people: was!.people.map((x) => (x.id === to.id ? to : x)) }));
  const has = p.apps.map((a) => a.id);
  const change = (body: object) => call<Person>("PUT", `people/${p.id}`, body).then(now, refused);
  const copy = () =>
    navigator.clipboard.writeText(p.link).then(
      () => toast("Copied."),
      () => toast("This browser does not let the page copy."),
    );
  const sends = "share" in navigator;
  const send = () =>
    void navigator.share({ url: p.link, text: `${both(p.apps.map((a) => a.name))}, for your iPhone` }).catch(() => undefined);
  const gone = p.state === "left";
  return (
    <div class="column person">
      <header class="head">
        <div>
          <h1>{p.name}</h1>
          <p class="quiet">
            <How of={p} />
          </p>
        </div>
        {!gone && (
          <div class="acts">
            <button
              type="button"
              class="button"
              onClick={() => {
                setName(p.name);
                setNote(p.note ?? "");
                raise(edit.current!);
              }}
            >
              Edit
            </button>
          </div>
        )}
      </header>
      {p.state === "asks" && (
        <div class="plate pad problem">
          <div>
            <p class="title">
              <Status of="due" text={`${p.name} has a new iPhone`} />
            </p>
            <p class="quiet">{`${/^iPhone/.test(p.new!) ? "An" : "A"} ${p.new} opened the link. Allowed, the apps move there, and the ${p.phone} opens them no longer.`}</p>
          </div>
          <div class="acts">
            <Act<Person>
              path={`people/${p.id}/allow`}
              body={{ yes: true, phone: p.new_id }}
              kind="main"
              doing="Allowing…"
              done="It is allowed, and Apple is told."
              after={now}
            >
              Allow
            </Act>
            <Act<Person>
              path={`people/${p.id}/allow`}
              body={{ yes: false }}
              doing="Refusing…"
              done="It stays with the one before."
              after={now}
            >
              Refuse
            </Act>
          </div>
        </div>
      )}
      {p.state === "ended" ? (
        <div class="acts link-acts">
          <Act<Person>
            path={`people/${p.id}`}
            method="PUT"
            body={{ link: true }}
            kind="main"
            doing="Making it…"
            done="There is a new link."
            after={now}
          >
            Make a new link
          </Act>
        </div>
      ) : (
        !gone && (
          <section>
            <h2>{p.name}’s link</h2>
            <code class="link">{p.link.replace(/^https:\/\//, "")}</code>
            <div class="acts link-acts">
              {sends && p.state === "waiting" ? (
                <>
                  <button type="button" class="button main" onClick={send}>
                    Send the link
                  </button>
                  <button type="button" class="button" onClick={copy}>
                    Copy
                  </button>
                </>
              ) : (
                <>
                  <button type="button" class="button main" onClick={copy}>
                    Copy the link
                  </button>
                  {sends && (
                    <button type="button" class="button" onClick={send}>
                      Send
                    </button>
                  )}
                </>
              )}
            </div>
            <p class="quiet below">
              {p.state === "waiting"
                ? `It works on one iPhone, the first to open it, until ${dayOf(p.until!)}.`
                : `Always the same one. It opens ${p.name}’s apps on the ${p.phone} only.`}
            </p>
          </section>
        )
      )}
      {!gone && (
        <section>
          <h2>Apps</h2>
          <Which
            all={all.apps}
            has={has}
            says={(a) =>
              line(
                p.apps.find((x) => x.id === a.id),
                a,
                p,
              )
            }
            turn={(app) => {
              const to = has.includes(app) ? has.filter((x) => x !== app) : [...has, app];
              if (!to.length) return void toast("The last one: stop sharing instead.");
              return change({ apps: to });
            }}
          />
        </section>
      )}
      <Act<Phones>
        path={`people/${p.id}`}
        method="DELETE"
        kind="danger"
        doing={gone ? "Removing…" : "Stopping…"}
        done={gone ? `${p.name} is off the list.` : `Nothing is shared with ${p.name} any more.`}
        title={gone ? undefined : `Stop sharing with ${p.name}?`}
        ask={
          gone
            ? undefined
            : p.phone
              ? `${p.apps.length === 1 ? `${p.apps[0]!.name} closes` : "The apps close"} the next time ${p.name} opens ${p.apps.length === 1 ? "it" : "them"} online. There are no more updates.`
              : "The link opens nothing from then on."
        }
        after={(to) => {
          back();
          put(() => to);
        }}
      >
        {gone ? "Remove from the list" : "Stop sharing"}
      </Act>
      <Sheet at={edit} title={p.name}>
        <div class="stack">
          <label class="field">
            Name
            <input type="text" value={name} maxLength={40} onInput={(e) => setName(e.currentTarget.value)} />
          </label>
          <label class="field">
            A note on their page
            <textarea rows={2} value={note} maxLength={300} onInput={(e) => setNote(e.currentTarget.value)} />
          </label>
        </div>
        <div class="acts">
          <Press
            kind="main"
            doing="Saving…"
            go={async () => {
              now(await call<Person>("PUT", `people/${p.id}`, { name, note }));
              lower(edit.current);
            }}
          >
            Save
          </Press>
          <button type="button" class="button" onClick={() => lower(edit.current)}>
            Stay
          </button>
        </div>
      </Sheet>
    </div>
  );
}
