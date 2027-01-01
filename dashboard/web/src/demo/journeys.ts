// The journeys through the dashboard. Each is one story, told in the order somebody would live it, and what is
// done in it stays done. Together they show every page, state, message and movement there is: whoever adds one adds
// it to the story it belongs to (tests/journeys.spec.ts says what no journey shows). It is how the look is checked.
// A journey has four to eight parts, and each sentence has to fit into two lines of the bar. After a change, its
// length is measured again (lengths.mjs).
import { plays } from "../opening";
import { go } from "../router";
import { BASE } from "../mode";
import { offerHome } from "../ui";
import { undress, wearOther } from "./look";
import { type Find, having, heading, type Journey, type Part, type Step } from "./play";
import { hasOlder, needs, NO_KEY, pulls, REPO, runs, runsOut, signsNow, TERMS, TOO_LONG } from "./kinds";
import { drawn, type World } from "./world";

const narrow = window.matchMedia("(max-width: 56.24rem), (max-width: 999px) and (max-height: 500px) and (pointer: coarse)").matches;
/** What the Mac says of itself where the last thing it tries does not work. */
const NO_TAP = { name: "Safari, and a tap", says: "the page was opened, and a tap did nothing" };
const HOUR = 3600_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

/** Opens the entry of a list with this title. */
const open = (title: string): Part => ({
  tap: () => {
    const all = [...document.querySelectorAll<HTMLElement>("#app .entry .what a.title")].filter((a) => a.checkVisibility());
    return all.find((a) => a.textContent === title) ?? all.find((a) => a.textContent?.includes(title));
  },
});
/** A button of the entry with this title. */
const its =
  (title: string, button: string): Find =>
  () =>
    [...(having(".entry", title)()?.querySelectorAll<HTMLElement>("button, a.button") ?? [])].find((b) => b.textContent === button);
/** The same of somebody who waits in line. */
const inLine =
  (title: string, button: string): Find =>
  () =>
    [...document.querySelectorAll<HTMLElement>("main section")]
      .filter((s) => s.querySelector("h2")?.textContent === "Waiting")
      .flatMap((s) => [...s.querySelectorAll<HTMLElement>(".entry")])
      .filter((e) => e.textContent?.includes(title))
      .flatMap((e) => [...e.querySelectorAll<HTMLElement>("button")])
      .find((b) => b.textContent === button);
/** The same in the list of what an owner's Mac did, does and is to do. */
const inCommands =
  (title: string, button: string): Find =>
  () =>
    [...document.querySelectorAll<HTMLElement>(".commands > li")]
      .filter((e) => e.textContent?.includes(title))
      .flatMap((e) => [...e.querySelectorAll<HTMLElement>("button")])
      .find((b) => b.textContent === button);
const command = (text: string): Part => ({
  tap: () => [...document.querySelectorAll<HTMLElement>(".commands a")].find((a) => a.textContent === text),
});
/** A row of Settings, and a button in one. */
const setting = (name: string): Part => ({ tap: new RegExp(`^${name}`), among: ".settings" });
const inSwitch = (name: string): Part => ({ tap: new RegExp(`^${name}`), among: ".column .settings" });
const inRow =
  (title: string, button: string): Find =>
  () =>
    [...(having(".settings > li", title)()?.querySelectorAll<HTMLElement>("button") ?? [])].find((b) => b.textContent === button);
/** The switch of a repository, in the list below a heading. */
const inHeld =
  (title: string, repo: string): Find =>
  () =>
    [...document.querySelectorAll<HTMLElement>("main section")]
      .filter((x) => x.querySelector("h2")?.textContent === title)
      .flatMap((x) => [...x.querySelectorAll<HTMLElement>("button.setting")])
      .find((b) => b.textContent?.startsWith(repo));
const back: Part = narrow ? { tap: ".back" } : { then: () => history.back() };
/** A button in the part of a page below a heading. */
const below =
  (title: string, button: string): Find =>
  () =>
    [...document.querySelectorAll<HTMLElement>("main section")]
      .filter((x) => x.querySelector("h2")?.textContent === title)
      .flatMap((x) => [...x.querySelectorAll<HTMLElement>("button")])
      .find((b) => b.textContent === button && !b.closest("dialog"));
/** To one of the places: on a phone some of them are behind More. */
const place = (name: RegExp): Part => ({ tap: name, among: narrow ? ".bar" : ".rail" });
const more = (name: string): Part[] => (narrow ? [{ tap: "More" }, { tap: name, among: ".sheet" }] : [place(new RegExp(`^${name}`))]);
const HOME = place(/^Home/);
const PULLS = place(/^Pull requests/);
const RUNS = place(/^Runs/);
const TESTS = place(/^Tests/);
const pr = (n: number) => new RegExp(`/pulls/alex/\\w+/${n}$`);
const API = /\/api\/v1\/(?!session)/;
const mend: Part = { then: (w) => w.mend() };
const arrives = (says: string, more: Partial<Step> = {}): Step => ({ says, do: mend, ...more });
const see = (what: Find): Part => ({ see: what });
/** Opens an address as a link from outside does: the page starts there. */
const visit = (to: string): Part => ({
  then: (w) => {
    go(to, false, "over");
    w.restart();
  },
});
/** A picture of an app, as a test takes it. */
const SHOT = (n: number) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100"><rect width="160" height="100" fill="#f4f6f5"/><rect width="160" height="12" fill="#cdd6d1"/><rect x="10" y="22" width="${60 + n * 15}" height="7" rx="2" fill="#51615d"/>${[
    0, 1, 2,
  ]
    .slice(n)
    .map((i) => `<rect x="10" y="${38 + i * 18}" width="140" height="13" rx="3" fill="#fff" stroke="#cdd6d1"/>`)
    .join("")}</svg>`;
/** A notification comes, and one that is there is tapped. */
const rings = (title: string, as?: Parameters<World["rings"]>[1]): Part => ({ then: (w) => w.rings(title, as) });
const RUNG: Part = { tap: ".rings", soon: true };
const hush: Part = { then: (w) => w.onRing(undefined) };
const main = () => document.querySelector("#app main")?.textContent ?? "";
const TOP = see(() => document.querySelector("#app main h1"));
/** Not every repository has as much to draw. */
const MEASURED = { "alex/harbor": "little", "alex/lantern": "stopped", "alex/standards": "nothing" } as const;

/** What it says once on a device, whether it was said here or not. */
const offers = () => {
  localStorage.removeItem(`standards-home-said${BASE}`);
  offerHome();
};

export const journeys = (): Journey[] => [
  {
    id: "start",
    name: "The first evening",
    says: "A passcode, GitHub, and the first repositories.",
    first: (w) => {
      w.fresh();
      w.be({ pace: "never", only: /\/session$/, empty: true, makesApp: true });
      w.bells({ way: "home" });
    },
    steps: [
      {
        part: "The film",
        says: "standards is started, and its icon comes alive. A tap skips it.",
        do: { then: () => void plays() },
      },
      {
        says: "The first time, before its server answers. A train is on its way.",
        do: { then: (w) => w.mend({ empty: true, makesApp: true }) },
      },
      {
        part: "The setup key",
        says: "It asks whose server this is. First, a key that is wrong.",
        do: [{ type: "Setup key", text: "my-server" }, { tap: "Continue" }],
      },
      {
        says: "Refused, in words. The right one is in the server's log.",
        do: [{ type: "Setup key", text: "demo-7fQ2-kT9x" }, { tap: "Continue" }],
      },
      {
        part: "A passcode",
        says: "A passcode: six digits, or longer. The last one sends it.",
        do: [{ tap: "Longer" }, { pad: "4826153" }],
      },
      { says: "Once more, to be sure. A finger slips at the last digit.", do: { pad: "4826154" } },
      {
        says: "Two different ones: the dots shake, and it begins again.",
        do: [{ pad: "4826153" }, { pad: "4826153" }],
      },
      { says: "A passkey is offered once. It is never needed.", do: { tap: "Add a passkey" } },
      {
        part: "GitHub",
        says: "Now GitHub: with an App it has GitHub make, or with yours.",
        do: { tap: "I have an App for this dashboard already" },
      },
      {
        says: "The way for an App of yours folds out. Here with the wrong file.",
        do: [{ type: "App ID", text: "1234567" }, { type: "The file with its key", text: "Dear diary," }, { tap: "Connect this App" }],
      },
      {
        says: "It says what is wrong with it. The short way is above.",
        do: { tap: "Connect GitHub" },
      },
      { says: "GitHub is read for the first time, one stop for each repository.", plays: true },
      { part: "Before anything ran", says: "Home, before anything ran. An empty page says what will be on it.", do: PULLS },
      { says: "No pull requests yet.", do: { choose: "Whose", to: "Dependency updates" } },
      { says: "None of a bot, either. The line goes to the tab you choose.", do: { tap: "Merged and closed" } },
      { says: "None that ended. The pages of the bar change softly.", do: RUNS },
      { says: "No runs.", do: TESTS },
      { says: narrow ? "No tests. What has no room in the bar rises from More." : "No tests.", do: more("Metrics") },
      { says: "Nothing to measure.", do: more("Repositories") },
      { says: "No repository that uses standards.", do: more("Standards") },
      { says: "And standards itself, which has held nothing up.", do: more("Settings") },
      { part: "Notifications", says: "Settings: a list, and a page behind each row.", do: setting("Notifications") },
      {
        says: "On an iPhone it says how to put standards on the Home Screen.",
        do: [{ then: (w) => w.bells({ way: "ready", home: true }) }],
      },
      { says: "Opened from the Home Screen there is a switch.", do: { tap: /^On this device/ } },
      { says: "The system asks, and only now. Here somebody says no.", do: { tap: "Don’t Allow" } },
      {
        says: "It asks only once, so here is where to change that.",
        do: [{ then: (w) => w.bells({ way: "ready" }) }, { tap: /^On this device/ }, { tap: "Allow" }],
      },
      {
        says: "On. Below: what is told, how soon, and that nothing rings at night.",
        do: [{ choose: "A pull request failed", to: "At once" }],
      },
      { says: "It counts once it is saved.", do: { tap: "Save" } },
      { says: "Saved, says a line at the foot, and goes by itself.", do: { tap: "Send a test" } },
      { says: "The push service took it, and here it is.", do: [RUNG, back] },
      {
        part: "Signing in",
        says: "The list says where it rings. Now the devices.",
        do: setting("Devices"),
      },
      { says: "Who is signed in: this device and another.", do: { tap: "Sign out here" } },
      {
        says: "The way in has no words. Somebody guesses.",
        do: { pad: "1111111" },
      },
      {
        says: "Not that one. It was the fifth wrong one in a row.",
        do: [{ then: (w) => w.tried(4) }, { pad: "2222222" }],
      },
      {
        says: "Too many: it waits, and counts. A passkey opens it all the same.",
        do: { tap: "Use a passkey", soon: true },
      },
      { says: "And in. That was the first evening." },
    ],
  },
  {
    id: "morning",
    name: "A red morning",
    says: "Main is red. Why, since when, and what fixes it.",
    first: (w) => w.hold(API),
    steps: [
      arrives("The page has the shape of what is coming, and a train goes over it.", { part: "The first page" }),
      {
        says: "Three things need you: what each is, how it stands, what to do.",
        do: see(heading("Running now")),
      },
      { says: "Below: what runs now, and main in every repository.", do: { tap: "See what failed" } },
      {
        part: "The run that failed",
        says: "The run as a line: thick while it works, red where it broke.",
        do: see(heading("One failure")),
      },
      { says: "The test that failed, where, and what it said.", do: { tap: "Output" } },
      { says: "Folded out: all it printed, and the command that repeats it.", do: { tap: "Copy" } },
      {
        part: "Its suites",
        says: "Copied. Now the suites, each with its checks and its time.",
        do: [see(heading("Suites")), { tap: /^e2e/ }],
      },
      { says: "One opens to its checks. The last thing in it is its log.", do: { tap: "Show the log", among: "details[open]" } },
      { says: "The end of the log, which is mostly what one wants of it.", do: { tap: "Run failed jobs again" } },
      {
        part: "Once more",
        says: "It is asked for: waiting, then planned, then its line grows.",
        do: { see: () => /attempt 2/.test(main()) && having("details.file", /^e2e.*(Getting ready|so far|checks)/)(), soon: true },
      },
      {
        says: "The machine is made ready, then each test drops in as it ends.",
        plays: true,
      },
      { says: "Passed. What had passed before did not run again.", do: back },
      {
        part: "What the phone said",
        says: "Back where you were. Main is green everywhere.",
        do: rings("atlas: main is red", { link: "/runs/alex/atlas/7698" }),
      },
      {
        says: "The phone had said it at night: by which commit, and which tests.",
        do: rings("main is green again", { link: "/runs/alex/atlas/7692" }),
      },
      { says: "Good news makes no sound, and takes the place of the bad.", do: RUNG },
      { says: "The run it is about." },
    ],
  },
  {
    id: "pull",
    name: "From red to main",
    says: "A pull request, from failing to merged.",
    first: (w) => w.rings("atlas #212 failed", { link: "/runs/alex/atlas/7698" }),
    steps: [
      { part: "The phone rings", says: "It begins on the phone: a pull request failed.", do: RUNG },
      { says: "A tap opened the run. Its pull request is among the others.", do: [{ then: (w) => w.hold(API) }, PULLS] },
      arrives("The heading is there at once, the rest is on its way.", { part: "The list" }),
      {
        says: "Every open one. Merge works where nothing is in the way.",
        do: { choose: "Whose", to: "Dependency updates" },
      },
      {
        says: "Only what bots opened.",
        do: { then: (w) => w.gives("alex/atlas", 211) },
      },
      {
        says: "The bot took it back, and the list closes the gap.",
        do: [{ choose: "Whose", to: "Everyone's" }, { then: (w) => w.hold(pr(212)) }, open("Import rows on every core")],
      },
      arrives("A pull request, before it is read.", { part: "The pull request" }),
      { says: "How it stands, what can be done, and what was said.", do: see(heading("Comments")) },
      {
        says: "standards says what failed; reviews and comments follow.",
        do: { tap: /^CI/ },
      },
      {
        says: "Its CI: the same line and failure as on the run's page.",
        do: [{ then: (w) => w.hold(/\/files$/) }, { tap: /changed files$/ }],
      },
      arrives("The changes are read when somebody wants to see them.", { part: "Its changes" }),
      { says: "Coloured as in an editor. A name folds its file away.", do: { tap: ".one-file h3 button" } },
      { says: "Folded. What was below has moved up.", do: [{ tap: ".one-file h3 button" }, { tap: "Run failed jobs again" }] },
      { part: "Mended", says: "The button says what it is doing. Merge waits, greyed out.", do: { tap: /^CI/ } },
      { says: "When the run has passed, Merge wakes up by itself.", plays: true },
      {
        says: "Ready to merge, and Home counts one more.",
        do: rings("harbor #41 is ready", {
          title: "✅ atlas #212 is ready",
          text: "Import rows on every core",
          link: `/pulls/${REPO}/212`,
        }),
      },
      { says: "Whoever is not looking hears it like this.", do: [hush, { tap: "Merge" }] },
      { part: "Taken back", says: "Merged. It can be taken back, and its branch cleared away.", do: { tap: "Revert" } },
      {
        says: narrow ? "What cannot be undone asks first, in a sheet from below." : "What cannot be undone asks first.",
        do: { tap: "Stay" },
      },
      { says: "Nothing happened. Now for real.", do: [{ tap: "Revert" }, { tap: "Revert" }] },
      { says: "A pull request that takes it back is open. The branch can go.", do: [{ tap: "Delete branch" }, { tap: "Delete branch" }] },
      { says: "Done.", do: back },
      { says: "The one that takes it back is on top.", do: { tap: "Merged and closed" } },
      { part: "What ended", says: "What ended, under its day.", do: { choose: "Repository", to: "atlas" } },
      { says: "Of one repository. One was closed and never merged.", do: open("Bump rayon") },
      { says: "It is read from what is left of it.", do: { tap: "CI" } },
      { says: "Its run is no longer kept, and it says so.", do: { tap: "Reopen" } },
      { says: "Open again.", do: [HOME, see(heading("Running now"))] },
      { says: "On Home, main has the change, and runs with it.", plays: true },
    ],
  },
  {
    id: "stuck",
    name: "What stands in the way",
    says: "Conflicts, reviews, drafts, and what helps.",
    to: "/pulls",
    first: (w) => {
      pulls(w);
      w.be({ each: true });
      w.anyway(false);
    },
    steps: [
      { part: "One of each kind", says: "A lamp and a word for every way a pull request can stand.", do: open("Its CI is running") },
      { says: "Its CI is running, so Merge waits.", do: [back, open("standards could not finish its CI")] },
      {
        part: "Merge anyway",
        says: "standards could not finish. Merging it anyway is turned off.",
        do: { tap: "Merge anyway is off" },
      },
      { says: "It leads to where it is turned on.", do: { tap: "Turn on" } },
      { says: "It asks, because it takes something away that protects main.", do: { tap: "Turn on" } },
      { says: "One repository after the other gets the rule, and the line counts.", plays: true },
      { says: "On, everywhere.", do: back },
      { says: "And here it can be pressed now.", do: { tap: "Merge anyway" } },
      { says: "It says what was not checked.", do: { tap: "Merge anyway" } },
      { says: "Merged, and written into the log.", do: [back, open("Behind its base")] },
      { part: "Behind its base", says: "Main has moved on under this one.", do: { tap: "Update branch" } },
      { says: "It is brought up to date, and its CI runs once more.", plays: true },
      { says: "Ready.", do: [back, open("Conflicts with its base")] },
      { part: "Not yet", says: "This one conflicts with main.", do: { tap: "CI" } },
      { says: "GitHub starts nothing for it, and it says why.", do: [back, open("GitHub is still working out")] },
      {
        says: "GitHub is still working out whether it can be merged.",
        do: [back, open("A draft")],
      },
      { part: "A draft", says: "A draft cannot be merged. This one is given up.", do: { tap: "Close" } },
      { says: "What can be undone does not ask. For a moment there is Undo.", do: { tap: "Undo", soon: true } },
      { says: "It is open again. And closed for good.", do: { tap: "Close" } },
      { says: "It can be reopened for as long as its branch is there.", do: [back, open("Without a word")] },
      { part: "What it says", says: "One without a description and without a comment.", do: { tap: "0 changed files" } },
      { says: "It does not change anything either.", do: [back, open("Its screens were photographed")] },
      { says: "Here an agent took pictures of the screens it changed.", do: see(having(".prose h3", "What it looks like")) },
      { says: "By day and night, on a phone and a computer.", do: [back, open(TOO_LONG)] },
      { says: "A very long title, and everything GitHub can write.", do: see(".prose table") },
      { says: "Tables, code, quotes, lists, and parts that fold.", do: { tap: /changed files$/ } },
      {
        part: "What it changes",
        says: "A change of 1,400 lines, coloured as one scrolls.",
        do: see(having(".one-file", "src/tiles/cache.rs")),
      },
      {
        says: "A file that was moved, a picture, a new file, and one that is gone.",
        do: [
          back,
          {
            then: (w) =>
              (w.how = {
                ...w.how,
                refuse:
                  "GitHub: At least 1 approving review is required by reviewers with write access. The base branch requires all commits to be signed, and one of them is not.",
              }),
          },
          { tap: its("Ready, and reviewed by agents", "Merge") },
        ],
      },
      {
        part: "GitHub refuses",
        says: "GitHub refuses, and says why. The page is as it was.",
        do: [mend, { tap: "Try again" }],
      },
      { says: "Then it goes, and the list closes the gap." },
    ],
  },
  {
    id: "review",
    name: "Before it is merged",
    says: "Fresh agents look at every change first.",
    to: "/pulls",
    first: (w) => {
      pulls(w);
      w.be({ each: true });
    },
    steps: [
      {
        part: "Reviewed",
        says: "Agents that did not write it have read it, used it and looked at it.",
        do: open("Ready, and reviewed by agents"),
      },
      { says: "What they found is on top: what was mended, and what was left and why.", do: see(".finding img") },
      { says: "What is wrong with a screen comes with its picture.", do: [back, open("Nobody has reviewed it yet")] },
      { part: "Nobody came", says: "CI passed, and no review came. GitHub lets nobody merge it.", do: { tap: "Merge without a review" } },
      { says: "Only you can, and it asks.", do: [{ tap: "Stay" }, back, open("Reviewed, and changed since")] },
      { says: "A review of an earlier commit does not count for what came since.", do: { tap: "Merge without a review" } },
      { says: "This time it goes in.", do: { tap: "Merge without a review" } },
      { says: "Merged, and written into the log.", do: [back, open("Something was found")] },
      {
        part: "Yours to decide",
        says: "An agent may not leave a bug. It mends it, or asks you.",
        do: { tap: "Merge with 1 finding open" },
      },
      { says: "It can go in as it is.", do: [{ tap: "Stay" }, back, open("Two findings are open")] },
      { says: "Two of them, found by one agent.", do: { tap: "Merge with 2 findings open" } },
      {
        says: "It says that they are not mended.",
        do: [
          { tap: "Stay" },
          {
            then: (w) => {
              w.be({});
              w.unreviewed();
            },
          },
          rings("harbor #44: 1 finding is open"),
        ],
      },
      { says: "What waits for you is said once: a finding at once,", do: [hush, rings("harbor #43 waits for a review")] },
      { says: "and no review when CI passed an hour ago.", do: [hush, HOME] },
      { part: "On Home", says: "Only what waits for you comes to Home.", do: { tap: its("Retries wait longer", "Decide") } },
      { says: "Decide leads to it.", do: [...more("Settings"), setting("Merging by itself")] },
      { part: "The switch", says: "All of it can be turned off, by you alone.", do: { tap: below("Review before merging", "Turn off") } },
      { says: "It asks, because then nobody but its author has seen a change.", do: { tap: "Turn off" } },
      { says: "Off, everywhere.", do: { tap: below("Review before merging", "Turn on") } },
      { says: "And on again." },
    ],
  },
  {
    id: "runs",
    name: "However a run goes",
    says: "Every way a run can stand and end.",
    to: "/runs",
    first: (w) => {
      runs(w);
      w.be({ each: true });
      w.hold(API);
    },
    steps: [
      { ...arrives("Runs, before they are read.", { part: "Every kind" }), do: { then: (w) => w.mend() } },
      { says: "One of each kind. A tap anywhere on one opens it.", do: open("Waits for a machine") },
      { says: "It waits for GitHub to give it a machine.", do: [back, open("Waits for the run before it")] },
      { says: "It waits for the run before it, and names it.", do: [back, open("Has passed, but for its report")] },
      { says: "All of it passed. Only the job that adds it up waits.", do: [back, open("Is being planned")] },
      { says: "standards works out what has to run.", do: [back, open("Is being cancelled")] },
      {
        part: "Cancelled",
        says: "It is being stopped: one still runs, the rest never begins.",
        do: [back, open("Was cancelled before anything ran")],
      },
      { says: "Stopped before anything ran.", do: [back, open("Was cancelled halfway")] },
      {
        says: "Its pull request was closed, which stops it: grey was cut off, hollow never began.",
        do: [back, open("Ended without running anything")],
      },
      { says: "GitHub started nothing at all.", do: [back, open("Could not be planned")] },
      {
        says: "A mistake in what the repository says of its tests: nothing ran, and here is why.",
        do: [back, open("Twelve tests failed")],
      },
      {
        part: "Failed",
        says: "Twelve failures, one with a name that is far too long.",
        do: see(having(".failure", "says nothing at all")),
      },
      { says: "Each has only what there is to say of it.", do: [see(heading("Suites")), { tap: /^unit/ }] },
      { says: "In its suite: passed, failed, skipped, and out of time.", do: [back, open("Failed, and no test is named")] },
      { says: "Something around the tests failed.", do: [back, open("Failed, and was not read yet")] },
      { says: "What its suites found has not been read yet.", do: [back, open("Two tests passed on the second try")] },
      {
        part: "Not its fault",
        says: "Two tests passed on the second try. They are not forgotten.",
        do: [back, open("standards could not finish it")],
      },
      {
        says: "Amber is never the repository's fault. It is tried again.",
        do: [back, open("Two jobs without a machine")],
      },
      { says: "One lost its machine, and the hollow one never got any.", do: [back, open("Passed at the third attempt")] },
      { says: "The third attempt. Only what ran again is drawn.", do: [back, open("A night with thirty jobs")] },
      { part: "Nights and releases", says: "A night, with every system.", do: [back, open("Release v1.4.0")] },
      { says: "A release.", do: [back, open("One suite, static")] },
      { says: "One suite by itself.", do: [back, open("Suites that wrote nothing down"), { tap: /^static/ }] },
      { says: "Its machine could not be made ready, so nothing was checked.", do: [back, open(TOO_LONG)] },
      { says: "And one whose title somebody took their time with.", do: [back, { choose: "How they ended", to: "Held up by standards" }] },
      { part: "Narrowed", says: "The list can be narrowed: here to what standards held up.", do: { choose: "Repository", to: "harbor" } },
      {
        says: "Nothing is like that, and it says what to do.",
        do: [
          { choose: "Repository", to: "Every repository" },
          { choose: "How they ended", to: "Any result" },
          {
            then: (w) => {
              w.be({});
              w.tell("all");
            },
          },
        ],
      },
      {
        part: "An ordinary day",
        says: "The runs of an ordinary day.",
        do: {
          then: (w) => {
            w.onMain(REPO, "Roads have names");
            w.tell("all");
          },
        },
      },
      {
        says: "A new one comes in on top, by itself.",
        do: [
          see(() => document.querySelectorAll("#app .entry")[8]), // (well down, at any time of day)
          {
            then: (w) => {
              w.onMain("alex/harbor", "The queue says how long it is");
              w.tell("all");
            },
          },
        ],
      },
      { says: "What somebody reads does not move. A line says there is more.", do: { tap: "Show", soon: true } },
      { says: "And there it is.", do: open("Roads have names") },
      { says: "It waits, is planned, and runs.", do: { tap: "Cancel run" } },
      { says: "It can be stopped.", do: { tap: "Cancel run" } },
      { says: "GitHub takes a moment for it.", plays: true },
      { says: "Cancelled, and nothing failed.", do: { tap: "Run everything again" } },
      { says: "All of it runs again.", plays: true },
      {
        says: "Passed, at the second attempt.",
        do: rings("atlas #211 is held up", { link: "/runs/alex/atlas/7675" }),
      },
      { part: "Held up", says: "The amber sign says what standards could not do.", do: RUNG },
      { says: "That was how runs go." },
    ],
  },
  {
    id: "release",
    name: "Release day",
    says: "One button, and what happens after it.",
    to: "/repos",
    first: (w) => {
      Object.assign(w.repo("alex/harbor"), { releases: true, suites: [], standard: [] });
      w.hold(API);
    },
    steps: [
      arrives("Repositories, before they are read.", { part: "The repositories" }),
      {
        says: "Each with its last version, its main and its night.",
        do: [{ then: (w) => w.hold(/\/iphone$|\/runs$/) }, open("atlas")],
      },
      arrives("One of them, before it is read.", { part: "One of them" }),
      { says: "Main, the night, and the version that is out.", do: { tap: "Check its settings" } },
      { says: "standards looks, which takes a while. Meanwhile: the suites.", do: see(heading("Suites")) },
      {
        says: "One suite can be run by itself, on main or on a pull request.",
        do: [{ choose: "Which suite", to: "restore on fedora" }, { tap: "Run it" }],
      },
      {
        part: "What is asked of it",
        says: "It starts. Further down: what is asked of every repository.",
        do: see(heading("Its settings and files")),
      },
      {
        says: "Two are not as they should be. The pull request above brings one.",
        do: see(heading("Its last runs")),
      },
      {
        part: "A new version",
        says: "The suite is among the last runs. Now the new version.",
        do: [{ choose: "Which number goes up", to: "Minor" }, { tap: "Release" }],
      },
      { says: "What will happen, and what will not be in it.", do: { tap: "Release" } },
      { says: "One is being made, and soon it says by which run.", do: { tap: "Its run", soon: true } },
      { says: "Everything is checked, built and published.", plays: true },
      { says: "Done.", do: rings("atlas v1.5.0 is out") },
      { says: "The phone has it as well. A tap leads to the repository.", do: RUNG },
      { part: "Taken back", says: "The new version is out. But something is wrong with it.", do: { tap: "Withdraw" } },
      { says: "Taken back for whoever has not got it yet.", do: { tap: "Withdraw" } },
      { says: "The one before is the newest again.", do: { tap: "Run the nightly now" } },
      { says: "The night's run begins early.", do: [...more("Repositories"), open("standards")] },
      { part: "Nothing yet", says: "A repository in which nothing has run.", do: [see(heading("Its last runs"))] },
      { says: "It says what would bring something here.", do: [back, open("harbor")] },
      { says: "One that has never released, and whose suites nobody knows.", do: see(heading("Its settings and files")) },
      {
        says: "It was never compared with the standard.",
        do: [{ then: (w) => w.compared("alex/harbor") }, see(heading("Its settings and files"))],
      },
      {
        says: "Everything is as the standard asks.",
        do: [
          {
            then: (w) => {
              w.finish();
              Object.assign(w.repo(REPO), {
                main: "failed",
                nightly: "failed",
                issues: [1, 2].map((n) => ({
                  repo: REPO,
                  number: 90 + n,
                  title: n === 1 ? "CI on main: 3 failures" : "The nightly run: 1 failure",
                  url: `https://github.com/${REPO}/issues/${90 + n}`,
                  created: ago(n * 5 * HOUR),
                })),
              });
              w.tell("all");
            },
          },
          back,
          open("atlas"),
          see(having(".row", "The nightly run: 1 failure")),
        ],
      },
      {
        part: "A bad night",
        says: "Main and the night are red, with what was written down about it.",
        do: rings("a release failed", { link: `/repos/${REPO}` }),
      },
      { says: "A release that failed is told at once.", do: RUNG },
      { says: "That was release day." },
    ],
  },
  {
    id: "tests",
    name: "Tests and numbers",
    says: "Finding a test, putting one aside, and every chart.",
    to: "/tests",
    first: (w) => {
      w.hold(API);
      w.how = { ...w.how, measuredOf: MEASURED };
    },
    steps: [
      arrives("Tests, before they are read.", {
        part: "Finding a test",
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      }),
      { says: "What makes trouble comes first: flaky, failed, or put aside.", do: { choose: "Order", to: "Slowest" } },
      { says: "Or the slowest.", do: open("tile_decode") },
      { says: "One that has never failed.", do: [back, { type: "Find a test", text: "zebra" }] },
      { says: "Every test is searched while one types. None is called that.", do: { type: "Find a test", text: "keeps_the" } },
      { says: "Part of a name is enough.", do: [{ then: (w) => w.hold(/\/tests\//) }, open("keeps_the_order")] },
      {
        ...arrives("One test, before it is read.", { part: "One test" }),
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      },
      { says: "Its last forty runs, and what it said when it failed.", do: { tap: "Quarantine" } },
      { says: "Put aside: it still runs, and stops nobody.", do: { tap: "Let it decide again" } },
      { says: "And it counts again. Each mark is a run.", do: { tap: () => [...document.querySelectorAll(".trail a")].at(-1) } },
      { says: "This is where it failed.", do: [back, back, { type: "Find a test", text: "pointer" }, open("zooms where the pointer is")] },
      {
        part: "Put aside",
        says: "standards put this one aside. It comes back by itself, too.",
        do: [back, { type: "Find a test", text: "" }],
      },
      {
        says: "One is in quarantine, and the list begins with that.",
        do: [{ then: (w) => (w.aside("route::finds_the_shortest_way", "TestQueueKeepsOrder"), w.tell("all")) }],
      },
      { says: "Somebody put two more aside.", do: { tap: /^Let (it|all) decide again$/ } },
      { says: "Or all of them at once, when what made them flaky is mended.", do: { tap: /^Let (it|all) decide again$/ } },
      { says: "They decide again.", do: [{ then: (w) => w.hold(/\/metrics/) }, ...more("Metrics")] },
      {
        ...arrives("The numbers, before they are read.", { part: "The numbers" }),
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      },
      { says: "The last seven days in eight numbers, each with its line.", do: see(heading("The board")) },
      {
        says: "A chart draws itself when one comes to it. A lamp for each day.",
        do: see(heading("Every pull request's run")),
      },
      { part: "The charts", says: "Every run falls to its place. A touch says which it is.", do: see(heading("How runs ended")) },
      { says: "How they ended.", do: see(heading("How long a run takes")) },
      { says: "How long one takes: the middle one, and nine of ten.", do: see(heading("Against the targets")) },
      { says: "Each group of suites against the time it may take.", do: see(heading("When runs start")) },
      { says: "The hours of the week.", do: see(heading("Where the minutes go")) },
      { says: "Which suites take the machines' time.", do: see(heading("What had to be tried again")) },
      { says: "What failed on standards' side and was tried again.", do: see(heading("Machine minutes")) },
      { says: "All of it in minutes.", do: see(heading("Checks on main")) },
      { says: "And how many checks main has.", do: { choose: "How far back", to: "Last 7 days" } },
      { part: "How far back", says: "A week.", do: { choose: "How far back", to: "Last 12 weeks" } },
      { says: "Twelve weeks: now each point is a week.", do: { tap: "Show numbers" } },
      { says: "The same as a table, which scrolls sideways.", do: [{ tap: "Show charts" }, { choose: "Repository", to: "harbor" }] },
      {
        part: "Little to draw",
        says: "A repository on its first day: hardly anything to draw.",
        do: [{ choose: "Repository", to: "lantern" }, see(heading("Every pull request's run"))],
      },
      {
        says: "One whose runs were all cancelled. Every chart says so.",
        do: see(heading("Against the targets")),
      },
      { says: "Down to the last.", do: [{ choose: "Repository", to: "standards" }] },
      {
        says: "And one in which nothing has run.",
        do: [
          { choose: "Repository", to: "Every repository" },
          see(heading("Every pull request\'s run")),
          { tap: () => [...document.querySelectorAll(".drop")].at(-1) },
        ],
      },
      { says: "From a dot in the chart to the run it stands for." },
    ],
  },
  {
    id: "app",
    name: "An app on your iPhone",
    says: "Trying it, installing it, and what Apple wants.",
    to: "/pulls/alex/harbor/41",
    first: (w) => {
      w.previews.get("alex/harbor/41")!.state = "none";
      w.apps.iphone = true;
    },
    steps: [
      { part: "A pull request with an app", says: "A pull request that changes an iPhone app has one more tab.", do: { tap: "iPhone" } },
      { says: "The app is not built yet, but its screens were photographed.", do: see(heading("What looks different")) },
      {
        says: "Before and now, by day and by night, step by step.",
        do: see(heading("Checks for the app")),
      },
      {
        says: "And what was checked on a Mac.",
        do: [
          {
            then: (w) => {
              w.previews.get("alex/harbor/41")!.state = "try";
              w.tell("iphone");
            },
          },
          { tap: "Try it" },
        ],
      },
      { part: "Trying it", says: "It is signed for your iPhone, and says how far it is.", plays: true },
      {
        says: "Ready, beside the app you have.",
        do: { tap: "Install" },
      },
      { says: "iOS asks, as it does for every app from outside its store.", do: { tap: "Install" } },
      { says: "It goes onto the Home Screen.", plays: true },
      { says: "On the iPhone. It is good, so it goes in.", do: [{ tap: "Merge" }, HOME, see(heading("Running now"))] },
      { part: "The new version", says: "Main runs with it. Then the next version is signed.", plays: true, do: TOP },
      {
        says: "The new version is there, and says which one you have.",
        do: rings("Lantern 1.6.0 is ready", { title: "✅ Harbor 1.5.0 is ready", text: "Retries wait longer each time." }),
      },
      { says: "This one opens your apps. What is new stands first.", do: RUNG },
      { says: "One press more, and iOS asks.", do: [{ tap: its("Harbor", "Update") }, { tap: "Install" }] },
      { says: "It takes the place of the one before, and what is in it stays.", plays: true },
      {
        says: "That was all: from the merge to the iPhone.",
        do: [
          PULLS,
          { tap: "Merged and closed" },
          open("Retries wait longer"),
          { then: (w) => w.dayLater("alex/harbor/41") },
          { tap: "iPhone" },
        ],
      },
      {
        says: "A day later there is nothing to try any more.",
        do: HOME,
      },
      {
        part: "Going back",
        says: "It is gone from what needs you. Now an app that went wrong.",
        do: [
          {
            then: (w) => {
              w.repo("alex/lantern").main = "passed";
              w.repo("alex/lantern").issues = [];
              w.tell("all");
            },
          },
          see(heading("Main, everywhere")),
          open("lantern"),
          see(heading("Versions")),
        ],
      },
      { says: "Every version that is kept. Back to an earlier one.", do: { tap: its("1.3.0", "Go back to it") } },
      { says: "It gets a new number: an iPhone never installs an older one.", do: { tap: "Go back" } },
      { says: "It is signed.", plays: true },
      {
        says: "It is the newest now, and your iPhone has an older one.",
        do: { tap: its("1.5.1", "Withdraw") },
      },
      { says: "Or one is only not offered any more.", do: { tap: "Withdraw" } },
      { says: "Then the one before is the newest again.", plays: true },
      {
        says: "The page follows by itself.",
        do: [
          {
            then: (w) => {
              w.installs("alex/lantern");
              w.app("alex/lantern").changes = 2;
              w.tell("iphone");
            },
          },
          { tap: "Release" },
        ],
      },
      {
        part: "By hand",
        says: "A version comes by itself with every merge. This asks for one now.",
        do: { tap: "Release" },
      },
      { says: "Main is tested first, and then it is signed.", plays: true },
      {
        says: "There it is.",
        do: {
          then: (w) => {
            w.installs("alex/lantern");
            w.app("alex/lantern").trouble = {
              title: "Apple has to allow NFC",
              text: "[iphone] rights asks for it. Ask Apple for it once, or take it out.",
              link: "https://developer.apple.com/contact/request/nfc",
              again: false,
            };
            w.tell("iphone");
          },
        },
      },
      {
        part: "What Apple wants",
        says: "What Apple has to allow is said with the way to it.",
        do: {
          then: (w) => {
            w.app("alex/lantern").trouble = {
              title: "Another account has its identifier",
              text: "com.example.lantern is taken. Choose another in tests/ci.toml.",
              again: false,
            };
            w.tell("iphone");
          },
        },
      },
      {
        says: "One that only a change of the app mends.",
        do: rings("couldn’t be signed"),
      },
      { says: "What could not be signed is told with why.", do: [RUNG, HOME, TOP] },
      {
        says: "That needs you, so it is on the first page, too.",
        do: [more("Repositories"), open("lantern")].flat(),
      },
      {
        says: "It stays until a version could be signed.",
        do: {
          then: (w) => {
            w.app("alex/lantern").trouble = { title: "Signing did not finish", text: "Apple did not answer in time.", again: true };
            w.tell("iphone");
          },
        },
      },
      {
        says: "What passes by itself is only told.",
        do: {
          then: (w) => {
            const a = w.app("alex/lantern");
            delete a.trouble;
            w.phones.phones.push({ id: "phone-2", name: "iPhone Air", state: "ready", added: ago(3 * HOUR) });
            a.installed.push({ ...a.installed[0]!, phone: "phone-2", name: "iPhone Air", version: "1.4.0", newer: true });
            w.tell("iphone");
          },
        },
      },
      { part: "Two iPhones", says: "Two iPhones, each with what it has.", do: rings("Your iPhone is added") },
      { says: "It can have the apps now.", do: [RUNG, open("Lantern"), { tap: /^Notifications about this app/ }] },
      {
        says: "No more notifications about this one.",
        do: {
          then: (w) => {
            Object.assign(w.app("alex/lantern"), { installed: [], earlier: [] });
            delete w.app("alex/lantern").newest!.notes;
            w.tell("iphone");
          },
        },
      },
      {
        says: "An app that nobody has installed yet.",
        do: {
          then: (w) => {
            w.phones.phones = [];
            w.tell("iphone");
          },
        },
      },
      {
        says: "There was not even an iPhone, nor a version before this one.",
        do: {
          then: (w) => {
            delete w.app("alex/lantern").newest;
            w.tell("iphone");
          },
        },
      },
      {
        says: "One without any version.",
        do: [
          {
            then: (w) => {
              w.phones.phones = [{ id: "phone-1", name: "iPhone 18 Pro", state: "ready", added: ago(120 * 24 * HOUR) }];
              const fresh = structuredClone(w.app("alex/harbor"));
              Object.assign(w.app("alex/lantern"), {
                newest: { ...fresh.newest!, version: "1.5.0" },
                earlier: [{ version: "1.4.0", released: ago(90 * 24 * HOUR) }],
                installed: [{ ...fresh.installed[0]! }],
              });
              hasOlder(w, "alex/lantern");
              runsOut(w, "alex/harbor", 24);
              signsNow(w);
              w.phones.trouble = TERMS;
              w.tell("iphone");
            },
          },
          HOME,
        ],
      },
      {
        part: "Running out",
        says: "New terms of Apple's, one that ends soon, and a new version.",
        do: { tap: "Open Apple" },
      },
      {
        says: "The demo stays here.",
        do: [
          rings("Harbor opens until"),
          {
            then: (w) => {
              delete w.phones.trouble;
              runsOut(w, "alex/harbor", 1);
              w.tell("iphone");
            },
          },
          TOP,
        ],
      },
      {
        says: "It was told in time. Nobody did it, and one more day is left.",
        do: [
          RUNG,
          {
            then: (w) => {
              runsOut(w, "alex/harbor", 0);
              w.tell("iphone");
            },
          },
          HOME,
        ],
      },
      { says: "The last one. And below, two are being signed.", do: see(heading("Running now")) },
      { says: "Two versions are made at once.", do: rings("membership ends on") },
      { says: "The one thing that costs money, a month before it runs out.", do: RUNG },
      { says: "That was the app." },
    ],
  },
  {
    id: "apps",
    name: "All your iPhone apps",
    says: "Installing them, adding an iPhone, and what runs out.",
    to: "/apps",
    first: (w) => {
      w.apps.iphone = true;
      hasOlder(w, "alex/lantern");
    },
    steps: [
      {
        part: "All of them",
        says: "Your own apps, without the App Store. One has a new version.",
        do: { tap: its("Lantern", "Update") },
      },
      { says: "iOS asks. First, no.", do: { tap: "Cancel" } },
      { says: "Nothing has changed.", do: [{ tap: its("Lantern", "Update") }, { tap: "Install" }] },
      { says: "Now yes. It says how far it is, and when iOS puts it on the Home Screen.", plays: true },
      {
        says: "It is the newest one.",
        do: { then: (w) => (hasOlder(w, "alex/harbor"), w.apps.stuck("alex/harbor")) },
      },
      {
        says: "Now and then iOS fetches nothing, silently. Here you are told why.",
        do: [{ tap: its("Harbor", "Install again") }, { tap: "Install" }],
      },
      { says: "Once more is enough.", plays: true },
      {
        says: "It is there.",
        do: {
          then: (w) => {
            runsOut(w, "alex/harbor", 20);
            w.app("alex/lantern").installed = [];
            w.tell("iphone");
          },
        },
      },
      {
        part: "What runs out",
        says: "Apple's signature lasts a year. A new one is there in time: press Renew.",
        do: { then: (w) => (runsOut(w, "alex/harbor", -2), w.tell("iphone")) },
      },
      {
        says: "After its last day it opens no more. What is in it is still there.",
        do: [{ tap: its("Harbor", "Renew") }, { tap: "Install" }],
      },
      { says: "And it opens again.", plays: true },
      {
        says: "The other one is not on this iPhone at all.",
        do: {
          then: (w) => {
            w.phones.trouble = TERMS;
            w.app("alex/lantern").trouble = { ...TERMS, title: "Another account has its identifier" };
            w.phones.membership = new Date(Date.now() + 12 * 24 * HOUR).toISOString().slice(0, 10);
            w.tell("iphone");
          },
        },
      },
      {
        says: "What Apple wants stands above them, and what cannot be signed says so.",
        do: see(heading("Your iPhones")),
      },
      {
        says: "The membership ends soon. Without it nothing new is signed.",
        do: [
          {
            then: (w) => {
              delete w.phones.trouble;
              delete w.app("alex/lantern").trouble;
              w.phones.membership = "2027-12-01";
              w.app("alex/lantern").making = { version: "1.6.0", state: "signing", step: 9, of: 26, at: ago(40_000) };
              w.tell("iphone");
            },
          },
          TOP,
        ],
      },
      { says: "That is over, and a new version is being signed.", do: open("Harbor") },
      {
        part: "A pull request of one",
        says: "An app opens on its repository's page, with what can be tried.",
        do: [see(heading("Pull requests to try")), { tap: "Try it" }],
      },
      { says: "It is signed for this iPhone.", plays: true },
      {
        says: "It goes beside the app, with a band on its icon.",
        do: [{ tap: its("#41", "Install") }, { tap: "Install" }],
      },
      { says: "The app itself stays as it is.", plays: true, do: more("iPhone apps") },
      { says: "It is among the others until it is merged.", do: [see(heading("Your iPhones")), { tap: /^iPhone 18 Pro/ }] },
      {
        part: "Your iPhones",
        says: "Each has a name.",
        do: [{ type: "Its name", text: "Alex's iPhone" }, { tap: "Save" }],
      },
      { says: "And can go off the list.", do: [{ tap: /^Alex's iPhone/ }, { tap: "Remove" }] },
      { says: "What was on it goes on opening.", do: TOP },
      { says: "Now the page does not know which iPhone it is on.", do: { tap: "Add this iPhone" } },
      { part: "Adding one", says: "Three steps. The first asks the iPhone for its number, no more.", do: { tap: "Begin" } },
      { says: "iOS asks whether to download it.", do: { tap: "Allow" } },
      { says: "The page goes on by itself after each step.", plays: true },
      { says: "It is ready, and nothing had to be typed.", do: { tap: "Show them" } },
      {
        says: "None of them is on it yet.",
        do: {
          then: (w) => {
            w.phones.phones.push({ id: "phone-9", name: "iPhone Air", state: "new", added: ago(HOUR), seen: ago(HOUR), ios: "27.0" });
            w.phones.trouble = NO_KEY;
            w.apps.this = "";
            w.tell("iphone");
          },
        },
      },
      {
        says: "A new one waits for Apple's key, and the page says how to get it.",
        do: [see(heading("Your iPhones")), { then: (w) => (delete w.phones.trouble, w.tell("iphone")) }],
      },
      {
        says: "Now it is told to Apple. Opened anew, the page asks where it is.",
        do: [
          { then: (w) => ((w.phones.phones.at(-1)!.state = "checking"), w.tell("iphone")) },
          { then: (w) => ((w.phones.phones.at(-1)!.state = "signing"), w.tell("iphone")) },
          TOP,
          {
            then: (w) => {
              w.phones.phones = w.phones.phones.slice(0, 1);
              w.tell("iphone");
            },
          },
          { tap: "iPhone 18 Pro", among: ".notice" },
        ],
      },
      {
        says: "Said once, and it knows what is there.",
        do: [
          {
            then: (w) => {
              w.apps.iphone = false;
              w.phones.phones.push({ id: "phone-9", name: "iPhone Air", state: "ready", added: ago(HOUR), seen: ago(HOUR), ios: "27.0" });
              w.app("alex/harbor").installed = [];
              w.tell("iphone");
            },
          },
          TOP,
        ],
      },
      {
        part: "On a computer",
        says: "On a computer it says how many iPhones have it.",
        do: { tap: its("Harbor", "Send to my iPhone") },
      },
      { says: "It can only be installed there. So the iPhone gets a notification.", do: RUNG },
      {
        says: "Pressed there, it opens this page. With one iPhone, it speaks of that.",
        do: [
          ...more("iPhone apps"),
          { then: (w) => ((w.phones.phones = w.phones.phones.slice(0, 1)), delete w.app("alex/lantern").newest, w.tell("iphone")) },
          open("Harbor"),
        ],
      },
      { says: "Adding an iPhone begins on the iPhone, too.", do: [...more("iPhone apps"), { tap: /^Add an iPhone/ }] },
      {
        says: "This address, once.",
        do: { then: (w) => (w.apps.adds("iPhone 17"), w.phones.phones.forEach((p) => p.state === "new" && (p.state = "checking"))) },
      },
      { says: "And it shows here, too, how far that is.", plays: true, do: more("iPhone apps") },
      { says: "Before there is any app, it says how one begins.", do: [{ then: (w) => w.be({ noApps: true }) }, visit("/apps")] },
      { says: "That one is not made here.", do: visit("/apps/none") },
      { says: "And a link to an app that has ended says so." },
    ],
  },
  {
    id: "share",
    name: "Your apps for someone else",
    says: "One link for each person, and you choose the apps.",
    to: "/apps",
    steps: [
      {
        part: "The link",
        says: "People stand below your iPhones. There is nobody yet.",
        do: [see(heading("People")), { tap: "Share with someone" }],
      },
      {
        says: "A name, and the apps for them. The others stay yours alone.",
        do: [
          { type: "Name", text: "Sam" },
          { tap: /^Harbor/, among: ".settings" },
        ],
      },
      {
        says: "A line for their page, if you like.",
        do: [{ type: "A note, if you like", text: "Tell me what you think of it!" }, { tap: "Make the link" }],
      },
      { says: "This link is Sam's. Send it any way you like.", do: { tap: /^Copy/ } },
      {
        part: "On their iPhone",
        says: "The first iPhone that opens it is theirs.",
        do: {
          then: (w) => {
            w.people.now("Sam", { state: "checking", phone: "iPhone 17", ios: "27.2" }, { state: "signing" });
            w.rings("opened your link", {
              title: "✅ Sam opened your link",
              text: "Their iPhone 17 is on the list now. Apple is told by itself.",
            });
          },
        },
      },
      {
        says: "Sam opened it. Apple looks at each new iPhone first.",
        do: [hush, { then: (w) => w.people.now("Sam", { state: "ready" }) }],
      },
      { says: "Apple took it. Harbor is signed for it, too.", do: { then: (w) => w.people.now("Sam", {}, { state: "none" }) } },
      {
        says: "Nothing is installed: that is up to Sam.",
        do: { then: (w) => w.people.now("Sam", {}, { state: "taken", version: "1.3.0" }) },
      },
      {
        says: "It is there, and was not opened yet.",
        do: { then: (w) => w.people.now("Sam", {}, { state: "has", seen: ago(26 * HOUR) }) },
      },
      { says: "And now it was. One app has to stay, or you stop sharing.", do: { tap: /^Harbor/, among: ".settings" } },
      { says: "One more for Sam is a switch.", do: { tap: /^Lantern/, among: ".settings" } },
      { says: "Name and note can change. The link never does.", do: [{ tap: "Edit" }, { tap: "Save" }] },
      {
        part: "Everybody",
        says: "Some time later there are more.",
        do: [
          {
            then: (w) => {
              w.people.now("Sam", {}, { state: "old", version: "1.2.0" }, "harbor");
              w.people.now("Sam", {}, { state: "has", version: "1.5.0", seen: ago(HOUR) }, "lantern");
              w.people.has("Kim", ["harbor"]);
              w.people.now("Kim", { state: "ready", phone: "iPhone Air" }, { state: "has", version: "1.3.0", seen: ago(3 * HOUR) });
              w.people.has("Robin", ["lantern"]);
              w.people.now("Robin", { state: "ended", since: ago(HOUR) });
              w.people.has("Mia", ["harbor"]);
              w.people.now("Mia", { state: "ready", phone: "iPhone 16" }, { state: "none" });
              w.people.has("Noor", ["harbor", "lantern"]);
              w.people.now("Noor", { state: "checking", phone: "iPhone 18 Pro", since: ago(HOUR) }, { state: "signing" });
              go("/apps", true, "over");
            },
          },
          see(heading("People")),
        ],
      },
      { says: "How each one stands, at a glance.", do: open("Sam") },
      {
        says: "Sam has not updated Harbor. It opens for a year without.",
        do: [{ then: (w) => w.people.now("Sam", {}, { state: "over", ends: ago(24 * HOUR).slice(0, 10) }, "harbor") }],
      },
      {
        says: "After that it stops. What is in it is kept, and an update opens it.",
        do: [{ then: () => go("/apps", true, "over") }, see(heading("People"))],
      },
      { says: "Robin did not open the link for a week, so it ended.", do: open("Robin") },
      { says: "A new one is a press.", do: { tap: "Make a new link" } },
      {
        part: "A new iPhone",
        says: "Kim opens the link on another iPhone.",
        do: [
          { then: () => go("/apps", true, "over") },
          see(heading("People")),
          {
            then: (w) => {
              w.people.now("Kim", { state: "asks", new: "iPhone 18 Pro", since: ago(0) });
              w.rings("Kim has a new iPhone");
            },
          },
        ],
      },
      {
        says: "The list says so, and so does the first page.",
        do: [hush, { then: () => go("/", true, "over") }, { tap: "See it", among: "main" }],
      },
      { says: "It waits for you. A no leaves everything as it was.", do: { tap: "Refuse" } },
      {
        says: "And a yes moves the apps there.",
        do: [{ then: (w) => w.people.now("Kim", { state: "asks", new: "iPhone 18 Pro", since: ago(0) }) }, { tap: "Allow" }],
      },
      {
        says: "Apple is told by itself.",
        do: [
          { then: () => go("/apps", true, "over") },
          see(heading("People")),
          {
            then: (w) => {
              w.people.now("Mia", { state: "left", since: ago(HOUR) });
              w.rings("took their iPhone off", { title: "✅ Mia took their iPhone off" });
            },
          },
        ],
      },
      {
        part: "The end",
        says: "Mia took the iPhone off, without asking anybody.",
        do: [hush, open("Mia"), { tap: "Remove from the list" }],
      },
      { says: "The others stay. Now you stop sharing with Sam.", do: [open("Sam"), { tap: "Stop sharing" }] },
      { says: "It asks first, and says what it means for Sam.", do: { tap: "Stop sharing" } },
      { says: "The apps close there. Yours are as they were.", do: visit("/apps/people/person-1") },
      { says: "An old address says so." },
    ],
  },
  {
    id: "signal",
    name: "In the tunnel",
    says: "No signal, slow answers, and links that lead nowhere.",
    steps: [
      {
        part: "No signal",
        says: "Live, says the lamp: what happens on GitHub is here at once.",
        do: { then: (w) => w.be({ lost: true }) },
      },
      {
        says: "No signal. What was there stays, in gray. Nothing can be pressed.",
        do: mend,
      },
      {
        says: "Back online, and everything is read again by itself.",
        do: [see(having(".state", "Live")), { then: (w) => (w.how = { ...w.how, late: true }) }, { tap: "Merge" }],
      },
      {
        says: "This was sent, and no answer comes. It may be done all the same.",
        do: [
          { see: having(".toast", "No answer yet."), soon: true },
          { tap: "Put it away" },
          { then: (w) => (w.how = { ...w.how, late: false, loses: true }) },
          { tap: "Merge" },
        ],
      },
      {
        says: "This one did not get there, so it did not happen, and it says so.",
        do: [{ tap: "Put it away", soon: true }, { then: (w) => w.be({ gone: true }) }],
      },
      {
        part: "The server is away",
        says: "There is signal, but the server does not answer.",
        do: [{ see: having(".toast", "Your server isn’t answering."), soon: true }, { tap: "Try now" }],
      },
      { says: "Still nothing.", do: mend },
      { says: "There it is.", do: { then: (w) => w.be({ cut: true }) } },
      {
        part: "Slow answers",
        says: "Only the live line is gone: the lamp says so quietly.",
        do: [{ then: (w) => w.hold(/\/runs$/) }, RUNS],
      },
      { says: "A page that was not read before stays a shape.", do: { then: (w) => w.fail(/\/runs$/) } },
      { says: "It says what is wrong, and what can be done.", do: { tap: "Try again" } },
      { says: "Still no answer.", do: mend },
      {
        says: "The line is back, and everything is read again.",
        do: [{ then: (w) => w.hold(/\/runs$/) }, { choose: "How they ended", to: "Failed" }],
      },
      {
        says: "A list that is asked something else keeps what it had, paler.",
        do: { then: (w) => w.fail(/\/runs$/) },
      },
      { says: "The old answer is still there, and says so.", do: mend },
      {
        says: "Now the right one.",
        do: [
          open("Drafts are kept offline"),
          { tap: /^e2e/ },
          { then: (w) => w.hold(/\/log$/) },
          { tap: "Show the log", among: "details[open]" },
        ],
      },
      { part: "Only a part", says: "A log is a large thing to ask GitHub for.", do: { then: (w) => w.fail(/\/log$/) } },
      { says: "The button becomes the way out.", do: [{ then: (w) => w.mend({ log: "" }) }, { tap: "Try again", among: "details[open]" }] },
      {
        says: "This one had nothing in it, and it says that, too.",
        do: [mend, PULLS, open("Import rows on every core"), { then: (w) => w.fail(/\/files$/) }, { tap: /changed files$/ }],
      },
      { says: "The changes cannot be read. The rest of the page does not mind.", do: [mend, { tap: "Try again" }] },
      {
        says: "Here they are.",
        do: [...more("Repositories"), { then: (w) => w.hold(/\/runs$/) }, open("harbor"), see(heading("Its last runs"))],
      },
      { says: "Only the last part of this page is still on its way.", do: { then: (w) => w.fail(/\/runs$/) } },
      {
        says: "And only that part says so.",
        do: [
          {
            then: (w) => {
              w.mend();
              w.hold(/hooks|audit|devices|tokens|passkeys/);
            },
          },
          ...more("Settings"),
          setting("Passcode"),
        ],
      },
      {
        says: "In Settings, each page asks for its own part.",
        do: [{ then: (w) => w.fail(/hooks|audit|devices|tokens|passkeys/) }],
      },
      { says: "The passkeys cannot be read. The rest of the page does not mind.", do: [back, setting("What was done here")] },
      { says: "Nor can the log.", do: [back, setting("GitHub")] },
      {
        says: "Each says for itself what it cannot show.",
        do: [
          {
            then: (w) =>
              w.mend({
                deaf: "GitHub's webhooks do not arrive: the dashboard's address answered GitHub with 403.",
                hooks: {
                  app: true,
                  heard: ago(5 * HOUR),
                  trouble: "The dashboard's address answered GitHub with 403. Is a sign-in in front of /hooks?",
                  checks: true,
                  every: 7,
                },
              }),
          },
          HOME,
        ],
      },
      {
        part: "Behind GitHub",
        says: "GitHub cannot reach the dashboard. It asks GitHub instead.",
        do: { tap: "Settings", among: ".note" },
      },
      { says: "What GitHub was told, and where to look.", do: { tap: "What GitHub sent" } },
      { says: "The demo stays here.", do: [{ then: (w) => w.mend({ stale: true }) }, HOME] },
      {
        says: "GitHub has not been read for a while, so it no longer says Live.",
        do: rings("GitHub cannot be read"),
      },
      { says: "That is told once.", do: [mend, rings("GitHub is read again")] },
      { says: "And once more when it is over.", do: [RUNG, { then: (w) => w.signOut() }, RUNS] },
      {
        part: "Signed out",
        says: "Signed out from another device. Nothing of your server is left here.",
        do: { pad: "123456" },
      },
      { says: "And the page goes on where it was.", do: visit(`/runs/${REPO}/1`) },
      { part: "Old links", says: "A run that is gone.", do: visit(`/pulls/${REPO}/9999`) },
      { says: "A pull request that is not there.", do: visit(`/tests/${REPO}?test=unit::gone`) },
      {
        says: "A test that is gone.",
        do: visit(`/tests/${REPO}?test=${encodeURIComponent("unit::nobody runs it any more")}`),
      },
      { says: "A test that no run has any more.", do: visit("/repos/alex/gone") },
      { says: "A repository it may not see.", do: visit("/nothing-here") },
      { part: "Off the line", says: "An address that is none: the end of the line.", do: { tap: "Go to the start" } },
      {
        says: "The start.",
        do: [{ then: (w) => (w.how = { ...w.how, odd: /\/pulls$/ }) }, PULLS],
      },
      { says: "A page that breaks takes only itself with it.", do: [mend, { tap: "Try again" }] },
      {
        says: "And the tree is off the line.",
        do: {
          then: (w) => {
            w.be({ gone: true });
            w.restart();
          },
        },
      },
      { says: "The page was opened while the server was away. It asks again by itself.", do: [mend, { see: ".entry", soon: true }] },
      {
        says: "It is back.",
        do: [
          { then: (w) => w.be({ standards: { channel: null } }) },
          ...more("Standards"),
          see(heading("The version of standards in use")),
        ],
      },
      {
        says: "Here something cannot be read because GitHub does not let it.",
        do: [mend, visit("/settings?error=GitHub%20did%20not%20make%20the%20App%3A%20the%20code%20was%20used%20already.")],
      },
      { says: "Somebody comes back from GitHub with an error." },
    ],
  },
  {
    id: "machines",
    name: "Machines for agents",
    says: "A larger computer, or a Mac, for an agent.",
    first: (w) => w.hold(API),
    to: "/machines",
    steps: [
      arrives("The machines, before they are read.", { part: "None in use" }),
      {
        says: "None is in use. Below is what there is for nothing.",
        do: {
          then: (w) => {
            w.waits.linux = 3;
            w.waits.macos = 1;
            w.tell("machines");
          },
        },
      },
      {
        says: "While CI waits for a machine, an agent gets none.",
        do: {
          then: (w) => {
            w.waits.linux = w.waits.macos = 0;
            w.hires("alex/atlas", "linux", { branch: "faster-import" });
          },
        },
      },
      {
        part: "One for an agent",
        says: "An agent asked for one: its repository, and its branch.",
        do: { then: (w) => w.hired(w.machines[0], { state: "preparing", what: "browsers (chromium)" }) },
      },
      {
        says: "It is there, and is made ready as CI's are.",
        do: { then: (w) => w.hired(w.machines[0], { state: "works", what: "cargo build --release" }) },
      },
      {
        says: "The command it runs, and since when.",
        do: {
          then: (w) => {
            w.hired(w.machines[0], { state: "idle", what: "cargo build --release", since: ago(4 * 60_000) });
            w.hires("alex/harbor", "macos", {
              branch: "lighthouse",
              state: "works",
              what: "standards iphone open empty --picture .qa/pictures/empty.png",
              since: ago(50_000),
            });
            w.hires("alex/lantern", "macos", { state: "elsewhere", since: ago(11 * 60_000) });
            w.hires("alex/atlas", "macos", { state: "elsewhere", branch: "rows", since: ago(25 * 60_000) });
          },
        },
      },
      {
        part: "Several",
        says: "One is idle and ends by itself. One says nothing of its work.",
        do: see(heading("Free time left")),
      },
      {
        says: "Every Mac there may be is taken, so nobody gets another.",
        do: {
          then: (w) => {
            w.waits.linux = 1;
            w.tell("machines");
          },
        },
      },
      {
        part: "CI goes first",
        says: "A pull request always goes first.",
        do: {
          then: (w) => {
            w.waits.linux = 4;
            w.minutes = 0;
            w.tell("machines");
          },
        },
      },
      {
        says: "More of them wait, and the month's free minutes are used up.",
        do: [
          {
            then: (w) => {
              w.waits.linux = 0;
              w.minutes = 1640;
              w.tell("machines");
            },
          },
          { tap: its("alex/harbor", "Stop") },
        ],
      },
      { part: "An end to it", says: "It asks first, because what runs there ends.", do: { tap: "Stay" } },
      { says: "It works on.", do: [{ tap: its("alex/harbor", "Stop") }, { tap: "Stop" }] },
      {
        says: "The agent hears it at once, and the list closes the gap.",
        plays: true,
        do: see(heading("Free time left")),
      },
      { says: "A Mac is available again." },
    ],
  },
  {
    id: "jobs",
    name: "A job of your own",
    says: "A long command, on a machine that costs nothing.",
    to: "/machines",
    first: (w) => w.hold(/\/(repos|machines\/.+)/),
    steps: [
      { part: "What to run", says: "You ask for the command. The machine is taken care of.", do: { tap: "Run a command" } },
      arrives("The form, before it is there."),
      {
        says: "No machine is there for this branch, so a new one will come.",
        do: [{ choose: "Repository", to: "alex/atlas" }, { type: "Branch", text: "faster-import" }, { tap: "Run" }],
      },
      {
        says: "It wants to know what to run. Two folders are to be kept.",
        do: [
          { type: "Command", text: "make fuzz" },
          { type: "Files to keep", text: "found, report" },
          { then: (w) => w.hold(/\/machines\/.+/) },
          { tap: "Run" },
        ],
      },
      arrives("The machine's page, before it is there.", { part: "It runs" }),
      {
        says: "It waits for GitHub's machine. You can close the page now.",
        do: {
          then: (w) => {
            const m = w.machines[0]!;
            w.hired(m, { state: "works" });
            w.commanded(m, w.done.get(m.run)!.all[0]!, { state: "runs", began: ago(0) });
          },
        },
      },
      {
        says: "It has begun.",
        do: {
          then: (w) => {
            const m = w.machines[0]!;
            w.commanded(
              m,
              w.done.get(m.run)!.all[0]!,
              {},
              "building the fuzzer\n#65536   cov: 1204  exec/s: 412\n#131072  cov: 1388  exec/s: 409\nnew finding: found/timeout-7c1e",
            );
          },
        },
      },
      { part: "Another beside it", says: "What it prints comes as it does.", do: { tap: "Run a command" } },
      {
        says: "The same branch, so the same machine. Or you ask for a new one.",
        do: { choose: "Machine", to: "new" },
      },
      {
        says: "Then it has a computer to itself. Here the first one will do.",
        do: [{ choose: "Machine", to: "" }, { type: "Command", text: "df -h" }, { tap: "Run" }],
      },
      { says: "Two at once, each with its own output.", do: { tap: its("df -h", "Stop") } },
      { says: "One is ended, and the other goes on.", do: { tap: its("df -h", "Run again") } },
      {
        says: "And again. The long one takes hours.",
        do: {
          then: (w) => {
            const m = w.machines[0]!;
            const all = w.done.get(m.run)!.all;
            w.commanded(m, all[0]!, { state: "passed", seconds: 0.4 }, "Filesystem  Size  Used\n/dev/root    72G   48G");
            w.commanded(
              m,
              all.at(-1)!,
              { state: "failed", code: 2, seconds: 12_300 },
              "#9961472 cov: 1911  exec/s: 408\n3 findings are in found/",
            );
            w.done
              .get(m.run)!
              .kept.push(
                { of: 1, paths: ["found"], files: 3, size: 48_000, at: ago(0) },
                { of: 1, paths: ["report"], files: 0, size: 0, at: ago(0), says: "there was nothing to keep" },
              );
            w.tell("machines");
            w.rings("atlas: make fuzz", { link: `/machines/alex/atlas/${m.run}` });
          },
        },
      },
      { part: "What it left", says: "Your phone says that it ended.", do: RUNG },
      { says: "Its exit code, and what was kept.", do: see(heading("Files to keep")) },
      {
        says: "One folder was never made. The other is here for a week.",
        do: [{ then: (w) => w.ended(w.machines[0]!) }, TOP],
      },
      { says: "The machine is gone. What it said and left is still here.", do: more("Machines") },
      {
        says: "Back at the list.",
        do: {
          then: (w) => {
            const m = w.hires("alex/harbor", "linux", { branch: "retry-page", page: true, state: "works", created: ago(38 * 60_000) });
            w.commands(m, "npm ci", { state: "passed", seconds: 48, began: ago(37 * 60_000) });
            w.commands(
              m,
              "npm run build",
              { state: "failed", code: 1, seconds: 180, began: ago(35 * 60_000) },
              "…\nsrc/retry.ts(41,7): error TS2322",
              true,
            );
            w.commands(m, "touch .env.test", { state: "passed", seconds: 0.1, began: ago(32 * 60_000) });
            w.commands(m, "npm run dev", { port: 3000, began: ago(31 * 60_000) }, "ready on http://localhost:3000");
            w.commands(
              m,
              "npx playwright test",
              { began: ago(120_000) },
              "Running 24 tests using 4 workers\n  ok  1  a retry waits longer each time (1.2s)",
            );
            w.done.get(m.run)!.hold_for = 1800;
            for (const [i, name] of ["queue", "retrying", "given-up"].entries())
              w.done.get(m.run)!.pictures.push({ path: `test-results/${name}.png`, src: drawn(SHOT(i)), at: ago((3 - i) * 40_000) });
            w.tell("machines");
          },
        },
      },
      { part: "An agent tries an app", says: "An agent has a server there, and runs a test beside it.", do: open("alex/harbor") },
      { says: "Everything it did, the newest first.", do: { tap: "npm run build" } },
      { says: "Long output keeps its end.", do: [{ tap: "touch .env.test" }, see(heading("Output of"))] },
      { says: "This one had nothing to say.", do: see(heading("Screenshots")) },
      {
        says: "What the agent saw: every picture it took is here too.",
        do: [
          {
            then: (w) => {
              const m = w.machines[0]!;
              w.commanded(m, w.done.get(m.run)!.all[0]!, { state: "passed", seconds: 131 });
              m.held = new Date(Date.now() + 26 * 60_000).toISOString();
              m.since = ago(4 * 60_000);
              w.tell("machines");
            },
          },
          TOP,
        ],
      },
      { says: "While the agent thinks, it holds the machine for a while.", do: { tap: "Run a command" } },
      {
        part: "No room",
        says: "You can run something there, too. Now all others are in use.",
        do: [
          { choose: "Machine", to: "new" },
          {
            then: (w) => {
              for (let i = 0; i < 9; i++) w.hires("alex/lantern", "linux", { state: "elsewhere" });
            },
          },
        ],
      },
      {
        says: "A new one is not free. The command would wait in line.",
        do: {
          then: (w) => {
            w.waits.linux = 1;
            w.tell("machines");
          },
        },
      },
      {
        says: "And CI always goes first.",
        do: {
          then: (w) => {
            w.waits.linux = 0;
            const m = w.hires("alex/atlas", "linux", {
              page: true,
              state: "idle",
              branch: "main",
              since: ago(60_000),
              held: new Date(Date.now() + 40_000).toISOString(),
            });
            go(`/machines/alex/atlas/${m.run}`, false, "over");
            w.restart();
          },
        },
      },
      { says: "Nobody has used this one yet. It is held for one more minute.", do: visit("/machines/alex/atlas/1") },
      {
        part: "Nothing there",
        says: "An old link: a week later nothing is kept of it.",
        do: [{ then: (w) => w.be({ empty: true }) }, visit("/machines/new")],
      },
      { says: "Where no repository runs standards, there is nothing to run on." },
    ],
  },
  {
    id: "line",
    name: "Waiting for a machine",
    says: "None is free, so everybody gets one in turn.",
    to: "/machines",
    first: (w) => {
      for (const [repo, branch] of [
        ["alex/lantern", "timer"],
        ["alex/harbor", "retry-page"],
        ["alex/atlas", "rows"],
        ["alex/standards", "main"],
      ] as const)
        for (const system of ["linux", "linux", "linux"] as const)
          w.hires(repo, system, { state: "elsewhere", branch, since: ago(18 * 60_000) });
      w.machines.splice(10);
    },
    steps: [
      {
        part: "All in use",
        says: "All ten are in use, and somebody asks for one.",
        do: {
          then: (w) =>
            void w.queues("alex/harbor", { branch: "retry-page", what: "npx playwright test", for: ["GitHub: 10 of 10 in use"] }),
        },
      },
      { says: "It is not sent away: it has a place in line.", do: see(heading("Waiting")) },
      {
        says: "For what, since when, and what it waits for.",
        do: {
          then: (w) => {
            const why = ["GitHub: 10 of 10 in use"];
            w.queues("alex/atlas", { branch: "faster-import", what: "cargo build --release", for: why, since: ago(60_000) });
            w.queues("alex/lantern", { branch: "timer", what: "make bench", for: why });
            w.queues("alex/atlas", { branch: "rows", what: "make fuzz", for: why, since: ago(50_000) });
          },
        },
      },
      {
        part: "Fair",
        says: "More come. Each repository has one turn after the other.",
        do: [{ tap: inLine("alex/lantern", "To the front") }, see(heading("Waiting"))],
      },
      {
        says: "You can say who is next.",
        do: {
          then: (w) => {
            w.waits.linux = 2;
            w.lined(["GitHub: 10 of 10 in use, and 2 CI jobs go first"]);
          },
        },
      },
      {
        part: "CI goes first",
        says: "A pull request still goes before all of them.",
        do: {
          then: (w) => {
            w.waits.linux = 0;
            w.ended(w.machines[0]!);
            w.unqueued(w.line[0]);
            w.lined(["GitHub: 10 of 10 in use"]);
            w.hires("alex/lantern", "linux", { branch: "timer", state: "preparing", what: "Go modules" });
          },
        },
      },
      {
        part: "Its turn",
        says: "One ended. The next in line has a machine, by itself.",
        do: { tap: inLine("alex/harbor", "Take out") },
      },
      { says: "You can take one out of the line. It asks first.", do: { tap: "Take out" } },
      { says: "Whoever waited there is told, and the others move up.", do: [TOP, { tap: "Run a command" }] },
      {
        part: "Your own",
        says: "A command of yours waits as well, and says so before.",
        do: [{ choose: "Repository", to: "alex/harbor" }, { type: "Command", text: "npm run soak" }, { tap: "Run" }],
      },
      {
        says: "Its page says which one it is. You can close it.",
        do: {
          then: (w) => {
            w.line = w.line.slice(-1);
            w.lined();
          },
        },
      },
      {
        says: "The others had theirs, and yours is next.",
        do: {
          then: (w) => {
            const m = w.machines.find((x) => x.state === "queued")!;
            w.line = [];
            w.hired(m, { state: "works", url: "https://github.com/alex/harbor/actions/runs/7001" });
            w.commanded(m, w.done.get(m.run)!.all[0]!, { state: "runs", began: ago(0) }, "soaking for 20 minutes");
          },
        },
      },
      { says: "Its turn came, and it runs." },
    ],
  },
  {
    id: "mac",
    name: "Your own Mac",
    says: "Agents try their work on its iPhones, and you see all of it.",
    to: "/machines",
    first: (w) => void (w.mac.good = 4500),
    steps: [
      { part: "Connecting it", says: "It stands below the other machines.", do: { tap: /^Your Mac/, among: "main" } },
      { says: "No Mac is connected yet, and what it would be for.", do: { tap: "Connect a Mac" } },
      { says: "One line to paste, good once. This one gets too old.", do: see(having(".note", "too old")), plays: true },
      { says: "Then there is a new one.", do: { tap: "Make a new line" } },
      { says: "It was pasted. The Mac says what it gives away, and asks there.", do: { then: (w) => w.mac.connects(false) } },
      { says: "Everything it needs is tried first.", do: [setting("What happens on it"), TOP] },
      { says: "Also every way out of the lock, before anything runs.", do: { then: (w) => w.mac.checks(4) } },
      { says: "None worked. The rest is an iPhone, a page and a tap.", do: { then: (w) => w.mac.checks(7) } },
      {
        part: "At work",
        says: "It is ready, and nobody uses it yet.",
        do: {
          then: (w) => {
            const notes = w.mac.uses("alex/atlas", "new-note", { shows: "localhost:3000", of: "notes" });
            w.mac.runs(
              notes,
              "pnpm install",
              { state: "passed", seconds: 12, began: ago(20 * 60_000) },
              "Done in 6.2s using pnpm v12.31.0",
            );
            w.mac.runs(notes, "pnpm dev", { port: 3000, began: ago(9 * 60_000) }, "Local: http://localhost:3000/");
            w.mac.runs(notes, 'iphone tap "New"', { began: ago(3000) });
            const lamp = w.mac.uses("alex/lantern", "three-lamps", { shows: "com.example.lantern, at three-lamps", of: "lamp" });
            w.mac.runs(lamp, "iphone app build", { state: "passed", seconds: 74, began: ago(6 * 60_000) }, "");
            w.mac.runs(
              lamp,
              "iphone app tests",
              { began: ago(128_000) },
              "Test LampScreen.dim() passed (1.2 s)\nTest Timer.untilAsleep() passed (4.1 s)",
            );
            w.mac.runs(
              w.mac.uses("alex/harbor", "timetable", { shows: "localhost:4000", of: "ferry" }),
              "npm start",
              { port: 4000, began: ago(12 * 60_000) },
              "listening on 4000",
            );
          },
        },
      },
      { says: "Three agents at once, each with an iPhone of its own, live.", do: see(heading("3 of 3 iPhones on")) },
      {
        says: "One of them, large. You see what it taps.",
        do: [{ tap: ".phones .glass" }, { then: (w) => w.mac.taps(w.mac.sessions[0]!) }],
      },
      {
        says: "It added a note. You can only look, or turn the iPhone off.",
        do: { tap: "Turn it off" },
      },
      { says: "Below: every command, who gave it, and how long it runs.", do: see(heading("What happened")) },
      { says: "What one of them prints, as it comes.", do: command("iphone app tests") },
      { says: "The same page a hired machine has. You can stop it.", do: { tap: "Stop" } },
      {
        part: "When it is full",
        says: "Whoever asked is told that you did.",
        do: [
          { then: () => go("/machines/mac", true, "over") },
          {
            then: (w) => {
              w.mac.waiting("alex/recipes", "iphone open http://localhost:5173", "Your Mac: 3 of 3 iPhones are in use", 120_000);
              w.mac.waiting("alex/almanac", "iphone app open", "Your Mac: 3 of 3 iPhones are in use", 50_000);
            },
          },
          see(heading("What happened")),
        ],
      },
      { says: "No iPhone is free: these two wait, and begin by themselves.", do: { tap: inCommands("alex/almanac", "To the front") } },
      {
        part: "Pausing it",
        says: "You need your Mac for yourself for a while.",
        do: [TOP, { tap: "Pause" }],
      },
      { says: "It asks one thing: whether what runs may finish.", do: { tap: "Let it finish" } },
      { says: "It may. Whoever waits is told why it waits.", do: { tap: "Go on" } },
      {
        says: "And on. This time all of it is to stop at once.",
        do: [{ tap: "Stop everything" }, { tap: "Stop everything" }],
      },
      {
        says: "Now nothing runs, and a pause has nothing to ask. Or it ends what runs.",
        do: [
          { tap: "Pause" },
          { tap: "Go on" },
          { then: (w) => w.mac.runs(w.mac.sessions[0]!, "pnpm test", { began: ago(4000) }, "") },
          { tap: "Pause" },
          { tap: "End it now" },
          { tap: "Go on" },
        ],
      },
      {
        part: "Asleep",
        says: "The lid is closed. That is no fault, and nobody is notified.",
        do: { then: (w) => (w.mac.says({ plugged: false, battery: 64 }, { state: "asleep", when: ago(0) }), w.mac.why("Your Mac sleeps")) },
      },
      {
        says: "What is asked for waits until it wakes up. Or it is turned off.",
        do: { then: (w) => (w.mac.says({}, { state: "off", when: ago(0) }), w.mac.why("")) },
      },
      {
        part: "Something is wrong",
        says: "After an update of macOS one of the ways out is open.",
        do: {
          then: (w) => {
            w.mac.says(
              {
                plugged: true,
                battery: 65,
                macos: "27.3",
                tried: { at: ago(0), ways: 17, worked: ["read a file of yours"] },
                trouble: "the lock does not hold: code of an app could read a file of yours",
                do: "Look for a new version of standards, or ask an agent to look at it.",
              },
              { state: "broken" },
            );
            w.rings("Your Mac does nothing");
          },
        },
      },
      { says: "So it does nothing at all, says so, and rings.", do: [hush, { tap: "Check again" }] },
      {
        says: "It looks for a new version, and tries everything again.",
        do: { then: (w) => (w.mac.says({ trouble: "", do: "" }, { state: "idle" }), w.mac.checks(7)) },
      },
      {
        says: "That one closed it. Another day, one wants to do more.",
        do: {
          then: (w) => {
            w.mac.says({ wants: ["iphone turn"] });
            w.rings("A new version may do more on your Mac");
          },
        },
      },
      { says: "The Mac waits for your yes, and names what is new.", do: [hush, { tap: "Allow" }] },
      {
        part: "The week",
        says: "Whose time it was. A repository shows what was done for it.",
        do: [
          {
            then: (w) => {
              const lamp = w.mac.sessions[1]!;
              const taps = ["Hall", "Brighter", "Until midnight", "Garden", "Timer", "Done"];
              taps.forEach((t, i) => {
                w.mac.runs(lamp, `iphone tap "${t}"`, { state: "passed", seconds: 2, began: ago((90 + i * 3) * 60_000) }, "");
                w.mac.runs(lamp, `iphone picture ${i + 1}.png`, { state: "passed", seconds: 3, began: ago((91 + i * 3) * 60_000) }, "");
              });
              w.mac.happens("Its iPhone was turned off", "alex/lantern", 80 * 60_000);
              w.mac.happens("Its copy went, to make room", "alex/lantern", 70 * 60_000);
              w.mac.happens("Awake again, after 7 hours", undefined, 200 * 60_000);
              w.mac.happens("Updated itself to version 4f1c2ab", undefined, 26 * 3_600_000);
            },
          },
          see(heading("What happened")),
          { choose: "Repository", to: "alex/lantern" },
        ],
      },
      {
        says: "Everything is kept for a week, ten to a page, with what it did by itself.",
        do: [{ choose: "Repository", to: "Every repository" }, { tap: "Older" }],
      },
      {
        says: "An older page stands still while more happens.",
        do: [see(having(".pages", "Page 2")), { tap: "Older" }, see(having(".pages", "Page 3")), { tap: "Newer" }, { tap: "Newest" }],
      },
      { says: "What a command printed is on its own page.", do: [TOP, { tap: "Settings", among: "main" }] },
      {
        part: "Its settings",
        says: "How many iPhones at once, and whether on battery.",
        do: [
          { tap: () => document.querySelector<HTMLElement>('[aria-label="One more"]') },
          { tap: () => document.querySelector<HTMLElement>('[aria-label="One less"]') },
          inSwitch("Only when plugged in"),
        ],
      },
      {
        says: "And how much of its disk. What nobody uses goes first.",
        do: [
          { tap: () => document.querySelector<HTMLElement>('[aria-label="5 GB more"]') },
          { tap: () => document.querySelector<HTMLElement>('[aria-label="5 GB less"]') },
        ],
      },
      { says: "iPhone apps have a switch of their own, only at the Mac.", do: { tap: "How" } },
      {
        says: "It says what that means. It was turned on there.",
        do: [{ tap: "Close" }, { then: (w) => w.mac.says({ apps: true }) }],
      },
      { says: "It is on now. And the same way off again.", do: [{ tap: "How" }, { tap: "Close" }] },
      { says: "One repository may not use it any more.", do: inSwitch("alex/harbor") },
      { says: "The list of what may happen there. The Mac has it itself.", do: see(heading("What may happen on it")) },
      {
        says: "What was checked. Here with something that does not work.",
        do: [see(heading("What was checked")), { then: (w) => w.mac.checks(7, NO_TAP) }],
      },
      {
        says: "It can be tried again, and cleaned up.",
        do: [{ tap: "Check again" }, { then: (w) => w.mac.checks(7) }, { tap: "Clean up" }, { tap: "Clean up" }],
      },
      {
        says: "And disconnected: the Mac takes everything away itself.",
        do: [{ tap: "Disconnect" }, { tap: "Disconnect" }],
      },
      { says: "As if it had never been there." },
    ],
  },
  {
    id: "services",
    name: "More free machines",
    says: "Two other services have some for nothing, too.",
    to: "/machines",
    first: (w) =>
      void Object.assign(
        w.repos.find((r) => r.name === "alex/lantern")!,
        { private: true },
      ),
    steps: [
      {
        part: "Where they come from",
        says: "GitHub's machines end after six hours. Here is a way to others.",
        do: see(heading("Free time left")),
      },
      { says: "It leads into Settings.", do: { tap: "Connect" } },
      { says: "Each says in a line what it is good for.", do: setting("Freestyle") },
      { part: "A key", says: "What one gets, what it costs, and what to do, in order.", do: see(heading("What to do")) },
      { says: "The links open the right place there. No key was pasted yet.", do: { tap: "Connect" } },
      { says: "It says what is missing. And now half a key.", do: [{ type: "The key from Freestyle", text: "wrong" }, { tap: "Connect" }] },
      { says: "A key that does not work is found out at once.", plays: true, do: { tap: "Use another key" } },
      { says: "The instructions again, and the whole key.", do: [{ type: "The key from Freestyle", text: "fs-2vK8" }, { tap: "Connect" }] },
      {
        part: "The checks",
        says: "Everything a job needs is tried on the real service.",
        plays: true,
        do: see(heading("What was checked")),
      },
      { says: "One thing it cannot do: that stays with GitHub. The rest is ready.", do: inSwitch("Private repositories too") },
      { says: "Private code goes there only if you say so.", do: inSwitch("Private repositories too") },
      { says: "And off again.", do: [back, setting("InstaBox")] },
      { part: "A second one", says: "The other has no limit of hours, and wants a card. It says why.", do: see(heading("What to do")) },
      { says: "One step more than before.", do: [{ type: "The key from InstaBox", text: "ibk_77" }, { tap: "Connect" }] },
      { says: "The same checks. This one can do all of it.", plays: true, do: [...more("Machines"), see(heading("Free time left"))] },
      { says: "What is left of both, beside GitHub's.", do: [TOP, { tap: "Run a command" }] },
      {
        part: "A whole night",
        says: "A command for a whole night.",
        do: [
          { choose: "Repository", to: "alex/atlas" },
          { type: "Command", text: "make fuzz-all" },
          { tap: "It may take longer than 5 hours" },
        ],
      },
      { says: "Without GitHub now. It says who gives the machine.", do: { choose: "Machine", to: "instabox" } },
      { says: "Or you choose for yourself.", do: [{ choose: "Machine", to: "" }, { tap: "Run" }] },
      {
        says: "From here on it is a machine like any other.",
        do: {
          then: (w) => {
            const m = w.machines[0]!;
            w.hired(m, { state: "works" });
            w.commanded(m, w.done.get(m.run)!.all[0]!, { state: "passed", seconds: 41_000 }, "nothing found");
          },
        },
      },
      {
        says: "It took eleven hours.",
        do: { then: (w) => w.hired(w.machines[0], { state: "asleep", what: "make fuzz-all", since: ago(120_000) }) },
      },
      { says: "Without work it sleeps, and keeps what was built.", do: { tap: "Run a command" } },
      { says: "The next command wakes it.", do: [{ type: "Command", text: "make report" }, { tap: "Run" }] },
      {
        says: "It takes seconds.",
        do: { then: (w) => w.hired(w.machines[0], { state: "waking", rests: new Date(Date.now() + 12 * 60_000).toISOString() }) },
      },
      {
        says: "Now and then one has to rest. The command waits until then.",
        do: [
          {
            then: (w) => {
              w.hired(w.machines[0], { state: "idle", what: "make report", rests: undefined });
              w.hires("alex/harbor", "linux", {
                on: "instabox",
                url: "",
                page: true,
                state: "works",
                what: "npm run soak",
                branch: "main",
              });
              w.source("freestyle", { hours: { used: 47.6, of: 50, left: 0, again: new Date(Date.now() + 9 * 24 * HOUR).toISOString() } });
            },
          },
          ...more("Machines"),
          see(heading("Free time left")),
        ],
      },
      { part: "None to be had", says: "One's hours are used up, and the other is at work.", do: [TOP, { tap: "Run a command" }] },
      {
        says: "Whoever asks now would wait in line for the second one.",
        do: [{ type: "Branch", text: "rows" }, { tap: "It may take longer than 5 hours" }],
      },
      { says: "It starts by itself when its turn comes.", do: { choose: "Machine", to: "freestyle" } },
      {
        says: "Not here: no waiting helps until the month is over.",
        do: [
          {
            then: (w) =>
              w.source("freestyle", { hours: { used: 2, of: 50, left: 45.5, again: new Date(Date.now() + 30 * 24 * HOUR).toISOString() } }),
          },
          { choose: "Repository", to: "alex/lantern" },
        ],
      },
      {
        says: "A private repository goes there only if you allow it.",
        do: [...more("Settings"), setting("Free machines"), setting("Freestyle")],
      },
      { part: "The end of it", says: "The key still works.", do: { tap: "Check again" } },
      { says: "Whenever something seems wrong, all of it can be tried again.", plays: true, do: { tap: "Disconnect" } },
      { says: "It asks first, because what runs there ends.", do: { tap: "Disconnect" } },
      { says: "It is as it was, and the key is forgotten.", do: [back, see(heading("Chats that reach only GitHub"))] },
      {
        part: "A chat on claude.ai",
        says: "Such a chat goes only where you let it. This is the one sentence for it.",
        do: { then: (w) => ((w.post = "public"), w.tell("machines")) },
      },
      {
        says: "Until then a repository can carry what it asks. Only a private one.",
        do: { then: (w) => ((w.post = "private"), w.tell("machines")) },
      },
      { says: "Now it works from there, too, some seconds slower." },
    ],
  },
  {
    id: "keeper",
    name: "Looking after it",
    says: "Its version, who is let in, and who rings.",
    to: "/standards",
    first: (w) => w.hold(API),
    steps: [
      arrives("Standards itself, before it is read.", { part: "Its version" }),
      { says: "The runs it held up. None was a repository's fault.", do: see(heading("The version of standards in use")) },
      {
        says: "Which version everybody's CI runs. A merge moves it on.",
        do: { tap: its("One issue for each kind of run", "Use this version") },
      },
      { says: "If one breaks something, an earlier one is a press away.", do: { tap: "Use this version" } },
      { says: "It is in use, from everybody's next run on.", do: { tap: its("Retries read the registry", "Use this version") } },
      { says: "Forward again asks as well, for its own tests may still run.", do: { tap: "Stay" } },
      {
        says: "It stays as it is. Or it is main's newest, for everybody.",
        do: [{ tap: its("Retries read the registry", "Use this version") }, { tap: "Use this version" }, TOP],
      },
      {
        says: "The tag is where main is.",
        do: {
          then: (w) => {
            w.be({ standards: { repos: { standards: 3, v1: 1 } } });
            w.tell("all");
          },
        },
      },
      {
        says: "One repository still calls version 1, and is counted apart.",
        do: [mend, ...more("Settings"), setting("Merging by itself"), setting("Patch updates")],
      },
      { part: "Merging by itself", says: "Patches of dependencies merge themselves from now on.", do: setting("Minor updates") },
      { says: "Minor updates too, if you like. Larger ones wait for you.", do: rings("harbor #39 merged by itself") },
      { says: "Each is told, without a sound.", do: [hush, see(heading("Merge anyway"))] },
      { says: "Turning this off only makes main safer, so it does not ask.", do: { tap: below("Merge anyway", "Turn off") } },
      { says: "One repository after the other.", plays: true },
      { says: "Off, everywhere.", do: [back, setting("API tokens")] },
      {
        part: "API tokens",
        says: "What lets an app or a script in. There is none yet.",
        do: [{ type: "What is the new one for?", text: "iPhone app" }, { tap: "Make a token" }],
      },
      { says: "It is shown this once, beside the address. Both go into the app.", do: { tap: "Copy the token" } },
      {
        says: "Copied.",
        do: [{ type: "What is the new one for?", text: "Morning script" }, { tap: "Make a token" }, { then: (w) => w.uses("iPhone app") }],
      },
      { says: "Two of them, each with when it was last used.", do: { tap: inRow("Morning script", "Stop it") } },
      { says: "What cannot be undone asks: whatever uses it is out at once.", do: { tap: "Stop it" } },
      { says: "Stopped.", do: { then: (w) => w.letIn("Firefox on Windows") } },
      { part: "Devices", says: "Every device that rings says it at once. A tap leads to who is in.", do: RUNG },
      { says: "A computer that is not yours.", do: { tap: inRow("Firefox on Windows", "Sign out") } },
      { says: "It would have to know the passcode to come back.", do: { tap: "Sign out" } },
      { says: "Out. Everybody at once can go, too.", do: { tap: "Sign out everywhere" } },
      { says: "Or one after the other.", do: [{ tap: "Stay" }, { tap: inRow("Last seen", "Sign out") }] },
      { says: "It asks for each of them.", do: { tap: "Sign out" } },
      {
        says: "Only this one is left.",
        do: [...more("Settings"), setting("Passcode"), { then: (w) => w.bells({ devices: [{ id: "4", name: "Safari on iPad" }] }) }],
      },
      { part: "The passcode", says: "The passcode: change it, how soon it asks, and passkeys.", do: { tap: "Add a passkey" } },
      { says: "Face ID or Touch ID opens it here from now on.", do: { tap: inRow("Added", "Remove") } },
      { says: "It asks before it goes.", do: [{ tap: "Remove" }, setting("Change it")] },
      {
        says: "To change it, it wants the one there is. Here it is not that one.",
        do: { pad: "111111" },
      },
      { says: "It says so, and begins again.", do: [{ pad: "123456" }, { pad: "246810" }, { pad: "246810" }] },
      { says: "Changed. Now this device is to ask for it.", do: { choose: "Ask for it", to: "At once" } },
      { says: "It needs the passcode once, so that it can ask with no signal, too.", do: { pad: "246810" } },
      {
        part: "The lock",
        says: "The lock is on.",
        do: { then: () => window.dispatchEvent(new Event("lock-now")) },
      },
      { says: "Out of sight for a moment, and it asks.", do: { pad: "246810" } },
      { says: "The signal goes up, and you are where you were.", do: [back, setting("Lock")] },
      {
        says: "Off again, with one tap.",
        do: [{ then: (w) => w.bells({ on: false, gone: true }) }, setting("Notifications")],
      },
      {
        part: "Who rings",
        says: "This browser lost its address. The switch gives it a new one.",
        do: [{ tap: /^On this device/ }, { tap: "Allow" }],
      },
      { says: "It rings here again.", do: { tap: /^On this device/ } },
      { says: "Or not.", do: { tap: "Turn off" } },
      { says: "Another device can be made quiet from here.", do: { tap: "Turn off" } },
      { says: "Quiet.", do: { then: (w) => w.bells({ way: "refused", home: false }) } },
      {
        says: "Where a browser was told to say no, it says how to change that.",
        do: { then: (w) => w.bells({ way: "none" }) },
      },
      { says: "And some have no notifications at all.", do: rings("The reconciler failed") },
      {
        says: "What keeps repositories in order has failed: where, and why.",
        do: [{ then: (w) => w.bells({ way: "ready", gone: false }) }, rings("The reconciler works again")],
      },
      { says: "Told once, whatever happens every hour.", do: [RUNG, ...more("Settings"), setting("What was done here")] },
      { part: "About it", says: "The log has all of it.", do: [back, setting("About")] },
      {
        says: "Which version runs, and where all of this comes from.",
        do: [{ then: (w) => w.be({ settings: { app: "", app_id: 0 } }) }, visit("/settings")],
      },
      { says: "A dashboard that was started with a token says so.", do: setting("GitHub") },
      {
        says: "It has no App to look after.",
        do: [
          { then: (w) => w.be({ settings: undefined, hooks: { app: true, heard: ago(40_000), checks: false, every: 7 } }) },
          visit("/settings/github"),
        ],
      },
      {
        says: "This App may not write checks yet. It says what to allow.",
        do: {
          then: (w) => {
            w.mend({ hooks: { app: true, heard: ago(1_000), checks: true, every: 7 } });
            w.tell("github");
          },
        },
      },
      {
        says: "Allowed, there is nothing left to say.",
        do: [mend, HOME, { then: offers }],
      },
      {
        says: "On an iPhone it says once how to keep it as an app.",
        do: [{ tap: "Put it away", soon: true }, { then: (w) => w.deployed() }],
      },
      { says: "A new version of this page is live. It waits until you want it.", do: { tap: "Reload" } },
      { says: "Loaded again, and you are where you were." },
    ],
  },
  {
    id: "agents",
    name: "Your agents",
    says: "Claude reads any link of this dashboard, and acts on it.",
    to: "/settings/agents",
    first: (w) => w.hold(API),
    steps: [
      arrives("Connected agents, before they are read.", { part: "Connecting one" }),
      {
        says: "None yet. This address goes into Claude or ChatGPT.",
        do: [{ tap: "Copy the address" }, visit("/oauth/authorize?client_id=claude&state=1")],
      },
      { says: "It sends you here. You say what it may do.", do: inSwitch("Actions that last") },
      { says: "It may read, and do everyday things. Or everything.", do: [inSwitch("Actions that last"), { tap: "Connect" }] },
      {
        says: "Connected.",
        do: {
          then: (w) => {
            w.agents = [
              ...w.agents,
              {
                id: "chatgpt",
                name: "ChatGPT",
                host: "chatgpt.com",
                made: ago(9 * 24 * HOUR),
                seen: ago(74 * HOUR),
                daily: false,
                lasting: false,
              },
              {
                id: "codex",
                name: "Codex",
                host: "localhost",
                made: ago(5 * 24 * HOUR),
                seen: ago(26 * HOUR),
                daily: true,
                lasting: false,
              },
              {
                id: "cursor",
                name: "Cursor",
                host: "cursor.com",
                made: ago(2 * 24 * HOUR),
                seen: ago(3 * HOUR),
                daily: false,
                lasting: true,
              },
            ];
            w.agentDid("rerun-failed", "alex/atlas run 7682");
            w.agentDid("merge", "alex/harbor#41");
            w.agentDid("release", "alex/recipes minor", "This repository does not say how it is released.");
          },
        },
      },
      { part: "What they do", says: "Four of them. The log says who did what, and what was refused.", do: setting("Claude") },
      { says: "One of them: what it may do, and what it did.", do: inSwitch("Everyday actions") },
      { part: "What one may", says: "From now on it reads, and does what lasts.", do: inSwitch("Actions that last") },
      { says: "Now it only reads. It is told so when it tries more.", do: [inSwitch("Everyday actions"), { tap: "Disconnect" }] },
      { part: "The end of it", says: "It asks first.", do: { tap: "Disconnect" } },
      { says: "It is out at once.", do: visit("/oauth/authorize") },
      { says: "A link that is too old connects nothing.", do: { tap: "Go to the start" } },
      { says: "That is all of it." },
    ],
  },
  {
    id: "own",
    name: "What your repositories are held to",
    says: "New versions, which ones, and an App from a terminal.",
    to: "/settings",
    first: (w) => w.hold(API),
    steps: [
      arrives("Settings, before they are read.", { part: "New versions" }),
      { says: "What standards does in your repositories is a page of its own.", do: setting("Your repositories") },
      {
        says: "A command asks the same in a terminal. New versions come by themselves.",
        do: { then: (w) => w.newer("2027.01.04") },
      },
      { says: "One is on its way. It is tried on all of these before they use it.", do: inSwitch("New versions come by themselves") },
      { says: "Now one waits until you say so.", do: visit("/settings") },
      { says: "Settings say that it is out.", do: [setting("Your repositories"), { tap: "Take it" }] },
      { says: "It is being tried.", plays: true },
      {
        part: "Which ones",
        says: "It broke nothing, and they all use it.",
        do: [see(heading("Which ones")), { tap: inHeld("Which ones", "harbor") }],
      },
      { says: "One that is off has its own CI again. Its code is not touched.", do: { tap: inHeld("Which ones", "harbor") } },
      {
        part: "At night",
        says: "And back. Below, which ones run everything at night.",
        do: [see(heading("Every night")), { tap: inHeld("Every night", "lantern") }],
      },
      {
        part: "Who else may write",
        says: "A private one uses fewer of the free minutes so.",
        do: [{ type: "Their names at GitHub", text: "sam?" }, { tap: "Keep" }],
      },
      {
        says: "That is no name at GitHub, and nothing was changed.",
        do: [{ type: "Their names at GitHub", text: "sam" }, { tap: "Keep" }],
      },
      {
        part: "An App from a terminal",
        says: "Kept. Now a terminal wants to give an App, and says a link.",
        do: [
          { then: (w) => (w.offers = { app: "standards of alex", from: "mac-of-alex", said: "", now: "alex-standards" }) },
          visit("/let/7QK2-M4XD"),
        ],
      },
      { says: "It says which computer asks, and which App goes.", do: { tap: "Let it" } },
      {
        says: "The key comes from the terminal. Nobody looked for it.",
        do: [{ then: (w) => (w.offers = { ...w.offers!, said: "" }) }, HOME, visit("/let/7QK2-M4XD")],
      },
      { says: "Whoever did not start that says no.", do: { tap: "No" } },
      { says: "Nothing changed.", do: [{ then: (w) => delete w.offers }, HOME, visit("/let/7QK2-M4XD")] },
      {
        part: "The first link",
        says: "An old link leads nowhere. A new dashboard gets a link as well.",
        do: [{ then: (w) => w.fresh() }, visit("/first/7QK2-M4XD")],
      },
      { says: "It leads straight to a passcode. There was no key to type.", do: { pad: "482615" } },
      { says: "Once more, and you are in." },
    ],
  },
  {
    id: "fix",
    name: "After a failed night",
    says: "The fix is merged, and only what failed runs again.",
    first: (w) => void w.badNight(),
    steps: [
      {
        part: "The night failed",
        says: "The nightly run failed, so it needs you.",
        do: { tap: () => having(".entry", "The nightly run failed")()?.querySelector("a") },
      },
      {
        says: "Two suites failed. Nothing was merged since, so nothing to check.",
        do: [{ then: (w) => w.onMain(REPO, "Wait for the disk after a restart") }, HOME],
      },
      {
        part: "The fix",
        says: "The fix is merged, and main runs what it always does.",
        plays: true,
        do: { then: (w) => void w.checks(w.repo(REPO)) },
      },
      {
        says: "What is left is checked by itself. The night needs you no more.",
        do: [...more("Repositories"), see(having(".entry", "Checking the fix"))],
      },
      { says: "The repository says so, too.", do: open("atlas") },
      { says: "Its nightly row leads to the check.", do: { tap: "Checking the fix" } },
      {
        part: "The check",
        says: "A run like any other, with a link to the night it is of.",
        plays: true,
      },
      { says: "Both have passed.", do: { tap: "the nightly that failed" } },
      {
        says: "Nightly fixed, with the run that proved each suite.",
        do: HOME,
      },
      {
        part: "Mended",
        says: "Nothing is left under Needs you.",
        do: rings("the nightly is fixed", { link: "/" }),
      },
      {
        says: "A night is told in the morning, and this when it is mended.",
        do: [hush, { then: (w) => void (w.badNight(), w.tell("all")) }, rings("the night failed", { link: "/" })],
      },
      {
        part: "Half a fix",
        says: "The other way it can go: a fix that mends one of the two.",
        do: [RUNG, { then: (w) => w.onMain(REPO, "The map waits for its tiles") }, RUNS],
      },
      { says: "Main runs.", plays: true, do: { then: (w) => void w.checks(w.repo(REPO), ["restore@fedora"]) } },
      {
        says: "And then the check, in the list like the others.",
        do: { tap: () => having(".entry", "Nightly fix: browser")()?.querySelector("a") },
      },
      { says: "One passes, one fails again.", plays: true },
      { says: "What failed, with its place and its command.", do: HOME },
      {
        part: "What is left",
        says: "It is back, with only what still has to pass.",
        do: [{ tap: () => having(".entry", "Still to pass: restore@fedora")()?.querySelector("a") }, { tap: "the nightly that failed" }],
      },
      {
        says: "What passed stays passed. The button checks the rest.",
        do: { tap: "Check the fix" },
      },
      { says: "It checks main as it is now, and only what is left.", plays: true },
      {
        says: "It passed.",
        do: {
          then: (w) => {
            const r = w.badNight();
            r.after = { state: "failed", left: ["restore@fedora"], fixed: [], gone: ["browser"], held: true };
            w.tell("all");
            go(`/runs/${REPO}/${r.night_run!}`, false, "over");
          },
        },
      },
      {
        part: "Rare ones",
        says: "Two rare ones: a suite that is gone, and a check that got stuck.",
        do: HOME,
      },
      {
        says: "It says so here as well.",
        do: {
          then: (w) => {
            const r = w.badNight();
            w.whose(r);
            go(`/runs/${REPO}/${r.night_run!}`, false, "over");
          },
        },
      },
      {
        says: "And a night that failed only because of a newer standards.",
        do: more("Repositories"),
      },
      {
        says: "So it is not this repository's failure, and needs nobody here.",
        do: rings("fails because of standards", { link: "/" }),
      },
      { says: "With the amber sign, and only once.", do: RUNG },
      { says: "That was the night." },
    ],
  },
  {
    id: "night",
    name: "A busy day, in both lights",
    says: "A quiet day gets busy, and then your phone changes its light.",
    first: (w) => {
      runs(w);
      pulls(w);
      w.calm();
    },
    steps: [
      {
        part: "A quiet day",
        says: "The line is clear: nothing needs you.",
        do: {
          then: (w) => {
            for (const [i, t] of ["Roads have names", "Tiles come from the disk", "A search in the map"].entries())
              w.after(i * 900, () => {
                w.start(REPO, "pr", t, `topic-${i}`);
                w.tell("all");
              });
          },
        },
      },
      {
        says: "They come in one after the other and run beside each other.",
        do: { tap: () => having(".entry", "A search in the map")()?.querySelector(".what a.title"), soon: true },
      },
      { says: "Each as it goes.", do: HOME },
      { says: "Home counts down as they end.", plays: true },
      {
        says: "Quiet again.",
        do: {
          then: (w) => {
            w.onMain(REPO, "Tiles are read twice", true);
            w.tell("all");
          },
        },
      },
      {
        part: "Main breaks",
        says: "Main runs with it. Look at it while it does.",
        do: { tap: () => having(".entry", "Tiles are read twice")()?.querySelector(".what a.title"), soon: true },
      },
      {
        says: "It is planned, and its suites begin.",
        do: { see: () => heading("One test has failed so far")() ?? heading("One failure")(), soon: true },
      },
      { says: "A test fails, and it is said before the run has ended.", plays: true, do: HOME },
      {
        part: "All of it",
        says: "One thing needs you, and the bar counts it.",
        do: {
          then: (w) => {
            w.be({ needs: needs(w) });
            w.tell("all");
          },
        },
      },
      { says: "Everything that can need you, at once.", do: see(heading("Running now")) },
      {
        says: "Your phone changes between light and dark, and standards goes with it.",
        do: [{ then: wearOther }, TOP],
      },
      {
        part: "The other light",
        says: "The same page in the other light, and the others after it.",
        do: [
          {
            then: (w) => {
              w.be({ each: true });
              w.tell("all");
            },
          },
          PULLS,
        ],
      },
      { says: "Every lamp of a pull request.", do: open("Its CI failed") },
      { says: "One of them.", do: { tap: /^CI/ } },
      { says: "Its failure.", do: { tap: /changed files$/ } },
      { says: "Its changes, in the colours of this light.", do: RUNS },
      { part: "Runs", says: "Every lamp of a run.", do: open("A night with thirty jobs") },
      { says: "The night's run.", do: [{ then: (w) => w.hold(/\/tests/) }, TESTS] },
      arrives("The train in this light."),
      { part: "Numbers", says: "The tests.", do: more("Metrics") },
      { says: "The numbers.", do: see(heading("The board")) },
      { says: "The board.", do: see(heading("How runs ended")) },
      { says: "The charts.", do: see(heading("When runs start")) },
      { says: "The hours.", do: [...more("Repositories"), open("atlas")] },
      { part: "The rest", says: "A repository.", do: more("Standards") },
      { says: "Standards.", do: more("Settings") },
      { says: "Settings.", do: setting("Devices") },
      { part: "And back", says: "Who is signed in.", do: { tap: "Sign out everywhere" } },
      { says: "A question.", do: { tap: "Stay" } },
      { says: "And what the phone rings with.", do: rings("3 things from CI") },
      { says: "What came in the quiet hours comes as one, in the morning.", do: [RUNG, ...more("Settings"), setting("Devices")] },
      { says: "The last thing.", do: { tap: "Sign out here" } },
      { says: "And the door.", do: { then: undress } },
      { says: "As your phone has it again." },
    ],
  },
];
