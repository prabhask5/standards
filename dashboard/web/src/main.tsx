import "@fontsource-variable/overpass/wght.css";
import { render } from "preact";
import { useCallback, useEffect, useState } from "preact/hooks";
import { call, listen, useData } from "./api";
import { Connect, Gate, type Session } from "./pages/gate";
import { type Home, HomePage } from "./pages/home";
import { MetricsPage } from "./pages/metrics";
import { PullPageView, PullsPage } from "./pages/pulls";
import { RepoPage, ReposPage } from "./pages/repos";
import { RunPage, RunsPage } from "./pages/runs";
import { SettingsPage } from "./pages/settings";
import { StandardsPage } from "./pages/standards";
import { TestPage, TestsPage } from "./pages/tests";
import { Link, usePlace } from "./router";
import "./style.css";
import { Toast, Waiting } from "./ui";

const PLACES: [string, string][] = [
  ["/", "Home"],
  ["/pulls", "Pull requests"],
  ["/runs", "Runs"],
  ["/tests", "Tests"],
  ["/metrics", "Metrics"],
  ["/repos", "Repos"],
  ["/standards", "Standards"],
  ["/settings", "Settings"],
];

function Page({ at, github }: { at: URL; github: boolean }) {
  const [kind = "", owner = "", name = "", id = ""] = at.pathname.split("/").slice(1).map(decodeURIComponent);
  const repo = `${owner}/${name}`;
  if (!github && kind !== "settings")
    return (
      <>
        <header class="head">
          <h1>Connect GitHub</h1>
        </header>
        <Connect />
      </>
    );
  switch (kind) {
    case "":
      return <HomePage />;
    case "pulls":
      return id ? <PullPageView key={at.pathname} repo={repo} number={id} /> : <PullsPage />;
    case "runs":
      return id ? <RunPage key={at.pathname} repo={repo} id={id} /> : <RunsPage />;
    case "tests":
      return name ? <TestPage key={at.href} repo={repo} test={at.searchParams.get("test") ?? ""} /> : <TestsPage />;
    case "metrics":
      return <MetricsPage />;
    case "repos":
      return name ? <RepoPage key={at.pathname} repo={repo} /> : <ReposPage />;
    case "standards":
      return <StandardsPage />;
    case "settings":
      return <SettingsPage github={github} />;
  }
  return (
    <>
      <h1>There is nothing here</h1>
      <p style={{ marginTop: "0.5rem" }}>
        <Link to="/">Go to the start</Link>
      </p>
    </>
  );
}

function Frame({ session, left }: { session: Session; left: () => void }) {
  const at = usePlace();
  const home = useData<Home>("home");
  const needs = home.data?.needs.length ?? 0;
  const pulls = home.data?.repos.reduce((n, r) => n + r.open_pulls, 0) ?? 0;
  const count: Record<string, number> = { "/": needs, "/pulls": pulls };
  const here = `/${at.pathname.split("/")[1] ?? ""}`;
  useEffect(() => {
    document.title = `${needs ? `(${needs}) ` : ""}${PLACES.find(([p]) => p === here)?.[1] ?? "Standards"} · standards`;
  }, [here, needs]);
  return (
    <div class="frame">
      <nav class="rail" aria-label="Places">
        <p class="mark">
          <img src="/icon.svg" alt="" width="22" height="22" />
          standards
        </p>
        {PLACES.map(([to, name]) => (
          <Link key={to} to={to} aria-current={here === to ? "page" : undefined} class={to === "/settings" ? "last" : ""}>
            <span>{name}</span>
            {!!count[to] && <span class="count">{count[to]}</span>}
          </Link>
        ))}
      </nav>
      <main id="main">
        <Page at={at} github={session.github} />
        {here === "/settings" && (
          <p style={{ marginTop: "2.5rem" }}>
            <button type="button" class="button" onClick={() => call("DELETE", "session").finally(left)}>
              Sign out
            </button>
          </p>
        )}
      </main>
      <Toast />
    </div>
  );
}

function App() {
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState("");
  const ask = useCallback(() => {
    call<Session>("GET", "session").then(
      (s) => {
        setError("");
        setSession(s);
        if (s.signed_in) listen();
      },
      (e: Error) => setError(e.message),
    );
  }, []);
  useEffect(() => {
    ask();
    window.addEventListener("signed-out", ask);
    return () => window.removeEventListener("signed-out", ask);
  }, [ask]);
  if (!session)
    return error ? (
      <main class="gate">
        <Waiting error={error} again={ask} />
      </main>
    ) : null;
  return session.signed_in ? <Frame session={session} left={ask} /> : <Gate session={session} done={ask} />;
}

render(<App />, document.getElementById("app")!);
