import { useState } from "preact/hooks";
import { call } from "../api";
import { Keypad, LEAST } from "../keypad";
import { BASE } from "../mode";
import { go } from "../router";
import { Press } from "../ui";

export interface Session {
  passcode: boolean;
  signed_in: boolean;
  github: boolean;
}

// How many digits the passcode has, so that the last one signs in. It is known on this device only.
const LENGTH = `standards-digits${BASE}`; // (the demo has a passcode of its own)
const remembered = () => {
  try {
    return Number(localStorage.getItem(LENGTH)) || undefined;
  } catch {
    return undefined;
  }
};
const remember = (n: number) => {
  try {
    localStorage.setItem(LENGTH, String(n));
  } catch {
    // a browser that keeps nothing: the button signs in
  }
};

export function Gate({ session, done }: { session: Session; done: () => void }) {
  return <main class="gate">{session.passcode ? <SignIn done={done} /> : <SetUp done={done} />}</main>;
}

/** Sends something once at a time, and says what was wrong with it. */
function useSend() {
  const [error, setError] = useState("");
  const [tries, setTries] = useState(0);
  const [busy, setBusy] = useState(false);
  const refuse = (why: string) => {
    setError(why[0]!.toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? "" : "."));
    setTries((n) => n + 1);
  };
  const send = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (x) {
      refuse((x as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { error, tries, busy, send, refuse, clear: () => setError("") };
}

function SignIn({ done }: { done: () => void }) {
  const { error, tries, busy, send } = useSend();
  // One that was refused may only have a new length: then the button sends it.
  const length = tries ? undefined : remembered();
  return (
    <Keypad
      title="Standards"
      says="Enter your passcode"
      word="Sign in"
      {...{ error, tries, busy, length }}
      send={(passcode) =>
        void send(async () => {
          await call("POST", "/auth/session", { passcode });
          remember(passcode.length);
          done();
        })
      }
    />
  );
}

/** The first visit of all: the key that shows whose server this is, then a passcode, twice. */
function SetUp({ done }: { done: () => void }) {
  const [key, setKey] = useState("");
  const [step, setStep] = useState<"key" | "choose" | "again">("key");
  const [chosen, setChosen] = useState("");
  const { error, tries, busy, send, refuse, clear } = useSend();
  if (step === "key")
    return (
      <form
        class="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void send(async () => {
            await call("POST", "/auth/setup/key", { key: key.trim() });
            setStep("choose");
          });
        }}
      >
        <h1>Set up the dashboard</h1>
        <label class="field">
          Setup key
          <input required autocomplete="off" autocapitalize="off" value={key} onInput={(e) => setKey(e.currentTarget.value)} />
          <small>It is in the container's log, on the line that begins with “setup key”.</small>
        </label>
        <p role="alert" class="refusal">
          {error}
        </p>
        <button class={`button main ${busy ? "busy" : ""}`} disabled={busy} aria-busy={busy}>
          {busy ? "Checking…" : "Continue"}
        </button>
      </form>
    );
  if (step === "choose")
    return (
      <Keypad
        key="choose"
        title="Choose a passcode"
        says={`${LEAST} to 12 digits. It is the only way in.`}
        word="Continue"
        {...{ error, tries, busy }}
        send={(code) => {
          clear();
          setChosen(code);
          setStep("again");
        }}
      />
    );
  return (
    <Keypad
      key="again"
      title="Enter it once more"
      says="The same digits again."
      word="Set passcode"
      {...{ error, tries, busy }}
      length={chosen.length}
      send={(code) => {
        if (code !== chosen) {
          setStep("choose");
          refuse("Those were two different passcodes. Choose one again.");
          return;
        }
        void send(async () => {
          await call("POST", "/auth/setup", { key: key.trim(), passcode: code });
          remember(code.length);
          done();
        });
      }}
    />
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
        <Press kind="main" doing="Going to GitHub…" go={async () => setForm(await call("GET", "/auth/github"))}>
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
  const { error, busy, send } = useSend();
  return (
    <form
      class="stack known"
      onSubmit={(e) => {
        e.preventDefault();
        void send(async () => {
          await call("POST", "/auth/github", { id: Number(id), key });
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
      <div role="alert">{error && <p class="refusal">{error}</p>}</div>
      <div class="acts">
        <button class={`button main ${busy ? "busy" : ""}`} disabled={busy || !key} aria-busy={busy}>
          {busy ? "Connecting…" : "Connect this App"}
        </button>
      </div>
    </form>
  );
}
