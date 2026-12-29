import { type ComponentChildren } from "preact";
import { useState } from "preact/hooks";
import { call, Refused, warm } from "../api";
import { ICONS } from "../icons";
import { Door, Keypad, LEAST, MOST, NOTHING, OPENS, type Tried } from "../keypad";
import { addPasskey, enterWithPasskey, keys, waved } from "../passkey";
import { BASE } from "../mode";
import { go } from "../router";
import { Press } from "../ui";

/** What the page asks first: who is there, and what the way in looks like. */
export interface Session {
  passcode: boolean;
  /** How many digits it has: the last one sends it. 0 while that is not known. */
  digits: number;
  signed_in: boolean;
  /** The owner is in, and is to choose a passcode now. */
  choose: boolean;
  github: boolean;
  passkey: boolean;
  /** Seconds until a passcode is looked at again. */
  wait: number;
}

/** Sends something once at a time, and says what was wrong with it. */
export function useTries(wait = 0) {
  const [tried, setTried] = useState<Tried>({ ...NOTHING, until: wait ? Date.now() + wait * 1000 : 0 });
  const [busy, setBusy] = useState(false);
  const refuse = (text: string, seconds = 0) => setTried(({ n }) => ({ n: n + 1, text, until: Date.now() + seconds * 1000 }));
  const send = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
    } catch (x) {
      if (!waved(x)) refuse((x as Error).message, x instanceof Refused ? x.wait : 0);
    } finally {
      setBusy(false);
    }
  };
  return { tried, busy, send, refuse };
}

export function SignIn({ session, done }: { session: Session; done: () => void }) {
  const { tried, busy, send } = useTries(session.wait);
  const [right, setRight] = useState(false);
  // The train goes by while the first page is read behind it.
  const open = () => {
    setRight(true);
    warm("home");
    window.setTimeout(done, OPENS());
  };
  return (
    <Door
      {...{ tried, busy, right }}
      digits={session.digits}
      send={(passcode) => void send(() => call("POST", "session", { passcode }).then(open))}
      passkey={session.passkey && keys.can() ? () => void send(() => enterWithPasskey().then(open)) : undefined}
    />
  );
}

/** A page of its own with the keypad, where a passcode is chosen or changed. */
function Asks({ title, says, back, children }: { title: string; says: string; back?: () => void; children: ComponentChildren }) {
  return (
    <div class="chooses">
      {back && (
        <button type="button" class="back shown" onClick={back}>
          {ICONS["before"]}
          <span>Back</span>
        </button>
      )}
      <h1>{title}</h1>
      <p class="quiet">{says}</p>
      {children}
    </div>
  );
}

/** Chooses a passcode, twice, and changes the one there is where that is asked for first. */
export function Choose({
  now,
  digits = 0,
  send: keep,
  back,
  framed,
}: {
  /** The one there is comes first. */
  now?: boolean;
  /** How many digits that one has. */
  digits?: number;
  send: (it: { now: string; passcode: string }) => Promise<unknown>;
  back?: () => void;
  /** The page around it has a way back already. */
  framed?: boolean;
}) {
  const [step, setStep] = useState<"now" | "new" | "again">(now ? "now" : "new");
  const [had, setHad] = useState("");
  const [long, setLong] = useState(LEAST);
  const [chosen, setChosen] = useState("");
  const { tried, busy, send, refuse } = useTries();
  if (step === "now")
    return (
      <Asks title="The one you have" says="Then you choose the new one." back={back}>
        <Keypad
          key="now"
          {...{ digits, tried, busy }}
          send={(code) =>
            void send(async () => {
              await call("POST", "passcode/check", { passcode: code });
              setHad(code);
              setStep("new");
            })
          }
        />
      </Asks>
    );
  if (step === "new")
    return (
      <Asks title="Choose a passcode" says="Six digits, or more. It opens standards on every device." back={framed ? undefined : back}>
        <Keypad
          key="new"
          digits={long}
          {...{ tried, busy }}
          longer={() => setLong((n) => Math.min(MOST, n + 1))}
          send={(code) => {
            setChosen(code);
            setStep("again");
          }}
        />
      </Asks>
    );
  return (
    <Asks title="Once more" says="The same digits, to be sure." back={framed ? undefined : () => setStep("new")}>
      <Keypad
        key="again"
        digits={chosen.length}
        {...{ tried, busy }}
        send={(code) => {
          if (code !== chosen) {
            setStep("new");
            refuse("Those were two different ones.");
            return;
          }
          void send(async () => {
            try {
              await keep({ now: had, passcode: code });
            } catch (e) {
              if (now) setStep("now"); // (what was wrong is the one before)
              throw e;
            }
          });
        }}
      />
    </Asks>
  );
}

/** The first visit of all: the key that shows whose server this is, a passcode, twice, and the offer of a passkey. */
export function SetUp({ session, done }: { session: Session; done: () => void }) {
  // The link `standards setup dashboard` gave has the key in it.
  const given = /^\/first\/([\w-]+)$/.exec(location.pathname.slice(BASE.length))?.[1] ?? "";
  const [key, setKey] = useState(given);
  const [step, setStep] = useState<"key" | "choose" | "offer">(session.signed_in || given ? "choose" : "key");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (step === "choose")
    return (
      <main class="gate">
        <Choose
          send={async ({ passcode }) => {
            try {
              await call("PUT", "passcode", { key: key.trim(), passcode });
            } catch (e) {
              if (!session.signed_in && /key/.test((e as Error).message)) {
                setError((e as Error).message);
                setStep("key");
                return;
              }
              throw e;
            }
            if (given) go("/", true);
            if (keys.can() && !session.passkey) setStep("offer");
            else done();
          }}
          back={session.signed_in ? undefined : () => setStep("key")}
        />
      </main>
    );
  if (step === "offer") return <Offer done={done} />;
  return (
    <main class="gate">
      <form
        class="stack"
        onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          call("POST", "session/key", { key: key.trim() })
            .then(
              () => setStep("choose"),
              (x: Error) => setError(x.message),
            )
            .finally(() => setBusy(false));
        }}
      >
        <h1>Set up standards</h1>
        <label class="field">
          Setup key
          <input required autocomplete="off" autocapitalize="off" value={key} onInput={(e) => setKey(e.currentTarget.value)} />
          <small>
            It is in the file .env that <code>standards setup dashboard</code> wrote, as SETUP_KEY. Without that file it is in the
            container's log, on the line that says “no passcode is set yet”.
          </small>
        </label>
        <p role="alert" class="refusal">
          {error}
        </p>
        <button class={`button main ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy}>
          {busy ? "Checking…" : "Continue"}
        </button>
      </form>
    </main>
  );
}

/** After a passcode was chosen: one page that offers a passkey, once. */
function Offer({ done }: { done: () => void }) {
  const [error, setError] = useState("");
  return (
    <main class="gate offers">
      <div class="offer">
        <span class="big">{ICONS["passkey"]}</span>
        <h1>Add a passkey?</h1>
        <p class="quiet">Then Face ID or Touch ID opens standards here. Your passcode goes on working, on every device.</p>
        <p role="alert" class="refusal">
          {error}
        </p>
      </div>
      <div class="stack">
        <Press
          kind="main"
          doing="Waiting for your device…"
          go={async () => {
            setError("");
            try {
              await addPasskey();
              done();
            } catch (e) {
              if (!waved(e)) setError((e as Error).message);
            }
          }}
        >
          {ICONS["passkey"]}
          Add a passkey
        </Press>
        <button type="button" class="button" onClick={done}>
          Not now
        </button>
        <p class="small quiet">You can add one later, in Settings under Passcode.</p>
      </div>
    </main>
  );
}

/** Makes the GitHub App: a form GitHub itself answers, so no key is copied by hand. */
export function Connect() {
  const [form, setForm] = useState<{ action: string; manifest: unknown }>();
  if (form)
    return (
      <form action={form.action} method="post" ref={(f) => f?.submit()}>
        <input type="hidden" name="manifest" value={JSON.stringify(form.manifest)} />
        <p class="quiet">Going to GitHub…</p>
      </form>
    );
  return (
    <div class="plate pad stack">
      <p>
        The dashboard reads GitHub through an App of your own. GitHub makes it from the next page: give it a name, press Create, then choose
        the repositories it may see. Its key comes back here by itself and stays on your server.
      </p>
      <div class="acts">
        <Press kind="main" doing="Going to GitHub…" go={async () => setForm(await call("GET", "github"))}>
          Connect GitHub
        </Press>
      </div>
      <details>
        <summary>I have an App for this dashboard already</summary>
        <KnownApp />
      </details>
    </div>
  );
}

/** Goes back to an App that exists, for a dashboard that lost its data. GitHub shows a key once, so it takes a new one. */
function KnownApp() {
  const [id, setId] = useState("");
  const [key, setKey] = useState("");
  const { tried, busy, send } = useTries();
  return (
    <form
      class="stack known"
      onSubmit={(e) => {
        e.preventDefault();
        void send(async () => {
          await call("POST", "github", { id: Number(id), key });
          go("/");
          window.dispatchEvent(new Event("signed-out")); // (who is signed in, and to what, is asked again)
        });
      }}
    >
      <p>
        Open <a href="https://github.com/settings/apps">your Apps on GitHub</a> and press Edit beside the dashboard's. Its App ID is at the
        top. Under Private keys, press Generate a private key: your browser downloads a file. The App keeps its repositories, and its
        webhooks are sent here from now on.
      </p>
      <label class="field">
        App ID
        <input required inputMode="numeric" pattern="[0-9]+" autocomplete="off" value={id} onInput={(e) => setId(e.currentTarget.value)} />
      </label>
      <label class="field">
        The file with its key
        <input
          required
          type="file"
          accept=".pem"
          onChange={(e) => {
            const file = e.currentTarget.files?.[0];
            void file?.text().then(setKey);
          }}
        />
        <small>It ends in .pem. It stays on your server, and you can delete the download afterwards.</small>
      </label>
      <div role="alert">{tried.text && <p class="refusal">{tried.text}</p>}</div>
      <div class="acts">
        <button class={`button main ${busy ? "busy" : ""}`} disabled={busy || !key} aria-busy={busy}>
          {busy ? "Connecting…" : "Connect this App"}
        </button>
      </div>
    </form>
  );
}
