import { useState } from "preact/hooks";
import { call } from "../api";
import { Keypad, LEAST } from "../keypad";
import { toast } from "../ui";

export interface Session {
  passcode: boolean;
  signed_in: boolean;
  github: boolean;
}

// How many digits the passcode has, so that the last one signs in. It is known on this device only.
const LENGTH = "standards-digits";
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
    setError(why);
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
          await call("POST", "session", { passcode, app: false });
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
            await call("POST", "setup/key", { key: key.trim() });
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
        <button class="button main" disabled={busy}>
          Continue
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
          await call("POST", "setup", { key: key.trim(), passcode: code });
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
        The dashboard reads GitHub through an App of your own. GitHub makes it from the next page: press Create (change the name if GitHub
        says it is taken), then choose the repositories it may see. Its key comes back here by itself and stays on your server.
      </p>
      <div class="acts">
        <button
          type="button"
          class="button main"
          onClick={() => call<{ action: string; manifest: unknown }>("GET", "setup/github").then(setForm, (e: Error) => toast(e.message))}
        >
          Connect GitHub
        </button>
      </div>
    </div>
  );
}
