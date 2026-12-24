import { useState } from "preact/hooks";
import { call } from "../api";
import { Press } from "../ui";

/** An app opens this in a browser: the owner says whether it is let in, and goes back to it with the answer. */
export function PairPage({ at }: { at: URL }) {
  const asks = (name: string) => at.searchParams.get(name) ?? "";
  const name = asks("name").trim() || "An app";
  const [went, setWent] = useState<{ to: string; yes: boolean }>();
  const [error, setError] = useState("");
  const answer = async (yes: boolean) => {
    try {
      const { go } = await call<{ go: string }>("POST", "/auth/pair", {
        name,
        challenge: asks("challenge"),
        back: asks("back"),
        state: asks("state"),
        yes,
      });
      setWent({ to: go, yes });
      location.href = go;
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <main class="gate">
      <div class="stack asks">
        <h1>{went ? (went.yes ? `${name} is let in` : `${name} is not let in`) : `Let ${name} in?`}</h1>
        {went ? (
          <p>
            Go back to the app. If it does not open by itself, <a href={went.to}>open it here</a>.
          </p>
        ) : (
          <>
            <p>
              It can do what this page does: see every repository, merge, release and close. Say yes only if you have just asked for this in
              the app. You can remove it in Settings.
            </p>
            <p role="alert" class="refusal">
              {error}
            </p>
            <div class="acts">
              <Press doing="Going back…" go={() => answer(false)}>
                Not now
              </Press>
              <Press kind="main" doing="Letting it in…" go={() => answer(true)}>
                Let it in
              </Press>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
