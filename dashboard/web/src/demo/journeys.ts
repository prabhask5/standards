// The journeys through the dashboard. Each is one story, told in the order somebody would live it, and what is
// done in it stays done. Together they show every page, state, message and movement there is: whoever adds one adds
// it to the story it belongs to (tests/demo.spec.ts says what no journey shows). It is how the look is checked.
import { go } from "../router";
import { wear } from "./look";
import { type Find, having, heading, type Journey, type Part, type Step } from "./play";
import { drawn, type World } from "./world";
import { hasOlder, needs, pulls, REPO, runs, runsOut, signsNow, TERMS, TOO_LONG } from "./specimens";

const narrow = window.matchMedia("(max-width: 56.24rem)").matches;
const HOUR = 3600_000;
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

/** Opens the entry of a list with this title. */
const open = (title: string): Part => ({
  tap: () => {
    const all = [...document.querySelectorAll<HTMLElement>("#app .entry .what > a")].filter((a) => a.checkVisibility());
    return all.find((a) => a.textContent === title) ?? all.find((a) => a.textContent?.includes(title));
  },
});
/** A button of the entry with this title. */
const its =
  (title: string, button: string): Find =>
  () =>
    [...(having(".entry", title)()?.querySelectorAll<HTMLElement>("button, a.button") ?? [])].find((b) => b.textContent === button);
/** A row of Settings, and a button in one. */
const setting = (name: string): Part => ({ tap: new RegExp(`^${name}`), among: ".settings" });
const inSwitch = (name: string): Part => ({ tap: new RegExp(`^${name}`), among: ".column .settings" });
const inRow =
  (title: string, button: string): Find =>
  () =>
    [...(having(".settings > li", title)()?.querySelectorAll<HTMLElement>("button") ?? [])].find((b) => b.textContent === button);
const back: Part = narrow ? { tap: ".back" } : { then: () => history.back() };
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
const arrives = (says: string, more: Partial<Step> = {}): Step => ({ says, next: "It arrives", do: mend, ...more });
const see = (what: Find): Part => ({ see: what });
/** Opens an address as a link from outside does: the page starts there. */
const visit = (to: string): Part => ({
  then: (w) => {
    go(to, false, "over");
    w.restart();
  },
});
const visitNow = (w: World, to: string) => {
  go(to, false, "over");
  w.restart();
};
/** A picture of an app, as a test takes it. */
const SHOT = (n: number) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100"><rect width="160" height="100" fill="#f4f6f5"/><rect width="160" height="12" fill="#cdd6d1"/><rect x="10" y="22" width="${60 + n * 15}" height="7" rx="2" fill="#51615d"/>${[
    0, 1, 2,
  ]
    .slice(n)
    .map((i) => `<rect x="10" y="${38 + i * 18}" width="140" height="13" rx="3" fill="#fff" stroke="#cdd6d1"/>`)
    .join("")}</svg>`;
const main = () => document.querySelector("#app main")?.textContent ?? "";
const TOP = see(() => document.querySelector("#app main h1"));
/** Not every repository has as much to draw. */
const MEASURED = { "alex/harbor": "little", "alex/lantern": "stopped", "alex/standards": "nothing" } as const;

export const journeys = (): Journey[] => [
  {
    id: "start",
    name: "The first evening",
    says: "From an address nobody has opened to a dashboard that knows your repositories.",
    first: (w) => {
      w.fresh();
      w.be({ pace: "never", only: /\/session$/, empty: true, makesApp: true });
    },
    steps: [
      {
        says: "The dashboard's address is opened for the first time. Until its server answers, a train is on its way.",
        next: "It answers",
        do: { then: (w) => w.mend({ empty: true, makesApp: true }) },
      },
      {
        says: "Nobody has set it up yet, so it asks whose server this is. First, a key that is wrong.",
        do: [{ type: "Setup key", text: "my-server" }, { tap: "Continue" }],
      },
      {
        says: "It is refused, in words. The right one is in the server's own log.",
        do: [{ type: "Setup key", text: "demo-7fQ2-kT9x" }, { tap: "Continue" }],
      },
      {
        says: "Now a passcode: six digits, or longer. The dots fill as the keys are tapped, and the last one sends it.",
        do: [{ tap: "Longer" }, { pad: "4826153" }],
      },
      { says: "Once more, to be sure. Here a finger slips at the last digit.", do: { pad: "4826154" } },
      {
        says: "Two different ones: the dots shake, it says so, and begins again. This time both are the same.",
        do: [{ pad: "4826153" }, { pad: "4826153" }],
      },
      { says: "A passkey is offered once. It is never needed.", do: { tap: "Add a passkey" } },
      {
        says: "The door is done. Now it needs GitHub: through an App it has GitHub make, or one you have already.",
        do: { tap: "I have an App for this dashboard already" },
      },
      {
        says: "The way for an App that exists folds out. Here somebody picks the wrong file.",
        do: [{ type: "App ID", text: "1234567" }, { type: "The file with its key", text: "Dear diary," }, { tap: "Connect this App" }],
      },
      {
        says: "It says what is wrong with it. The short way is the button above. GitHub's own page would come next; it is left out here.",
        do: { tap: "Connect GitHub" },
      },
      { says: "GitHub is read for the first time. The train stops at each repository, and the line under it fills.", plays: true },
      { says: "Home, before anything has run. An empty page always says what will be on it, and what brings it.", do: PULLS },
      { says: "No pull requests yet.", do: { choose: "Whose", to: "Dependency updates" } },
      { says: "None of a bot, either. The line under the tabs goes to the one you choose.", do: { tap: "Merged and closed" } },
      { says: "None that ended. Pages of the bar change softly from one to the next.", do: RUNS },
      { says: "No runs.", do: TESTS },
      { says: narrow ? "No tests. What has no room in the bar rises from More." : "No tests.", do: more("Metrics") },
      { says: "Nothing to measure.", do: more("Repositories") },
      { says: "No repository that uses standards.", do: more("Standards") },
      { says: "And standards itself, which has held nothing up.", do: more("Settings") },
      { says: "Settings: a list, and a page behind each row.", do: setting("Notifications") },
      {
        says: "What comes to your phone, and when: an address, and a rule for each kind of news.",
        do: [
          { type: "The ntfy topic's address", text: "https://ntfy.sh/alex-9b2e" },
          { type: "Its access token", text: "tk_made-up" },
          { choose: "A pull request failed", to: "At once" },
        ],
      },
      { says: "It counts once it is saved.", do: { tap: "Save" } },
      { says: "Saved, says a line at the foot. It goes by itself, or when you tap it.", do: { tap: "Send a test push" } },
      {
        says: "Every kind of push, as the phone shows them. The sign in front says at a glance how it stands. Scroll through them.",
        shows: "pushes",
        do: [back, setting("Devices")],
      },
      { says: "Who is signed in: this device and another.", do: { tap: "Sign out here" } },
      {
        says: "The way in has no words: a train far down the line, the dots and the keys. Another evening, and somebody guesses.",
        do: { pad: "1111111" },
      },
      {
        says: "The train came nearer with each digit, and it was not that one. The fifth wrong one in a row was the last for now.",
        do: [{ then: (w) => w.tried(4) }, { pad: "2222222" }],
      },
      {
        says: "Too many: it waits for half a minute, and counts. A passkey opens it all the same.",
        do: { tap: "Use a passkey", soon: true },
      },
      { says: "And in. That was the first evening." },
    ],
  },
  {
    id: "morning",
    name: "A red morning",
    says: "Main broke. From the first page to the test that failed, and back to green.",
    first: (w) => w.hold(API),
    steps: [
      arrives("The page has the shape of what is coming, and a train goes over it with its light. The bar is there at once."),
      {
        says: "Three things need you, the most urgent first. Each says what it is, how it stands and what to do about it.",
        do: see(heading("Running now")),
      },
      { says: "Below: what runs now, and how main stands in every repository.", do: { tap: "See what failed" } },
      {
        says: "The page slides in. The run as a line: thin while a suite waits for its machine, thick while it works, red where it broke.",
        do: see(heading("One failure")),
      },
      { says: "The test that failed, where, and what it said. All it printed is folded away.", do: { tap: "Output" } },
      { says: "Folded out. Below it is the command that repeats this on your computer.", do: { tap: "Copy" } },
      { says: "Copied. Now the suites, each with its checks and its time.", do: [see(heading("Suites")), { tap: /^e2e/ }] },
      { says: "One opens to its checks. The last thing in it is its log.", do: { tap: "Show the log", among: "details[open]" } },
      { says: "The end of the log, which is mostly what one wants of it.", do: { tap: "Run failed jobs again" } },
      {
        says: "It is asked for: waiting, then planned, then its line grows. The suite you had open is open again as soon as it runs.",
        do: { see: () => /attempt 2/.test(main()) && having("details.file", /^e2e.*(Getting ready|so far|checks)/)(), soon: true },
      },
      {
        says: "While it runs: its machine is made ready, then each test drops in on top as it ends. Half a minute here, minutes on GitHub.",
        plays: true,
      },
      { says: "Passed. Suites that had passed before did not run again, and it says so.", do: back },
      { says: "Back where you were, one thing less, and main is green everywhere." },
    ],
  },
  {
    id: "pull",
    name: "From red to main",
    says: "A pull request whose CI failed: read, run again, merged and cleared away.",
    to: "/pulls",
    first: (w) => w.hold(API),
    steps: [
      arrives("Pull requests. The heading is there at once, the rest is on its way."),
      {
        says: "Every open one, of every repository. Merge can be pressed where nothing is in the way.",
        do: { choose: "Whose", to: "Dependency updates" },
      },
      {
        says: "Only what bots opened.",
        next: "It is closed",
        do: { then: (w) => w.gives("alex/atlas", 211) },
      },
      {
        says: "The bot took it back. The list closes the gap, and says what is there instead.",
        do: [{ choose: "Whose", to: "Everyone's" }, { then: (w) => w.hold(pr(212)) }, open("Import rows on every core")],
      },
      arrives("A pull request, before it is read."),
      { says: "How it stands, what can be done, and what was said: the description first.", do: see(heading("Comments")) },
      {
        says: "standards says what failed; the agent's review and people's comments follow, with the line they are about.",
        do: { tap: /^CI/ },
      },
      {
        says: "Its CI: the same line and the same failure as on the run's own page.",
        do: [{ then: (w) => w.hold(/\/files$/) }, { tap: /changed files$/ }],
      },
      arrives("The changes are read when somebody wants to see them."),
      { says: "Coloured as in an editor. A file folds away when its name is pressed.", do: { tap: ".one-file h3 button" } },
      { says: "Folded. What was below has moved up.", do: [{ tap: ".one-file h3 button" }, { tap: "Run failed jobs again" }] },
      { says: "The button says what it is doing until GitHub has answered. Merge waits, greyed out.", do: { tap: /^CI/ } },
      { says: "The run goes by here too. When it has passed, Merge wakes up by itself.", plays: true },
      { says: "Ready to merge, and Home counts one more.", do: { tap: "Merge" } },
      { says: "Merged. From here it can be taken back, and its branch cleared away.", do: { tap: "Revert" } },
      {
        says: narrow
          ? "What cannot simply be undone asks first, in a sheet from below. It can be pulled down, or tapped away beside it."
          : "What cannot simply be undone asks first.",
        do: { tap: "Stay" },
      },
      { says: "Nothing happened. Now for real.", do: [{ tap: "Revert" }, { tap: "Revert" }] },
      { says: "A pull request that takes it back is open. The branch can go.", do: [{ tap: "Delete branch" }, { tap: "Delete branch" }] },
      { says: "Done.", do: back },
      { says: "The list has closed the gap, and the one that takes it back is on top.", do: { tap: "Merged and closed" } },
      { says: "What ended, under its day.", do: { choose: "Repository", to: "atlas" } },
      { says: "Of one repository. One of these was closed and never merged.", do: open("Bump rayon") },
      { says: "It is read from what is left of it.", do: { tap: "CI" } },
      { says: "Its run is no longer kept, and it says so.", do: { tap: "Reopen" } },
      { says: "Open again.", do: [HOME, see(heading("Running now"))] },
      { says: "On Home, main has the change, and runs with it.", plays: true },
    ],
  },
  {
    id: "stuck",
    name: "What stands in the way",
    says: "Every way a pull request can stand that is not simply ready, and what helps.",
    to: "/pulls",
    first: (w) => {
      pulls(w);
      w.be({ each: true });
      w.anyway(false);
    },
    steps: [
      { says: "A list with one of each kind: a lamp and a word for every way a pull request can stand.", do: open("Its CI is running") },
      { says: "Its CI is running, so Merge waits.", do: [back, open("standards could not finish its CI")] },
      {
        says: "Nothing of it failed, but standards could not finish. Merging it anyway is turned off, and the button says so.",
        do: { tap: "Merge anyway is off" },
      },
      { says: "It leads to where it is turned on.", do: { tap: "Turn on" } },
      { says: "It asks, because it takes something away that protects main.", do: { tap: "Turn on" } },
      { says: "standards changes the rule of one repository after the other, and the line counts them.", plays: true },
      { says: "On, everywhere.", do: back },
      { says: "And here it can be pressed now.", do: { tap: "Merge anyway" } },
      { says: "It says what was not checked.", do: { tap: "Merge anyway" } },
      { says: "Merged, and written into the log.", do: [back, open("Behind its base")] },
      { says: "Main has moved on under this one.", do: { tap: "Update branch" } },
      { says: "The branch is brought up to date, and its CI runs once more.", plays: true },
      { says: "Ready.", do: [back, open("Conflicts with its base")] },
      { says: "This one conflicts with main.", do: { tap: "CI" } },
      { says: "GitHub starts nothing for it, and it says why.", do: [back, open("GitHub is still working out")] },
      {
        says: "GitHub is still working out whether it can be merged. The lamp breathes.",
        do: [back, open("Ready, and its review is due")],
      },
      { says: "It could be merged, but no agent has looked at the last commit yet.", do: [back, open("A draft")] },
      { says: "A draft cannot be merged. This one is given up.", do: { tap: "Close" } },
      { says: "It can come back for as long as its branch is there.", do: { tap: "Close" } },
      { says: "Closed.", do: [back, open("Without a word")] },
      { says: "One without a description and without a comment.", do: { tap: "0 changed files" } },
      { says: "It does not change anything either.", do: [back, open("Its screens were photographed")] },
      { says: "Here an agent took pictures of the screens it changed.", do: see(having(".prose h3", "What it looks like")) },
      { says: "By day and by night, on a phone and a computer. The table scrolls sideways by itself.", do: [back, open(TOO_LONG)] },
      { says: "One with a very long title, and a description with everything GitHub can write.", do: see(".prose table") },
      { says: "Tables, code, quotes, lists, and parts that fold.", do: { tap: /changed files$/ } },
      {
        says: "A change of 1,400 lines, coloured as you scroll. Then the smaller ones.",
        do: see(having(".one-file", "src/tiles/cache.rs")),
      },
      {
        says: "A file that was only moved, a picture, a new file and one that is gone.",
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
          { tap: its("Ready, and reviewed by an agent", "Merge") },
        ],
      },
      {
        says: "GitHub refuses, and what it says is said here as it is.",
        do: [mend, { tap: its("Ready, and reviewed by an agent", "Merge") }],
      },
      { says: "Then it goes, and the list closes the gap." },
    ],
  },
  {
    id: "runs",
    name: "However a run goes",
    says: "Every way a run can stand and end, and one that is stopped halfway.",
    to: "/runs",
    first: (w) => {
      runs(w);
      w.be({ each: true });
      w.hold(API);
    },
    steps: [
      { ...arrives("Runs, before they are read."), do: { then: (w) => w.mend() } },
      { says: "One of each kind, the way a list has them. Tap anywhere on one to open it.", do: open("Waits for a machine") },
      { says: "It waits for GitHub to give it a machine.", do: [back, open("Waits for the run before it")] },
      { says: "Runs of one branch go one after the other. It names the one it waits for.", do: [back, open("Is being planned")] },
      { says: "standards works out what has to run.", do: [back, open("Is being cancelled")] },
      {
        says: "It is being stopped: what had ended keeps its colour, one still runs, and the rest never begins.",
        do: [back, open("Was cancelled before anything ran")],
      },
      { says: "Stopped before anything ran.", do: [back, open("Was cancelled halfway")] },
      {
        says: "Stopped halfway: grey is what was cut off, hollow is what never got a machine.",
        do: [back, open("Ended without running anything")],
      },
      { says: "GitHub started nothing at all.", do: [back, open("Twelve tests failed")] },
      {
        says: "Twelve failures, with a name that is far too long, one that ran out of time, and one that says nothing.",
        do: see(having(".failure", "says nothing at all")),
      },
      { says: "Each has only what there is to say of it.", do: [see(heading("Suites")), { tap: /^unit/ }] },
      { says: "In its suite: passed, failed, skipped, and out of time.", do: [back, open("Failed, and no test is named")] },
      { says: "Something around the tests failed.", do: [back, open("Failed, and was not read yet")] },
      { says: "What its suites found has not been read yet.", do: [back, open("Two tests passed on the second try")] },
      {
        says: "Two tests failed once and then passed by themselves. The run is green, and they are not forgotten.",
        do: [back, open("standards could not finish it")],
      },
      {
        says: "Amber is never the repository's fault: standards or GitHub could not go on. What is missing is asked for again.",
        do: [back, open("Two jobs without a machine")],
      },
      { says: "One lost its machine while it worked, and the hollow one never got any.", do: [back, open("Passed at the third attempt")] },
      { says: "The third attempt. Only what ran again is drawn.", do: [back, open("A night with thirty jobs")] },
      { says: "A night, with every system.", do: [back, open("Release v1.4.0")] },
      { says: "A release.", do: [back, open("One suite, static")] },
      { says: "One suite by itself.", do: [back, open("Suites that wrote nothing down"), { tap: /^static/ }] },
      { says: "Its machine could not be made ready, so there are no checks in it.", do: [back, open(TOO_LONG)] },
      { says: "And one whose title somebody took their time with.", do: [back, { choose: "How they ended", to: "Held up by standards" }] },
      { says: "The list can be narrowed: here to what standards held up.", do: { choose: "Repository", to: "harbor" } },
      {
        says: "Nothing is like that, and it says what to do.",
        next: "All of them",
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
        says: "The runs of an ordinary day.",
        next: "A merge",
        do: {
          then: (w) => {
            w.onMain(REPO, "Roads have names");
            w.tell("all");
          },
        },
      },
      { says: "A new one comes in on top, by itself.", do: open("Roads have names") },
      { says: "It waits, is planned, and runs.", do: { tap: "Cancel run" } },
      { says: "It can be stopped.", do: { tap: "Cancel run" } },
      { says: "GitHub takes a moment for it.", plays: true },
      { says: "Cancelled, and nothing failed.", do: { tap: "Run everything again" } },
      { says: "All of it runs again.", plays: true },
      { says: "Passed, at the second attempt." },
    ],
  },
  {
    id: "release",
    name: "Release day",
    says: "A repository, its suites, its settings, and a new version of it.",
    to: "/repos",
    first: (w) => {
      Object.assign(w.repo("alex/harbor"), { releases: true, suites: [], standard: [] });
      w.hold(API);
    },
    steps: [
      arrives("Repositories, before they are read."),
      {
        says: "Each with its last version, its main and its night. Those without standards are named below.",
        do: [{ then: (w) => w.hold(/\/iphone$|\/runs$/) }, open("atlas")],
      },
      arrives("One of them, before it is read."),
      { says: "Main, the night, and the version that is out.", do: { tap: "Check its settings" } },
      { says: "That is asked of standards, and takes a while there. Meanwhile: the suites.", do: see(heading("Suites")) },
      {
        says: "One suite can be run by itself, on main or on a pull request.",
        do: [{ choose: "Which suite", to: "restore on fedora" }, { tap: "Run it" }],
      },
      { says: "It starts. Further down: what the standard asks of every repository.", do: see(heading("Its settings and files")) },
      {
        says: "Two are not as they should be. What there is to say of one shows when it is tapped.",
        do: { tap: "The files every repository has" },
      },
      { says: "The pull request that brings it is named above.", do: see(heading("Its last runs")) },
      {
        says: "The suite is among the last runs. Now the new version.",
        do: [{ choose: "Which number goes up", to: "Minor" }, { tap: "Release" }],
      },
      { says: "It says what will happen, and what will not be in it because it was not merged.", do: { tap: "Release" } },
      { says: "The row says that one is being made, and soon which run does it.", do: { tap: "Its run", soon: true } },
      { says: "Everything is checked, built and published.", plays: true },
      { says: "Done.", do: back },
      { says: "The new version is out, and nothing has been merged since. But something is wrong with it.", do: { tap: "Withdraw" } },
      { says: "Taken back for whoever has not got it yet.", do: { tap: "Withdraw" } },
      { says: "The one before is the newest again.", do: { tap: "Run the nightly now" } },
      { says: "The night's run begins early.", do: [back, open("standards")] },
      { says: "A repository in which nothing has run.", do: [see(heading("Its last runs"))] },
      { says: "It says what would bring something here.", do: [back, open("harbor")] },
      { says: "A repository that has never released, whose suites nobody knows yet.", do: see(heading("Its settings and files")) },
      {
        says: "It was never compared with the standard.",
        next: "It is compared",
        do: [{ then: (w) => w.compared("alex/harbor") }, see(heading("Its settings and files"))],
      },
      {
        says: "Everything is as the standard asks.",
        next: "A bad night",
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
      { says: "Main and the night are red. What standards wrote down about it is linked here." },
    ],
  },
  {
    id: "tests",
    name: "Tests and numbers",
    says: "Finding a test, putting one aside, and every chart there is.",
    to: "/tests",
    first: (w) => {
      w.hold(API);
      w.how = { ...w.how, measuredOf: MEASURED };
    },
    steps: [
      arrives("Tests, before they are read.", {
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      }),
      { says: "What makes trouble comes first: flaky, failed, or put aside.", do: { choose: "Order", to: "Slowest" } },
      { says: "Or the slowest.", do: open("tile_decode") },
      { says: "One that has never failed.", do: [back, { type: "Find a test", text: "zebra" }] },
      { says: "Every test there is gets searched while you type. None is called that.", do: { type: "Find a test", text: "keeps_the" } },
      { says: "Part of a name is enough.", do: [{ then: (w) => w.hold(/\/tests\//) }, open("keeps_the_order")] },
      {
        ...arrives("One test, before it is read."),
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      },
      { says: "Its last forty runs, the newest at the right, and what it said when it failed.", do: { tap: "Quarantine" } },
      { says: "It can be put aside.", do: { tap: "Quarantine" } },
      { says: "It still runs, and stops nobody.", do: { tap: "Let it decide again" } },
      { says: "And it counts again. Each mark is a run.", do: { tap: () => [...document.querySelectorAll(".trail a")].at(-1) } },
      { says: "This is where it failed.", do: [back, back, { type: "Find a test", text: "pointer" }, open("zooms where the pointer is")] },
      {
        says: "One that standards put aside by itself. After twenty clean runs it comes back by itself, too.",
        do: [back, { type: "Find a test", text: "" }],
      },
      {
        says: "One is in quarantine, and the list begins with that.",
        next: "Two more",
        do: [{ then: (w) => (w.aside("route::finds_the_shortest_way", "TestQueueKeepsOrder"), w.tell("all")) }],
      },
      { says: "Somebody put two more aside.", do: { tap: /^Let (it|all) decide again$/ } },
      { says: "Or all of them at once, when what made them flaky is mended.", do: { tap: /^Let (it|all) decide again$/ } },
      { says: "They decide again.", do: [{ then: (w) => w.hold(/\/metrics/) }, ...more("Metrics")] },
      {
        ...arrives("The numbers, before they are read."),
        do: { then: (w) => w.mend({ measuredOf: MEASURED }) },
      },
      { says: "The last seven days in eight numbers. They count up, and each draws its line.", do: see(heading("The board")) },
      {
        says: "Every chart draws itself when you come to it. The board: a lamp for each day.",
        do: see(heading("Every pull request's run")),
      },
      { says: "Every run falls to its place. Touch one to read it; a press opens it.", do: see(heading("How runs ended")) },
      { says: "How they ended.", do: see(heading("How long a run takes")) },
      { says: "How long one takes: the middle one, and how far nine of ten go.", do: see(heading("Against the targets")) },
      { says: "Each group of suites against the time it may take.", do: see(heading("When runs start")) },
      { says: "The hours of the week.", do: see(heading("Where the minutes go")) },
      { says: "Which suites take the machines' time.", do: see(heading("What had to be tried again")) },
      { says: "What failed on standards' side and was simply tried again.", do: see(heading("Machine minutes")) },
      { says: "All of it in minutes.", do: see(heading("Checks on main")) },
      { says: "And how many checks main has.", do: { choose: "How far back", to: "Last 7 days" } },
      { says: "A week.", do: { choose: "How far back", to: "Last 12 weeks" } },
      { says: "Twelve weeks: now each point is a week.", do: { tap: "Show numbers" } },
      { says: "The same as a table, which scrolls sideways.", do: [{ tap: "Show charts" }, { choose: "Repository", to: "harbor" }] },
      {
        says: "A repository on its first day: hardly anything to draw, and nothing to compare with.",
        do: [{ choose: "Repository", to: "lantern" }, see(heading("Every pull request's run"))],
      },
      {
        says: "One whose runs were all cancelled: every chart says for itself that there is nothing.",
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
    says: "From a pull request you try out to the version on your phone, and what Apple wants.",
    to: "/pulls/alex/harbor/41",
    first: (w) => void (w.previews.get("alex/harbor/41")!.state = "none"),
    steps: [
      { says: "Where a pull request changes an iPhone app, it has one more tab.", do: { tap: "iPhone" } },
      { says: "The app is not built yet, but its screens were photographed.", do: see(heading("What looks different")) },
      {
        says: "Before and now, by day and by night, for every step of the app's demo that looks different.",
        do: see(heading("Checks for the app")),
      },
      {
        says: "And what was checked on a Mac.",
        next: "It is built",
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
      { says: "It is signed for your iPhone: it waits for a Mac, and then says how far it is.", plays: true },
      {
        says: "Ready, beside the app you have.",
        do: [
          { tap: "Install preview" },
          {
            then: (w) => {
              w.previews.get("alex/harbor/41")!.state = "installed";
              w.tell("iphone");
            },
          },
        ],
      },
      { says: "On the iPhone. It is good, so it goes in.", do: [{ tap: "Merge" }, HOME, see(heading("Running now"))] },
      { says: "Main runs with it. Then the next version is signed, step by step, among what is running.", plays: true, do: TOP },
      {
        says: "The new version is there, and says which one you have.",
        do: [
          { tap: its("is ready", "Install") },
          { then: (w) => w.installs("alex/harbor") },
          PULLS,
          { tap: "Merged and closed" },
          open("Retries wait longer"),
          { then: (w) => w.dayLater("alex/harbor/41") },
          { tap: "iPhone" },
        ],
      },
      {
        says: "Installed. A day later the pull request has nothing to try any more, and its screens are main's.",
        do: HOME,
      },
      {
        says: "And it is gone from what needs you. Now an app that went wrong.",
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
          see(having(".row", "iPhone app")),
        ],
      },
      { says: "Its version, how long it opens, and what is on your iPhone.", do: { tap: "Go back" } },
      { says: "Back to an earlier version. Which one?", do: { choose: "To which version", to: "1.3.0" } },
      { says: "It comes out again under a new number, because an iPhone never installs an older one.", do: { tap: "Go back" } },
      { says: "It is signed.", plays: true },
      {
        says: "It is the newest now, and your iPhone has an older one.",
        do: [{ tap: "Go back" }, { choose: "To which version", to: "none" }],
      },
      { says: "Or it is only not offered any more.", do: { tap: "Withdraw" } },
      { says: "Then the one before is the newest again. That one is on your iPhone.", plays: true },
      {
        says: "The page follows by itself.",
        next: "Two merges",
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
      { says: "A version comes by itself with every merge. This asks for one now.", do: { tap: "Release" } },
      { says: "Main is tested first, and then it is signed.", plays: true },
      {
        says: "There it is.",
        next: "Apple says no",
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
        says: "What Apple has to allow is said with the way to it.",
        next: "Another no",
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
      { says: "One that only a change of the app mends.", do: [HOME, TOP] },
      {
        says: "That needs you, so it is on the first page, too.",
        do: [more("Repositories"), open("lantern"), see(having(".row", "iPhone app"))].flat(),
      },
      {
        says: "It stays until a version could be signed.",
        next: "Apple is away",
        do: {
          then: (w) => {
            w.app("alex/lantern").trouble = { title: "Signing did not finish", text: "Apple did not answer in time.", again: true };
            w.tell("iphone");
          },
        },
      },
      {
        says: "What passes by itself is only told.",
        next: "A second iPhone",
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
      { says: "Two iPhones, each with what it has.", do: { tap: /^Pushes about this app/ } },
      {
        says: "No more pushes about this one.",
        next: "Long before",
        do: {
          then: (w) => {
            Object.assign(w.app("alex/lantern"), { installed: [], earlier: [] });
            w.tell("iphone");
          },
        },
      },
      {
        says: "An app that nobody has installed yet.",
        next: "And before",
        do: {
          then: (w) => {
            w.phones.phones = [];
            w.tell("iphone");
          },
        },
      },
      {
        says: "There was not even an iPhone, nor a version before this one.",
        next: "Before that",
        do: {
          then: (w) => {
            delete w.app("alex/lantern").newest;
            w.tell("iphone");
          },
        },
      },
      {
        says: "One without any version.",
        next: "Months later",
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
        says: "All an app can need you for: new terms of Apple's, one that stops opening soon, and a new version.",
        do: { tap: "Open Apple" },
      },
      {
        says: "The demo stays here.",
        next: "Weeks later",
        do: [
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
        says: "Nobody installed it again, and it opens for one more day.",
        next: "The next day",
        do: {
          then: (w) => {
            runsOut(w, "alex/harbor", 0);
            w.tell("iphone");
          },
        },
      },
      { says: "The last one. And below, two are being signed.", do: see(heading("Running now")) },
      { says: "That was the app." },
    ],
  },
  {
    id: "signal",
    name: "In the tunnel",
    says: "A bad line, answers that do not come, and links that lead nowhere.",
    steps: [
      {
        says: "The lamp under the heading says Live: what happens on GitHub is here at once.",
        next: "Into the tunnel",
        do: {
          then: (w) => {
            w.how = { ...w.how, cut: true };
            w.be({ cut: true });
          },
        },
      },
      {
        says: "The line is gone. It says so quietly, and everything that was there stays.",
        do: [{ then: (w) => w.hold(/\/runs$/) }, RUNS],
      },
      { says: "A page that was not read before stays a shape.", next: "Time runs out", do: { then: (w) => w.fail(/\/runs$/) } },
      { says: "It says what is wrong, and what can be done.", do: { tap: "Try again" } },
      { says: "Still no answer.", next: "Out again", do: mend },
      {
        says: "The line is back, and with it everything is read again by itself.",
        do: [{ then: (w) => w.hold(/\/runs$/) }, { choose: "How they ended", to: "Failed" }],
      },
      {
        says: "A list that is asked something else keeps what it had, paler, with a light running over it.",
        next: "No answer",
        do: { then: (w) => w.fail(/\/runs$/) },
      },
      { says: "The old answer is still there, and says so.", do: [mend, { tap: "Try again" }] },
      {
        says: "Now the right one.",
        do: [
          open("Drafts are kept offline"),
          { tap: /^e2e/ },
          { then: (w) => w.hold(/\/log$/) },
          { tap: "Show the log", among: "details[open]" },
        ],
      },
      { says: "A log is a large thing to ask GitHub for.", next: "No answer", do: { then: (w) => w.fail(/\/log$/) } },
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
      { says: "Only the last part of this page is still on its way.", next: "No answer", do: { then: (w) => w.fail(/\/runs$/) } },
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
        next: "No answer",
        do: [{ then: (w) => w.fail(/hooks|audit|devices|tokens|passkeys/) }],
      },
      { says: "The passkeys cannot be read. The rest of the page does not mind.", do: [back, setting("What was done here")] },
      { says: "Nor can the log.", do: [back, setting("GitHub")] },
      {
        says: "Each says for itself what it cannot show.",
        next: "Later",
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
      { says: "GitHub cannot reach the dashboard. It asks GitHub instead, and says so.", do: { tap: "Settings", among: ".note" } },
      { says: "What GitHub was told, and where to look.", do: { tap: "What GitHub sent" } },
      { says: "The demo stays here.", next: "An hour later", do: [{ then: (w) => w.mend({ stale: true }) }, HOME] },
      {
        says: "GitHub has not been read for a while, so it no longer says Live.",
        next: "It runs out",
        do: [mend, { then: (w) => w.signOut() }, RUNS],
      },
      { says: "The passcode is asked for in the middle of it.", do: { pad: "123456" } },
      { says: "And the page goes on where it was.", next: "An old link", do: visit(`/runs/${REPO}/1`) },
      { says: "A run that is gone.", next: "Another", do: visit(`/pulls/${REPO}/9999`) },
      { says: "A pull request that is not there.", next: "Another", do: visit(`/tests/${REPO}?test=unit::gone`) },
      {
        says: "A test that is gone.",
        next: "Another",
        do: visit(`/tests/${REPO}?test=${encodeURIComponent("unit::nobody runs it any more")}`),
      },
      { says: "A test that no run has any more.", next: "Another", do: visit("/repos/alex/gone") },
      { says: "A repository it may not see.", next: "Another", do: visit("/nothing-here") },
      { says: "An address that is none.", do: { tap: "Go to the start" } },
      {
        says: "The start.",
        next: "It restarts",
        do: {
          then: (w) => {
            w.be({ gone: true });
            w.restart();
          },
        },
      },
      { says: "The page was opened while the server was away.", do: [mend, { tap: "Try again" }] },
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
        next: "One more error",
        do: [mend, visit("/settings?error=GitHub%20did%20not%20make%20the%20App%3A%20the%20code%20was%20used%20already.")],
      },
      { says: "Somebody comes back from GitHub with an error. That was the tunnel." },
    ],
  },
  {
    id: "machines",
    name: "Machines for agents",
    says: "An agent needs a larger computer, or a Mac: who has one, what it does, and an end to it.",
    first: (w) => w.hold(API),
    to: "/machines",
    steps: [
      arrives("The machines, before they are read."),
      {
        says: "None is in use. Below is what there is for nothing.",
        next: "CI is busy",
        do: {
          then: (w) => {
            w.waits.linux = 3;
            w.waits.macos = 1;
            w.tell("machines");
          },
        },
      },
      {
        says: "While jobs of CI wait for a machine, an agent gets none: a pull request always goes first.",
        next: "CI is done, and one is asked for",
        do: {
          then: (w) => {
            w.waits.linux = w.waits.macos = 0;
            w.hires("alex/atlas", "linux", { branch: "faster-import" });
          },
        },
      },
      {
        says: "An agent asked for one, and GitHub has not given it yet. It says whose it is: the repository, and the branch.",
        next: "It comes",
        do: { then: (w) => w.hired(w.machines[0], { state: "preparing", what: "browsers (chromium)" }) },
      },
      {
        says: "It is there, and is made ready as CI's are.",
        next: "It works",
        do: { then: (w) => w.hired(w.machines[0], { state: "works", what: "cargo build --release" }) },
      },
      {
        says: "The command it runs, and since when.",
        next: "More of them",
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
        says: "One has nothing to do and ends by itself after ten minutes. One is used by a program that says nothing of it here.",
        do: see(heading("Free time left")),
      },
      {
        says: "Every Mac there may be at once is taken, so nobody gets another.",
        next: "CI needs one",
        do: {
          then: (w) => {
            w.waits.linux = 1;
            w.tell("machines");
          },
        },
      },
      {
        says: "A pull request always goes first: while its job waits for a machine, no agent gets another one.",
        next: "A busy hour",
        do: {
          then: (w) => {
            w.waits.linux = 4;
            w.minutes = 0;
            w.tell("machines");
          },
        },
      },
      {
        says: "The same with more of them. And the month's free minutes are used up, which only private repositories need.",
        next: "Later",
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
      { says: "It asks first, because what runs there ends.", do: { tap: "Stay" } },
      { says: "It works on.", do: [{ tap: its("alex/harbor", "Stop") }, { tap: "Stop" }] },
      {
        says: "The agent hears it at once, GitHub takes a moment, and the list closes the gap.",
        plays: true,
        do: see(heading("Free time left")),
      },
      { says: "A Mac is available again." },
    ],
  },
  {
    id: "jobs",
    name: "A job of your own",
    says: "A command that is too much for your own computer: it runs on a machine for nothing, and what it made is there when you come back.",
    to: "/machines",
    first: (w) => w.hold(/\/(repos|machines\/.+)/),
    steps: [
      { says: "The command is what you ask for. Which machine it runs on is taken care of.", do: { tap: "Run a command" } },
      arrives("The form, before it is there."),
      {
        says: "Nothing is there yet for this repository and branch, so a new machine will come.",
        do: [{ choose: "Repository", to: "alex/atlas" }, { type: "Branch", text: "faster-import" }, { tap: "Run" }],
      },
      {
        says: "It wants to know what to run. A folder it makes is to be kept.",
        do: [
          { type: "Command", text: "make fuzz" },
          { type: "Files to keep", text: "found, report" },
          { then: (w) => w.hold(/\/machines\/.+/) },
          { tap: "Run" },
        ],
      },
      arrives("The machine's page, before it is there."),
      {
        says: "The command waits here until GitHub has given the machine. You can close the page now.",
        next: "It comes",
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
        next: "It prints",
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
      { says: "What it prints comes as it does. Another command can run beside it.", do: { tap: "Run a command" } },
      {
        says: "The same repository and branch: it goes to the machine that is there. Or you ask for a new one.",
        do: { choose: "Machine", to: "new" },
      },
      {
        says: "Then it has a computer to itself. Here the first one will do.",
        do: [{ choose: "Machine", to: "" }, { type: "Command", text: "df -h" }, { tap: "Run" }],
      },
      {
        says: "Two at once, each with its own output. A tap on one shows what it says.",
        do: { tap: its("df -h", "Stop") },
      },
      { says: "One is ended, and the other goes on.", do: { tap: its("df -h", "Run again") } },
      {
        says: "And again.",
        next: "Hours later",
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
          },
        },
      },
      {
        says: "It ended with an exit code of its own, and what it was to keep is here. One of the two folders it never made.",
        do: see(heading("Files to keep")),
      },
      {
        says: "The other can be downloaded for a week, also when the machine is long gone.",
        next: "The machine ends",
        do: [{ then: (w) => w.ended(w.machines[0]!) }, TOP],
      },
      { says: "It is over. Nothing more runs on it, and everything it said and left can be looked at.", do: more("Machines") },
      {
        says: "Back at the list.",
        next: "An agent tries an app",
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
      { says: "The port of its server is open to the agent, and a test runs beside it.", do: open("alex/harbor") },
      { says: "Everything the agent did there, the newest first.", do: { tap: "npm run build" } },
      { says: "Long output keeps its end.", do: [{ tap: "touch .env.test" }, see(heading("Output of"))] },
      { says: "This one had nothing to say.", do: see(heading("Screenshots")) },
      {
        says: "What the agent saw: every picture it fetched is here too.",
        next: "It thinks",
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
      {
        says: "Between two commands an agent thinks. It holds the machine meanwhile, so that CI does not take it.",
        do: { tap: "Run a command" },
      },
      {
        says: "You can run something there as well. Now all others are in use.",
        next: "CI waits",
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
        says: "A new one has to wait until one of them ends.",
        next: "CI waits",
        do: {
          then: (w) => {
            w.waits.linux = 1;
            w.tell("machines");
          },
        },
      },
      {
        says: "And CI always goes first.",
        next: "One that nobody used",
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
            visitNow(w, `/machines/alex/atlas/${m.run}`);
          },
        },
      },
      {
        says: "A machine somebody asked for and has not used yet. It is held for one more minute.",
        next: "An old link",
        do: visit("/machines/alex/atlas/1"),
      },
      {
        says: "A week later nothing is kept of it.",
        next: "Without a repository",
        do: [{ then: (w) => w.be({ empty: true }) }, visit("/machines/new")],
      },
      { says: "Where no repository runs standards there is nothing to run on." },
    ],
  },
  {
    id: "services",
    name: "More free machines",
    says: "GitHub ends a job after six hours. Two other services have machines for nothing too, and are connected with a key.",
    to: "/machines",
    first: (w) =>
      void Object.assign(
        w.repos.find((r) => r.name === "alex/lantern")!,
        { private: true },
      ),
    steps: [
      { says: "At the end of the free time there is a way to more of it.", do: see(heading("Free time left")) },
      { says: "It leads into Settings.", do: { tap: "Connect" } },
      { says: "GitHub is there from the start. What each of the others is good for stands below its name.", do: setting("Freestyle") },
      { says: "What one gets, what it costs, and what to do, in order.", do: see(heading("What to do")) },
      { says: "The links open the right place there. Here nothing was pasted yet.", do: { tap: "Connect" } },
      { says: "It says what is missing. And now half a key.", do: [{ type: "The key from Freestyle", text: "wrong" }, { tap: "Connect" }] },
      { says: "A key that does not work is found out at once, and the service stays unused.", plays: true, do: { tap: "Use another key" } },
      { says: "The instructions again, and the whole key.", do: [{ type: "The key from Freestyle", text: "fs-2vK8" }, { tap: "Connect" }] },
      {
        says: "Everything a job needs is tried on the real service: a machine starts, answers, sleeps, wakes up and is gone again.",
        plays: true,
        do: see(heading("What was checked")),
      },
      { says: "One thing it cannot do. That stays with GitHub, and the rest is ready.", do: inSwitch("Private repositories too") },
      { says: "Private code goes there only if you say so.", do: inSwitch("Private repositories too") },
      { says: "And off again.", do: [back, setting("InstaBox")] },
      { says: "The other one has no limit of hours, and wants a card. It says what that is for.", do: see(heading("What to do")) },
      { says: "One step more than before.", do: [{ type: "The key from InstaBox", text: "ibk_77" }, { tap: "Connect" }] },
      { says: "The same checks. This one can do all of it.", plays: true, do: [...more("Machines"), see(heading("Free time left"))] },
      { says: "What is left of both, beside GitHub's.", do: [TOP, { tap: "Run a command" }] },
      {
        says: "A command for a whole night.",
        do: [
          { choose: "Repository", to: "alex/atlas" },
          { type: "Command", text: "make fuzz-all" },
          { tap: "It may take longer than 5 hours" },
        ],
      },
      { says: "GitHub is left out now, and it says who gives the machine.", do: { choose: "Machine", to: "instabox" } },
      { says: "Or you choose for yourself.", do: [{ choose: "Machine", to: "" }, { tap: "Run" }] },
      {
        says: "From here on it is a machine like any other.",
        next: "It runs, and ends",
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
        next: "Two minutes later",
        do: { then: (w) => w.hired(w.machines[0], { state: "asleep", what: "make fuzz-all", since: ago(120_000) }) },
      },
      { says: "Without work it sleeps, which uses no hours, and keeps what was built.", do: { tap: "Run a command" } },
      { says: "The next command wakes it.", do: [{ type: "Command", text: "make report" }, { tap: "Run" }] },
      {
        says: "It takes seconds.",
        next: "It has to rest",
        do: { then: (w) => w.hired(w.machines[0], { state: "waking", rests: new Date(Date.now() + 12 * 60_000).toISOString() }) },
      },
      {
        says: "A service may want one to rest for a while. It says until when, and the command waits.",
        next: "Later",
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
      { says: "The hours of one are used up, and the other is at work.", do: [TOP, { tap: "Run a command" }] },
      {
        says: "And whoever asks for one of them hears why there is none.",
        do: [{ type: "Branch", text: "rows" }, { tap: "It may take longer than 5 hours" }],
      },
      { says: "Nobody has a machine for so long just now.", do: { choose: "Machine", to: "freestyle" } },
      {
        says: "Why not this one.",
        next: "Next month",
        do: [
          {
            then: (w) =>
              w.source("freestyle", { hours: { used: 2, of: 50, left: 45.5, again: new Date(Date.now() + 30 * 24 * HOUR).toISOString() } }),
          },
          { choose: "Repository", to: "alex/lantern" },
        ],
      },
      {
        says: "A private repository does not go there unless you allow it.",
        do: [...more("Settings"), setting("Free machines"), setting("Freestyle")],
      },
      { says: "The key works still.", do: { tap: "Check again" } },
      { says: "Whenever something seems wrong, all of it can be tried again.", plays: true, do: { tap: "Disconnect" } },
      { says: "It asks first, because what runs there ends.", do: { tap: "Disconnect" } },
      { says: "It is as it was, and the key is forgotten." },
    ],
  },
  {
    id: "keeper",
    name: "Looking after it",
    says: "The version of standards itself, who is let in, and a new version of this page.",
    to: "/standards",
    first: (w) => w.hold(API),
    steps: [
      arrives("Standards itself, before it is read."),
      { says: "The runs it held up, none of which was a repository's fault.", do: see(heading("The version of standards in use")) },
      {
        says: "Which version every repository's CI runs. A merge moves it on by itself.",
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
        next: "One left behind",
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
      { says: "Small updates of dependencies merge themselves from now on.", do: see(heading("Merge anyway")) },
      { says: "Turning this off only makes main safer, so it does not ask.", do: { tap: "Turn off" } },
      { says: "One repository after the other.", plays: true },
      { says: "Off, everywhere.", do: [back, setting("API tokens")] },
      {
        says: "What lets an app or a script in. There is none yet.",
        do: [{ type: "What is the new one for?", text: "iPhone app" }, { tap: "Make a token" }],
      },
      { says: "It is shown this once, beside the address. Both go into the app.", do: { tap: "Copy the token" } },
      {
        says: "Copied.",
        next: "The app uses it",
        do: [{ type: "What is the new one for?", text: "Morning script" }, { tap: "Make a token" }, { then: (w) => w.uses("iPhone app") }],
      },
      { says: "Two of them, each with when it was last used.", do: { tap: inRow("Morning script", "Stop it") } },
      { says: "What cannot be undone asks: whatever uses it is out at once.", do: { tap: "Stop it" } },
      { says: "Stopped.", do: [back, { then: (w) => w.letIn("Firefox on Windows") }, setting("Devices")] },
      { says: "Somebody signed in on a computer that is not yours.", do: { tap: inRow("Firefox on Windows", "Sign out") } },
      { says: "It would have to know the passcode to come back.", do: { tap: "Sign out" } },
      { says: "Out. Everybody at once can go, too.", do: { tap: "Sign out everywhere" } },
      { says: "Not today.", do: [{ tap: "Stay" }, back, setting("Passcode")] },
      { says: "The passcode: change it, how soon it asks, and passkeys.", do: { tap: "Add a passkey" } },
      { says: "Face ID or Touch ID opens it here from now on.", do: { tap: inRow("Added", "Remove") } },
      { says: "It asks before it goes.", do: [{ tap: "Remove" }, setting("Change it")] },
      {
        says: "To change the passcode it wants the one there is. Here it is not that one.",
        do: { pad: "111111" },
      },
      { says: "It says so, and begins again.", do: [{ pad: "123456" }, { pad: "246810" }, { pad: "246810" }] },
      { says: "Changed. Now this device is to ask for it.", do: { choose: "Ask for it", to: "At once" } },
      { says: "It needs the passcode once, so that it can ask with no signal, too.", do: { pad: "246810" } },
      {
        says: "The lock is on.",
        next: "You come back",
        do: { then: () => window.dispatchEvent(new Event("lock-now")) },
      },
      { says: "Out of sight for a moment, and it asks.", do: { pad: "246810" } },
      { says: "The signal goes up, the train comes through, and you are where you were.", do: [back, setting("Lock")] },
      { says: "Off again, with one tap.", do: setting("What was done here") },
      { says: "The log has all of it.", do: [back, setting("About")] },
      {
        says: "Which version runs, what an app can read, and where all of this comes from.",
        next: "By a token",
        do: [{ then: (w) => w.be({ settings: { app: "", app_id: 0 } }) }, visit("/settings")],
      },
      { says: "A dashboard that was started with a token says so in the list.", do: setting("GitHub") },
      {
        says: "It has no App to look after.",
        next: "An App from before",
        do: [
          { then: (w) => w.be({ settings: undefined, hooks: { app: true, heard: ago(40_000), checks: false, every: 7 } }) },
          visit("/settings/github"),
        ],
      },
      {
        says: "This one may not write checks, so a green pull request waits for a machine that has nothing left to test. It says what to allow.",
        next: "It is allowed",
        do: {
          then: (w) => {
            w.mend({ hooks: { app: true, heard: ago(1_000), checks: true, every: 7 } });
            w.tell("github");
          },
        },
      },
      {
        says: "Allowed, there is nothing left to say.",
        next: "It is updated",
        do: [mend, HOME, { then: (w) => w.deployed() }],
      },
      { says: "A new version of this page is live. It waits until you want it.", do: { tap: "Reload", leaves: true } },
      { says: "Loaded again, and you are where you were." },
    ],
  },
  {
    id: "fix",
    name: "After a failed night",
    says: "Last night's run failed. The fix is merged, and only what failed runs again, by itself.",
    first: (w) => void w.badNight(),
    steps: [
      {
        says: "The nightly run failed, so it needs you.",
        do: { tap: () => having(".entry", "The nightly run failed")()?.querySelector("a") },
      },
      {
        says: "Two suites failed, one of them on fedora alone. Nothing was merged since, so there is nothing to check yet.",
        next: "The fix is merged",
        do: [{ then: (w) => w.onMain(REPO, "Wait for the disk after a restart") }, HOME],
      },
      {
        says: "Main runs what it always does. What passes there counts as proof, and need not run again.",
        plays: true,
        do: { then: (w) => void w.checks(w.repo(REPO)) },
      },
      {
        says: "What is left is checked by itself, and the night no longer needs you: only the check runs, here among the runs that go on.",
        do: [...more("Repositories"), see(having(".entry", "Checking the fix"))],
      },
      { says: "The repository says so, too.", do: open("atlas") },
      { says: "Its nightly row leads to the check.", do: { tap: "Checking the fix" } },
      {
        says: "A run like any other: its suites, their steps and tests as they end, its logs, and Cancel. The night it is of is linked.",
        plays: true,
      },
      { says: "Both have passed.", do: { tap: "the nightly that failed" } },
      {
        says: "Nightly fixed, with the run that proved each. The night itself stays the failed run it was, and its issue is closed.",
        do: HOME,
      },
      {
        says: "Nothing is left under Needs you. A push says that it is fixed.",
        next: "Another night",
        do: { then: (w) => void (w.badNight(), w.tell("all")) },
      },
      {
        says: "The other way it can go. The same two suites fail, and a fix is merged that mends one of them.",
        next: "It is merged",
        do: [{ then: (w) => w.onMain(REPO, "The map waits for its tiles") }, RUNS],
      },
      { says: "Main runs.", plays: true, do: { then: (w) => void w.checks(w.repo(REPO), ["restore@fedora"]) } },
      {
        says: "And then the check, in the list like the others.",
        do: { tap: () => having(".entry", "Nightly fix: browser")()?.querySelector("a") },
      },
      { says: "One passes, one fails again.", plays: true },
      { says: "What failed is here with its place and its command, as in every run.", do: HOME },
      {
        says: "It is back, with only what still has to pass. It leads to the check, which has the newest failure.",
        do: [{ tap: () => having(".entry", "Still to pass: restore@fedora")()?.querySelector("a") }, { tap: "the nightly that failed" }],
      },
      {
        says: "What passed stays passed. A merge that can matter has the rest checked. Where standards cannot tell, there is the button.",
        do: { tap: "Check the fix" },
      },
      { says: "It checks main as it is now, and only what is left.", plays: true },
      {
        says: "It passed.",
        next: "No machine",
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
        says: "Two rare ones. A suite the fix took away has nothing left to prove. And a check that could not be finished is no failure: it was tried for a day.",
        do: HOME,
      },
      {
        says: "It says so here as well.",
        next: "Whose failure it is",
        do: {
          then: (w) => {
            const r = w.badNight();
            w.whose(r);
            go(`/runs/${REPO}/${r.night_run!}`, false, "over");
          },
        },
      },
      {
        says: "One more: the night failed only because the pipeline has a newer version. That was tried, on the same commit, with the version before.",
        do: more("Repositories"),
      },
      { says: "So it is not this repository's failure, and needs nobody here." },
    ],
  },
  {
    id: "night",
    name: "A busy day, and night",
    says: "A quiet day gets busy, everything that can need you does, and then it is dark.",
    first: (w) => {
      runs(w);
      pulls(w);
      w.calm();
    },
    steps: [
      {
        says: "The line is clear: nothing needs you, and main is green everywhere.",
        next: "Three pushes",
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
        do: { tap: () => having(".entry", "A search in the map")()?.querySelector(".what > a"), soon: true },
      },
      { says: "Each as it goes.", do: HOME },
      { says: "Home counts down as they end.", plays: true },
      {
        says: "Quiet again.",
        next: "Main breaks",
        do: {
          then: (w) => {
            w.onMain(REPO, "Tiles are read twice", true);
            w.tell("all");
          },
        },
      },
      {
        says: "Main runs with it. Look at it while it does.",
        do: { tap: () => having(".entry", "Tiles are read twice")()?.querySelector(".what > a"), soon: true },
      },
      {
        says: "It is planned, and its suites begin.",
        do: { see: () => heading("One test has failed so far")() ?? heading("One failure")(), soon: true },
      },
      { says: "A test fails while the others still run: it is said at once, before the run has ended.", plays: true, do: HOME },
      {
        says: "One thing needs you, and the bar counts it.",
        next: "All of it",
        do: {
          then: (w) => {
            w.be({ needs: needs(w) });
            w.tell("all");
          },
        },
      },
      { says: "Everything that can need you: main, a night, a release, two to merge and one to decide.", do: see(heading("Running now")) },
      {
        says: "It was a long day.",
        next: "It gets dark",
        do: [{ then: () => wear("dark") }, TOP],
      },
      {
        says: "The same page by night. From here the main pages once more in the dark.",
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
      { says: "Its changes, in the colours of the night.", do: { tap: "Close" } },
      { says: "A question.", do: [{ tap: "Stay" }, RUNS] },
      { says: "Every lamp of a run.", do: open("A night with thirty jobs") },
      { says: "The night's run.", do: [{ then: (w) => w.hold(/\/tests/) }, TESTS] },
      arrives("The train by night, with its light on."),
      { says: "The tests.", do: more("Metrics") },
      { says: "The numbers.", do: see(heading("The board")) },
      { says: "The board.", do: see(heading("How runs ended")) },
      { says: "The charts.", do: see(heading("When runs start")) },
      { says: "The hours.", do: [...more("Repositories"), open("atlas")] },
      { says: "A repository.", do: more("Standards") },
      { says: "Standards.", do: more("Settings") },
      { says: "Settings.", do: setting("Devices") },
      { says: "Who is signed in.", do: { tap: "Sign out here" } },
      { says: "And the door. Good night." },
    ],
  },
];
