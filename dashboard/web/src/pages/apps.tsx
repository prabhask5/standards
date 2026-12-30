// The owner's iPhone apps, onto the iPhones (../../../shelf.go): the list with what each one can do now, and how an
// iPhone is added. What an app has beside that stands on the page of its repository (iphone.tsx).
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { type AppPreview, call, type OnThis, type Phone, type PhoneApp, type Phones, useData } from "../api";
import { Waiting } from "../loading";
import { lower, raise } from "../motion";
import { fromHome, iPhone } from "../push";
import { go, Link } from "../router";
import { Act, Command, Empty, Entries, Entry, Press, Sheet, Status, Time, toast } from "../ui";
import { AppIcon, dayOf, daysLeft, Signs } from "./iphone";
import { Row } from "./settings";

export const usePhones = () => useData<Phones>("iphone", (w) => w === "iphone");

/** The device's own part. The demo puts itself in its place. */
export const device = {
  iPhone,
  /** iOS asks whether to install it. */
  open: (link: string) => void (location.href = link),
  /** Safari downloads a profile, and iOS asks about it. (The Home Screen's own window cannot take one; Safari can.) */
  profile: async (at: string): Promise<void> => void (location.href = fromHome() ? at.replace(/^https:/, "x-safari-https:") : at),
};

/** From how many days before the end the new signature is offered. */
const SOON = 45;
const until = (day: string) => Math.round((new Date(`${day}T23:59:59`).getTime() - Date.now()) / 86400_000 - 0.5);

type Stands = { state: ComponentChildren; press?: "Install" | "Update" | "Renew" | "Install again"; first?: boolean; says?: string };

/** How an app, or what a pull request makes of it, stands on this iPhone, and what can be done. */
function stands(here: OnThis | undefined, newest: string | undefined): Stands {
  const h = here ?? { state: "none", newer: false };
  if (h.state === "asked") return { state: <Status of="running" text="iOS asks whether to install it" />, first: true };
  if (h.state === "sending")
    return { state: <Status of="running" text={`Going onto this iPhone, ${Math.floor((h.share ?? 0) * 100)} %`} />, first: true };
  if (h.state === "finishing") return { state: <Status of="running" text="iOS puts it on the Home Screen" />, first: true };
  if (h.state === "stuck")
    return {
      state: <Status of="standards" text="iOS has not fetched it" />,
      press: "Install again",
      first: true,
      says: "It stops without a word when storage is full, or in Low Data Mode",
    };
  if (h.state === "none") return { state: <Status of="none" text="Not on this iPhone" />, press: "Install" };
  const left = h.ends ? until(h.ends) : 999;
  if (left < 0)
    return { state: <Status of="failed" text="Does not open any more" />, ...(h.newer ? { press: "Renew" as const } : {}), first: true };
  if (h.newer && h.version !== newest) return { state: <Status of="queued" text="New version" />, press: "Update", first: true };
  if (left <= SOON)
    return { state: <Status of="queued" text={daysLeft(left)} />, ...(h.newer ? { press: "Renew" as const, first: true } : {}) };
  return { state: <Status of="passed" text="Newest" /> };
}

/** Has iOS ask whether to install it. */
export function Install({
  app,
  pull = 0,
  main,
  again,
  children,
}: {
  app: PhoneApp;
  pull?: number;
  main?: boolean | undefined;
  again: () => void;
  children: ComponentChildren;
}) {
  return (
    <Press
      kind={main ? "main" : ""}
      doing="Asking…"
      go={async () => {
        const { link } = await call<{ link: string }>("POST", `iphone/${app.id}/install`, pull ? { pull } : {});
        again();
        device.open(link);
      }}
    >
      {children}
    </Press>
  );
}

export const Send = ({ app, pull = 0, again }: { app: PhoneApp; pull?: number; again: () => void }) => (
  <Act
    path={`iphone/${app.id}/send`}
    body={pull ? { pull } : {}}
    doing="Sending…"
    done="A notification is on your iPhone. Press it there."
    after={again}
  >
    Send to my iPhone
  </Act>
);

/** What can be done with an app now, on the device that shows it. */
export function InstallOr({ app, main, again }: { app: PhoneApp; main?: boolean; again: () => void }) {
  if (!app.newest) return null;
  if (device.iPhone() && !app.here) return null; // (which iPhone this is has to be said first)
  if (!device.iPhone()) return <Send app={app} again={again} />;
  const s = stands(app.here, app.newest.version);
  if (s.press)
    return (
      <Install app={app} main={main || s.first} again={again}>
        {s.press}
      </Install>
    );
  return app.here?.state === "has" && app.open ? (
    <a class="button" href={app.open}>
      Open
    </a>
  ) : null;
}

/** On how many iPhones the newest one is, for a device that is none of them. */
function Everywhere({ app, all }: { app: PhoneApp; all: Phones }) {
  const n = app.installed.filter((h) => !h.newer).length;
  const of = all.phones.length;
  if (!of) return <Status of="none" text="No iPhone is added yet" />;
  if (!app.installed.length) return <Status of="none" text="On no iPhone yet" />;
  return n >= of || n === app.installed.length ? (
    <Status of="passed" text={of > 1 ? `Newest, on ${n} of ${of} iPhones` : "Newest"} />
  ) : (
    <Status of="queued" text={of > 1 ? `Newest on ${n} of ${of} iPhones` : "New version"} />
  );
}

const versions = (app: PhoneApp, here: boolean) => {
  const v = app.newest?.version;
  if (!v) return "No version yet";
  const has = app.here?.version;
  if (!here) return v;
  return has === v ? `${v}, on this iPhone` : has ? `${v} is ready. This iPhone has ${has}` : v;
};

function AppLine({ app, all, again, here }: { app: PhoneApp; all: Phones; again: () => void; here: boolean }) {
  const s = here && app.newest ? stands(app.here, app.newest.version) : undefined;
  const wrong = app.trouble && !app.trouble.again;
  return (
    <Entry
      icon={<AppIcon of={app} />}
      to={`/repos/${app.repo}`}
      title={app.name}
      lines={[app.repo, s?.says ?? versions(app, here)]}
      when={app.newest && <Time at={app.newest.released} />}
      state={
        app.making ? (
          <Signs it={app.making} />
        ) : wrong ? (
          <Status of="failed" text="It could not be signed" />
        ) : s ? (
          s.state
        ) : app.newest ? (
          <Everywhere app={app} all={all} />
        ) : (
          <Status of="none" text="No version yet" />
        )
      }
      act={<InstallOr app={app} again={again} />}
    />
  );
}

export function PreviewActs({ app, p, again, main }: { app: PhoneApp; p: AppPreview; again: () => void; main?: boolean }) {
  if (p.making) return <Signs it={p.making} />;
  if (!p.ready)
    return (
      <Act
        path={`iphone/${app.id}/try`}
        body={{ pull: p.pull }}
        doing="Asking…"
        done="It is signed for your iPhone. That takes about a minute."
        after={again}
        kind={main ? "main" : ""}
      >
        Try it
      </Act>
    );
  if (!device.iPhone()) return <Send app={app} pull={p.pull} again={again} />;
  if (!p.here) return null;
  if (p.here.state === "has" && !p.here.newer)
    return (
      <a class="button" href={p.open}>
        Open
      </a>
    );
  if (["asked", "sending", "finishing"].includes(p.here.state)) return null;
  return (
    <Install app={app} pull={p.pull} main={main} again={again}>
      Install
    </Install>
  );
}

/** What a pull request makes of an app. */
export function PreviewLine({ app, p, again, named }: { app: PhoneApp; p: AppPreview; again: () => void; named?: boolean }) {
  const goes = p.ready && p.here && p.here.state !== "none" ? stands(p.here, p.here.newer ? "" : p.here.version).state : undefined;
  return (
    <Entry
      icon={<AppIcon of={app} pull />}
      to={`/pulls/${app.repo}/${p.pull}?tab=iphone`}
      title={named ? `${app.name} #${p.pull}` : p.title}
      lines={[named ? p.title : `#${p.pull}`, p.trouble ? `${p.trouble.title}. ${p.trouble.text}` : `Goes beside ${app.name}`]}
      when={<Time at={p.at} />}
      state={p.making ? undefined : (goes ?? (p.ready ? <Status of="passed" text="Ready" /> : <Status of="none" text="Can be tried" />))}
      act={<PreviewActs app={app} p={p} again={again} />}
    />
  );
}

const PHONE: Record<Phone["state"], string> = {
  new: "Apple is told about it",
  checking: "Apple looks at it, which can take a day",
  signing: "Your apps are signed for it",
  ready: "",
};

export function AppsPage() {
  const { data: all, error, again, put } = usePhones();
  const [of, setOf] = useState<Phone>();
  const sheet = useRef<HTMLDialogElement>(null);
  if (!all) return <Waiting like="list" error={error} again={again} />;
  const phone = device.iPhone();
  const here = phone && !!all.this;
  const first = (a: PhoneApp) => (here && stands(a.here, a.newest?.version).first ? 0 : 1);
  const apps = [...all.apps].sort((a, b) => first(a) - first(b));
  const previews = all.apps.flatMap((app) =>
    app.previews.filter((p) => p.ready || p.making || p.here?.state === "has").map((p) => ({ app, p })),
  );
  const show = (p: Phone) => {
    setOf(p);
    raise(sheet.current!);
  };
  return (
    <>
      <header class="head">
        <div>
          <h1>iPhone apps</h1>
          <p class="small">Your own apps, straight onto your iPhones.</p>
        </div>
      </header>
      {all.trouble && (
        <div class="plate pad notice">
          <p class="title">{all.trouble.title}</p>
          <p class="quiet">{all.trouble.text}</p>
          {all.trouble.link && (
            <div class="acts">
              <a class="button" href={all.trouble.link}>
                Open Apple
              </a>
            </div>
          )}
        </div>
      )}
      {phone && !all.this && <Which all={all} put={put} />}
      {apps.length + previews.length > 0 ? (
        <Entries>
          {apps.map((app) => (
            <AppLine key={app.id} app={app} all={all} again={again} here={here} />
          ))}
          {previews.map(({ app, p }) => (
            <PreviewLine key={`${app.id} ${p.pull}`} app={app} p={p} again={again} named />
          ))}
        </Entries>
      ) : (
        <Empty title="No repository has an app yet">
          An agent makes one in any repository: <code>standards iphone new</code> writes a small app that is built, tested and signed from
          its first merge on.
        </Empty>
      )}
      <section>
        <h2>Your iPhones</h2>
        <ul class="plate settings">
          {all.phones.map((p) => (
            <li key={p.id}>
              <button type="button" class="setting" onClick={() => show(p)}>
                <span class="what">
                  <span class="title">{p.name}</span>
                  <span class="under">
                    {(p.state === "new" && all.trouble ? "Waits for what is said above" : PHONE[p.state]) || (
                      <>
                        {p.id === all.this ? "This one" : "Added"}
                        {p.ios ? `, iOS ${p.ios}` : ""}
                        {p.id !== all.this && (
                          <>
                            , last here <Time at={p.seen ?? p.added} />
                          </>
                        )}
                      </>
                    )}
                  </span>
                </span>
              </button>
            </li>
          ))}
          <Row name="Add an iPhone" says={phone ? "Three steps, here on it" : "Three steps, on the iPhone itself"} to="/apps/add" />
        </ul>
        {all.membership && until(all.membership) <= 30 && (
          <p class="quiet below">Apple’s membership ends on {dayOf(all.membership)}. Without it nothing new can be signed.</p>
        )}
      </section>
      <Sheet at={sheet} title={of?.name ?? ""}>
        {of && <OnePhone key={of.id} of={of} all={all} put={put} shut={() => lower(sheet.current)} />}
      </Sheet>
    </>
  );
}

type Put = (change: (now: Phones | undefined) => Phones) => void;

function OnePhone({ of: p, all, put, shut }: { of: Phone; all: Phones; put: Put; shut: () => void }) {
  const [name, setName] = useState(p.name);
  const change = async (what: object) => {
    const now = await call<Phones>("PUT", `iphones/${p.id}`, what);
    put(() => now);
    shut();
  };
  return (
    <>
      <label class="field">
        Its name
        <input type="text" value={name} maxLength={40} onInput={(e) => setName(e.currentTarget.value)} />
      </label>
      <p class="quiet below">
        Added {dayOf(p.added)}
        {p.ios ? `, with iOS ${p.ios}` : ""}. Taken off the list, what is on it opens until its signature ends.
      </p>
      <div class="acts">
        <Press kind="main" doing="Saving…" go={() => change({ name })}>
          Save
        </Press>
        {device.iPhone() && all.this !== p.id && (
          <Press doing="Saving…" go={() => change({ this: true })}>
            This is it
          </Press>
        )}
        <Press
          kind="danger"
          doing="Removing…"
          go={async () => {
            const now = await call<Phones>("DELETE", `iphones/${p.id}`);
            put(() => now);
            shut();
            toast(`${p.name} is off the list.`);
          }}
        >
          Remove
        </Press>
      </div>
    </>
  );
}

/** The dashboard is on an iPhone, and does not know which. */
function Which({ all, put }: { all: Phones; put: Put }) {
  return (
    <div class="plate pad notice">
      <p class="title">Which iPhone is this?</p>
      <p class="quiet">Then this page can say what is on it, and install the rest.</p>
      <div class="acts">
        {all.phones.map((p) => (
          <Press
            key={p.id}
            doing="Saving…"
            go={async () => {
              const now = await call<Phones>("PUT", `iphones/${p.id}`, { this: true });
              put(() => now);
            }}
          >
            {p.name}
          </Press>
        ))}
        <Link to="/apps/add" class={`button ${all.phones.length ? "" : "main"}`}>
          {all.phones.length ? "Another one" : "Add this iPhone"}
        </Link>
      </div>
    </div>
  );
}

// ---- Adding an iPhone --------------------------------------------------------------------------------

interface Invite {
  profile: string;
  until: string;
}

/** Three steps, which go on by themselves: what happened on the iPhone shows here the moment it has. */
export function AddPhone() {
  const { data: all, error, again } = usePhones();
  const [invite, setInvite] = useState<Invite>();
  const [opened, setOpened] = useState(false);
  const [wrong, setWrong] = useState("");
  // Those that were there before are not the one that is added now.
  const had = useRef<Set<string> | undefined>(undefined);
  if (all && !had.current) had.current = new Set(all.phones.filter((p) => p.state === "ready").map((p) => p.id));
  useEffect(() => {
    call<Invite>("POST", "iphones").then(setInvite, (e: Error) => setWrong(e.message));
  }, []);
  if (!all) return <Waiting like="list" error={error} again={again} />;
  const it = all.phones.find((p) => !had.current!.has(p.id));
  const phone = device.iPhone();
  const step = !it ? (opened ? 1 : 0) : it.state === "ready" ? 3 : 2;
  const steps: [string, ComponentChildren][] = [
    ["Allow the profile", "iOS asks whether to download it. Press Allow, then Close."],
    [
      "Install it",
      "In Settings, at the top: Profile Downloaded. Press Install. It tells the iPhone's number, and takes itself away again.",
    ],
    [
      "The apps are signed for it",
      it?.state === "new" && all.trouble
        ? `${all.trouble.title}. ${all.trouble.text}`
        : it?.state === "checking"
          ? "Apple looks at a new iPhone first. That can take a day, and nothing is to do meanwhile."
          : "Apple is told, and each app is signed again. Nothing is to do.",
    ],
  ];
  return (
    <>
      <header class="head">
        <div>
          <h1>Add an iPhone</h1>
          <p class="small">Apple lets an app onto iPhones it knows by their number. This page sees by itself when each step is done.</p>
        </div>
      </header>
      {step === 3 ? (
        <div class="plate pad notice">
          <p class="title">{it!.name} is ready</p>
          <p class="quiet">What it can have is one press away.</p>
          <div class="acts">
            <Link to="/apps" class="button main">
              Show them
            </Link>
          </div>
        </div>
      ) : phone ? (
        !it && (
          <div class="acts begins">
            <button
              type="button"
              class={`button main ${invite ? "" : "busy"}`}
              disabled={!invite}
              onClick={() => {
                void device.profile(invite!.profile);
                setTimeout(() => setOpened(true), 600);
              }}
            >
              {opened ? "Once more" : "Begin"}
            </button>
          </div>
        )
      ) : (
        !it && (
          <div class="plate pad notice">
            <p class="title">Open this on the iPhone</p>
            <p class="quiet">In Safari there. It is good for half an hour, and for one iPhone.</p>
            {invite && <Command text={invite.profile} />}
          </div>
        )
      )}
      {wrong && <p class="wrong">{wrong}</p>}
      <ol class="plate entries">
        {steps.map(([name, says], i) => (
          <li class="entry" key={name}>
            <div class="what with-icon">
              <span class={`step ${i < step ? "is-done" : ""}`}>{i < step ? "✓" : i + 1}</span>
              <div>
                <p class="title">{name}</p>
                <p class="under">
                  <span>{says}</span>
                </p>
              </div>
            </div>
            <div class="how">
              {i < step ? <Status of="passed" text="Done" /> : i === step && (it || opened) ? <Status of="running" text="Waiting" /> : null}
            </div>
          </li>
        ))}
      </ol>
      {step < 3 && <p class="quiet">Cut off in the middle? Open this page again: it goes on by itself.</p>}
    </>
  );
}

/** Where a link into an app's page, from a notification or from the app itself, really leads. */
export function ToApp({ id, pull }: { id: string; pull: string }) {
  const { data: all, error, again } = usePhones();
  const app = all?.apps.find((a) => a.id === id);
  useEffect(() => {
    if (app) go(pull ? `/pulls/${app.repo}/${pull}?tab=iphone` : `/repos/${app.repo}`, true, "over");
  }, [app, pull]);
  if (all && !app)
    return (
      <>
        <header class="head">
          <h1>iPhone apps</h1>
        </header>
        <Empty title="There is no such app any more">
          Its repository has none now. <Link to="/apps">All your apps</Link>
        </Empty>
      </>
    );
  return <Waiting like="repo" error={error} again={again} />;
}
