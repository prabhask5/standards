import { useState } from "preact/hooks";
import { call } from "../api";
import { toast } from "../ui";

export interface Session {
  passcode: boolean;
  signed_in: boolean;
  github: boolean;
}

/** Signing in, or on the very first visit choosing what one signs in with. */
export function Gate({ session, done }: { session: Session; done: () => void }) {
  const [key, setKey] = useState("");
  const [passcode, setPasscode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const first = !session.passcode;
  const send = async (e: Event) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await (first ? call("POST", "setup", { key: key.trim(), passcode }) : call("POST", "session", { passcode, app: false }));
      done();
    } catch (x) {
      setError((x as Error).message);
      setPasscode("");
    } finally {
      setBusy(false);
    }
  };
  return (
    <main class="gate">
      <form class="stack" onSubmit={send}>
        <h1>{first ? "Set up the dashboard" : "Standards"}</h1>
        {first && (
          <label class="field">
            Setup key
            <input required autocomplete="off" autocapitalize="off" value={key} onInput={(e) => setKey(e.currentTarget.value)} />
            <small>It is in the container's log, on the line that begins with “setup key”.</small>
          </label>
        )}
        <label class="field">
          {first ? "A passcode for signing in" : "Passcode"}
          <input
            required
            type="password"
            minLength={first ? 6 : 1}
            autocomplete={first ? "new-password" : "current-password"}
            value={passcode}
            onInput={(e) => setPasscode(e.currentTarget.value)}
          />
          {first && <small>6 characters or more. It is the only way in, so keep it where you keep passwords.</small>}
        </label>
        <p role="alert" class="is-failed state">
          {error}
        </p>
        <button class="button main" disabled={busy}>
          {first ? "Set passcode" : "Sign in"}
        </button>
      </form>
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
