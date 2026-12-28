import { render } from "preact";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { call, listen } from "./api";
import { Connect, Gate, type Session } from "./pages/gate";
import { HomePage, useHome } from "./pages/home";
import { MachinesPage, MachineView, RunCommand } from "./pages/machines";
import { MetricsPage } from "./pages/metrics";
import { PairPage } from "./pages/pair";
import { PullPageView, PullsPage } from "./pages/pulls";
import { RepoPage, ReposPage } from "./pages/repos";
import { RunPage, RunsPage } from "./pages/runs";
import { SettingsPage } from "./pages/settings";
import { StandardsPage } from "./pages/standards";
import { TestPage, TestsPage } from "./pages/tests";
import { ICONS } from "./icons";
import { BASE, turnedOn } from "./mode";
import { folds, sinks } from "./motion";
import { PLACES } from "./places";
import { address, go, inside, Link, usePlace } from "./router";
import "./style.css";
import { Back, Empty, Press, Toast } from "./ui";
import { UnderWay, Waiting } from "./loading";

// On a phone four places are always there, and the others are one tap further.
const CLOSE = ["/", "/pulls", "/runs", "/tests"];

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
      return id ? <PullPageView key={at.pathname} repo={repo} number={id} /> : <PullsPage at={at} />;
    case "runs":
      return id ? <RunPage key={at.pathname} repo={repo} id={id} /> : <RunsPage />;
    case "tests":
      return name ? <TestPage key={at.href} repo={repo} test={at.searchParams.get("test") ?? ""} /> : <TestsPage />;
    case "metrics":
      return <MetricsPage />;
    case "repos":
      return name ? <RepoPage key={at.pathname} repo={repo} /> : <ReposPage />;
    case "machines":
      return id ? <MachineView key={at.pathname} repo={repo} run={id} /> : owner === "new" ? <RunCommand at={at} /> : <MachinesPage />;
    case "standards":
      return <StandardsPage />;
    case "settings":
      return <SettingsPage github={github} />;
  }
  return (
    <>
      <header class="head">
        <h1>There is nothing here</h1>
      </header>
      <Empty title="This address leads to no page">
        A link may be from an older version of the dashboard, or not complete.{" "}
        <Link to="/" over>
          Go to the start
        </Link>
      </Empty>
    </>
  );
}

/** The places on a phone: a bar that floats above the page, with what does not fit behind More. */
const placeOf = (at: URL) => `/${at.pathname.split("/")[1] ?? ""}`;

function Bar({ count }: { count: Record<string, number> }) {
  const at = usePlace(true);
  const here = placeOf(at);
  const [open, setOpen] = useState(false);
  const rest = PLACES.filter(([to]) => !CLOSE.includes(to));
  const among = rest.some(([to]) => to === here);
  const sheet = useRef<HTMLDivElement>(null);
  const shade = useRef<HTMLDivElement>(null);
  const shut = async () => {
    await sinks(sheet.current, shade.current);
    setOpen(false);
  };
  useLayoutEffect(() => setOpen(false), [at.pathname]); // (gone before the page moves)
  useEffect(() => {
    if (!open) return;
    const on = (e: KeyboardEvent) => e.key === "Escape" && void shut();
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [open]);
  return (
    <>
      {open && <div class="shade" ref={shade} onClick={shut} />}
      <nav class="bar" aria-label="Places">
        {open && (
          <div class="sheet" id="more" ref={sheet}>
            {rest.map(([to, name]) => (
              <Link key={to} to={to} over aria-current={here === to ? "page" : undefined}>
                {ICONS[to]}
                <span>{name}</span>
              </Link>
            ))}
          </div>
        )}
        {PLACES.filter(([to]) => CLOSE.includes(to)).map(([to, name]) => (
          <a
            key={to}
            href={address(to)}
            aria-label={name + (count[to] ? `, ${count[to]}` : "")}
            aria-current={here === to ? "page" : undefined}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
              e.preventDefault();
              setOpen(false);
              if (here === to && location.pathname === address(to)) window.scrollTo({ top: 0, behavior: "smooth" });
              go(to, false, "over");
            }}
          >
            <span class="mark">
              {ICONS[to]}
              {!!count[to] && <span class="count">{count[to]}</span>}
            </span>
            <span>{to === "/pulls" ? "PRs" : name}</span>
          </a>
        ))}
        <button
          type="button"
          aria-expanded={open}
          aria-controls="more"
          class={among ? "on" : ""}
          onClick={() => (open ? void shut() : setOpen(true))}
        >
          <span class="mark">{ICONS["more"]}</span>
          <span>More</span>
        </button>
      </nav>
    </>
  );
}

function Frame({ session, left }: { session: Session; left: () => void }) {
  const at = usePlace();
  const home = useHome();
  const needs = home.data?.needs.length ?? 0;
  const pulls = home.data?.repos.reduce((n, r) => n + r.open_pulls, 0) ?? 0;
  const count: Record<string, number> = { "/": needs, "/pulls": pulls };
  const here = placeOf(at);
  useEffect(() => {
    document.title = `${needs ? `(${needs}) ` : ""}${PLACES.find(([p]) => p === here)?.[1] ?? "Standards"} · standards`;
  }, [here, needs]);
  return (
    <div class="frame">
      <nav class="rail" aria-label="Places">
        <p class="mark">
          <img src={address("/icon.svg")} alt="" width="24" height="24" />
          <span>standards</span>
        </p>
        {PLACES.map(([to, name]) => (
          <Link key={to} to={to} over aria-current={here === to ? "page" : undefined}>
            {ICONS[to]}
            <span class="name">{name}</span>
            {!!count[to] && <span class="count">{count[to]}</span>}
          </Link>
        ))}
      </nav>
      <Bar count={count} />
      <main id="main">
        {inside() && <Back key={at.pathname} />}
        {home.data?.first && here !== "/settings" ? <UnderWay first={home.data.first} /> : <Page at={at} github={session.github} />}
        {here === "/settings" && (
          <p style={{ marginTop: "2.5rem" }}>
            <Press doing="Signing out…" go={() => call("DELETE", "/auth/session").finally(left)}>
              Sign out
            </Press>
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
    call<Session>("GET", "/auth/session").then(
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
        <Waiting like="list" error={error} again={ask} />
      </main>
    ) : (
      <main class="gate starts">
        <UnderWay />
      </main>
    );
  if (session.signed_in && location.pathname === address("/pair")) return <PairPage at={new URL(location.href)} />;
  return session.signed_in ? <Frame session={session} left={ask} /> : <Gate session={session} done={ask} />;
}

folds();
const root = document.getElementById("app")!;
if (!BASE) render(<App />, root);
else {
  render(
    <main class="gate starts">
      <UnderWay />
    </main>,
    root,
  );
  void import("./demo").then((d) => (turnedOn() ? d.start(App, root) : render(<d.Switch />, root)));
}
