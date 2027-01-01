package main

import (
	"bytes"
	"cmp"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Server answers the browser, GitHub's webhooks and the uptime monitor.
type Server struct {
	giving      giving    // the terminal that wants to give it an App
	upstream    time.Time // the last look for a new version of the framework, by the keeper alone
	store       *Store
	gh          *GitHub
	watch       *Watcher
	hub         *Hub
	notify      *Notifier
	progress    *Progress
	shelf       Shelf // the iPhone apps, and the iPhones
	relay       relay // where their servers ring them
	guard       *Guard
	address     string // where people reach it, without a slash at the end
	web         http.Handler
	started     time.Time
	unreadSince time.Time // when GitHub was read last, while the owner was told that it cannot be
	asked       Questions
	lines       Lines
	sources     *Sources
	mac         theMac
	letting     letting      // agents that want to be connected (agents.go)
	itself      http.Handler // what routes() made, for what this program asks itself (mcp.go)
	missed      misses       // links that nobody has (guests.go)
	kit         struct {     // what agents are told, as GitHub has it
		mu    sync.Mutex
		files map[string]toldFile
	}
	finding finding       // a repository that was made a moment ago (desk.go)
	proving sync.Mutex    // an agent shows that it may have a machine of another service (lineAway)
	hiring  sync.Mutex    // one machine is asked for at a time
	turn    chan struct{} // it may be somebody's turn (waiting.go)
	api     []route       // everything routes() serves as JSON
	looks   time.Duration // between two looks at a run that goes on (follow); as often as at everything else unless a test says

	tested  sync.Mutex // indexes, parts
	indexes map[string]*index
	parts   map[int64]*JobRec // by artifact: what the ended jobs of a run that goes on left
}

type handler func(w http.ResponseWriter, r *http.Request) (any, error)

// say is an error with the status it is answered with, and for how many seconds asking again is of no use.
type say struct {
	status int
	text   string
	wait   int
}

func (e say) Error() string { return e.text }

// idOf is an id that is a word, and no number of GitHub's.
var idOf = []param{{name: "id"}}

func (s *Server) routes() http.Handler {
	m := http.NewServeMux()
	s.api = nil
	m.HandleFunc("GET /health", s.health)
	m.HandleFunc("GET /health/live", func(w http.ResponseWriter, _ *http.Request) { plain(w, 200, "ok") })
	m.HandleFunc("POST /hooks/github", s.hook)
	m.HandleFunc("POST /hooks/run", s.hookRun)
	m.HandleFunc("POST /hooks/progress", s.hookProgress)
	m.HandleFunc("GET /hooks/gate", s.gateUp)
	s.lineRoutes(m)
	s.macRoutes(m)
	s.appRoutes(m)
	s.giveRoutes(m)
	s.agentRoutes(m)

	// Who may come in. The page's own: a token can do none of it. Each says for itself who asks, as everything under
	// /api does, so that nothing else has to be open.
	codeOf := []param{{name: "code", says: "What the link ends with."}}
	serve(s, m, open, "GET /api/v1/session", about{id: "session", says: "Whether whoever asks is signed in, and what the way in looks like."}, s.session)
	serve(s, m, open, "POST /api/v1/session", about{id: "signIn", says: "Signs a browser in with the passcode. After five wrong ones, everybody's together, none is looked at for 30 seconds, then for twice as long each time, up to an hour.", takes: PasscodeIn{}}, s.signIn)
	serve(s, m, pages, "DELETE /api/v1/session", about{proof: true, id: "signOut", says: "Signs this browser out."}, s.signOut)
	serve(s, m, open, "POST /api/v1/session/key", about{id: "checkKey", says: "Whether the setup key is the one in the server's log.", takes: KeyIn{}}, s.checkKey)
	serve(s, m, open, "PUT /api/v1/passcode", about{proof: true, id: "setPasscode", says: "Sets the passcode, 6 to 12 digits: the first with the setup key, another with the one there is.", takes: Choice{}}, s.choose)
	serve(s, m, pages, "POST /api/v1/passcode/check", about{proof: true, id: "checkPasscode", says: "Whether it is the passcode, for the lock of a browser that is signed in. A wrong one counts.", takes: PasscodeIn{}}, s.checkOnly)
	serve(s, m, open, "POST /api/v1/passkeys/ask", about{id: "askPasskey", says: "The question a passkey answers, once and within five minutes."}, s.passkeyAsk)
	serve(s, m, open, "POST /api/v1/session/passkey", about{id: "signInWithPasskey", says: "Signs a browser in with a passkey.", takes: PasskeyUse{}}, s.passkeyIn)
	serve(s, m, pages, "GET /api/v1/passkeys", about{id: "passkeys", says: "The passkeys of this address."}, s.passkeys)
	serve(s, m, pages, "POST /api/v1/passkeys/read", about{proof: true, id: "passkeysForApp", says: "The same as `GET passkeys`, for a token: a GET has no body, and the passcode goes nowhere else."}, s.passkeys)
	serve(s, m, pages, "POST /api/v1/passkeys", about{id: "addPasskey", says: "Keeps a new one.", takes: PasskeyIn{}}, s.passkeyAdd)
	serve(s, m, pages, "DELETE /api/v1/passkeys/{id}", about{proof: true, id: "removePasskey", says: "Removes one.", path: idOf}, s.passkeyDrop)
	serve(s, m, pages, "GET /api/v1/devices", about{id: "devices", says: "The browsers that are signed in, whoever asks first."}, s.devices)
	serve(s, m, pages, "POST /api/v1/devices/read", about{proof: true, id: "devicesForApp", says: "The same as `GET devices`, for a token: a GET has no body, and the passcode goes nowhere else."}, s.devices)
	serve(s, m, pages, "DELETE /api/v1/devices/{id}", about{proof: true, id: "signOutDevice", says: "Signs one out.", path: idOf}, s.removeDevice)
	serve(s, m, pages, "DELETE /api/v1/devices", about{proof: true, id: "signOutEverywhere", says: "Signs every browser out, this one too. Tokens go on working."}, s.removeDevices)
	serve(s, m, pages, "GET /api/v1/tokens", about{id: "tokens", says: "The API tokens, the newest first."}, s.tokens)
	serve(s, m, pages, "POST /api/v1/tokens/read", about{proof: true, id: "tokensForApp", says: "The same as `GET tokens`, for a token: a GET has no body, and the passcode goes nowhere else."}, s.tokens)
	serve(s, m, pages, "POST /api/v1/tokens", about{proof: true, id: "makeToken", says: "Makes one. It is said this once, and does not run out.", takes: TokenIn{}}, s.makeToken)
	serve(s, m, pages, "DELETE /api/v1/tokens/{id}", about{proof: true, id: "stopToken", says: "Stops one: it opens nothing any more, and its streams end at once.", path: idOf}, s.stopToken)
	serve(s, m, mine, "GET /api/v1/github", about{id: "connectGitHub", says: "The form that has GitHub make the App."}, s.connect)
	serve(s, m, mine, "POST /api/v1/github", about{id: "useApp", says: "Connects an App that is there already.", takes: KnownApp{}}, s.connectKnown)
	serve(s, m, mine, "PUT /api/v1/settings/merge-anyway", about{id: "setMergeAnyway", says: "Turns \"Merge anyway\" on or off.", takes: AnywayDo{}}, s.setAnyway)
	serve(s, m, mine, "PUT /api/v1/settings/review", about{proofs: true, id: "setReview", says: "Whether a pull request is merged only once fresh agents have reviewed it. A token or an agent may turn it on. Turning it off is the owner's: a token sends the passcode as `proof` with it, and an agent cannot.", takes: ReviewDo{}}, s.setReview)
	serve(s, m, pages, "GET /api/v1/github/given/{code}", about{id: "givenApp", says: "The App a terminal wants to give the dashboard (`standards setup dashboard`), by the code in its link.", path: codeOf}, s.giveSays)
	serve(s, m, pages, "POST /api/v1/github/given/{code}", about{id: "takeGivenApp", says: "Lets that terminal give it, or not.", path: codeOf, takes: GiveDo{}}, s.giveSay)
	m.HandleFunc("GET /setup/github", s.connected)

	// Everything else, for the page and for whoever has a token.
	ofRepo := param{name: "repo", says: "Only this repository, owner/name."}
	most := func(n string) param {
		return param{name: "most", says: "How many at most; " + n + " unless it is said.", number: true}
	}
	serve(s, m, open, "GET /api/v1/instance", about{id: "instance", says: "What this server is, for whoever has its address. An answer that is not this JSON means that a sign-in in front of it covers /api."}, s.instance)
	serve(s, m, mine, "GET /api/v1/words", about{id: "words", says: "What the page calls each state."}, func(http.ResponseWriter, *http.Request) (Words, error) { return words, nil })
	serve(s, m, mine, "GET /api/v1/notices", about{id: "notices", says: "What is worth telling the owner, oldest first: for an app's own pushes. The event `notice` says that there is another.",
		asks: []param{{name: "after", says: "Only those after this one: `last` of the answer before.", number: true}}}, s.noticeList)
	m.HandleFunc("GET /api/v1/live", func(w http.ResponseWriter, r *http.Request) {
		if err := s.notIn(r); err != nil {
			fail(w, err)
			return
		}
		s.hub.serve(w, r, func() bool { return s.signedIn(r) })
	})
	m.HandleFunc("GET /api/v1/pictures/{owner}/{name}/{commit}/{path...}", s.picture)

	serve(s, m, mine, "GET /api/v1/home", about{id: "home", says: "What waits for the owner, what runs, and how every repository stands."}, s.home)
	serve(s, m, mine, "GET /api/v1/pulls", about{id: "pulls", says: "Every open pull request, the one that changed last first."}, func(http.ResponseWriter, *http.Request) ([]Pull, error) { return s.pullList(), nil })
	serve(s, m, mine, "GET /api/v1/pulls/past", about{id: "pastPulls", says: "The merged and closed ones, the one that ended last first. `added`, `merge`, `ci` and what else only an open one has is empty.", asks: []param{ofRepo, most("100")}}, s.pastList)
	serve(s, m, mine, "GET /api/v1/pulls/{owner}/{name}/{number}", about{id: "pullRequest", says: "One, with its description and conversation as GitHub's HTML, and its last run. A link in them to something the dashboard has a page for leads to that page, and a picture that lies in a private repository has an address under `/api/v1/pictures/`, which takes the same token."}, s.pull)
	serve(s, m, mine, "GET /api/v1/pulls/{owner}/{name}/{number}/files", about{id: "pullFiles", says: "What it changes, file by file."}, s.pullFiles)
	serve(s, m, mine, "POST /api/v1/pulls/{owner}/{name}/{number}/{action}", about{id: "actOnPull", says: "Does something to it, and answers how it is from then on.", takes: PullDo{}, may: true,
		path: []param{{name: "action", says: "merge: everything passed, and where it is asked for fresh agents have reviewed it. merge-anyway: nothing of the change failed, but standards or GitHub could not finish.", one: names(pullActions)}}}, s.pullDo)
	serve(s, m, pages, "POST /api/v1/pulls/{owner}/{name}/{number}/merge-unreviewed", about{proof: true, id: "mergeUnreviewed", says: "Merges one that passed though no agent has reviewed it, or though a finding of the review is open. It is the owner's alone.", takes: PullDo{}, may: true}, s.mergeUnreviewed)
	serve(s, m, mine, "GET /api/v1/runs", about{id: "runs", says: "CI runs, newest first.", asks: []param{ofRepo, {name: "state", says: "Only those that stand like this."}, most("200")}}, s.runList)
	serve(s, m, mine, "GET /api/v1/runs/{owner}/{name}/{id}", about{id: "run", says: "One, with its jobs, their suites and tests, and what failed."}, s.run)
	serve(s, m, mine, "GET /api/v1/runs/{owner}/{name}/{id}/live", about{id: "runLive", says: "What the jobs of a run that goes on have said so far: the step each is at (`doing`), the `steps` that have ended, and its tests as they end."}, s.runLive)
	serve(s, m, mine, "GET /api/v1/runs/{owner}/{name}/{id}/jobs/{job}/log", about{id: "jobLog", says: "The end of a job's log."}, s.log)
	serve(s, m, mine, "POST /api/v1/runs/{owner}/{name}/{id}/{action}", about{id: "actOnRun", says: "Runs it again or stops it, and answers how it is from then on.",
		path: []param{{name: "action", one: names(runActions)}}}, s.runDo)
	serve(s, m, mine, "GET /api/v1/tests", about{id: "tests", says: "Tests, the ones that make trouble first.",
		asks: []param{ofRepo, {name: "find", says: "Words that are all in its repository, suite or name."}, {name: "order", says: "slow: the slowest first.", one: []string{"slow"}}, most("100")}}, s.testList)
	serve(s, m, mine, "POST /api/v1/tests", about{id: "releaseTests", says: "Lets every quarantined test decide again, of one repository or of all.", takes: TestsDo{}}, s.testsDo)
	serve(s, m, mine, "GET /api/v1/tests/{owner}/{name}", about{id: "test", says: "One test with its last runs.", asks: []param{{name: "test", says: "Its suite and its `id`, as suite::id."}}}, s.test)
	serve(s, m, mine, "POST /api/v1/tests/{owner}/{name}", about{id: "holdTest", says: "Puts a test into quarantine or lets it out. `test` is its suite and its `id`, as suite::id.", takes: TestDo{}}, s.testDo)
	serve(s, m, mine, "GET /api/v1/metrics", about{id: "metrics", says: "How fast and how reliable CI is.",
		asks: []param{ofRepo, {name: "days", says: "7, 30 or 84; what suits the runs unless it is said.", number: true}, {name: "zone", says: "Minutes the reader is ahead of UTC: where a day begins.", number: true}}}, s.metrics)
	serve(s, m, mine, "GET /api/v1/repos", about{id: "repos", says: "Every repository, the one that was pushed to last first."}, func(http.ResponseWriter, *http.Request) ([]Repo, error) { return s.repoList(), nil })
	serve(s, m, mine, "POST /api/v1/repos/{owner}/{name}/{action}", about{id: "actOnRepo", says: "Starts something in a repository. The run it makes comes a few seconds later.", takes: RepoDo{}, may: true,
		path: []param{{name: "action", one: repoActions}}}, s.repoDo)
	serve(s, m, mine, "GET /api/v1/iphone", about{id: "phones", says: "The owner's iPhone apps: their versions, the iPhones, and what each has. Asked by a browser that is on one of the iPhones, `here` says how each app stands there."}, s.phoneList)
	m.HandleFunc("GET /api/v1/iphone/{id}/icon", s.phoneIcon)
	serve(s, m, mine, "POST /api/v1/iphone/{id}/{action}", about{id: "actOnApp", says: "Does something with an app, and answers how it is from then on. try: signs what a pull request makes of it. back: an earlier version comes out again. withdraw: its page offers the one before. send: a notification on the owner's iPhones, which installs it when it is pressed. release: what is merged and in no version. pushes: whether they come.", takes: PhoneDo{}, may: true,
		path: []param{{name: "action", one: phoneActions}}}, s.phoneDo)
	serve(s, m, mine, "POST /api/v1/iphone/{id}/install", about{id: "installApp", says: "A link that has an iPhone ask whether to install it, good for ten minutes. It is opened there.", takes: AppInstall{}, may: true, path: idOf}, s.appInstall)
	serve(s, m, pages, "POST /api/v1/iphones", about{proof: true, id: "addPhone", says: "A profile that asks an iPhone which one it is, to open there in Safari within half an hour. It installs nothing. The browser that asks is taken to be on that iPhone."}, s.phoneInvite)
	serve(s, m, pages, "PUT /api/v1/iphones/{id}", about{proof: true, id: "changePhone", says: "Names one, or says that this browser is on it.", takes: PhoneNamed{}, path: idOf}, s.phoneChange)
	serve(s, m, pages, "DELETE /api/v1/iphones/{id}", about{proof: true, id: "removePhone", says: "Takes one off the list. What is on it goes on opening until its signature ends.", path: idOf}, s.phoneRemove)
	serve(s, m, mine, "POST /api/v1/people", about{id: "shareApps", says: "Shares apps with somebody, and answers with the link to give to them. The first iPhone that opens it is theirs; one that nobody opened ends after seven days.", takes: Sharing{}}, s.shareMade)
	serve(s, m, mine, "PUT /api/v1/people/{id}", about{id: "changeSharing", says: "Changes a name, a note or which apps are shared. An app that is not shared any more closes when it is next opened with a signal.", takes: Sharing{}, path: idOf}, s.shareChanged)
	serve(s, m, mine, "DELETE /api/v1/people/{id}", about{id: "stopSharing", says: "Stops sharing with somebody. Their link opens nothing from now on, and their apps close when they are next opened with a signal.", path: idOf}, s.shareEnded)
	serve(s, m, mine, "POST /api/v1/people/{id}/allow", about{id: "allowPhone", says: "Says yes or no to somebody's new iPhone, which takes the place of the one before.", takes: Allowing{}, path: idOf}, s.shareAllowed)
	serve(s, m, mine, "GET /api/v1/pulls/{owner}/{name}/{number}/iphone", about{id: "pullPhone", says: "What it makes of the repository's iPhone app: whether it can be tried, and which screens look different."}, s.pullPhone)
	serve(s, m, mine, "GET /api/v1/standard", about{id: "standard", says: "What the owner's repositories are held to, as far as it is theirs to choose: `standard.toml` of their standards repository."}, func(_ http.ResponseWriter, r *http.Request) (Standard, error) { return s.standard(r.Context()) })
	serve(s, m, mine, "PUT /api/v1/standard", about{id: "setStandard", says: "Changes one thing of it, as a commit there, and answers how it is then.", takes: StandardDo{}}, s.setStandard)
	serve(s, m, mine, "POST /api/v1/standard/take", about{id: "takeStandard", says: "Takes the new version of standards that waits for a yes. It is tried on every repository before any of them uses it."}, s.takeStandard)
	serve(s, m, mine, "GET /api/v1/standards", about{id: "standards", says: "Which commit of standards every repository runs, and the runs it held up."}, s.standards)
	serve(s, m, mine, "POST /api/v1/standards/channel", about{id: "moveChannel", says: "Has every repository run another commit of standards.", takes: ChannelDo{}}, s.channelDo)
	serve(s, m, mine, "GET /api/v1/machines", about{id: "machines", says: "What whoever starts a machine (docs/machines.md) has to know before: whether a runner is to spare, and what is left of the free minutes a private repository's would use. And which are there: who has each, and what it does."}, s.machines)
	serve(s, m, mine, "POST /api/v1/machines/{owner}/{name}/{run}/stop", about{id: "stopMachine", says: "Ends one, and answers how it stands from then on. A run of CI is none: that is stopped with `actOnRun`."}, s.stopMachine)
	// Your Mac (mac.go). Who may use it, and that there is one, is the owner's alone to say, in a browser.
	serve(s, m, mine, "GET /api/v1/mac", about{id: "mac", says: "The owner's own Mac: how it stands, what runs there, which iPhones are on, who waits, and what was done in seven days."}, s.macIs)
	serve(s, m, mine, "GET /api/v1/mac/log", about{id: "macLog", says: "All that happened on the Mac in seven days, a page at a time: the commands, what runs and who waits first, and what it did by no command (an iPhone went off, it slept, a new version came). What a command printed: `commandOutput`.",
		asks: []param{ofRepo, most("10"), {name: "from", says: "Where the page begins: `next` of the one before it.", number: true}, {name: "until", says: "Nothing later than this moment, so that a page stands still while more happens."}}}, s.macLog)
	serve(s, m, pages, "POST /api/v1/mac/connect", about{proof: true, id: "connectMac", says: "A line to paste into the Mac's Terminal. It connects one, once, within ten minutes."}, s.macConnect)
	serve(s, m, pages, "PUT /api/v1/mac/settings", about{proof: true, id: "setMac", says: "How many iPhones at once, how many GB of its disk, whether on battery, and which repositories may not use it.", takes: MacSettings{}}, s.macSet)
	serve(s, m, pages, "POST /api/v1/mac/allow", about{proof: true, id: "allowMac", says: "Says yes to what a new version of the bridge adds to its list."}, s.macAllow)
	serve(s, m, mine, "DELETE /api/v1/mac", about{id: "disconnectMac", says: "Its key opens nothing from now on, and what runs there ends."}, s.macDrop)
	serve(s, m, mine, "POST /api/v1/mac/{action}", about{id: "actOnMac", says: "pause: new commands wait, and with `now` what runs ends. resume: they go on. stop: what runs ends. check: everything is tried again. clean: what sessions left goes.",
		path: []param{{name: "action", one: names(macDoes)}}, takes: MacDo{}, may: true}, s.macAct)
	serve(s, m, mine, "POST /api/v1/mac/phones/{owner}/{name}/{run}/off", about{id: "turnPhoneOff", says: "Turns the iPhone of a session off."}, s.macPhoneOff)
	m.HandleFunc("GET /api/v1/mac/phones/{owner}/{name}/{run}/picture", s.macLooks)
	serve(s, m, mine, "POST /api/v1/machines/line/{place}/{action}", about{id: "actOnPlace", says: "Moves somebody who waits for a machine to the front of the line, or takes them out of it, and answers how the machines stand from then on. Whoever waits is told.",
		path: []param{{name: "place"}, {name: "action", one: []string{"front", "out"}}}}, s.placeDo)
	serve(s, m, mine, "POST /api/v1/machines", about{id: "runCommand", says: "Runs a command on a machine: the one that is there for the repository, the branch and the system, or a new one. It goes on without whoever asked.", takes: CommandIn{}}, s.runCommand)
	serve(s, m, mine, "GET /api/v1/machines/{owner}/{name}/{run}", about{id: "machine", says: "One machine: its commands, the newest first, the ports of its servers, and the pictures and files that came from it. Also for a while after it has ended."}, s.machine)
	serve(s, m, mine, "GET /api/v1/machines/{owner}/{name}/{run}/commands/{number}", about{id: "commandOutput", says: "What a command printed, its end where that is long."}, s.commandOutput)
	serve(s, m, mine, "POST /api/v1/machines/{owner}/{name}/{run}/commands/{number}/{action}", about{id: "actOnCommand", says: "Ends a command, or runs it again on the same machine, and answers how the machine is from then on.",
		path: []param{{name: "action", one: []string{"stop", "again"}}}}, s.commandDo)
	m.HandleFunc("GET /api/v1/machines/{owner}/{name}/{run}/files/{number}", s.keptFile)
	m.HandleFunc("GET /api/v1/machines/{owner}/{name}/{run}/pictures/{number}", s.keptPicture)
	of := []param{{name: "source", one: sourceNames()}}
	serve(s, m, mine, "GET /api/v1/sources", about{id: "sources", says: "The services other than GitHub that have machines for nothing: which are connected, what was tried there and how it went, and what is left of the month. A key is never said."}, s.sourcesAre)
	serve(s, m, mine, "POST /api/v1/sources/{source}", about{id: "connectSource", says: "Connects one with a key, or changes what may go there. A new key is tried at once on the real service, which takes a minute or two: `trying`, `checks` and the event `machines` say how far it is.", path: of, takes: SourceIn{}}, s.sourceChange)
	serve(s, m, mine, "POST /api/v1/sources/{source}/check", about{id: "checkSource", says: "Tries everything again.", path: of}, s.sourceCheck)
	serve(s, m, mine, "DELETE /api/v1/sources/{source}", about{id: "dropSource", says: "Forgets its key, and ends the machines there.", path: of}, s.sourceDrop)
	serve(s, m, mine, "GET /api/v1/settings", about{id: "settings", says: "What Settings shows."}, s.settings)
	serve(s, m, mine, "PUT /api/v1/settings", about{id: "changeSettings", says: "Changes `notify`, `auto_patch` and `auto_minor`, each only where it is sent: send what was changed, because another device may have changed the other. The rest is taken and left as it is, `merge_anyway` too, which has a switch of its own (`setMergeAnyway`).", takes: PrefsDo{}}, s.changeSettings)
	serve(s, m, mine, "GET /api/v1/settings/hooks", about{id: "webhooks", says: "Whether GitHub's webhooks arrive."}, func(_ http.ResponseWriter, r *http.Request) (Hooks, error) { return s.watch.hooks(r.Context()), nil })
	serve(s, m, pages, "GET /api/v1/push", about{id: "ringing", says: "Which devices notifications come to, and the key a browser makes its address with."}, s.ringing)
	serve(s, m, pages, "POST /api/v1/push/read", about{proof: true, id: "ringingForApp", says: "The same as `GET push`, for a token: a GET has no body, and the passcode goes nowhere else."}, s.ringing)
	serve(s, m, pages, "PUT /api/v1/push", about{id: "ring", says: "Has notifications come to this browser, at the address its push service gave it. Another address takes the place of the one before.", takes: Subscription{}}, s.ring)
	serve(s, m, pages, "DELETE /api/v1/push/{id}", about{proof: true, alone: func(r *http.Request) bool { return r.PathValue("id") == "this" }, id: "hush", says: "Has none come to a device any more; `this` is whoever asks.", path: idOf}, s.hushDevice)
	serve(s, m, pages, "POST /api/v1/push/test", about{id: "testPush", says: "Sends one to this browser, and answers whether its push service took it."}, s.testPush)
	serve(s, m, mine, "POST /api/v1/push/app", about{id: "ringApp", says: "An iPhone app says where it is reached while it is closed: the address that the dashboard it was installed from gave it. Send it at each launch: the last one counts, and it goes with the API token it came with. `kind`: device, notifications (what it is when left out), with the `keys` they are sealed with; activity, one Live Activity that is shown, with its `about`; activity_start, lets the dashboard start one for a release. `wants` are the kinds of notices it wants, or for activity_start `run`; left out, all.", takes: AppIn{}}, s.appRing)
	serve(s, m, mine, "DELETE /api/v1/push/app", about{id: "hushApp", says: "It is not reached there any more. Also right where it never was.", takes: AppOut{}}, s.appHush)
	serve(s, m, mine, "POST /api/v1/push/app/test", about{id: "testApp", says: "Sends the test to the iPhones that were registered with this token, and answers when their dashboard has. Once in five seconds."}, s.appTest)
	serve(s, m, mine, "GET /api/v1/audit", about{id: "audit", says: "What was done here, newest first."}, func(http.ResponseWriter, *http.Request) ([]Entry, error) { return s.store.Audit(200), nil })
	description := openAPI(s.api)
	m.Handle("GET /api/v1/openapi.json", s.json(func(http.ResponseWriter, *http.Request) (any, error) { return description, nil }, open, about{}))
	m.HandleFunc("/api/", func(w http.ResponseWriter, _ *http.Request) { fail(w, say{404, "there is nothing at this address", 0}) })
	s.guestRoutes(m)
	m.Handle("/", s.web)
	s.itself, s.notify.itself = m, m
	return protect(m)
}

func protect(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https://*.githubusercontent.com https://github.com; media-src 'self' https://*.githubusercontent.com https://github.com; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self' https://github.com; base-uri 'none'")
		next.ServeHTTP(w, r)
	})
}

func plain(w http.ResponseWriter, status int, text string) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	fmt.Fprintln(w, text)
}

// bodyLasts is how long a body may take to arrive. Who asks is looked at once it is there, and a request that is held open
// for hours is no way around that.
const bodyLasts = 10 * time.Second

// inTime reads a body of at most so many bytes, in its time. What comes after it, a stream for hours, has as long as it takes.
func inTime(w http.ResponseWriter, r *http.Request, most int64) ([]byte, error) {
	c := http.NewResponseController(w)
	timed := c.SetReadDeadline(time.Now().Add(bodyLasts)) == nil // (not where the program asks itself)
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, most))
	if timed && err == nil {
		err = c.SetReadDeadline(time.Time{})
	}
	return body, err
}

// Wrong is every answer that is not what was asked for: a word for a program, and a sentence for the owner.
type Wrong struct {
	Error Refused `json:"error"`
}

type Refused struct {
	Code    string `json:"code" one:"signed_out,wrong,not_there,not_so,moved_on,no_github,github_refused,github_down,wait,bad_request,other_site,browser_only,app_only,needs_proof,wrong_passcode,no_passcode"`
	Message string `json:"message"`
	Wrong   *bool  `json:"wrong,omitempty"` // with `wait`, and a token's passcode: whether it was looked at, and wrong
}

var (
	errMoved     = say{409, "It has a newer commit than the one you were shown. Look at it again.", 0}
	errSignedOut = say{401, "Sign in first.", 0}
	// What a token may not: who comes in is decided where the owner is.
	errBrowserOnly = say{403, "Only a browser that is signed in can do that.", 0}
)

func fail(w http.ResponseWriter, err error) {
	status := 502
	var e say
	var r *Refusal
	switch {
	case errors.As(err, &e):
		status = e.status
	case errors.Is(err, errNotThere):
		status = 404
	case errors.Is(err, errNoApp):
		status = 409
	case errors.As(err, &r) && r.Status < 500:
		status = 422
	}
	code := map[int]string{400: "bad_request", 401: "signed_out", 403: "other_site", 404: "not_there", 409: "not_so", 422: "github_refused", 429: "wait"}[status]
	switch {
	case errors.Is(err, errMoved):
		code = "moved_on"
	case errors.Is(err, errBrowserOnly):
		code = "browser_only"
	case errors.Is(err, errAppOnly):
		code = "app_only"
	case errors.Is(err, errProof):
		code = "needs_proof"
	case errors.Is(err, errNotThatOne):
		code = "wrong_passcode"
	case errors.Is(err, errNoPasscode):
		code = "no_passcode"
	case errors.Is(err, errWrong), errors.Is(err, errKey):
		code = "wrong"
	case errors.Is(err, errNoApp):
		code = "no_github"
	case code == "":
		code = "github_down"
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	if e.wait == 0 && (status == 429 || status == 503) {
		e.wait = 30
	}
	if e.wait > 0 {
		w.Header().Set("Retry-After", strconv.Itoa(e.wait))
	}
	w.WriteHeader(status)
	out := Wrong{Refused{Code: code, Message: sentence(err.Error())}}
	var tried heldBack
	if errors.As(err, &tried) {
		out.Error.Wrong = &tried.wrong
	}
	_ = json.NewEncoder(w).Encode(out)
}

// sentence is what is shown: it begins with a capital letter and ends with a stop. (But for a name, which stays.)
func sentence(text string) string {
	if text == "" {
		return "It was not done."
	}
	if first, _, _ := strings.Cut(text, " "); !strings.ContainsAny(first, "/.:_-") && first != "standards" {
		text = strings.ToUpper(text[:1]) + text[1:]
	}
	if !strings.ContainsAny(text[len(text)-1:], ".!?…") {
		text += "."
	}
	return text
}

// passed says that this program asks itself, for an agent (mcp.go).
func passed(r *http.Request) bool { _, is := r.Context().Value(whoIs{}).(who); return is }

func (s *Server) json(h handler, d door, a about) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !sameSite(r) {
			fail(w, say{403, "This request came from another site.", 0})
			return
		}
		if d != open {
			if err := s.notIn(r); err != nil {
				fail(w, err)
				return
			}
		}
		// (not a 401: an app would take that for the end of its token. What is open to change is the way in.)
		word, cookie := token(r)
		asks := passed(r) || word != "" && !cookie
		kept := asks && (d == pages || d == open && r.Method != http.MethodGet)
		if kept && (passed(r) || !a.proof || a.alone != nil && a.alone(r)) {
			fail(w, errBrowserOnly)
			return
		}
		if r.Method != http.MethodGet {
			body, err := inTime(w, r, 1<<20)
			if err != nil {
				fail(w, say{400, "The request's body cannot be read.", 0})
				return
			}
			r.Body, r.ContentLength = io.NopCloser(bytes.NewReader(body)), int64(len(body))
			// Whoever asks may have been shut out while it came. (Where the door is open to anyone, a token that was stopped
			// comes this far.)
			if d != open || kept {
				if err := s.notIn(r); err != nil {
					fail(w, err)
					return
				}
			}
		}
		if kept {
			if err := s.proven(r); err != nil {
				fail(w, err)
				return
			}
		}
		out, err := h(w, r)
		if err != nil {
			fail(w, err)
			return
		}
		data, err := json.Marshal(out)
		if err != nil {
			fail(w, err)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		if r.Method == http.MethodGet {
			// Weak, because a proxy that compresses the answer makes it so anyway.
			sum := sha256.Sum256(data)
			mark := `"` + hex.EncodeToString(sum[:12]) + `"`
			w.Header().Set("ETag", "W/"+mark)
			if strings.Contains(r.Header.Get("If-None-Match"), mark) {
				w.WriteHeader(http.StatusNotModified)
				return
			}
		}
		_, _ = w.Write(append(data, '\n'))
	})
}

func read(r *http.Request, into any) error {
	d := json.NewDecoder(r.Body)
	d.DisallowUnknownFields()
	if err := d.Decode(into); err != nil {
		return say{400, "the request's body cannot be read: " + err.Error(), 0}
	}
	if _, err := d.Token(); err != io.EOF { // (one thing and nothing after it: who looks at a body twice sees the same)
		return say{400, "the request's body cannot be read: something follows it", 0}
	}
	return nil
}

// stale says that GitHub has not been read for so long that something is wrong.
func (s *Server) stale(v Settings, synced, now time.Time) bool {
	return (v.App != nil || s.gh.token != "") && now.Sub(synced) > unreadFor && now.Sub(s.started) > unreadFor
}

const unreadFor = 15 * time.Minute

// unread tells the owner once that GitHub cannot be read, and once that it is again.
func (s *Server) unread(now time.Time) {
	s.watch.state.mu.RLock()
	synced := s.watch.state.Synced
	s.watch.state.mu.RUnlock()
	v, err := s.store.Settings()
	if err != nil {
		return
	}
	switch {
	case s.stale(v, synced, now):
		if s.unreadSince.IsZero() {
			s.unreadSince = synced
			s.notify.say("unread "+synced.Format(time.RFC3339), githubNotice(false))
		}
	case !s.unreadSince.IsZero() && synced.After(s.unreadSince):
		s.notify.say("read again "+s.unreadSince.Format(time.RFC3339), githubNotice(true))
		s.unreadSince = time.Time{}
	}
}

func githubNotice(read bool) Notice {
	x := Notice{Kind: "system", What: "github", Mood: "caution", Title: "GitHub cannot be read", Text: "Not for 15 minutes. What the pages show is from then, and it is asked again by itself.", Link: "/", Thing: "github"}
	if read {
		x.Mood, x.Title, x.Text = "good", "GitHub is read again", "Everything is current."
	}
	return x
}

// health is for an uptime monitor: these lines are an interface, and none of them names a repository.
func (s *Server) health(w http.ResponseWriter, _ *http.Request) {
	if !s.store.works() {
		plain(w, 503, "the data directory cannot be written")
		return
	}
	s.watch.state.mu.RLock()
	synced := s.watch.state.Synced
	s.watch.state.mu.RUnlock()
	v, err := s.store.Settings()
	if err != nil {
		plain(w, 503, "the settings cannot be read")
		return
	}
	if s.stale(v, synced, time.Now()) {
		plain(w, 503, "GitHub has not been read for 15 minutes")
		return
	}
	plain(w, 200, "ok")
}

// ---- GitHub's App --------------------------------------------------------------------------------

// Connect is a form that is posted to GitHub.
type Connect struct {
	Action   string         `json:"action"`
	Manifest map[string]any `json:"manifest"`
}

// connect gives the page the form that has GitHub make the App.
func (s *Server) connect(_ http.ResponseWriter, _ *http.Request) (Connect, error) {
	return Connect{"https://github.com/settings/apps/new", manifest(s.address, "Standards dashboard "+random(3))}, nil
}

// KnownApp is one that exists.
type KnownApp struct {
	ID  int64  `json:"id"`
	Key string `json:"key"` // the text of the .pem file
}

// connectKnown takes an App that exists: its number, and a key the owner made on its page. GitHub shows a key
// once, when it is made, so a dashboard that lost its data cannot be given the old one again.
func (s *Server) connectKnown(_ http.ResponseWriter, r *http.Request) (Done, error) {
	var in KnownApp
	if err := read(r, &in); err != nil {
		return Done{}, err
	}
	err := s.useApp(r.Context(), in.ID, in.Key, false)
	s.done(r, "connect GitHub", "the dashboard", err)
	if err != nil {
		return Done{}, refused(err)
	}
	return Done{true}, nil
}

// useApp speaks at GitHub as this App from now on. With `same` it has to be of the account of the one there is: whoever
// is talked into a yes by a stranger's terminal does not hand the dashboard over.
func (s *Server) useApp(ctx context.Context, id int64, key string, same bool) error {
	app, err := s.gh.known(ctx, id, key, s.address)
	if err != nil {
		return err
	}
	if v, err := s.store.Settings(); err != nil {
		return err
	} else if same && v.App != nil && v.App.Owner != "" && !strings.EqualFold(v.App.Owner, app.Owner) {
		return fmt.Errorf("the App %s is of %s, and this dashboard is of %s", app.Slug, app.Owner, v.App.Owner)
	}
	if err := s.store.Change(func(v *Settings) error { v.App = app; return nil }); err != nil {
		return err
	}
	s.hub.tell("settings")
	s.gh.reconnect()
	s.watch.poke("*")
	return nil
}

// connected is where GitHub sends the browser back to, with a code that is good once.
func (s *Server) connected(w http.ResponseWriter, r *http.Request) {
	if !s.signedIn(r) {
		http.Redirect(w, r, "/", http.StatusSeeOther)
		return
	}
	code := r.URL.Query().Get("code")
	if code == "" { // back from installing it
		s.gh.reconnect()
		s.watch.poke("*")
		http.Redirect(w, r, "/", http.StatusSeeOther)
		return
	}
	app, err := s.gh.adopt(r.Context(), code)
	if err == nil {
		err = s.store.Change(func(v *Settings) error { v.App = app; return nil })
		s.hub.tell("settings")
	}
	s.done(r, "connect GitHub", "the dashboard", err)
	if err != nil {
		http.Redirect(w, r, "/settings/github?error="+url.QueryEscape(err.Error()), http.StatusSeeOther)
		return
	}
	s.gh.reconnect()
	http.Redirect(w, r, "https://github.com/apps/"+url.PathEscape(app.Slug)+"/installations/new", http.StatusSeeOther)
}

// ---- GitHub's webhooks ----------------------------------------------------------------------------

func (s *Server) hook(w http.ResponseWriter, r *http.Request) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 25<<20))
	v, err2 := s.store.Settings()
	if err != nil || err2 != nil || v.App == nil || !signed(v.App.WebhookSecret, body, r.Header.Get("X-Hub-Signature-256")) {
		plain(w, 401, "not signed by GitHub")
		return
	}
	if r.Header.Get("X-GitHub-Event") == "push" && s.posted(body) {
		plain(w, 202, "ok")
		return
	}
	if s.watch.take(r.Header.Get("X-GitHub-Event"), body) != nil {
		plain(w, 400, "not JSON")
		return
	}
	s.starts(r.Header.Get("X-GitHub-Event"), body)
	plain(w, 202, "ok")
}

// ---- pages ----------------------------------------------------------------------------------------

func (s *Server) repoList() []Repo {
	s.watch.state.mu.RLock()
	out := []Repo{}
	for _, r := range s.watch.state.Repos {
		one := *r
		one.Releasing = r.releasing()
		one.Standard = slices.Clone(r.Standard)
		out = append(out, one)
	}
	s.watch.state.mu.RUnlock()
	for _, r := range out {
		for i := range r.Standard {
			r.Standard[i].Pulls = s.watch.named(r.Name, r.Standard[i].Says)
		}
	}
	slices.SortFunc(out, func(a, b Repo) int { return cmp.Or(b.Pushed.Compare(a.Pushed), cmp.Compare(a.Name, b.Name)) })
	return out
}

func (s *Server) pullList() []Pull {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	out := []Pull{}
	for _, p := range s.watch.state.Pulls {
		out = append(out, *p)
	}
	slices.SortFunc(out, func(a, b Pull) int {
		return cmp.Or(b.Updated.Compare(a.Updated), cmp.Compare(a.Repo, b.Repo), b.Number-a.Number)
	})
	return out
}

// PastPulls is what was merged or closed.
type PastPulls struct {
	Total int      `json:"total"`
	Pulls []Pull   `json:"pulls"`
	Repos []string `json:"repos"` // that have any
}

// pastList is the merged and closed pull requests, the one that ended last first.
func (s *Server) pastList(_ http.ResponseWriter, r *http.Request) (PastPulls, error) {
	repo, most := r.URL.Query().Get("repo"), 100
	if n, err := strconv.Atoi(r.URL.Query().Get("most")); err == nil {
		most = min(max(n, 1), 5000)
	}
	out, repos := []Pull{}, map[string]bool{}
	s.watch.state.mu.RLock()
	for _, p := range s.watch.state.Past {
		repos[p.Repo] = true
		if repo == "" || p.Repo == repo {
			out = append(out, *p)
		}
	}
	s.watch.state.mu.RUnlock()
	slices.SortFunc(out, func(a, b Pull) int {
		return cmp.Or(b.Ended.Compare(a.Ended), cmp.Compare(a.Repo, b.Repo), b.Number-a.Number)
	})
	return PastPulls{len(out), out[:min(most, len(out))], slices.AppendSeq([]string{}, slices.Values(slices.Sorted(maps.Keys(repos))))}, nil
}

// newest is the order runs are listed in. Two that began in the same second have one too, always the same: an
// answer that nothing changed in stays as it was, to the byte (its ETag, and what the stream of events promises).
func newest(a, b Run) int {
	return cmp.Or(b.Created.Compare(a.Created), cmp.Compare(b.ID, a.ID))
}

func (s *Server) allRuns() []Run {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	out := []Run{}
	for _, runs := range s.watch.state.Runs {
		out = append(out, runs...)
	}
	slices.SortFunc(out, newest)
	return out
}

// Need is one thing that waits for the owner.
type Need struct {
	Kind  string    `json:"kind" one:"merge,red,release,nightly,standards,apple,app,renew,person,review"`
	Repo  string    `json:"repo"`
	Title string    `json:"title"`
	Text  string    `json:"text"`
	Link  string    `json:"link"`
	Pull  *Pull     `json:"pull,omitempty"`
	At    time.Time `json:"at"`
	URL   string    `json:"url,omitempty"`  // where it is done, when that is somewhere else
	Days  *int      `json:"days,omitempty"` // that are left, for renew
}

// Home is the first page.
type Home struct {
	Needs  []Need    `json:"needs"`
	Going  []Run     `json:"going"`
	Signs  []Signing `json:"signing"` // iPhone apps that are being signed now
	Repos  []Repo    `json:"repos"`
	Week   []Week    `json:"week"`   // the week before, and this one
	Synced time.Time `json:"synced"` // when GitHub was last read, to the minute: an answer nothing changed in stays the same
	Deaf   string    `json:"deaf"`   // why its webhooks do not arrive, or nothing
	First  *First    `json:"first,omitempty"`
}

// First is how far the first reading of GitHub is, while it goes on.
type First struct {
	Repos []ReadRepo `json:"repos"`
}

// needs is everything that waits for the owner. How much it is stands on the app's icon, too.
func (s *Server) needs() []Need {
	needs := phoneNeeds(s.phones(), time.Now())
	repos, runs, pulls := s.repoList(), s.allRuns(), s.pullList()
	when := map[int64]time.Time{}
	for _, r := range runs {
		when[r.ID] = r.Created
	}
	for _, r := range repos {
		if r.Main == "failed" {
			needs = append(needs, Need{Kind: "red", Repo: r.Name, Title: "Main is red", Text: "The last run on the default branch failed.", Link: fmt.Sprintf("/runs/%s/%d", r.Name, r.MainRun), At: when[r.MainRun]})
		}
		if a := r.After; r.Nightly == "failed" && (a == nil || a.State == "failed") { // what is being checked, or was fixed, needs nobody
			at, says := r.NightRun, "Everything, on every system, once a night."
			if a != nil {
				at, says = cmp.Or(a.Run, at), a.about()
			}
			needs = append(needs, Need{Kind: "nightly", Repo: r.Name, Title: "The nightly run failed", Text: says, Link: fmt.Sprintf("/runs/%s/%d", r.Name, at), At: cmp.Or(when[at], when[r.NightRun])})
		}
	}
	released := map[string]bool{}
	for _, r := range runs { // (the newest first: what was tried again since, or came out, needs nobody)
		if r.Mode != "release" || r.State == "cancelled" || released[r.Repo] {
			continue
		}
		released[r.Repo] = true
		if r.State == "failed" && time.Since(r.Created) < 7*24*time.Hour {
			title := "The release failed"
			if r.Event == "push" { // (of a tag, which says which one it is)
				title = "The release " + r.Branch + " failed"
			}
			needs = append(needs, Need{Kind: "release", Repo: r.Repo, Title: title, Text: r.Title, Link: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), At: r.Created})
		}
	}
	for _, p := range pulls {
		if now := time.Now(); p.asks(now) {
			n := Need{Kind: "review", Repo: p.Repo, Title: p.Title, Text: "It waits for a review", Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), Pull: &p, At: p.passedAt()}
			if p.Merge == "finding" {
				n.Text = openFindings(p.Findings)
			}
			needs = append(needs, n)
		}
		if p.Merge == "ready" || p.Merge == "checking" {
			needs = append(needs, Need{Kind: "merge", Repo: p.Repo, Title: p.Title, Text: "Everything passed.", Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), Pull: &p, At: p.Updated})
		}
		if p.Merge == "standards" {
			needs = append(needs, Need{Kind: "standards", Repo: p.Repo, Title: p.Title, Text: "Nothing of the change failed; standards could not finish.", Link: fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), Pull: &p, At: p.Updated})
		}
	}
	return needs
}

func (s *Server) home(_ http.ResponseWriter, _ *http.Request) (Home, error) {
	needs, repos, runs := s.needs(), s.repoList(), s.allRuns()
	going := []Run{}
	for _, r := range runs {
		if r.Ended.IsZero() && r.State != "cancelled" && !r.Adding {
			going = append(going, r)
		}
	}
	s.watch.state.mu.RLock()
	signs := s.watch.state.signing()
	synced, first, deaf := s.watch.state.Synced, slices.Clone(s.watch.first), s.watch.deaf
	s.watch.state.mu.RUnlock()
	out := Home{Needs: needs, Going: going, Signs: signs, Repos: repos, Week: weekly(runs, 2, time.Now().UTC()), Synced: synced.Truncate(time.Minute), Deaf: deaf}
	if first != nil {
		out.First = &First{first}
	}
	return out, nil
}

func repoOf(r *http.Request) string { return r.PathValue("owner") + "/" + r.PathValue("name") }

func (s *Server) known(repo string) (Repo, error) {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	if r := s.watch.state.Repos[repo]; r != nil {
		return *r, nil
	}
	return Repo{}, errNotThere
}

// Said is one entry of a pull request's conversation.
type Said struct {
	Author string    `json:"author"`
	Avatar string    `json:"avatar"`
	Kind   string    `json:"kind" one:"comment,review,line,standards"`
	State  string    `json:"state,omitempty"`
	Body   string    `json:"body"`
	File   string    `json:"file,omitempty"`
	Line   int       `json:"line,omitempty"`
	At     time.Time `json:"at"`
	URL    string    `json:"url"`
}

type person struct {
	Login  string `json:"login"`
	Avatar string `json:"avatar_url"`
}

// PullPage is all of one pull request but its files.
type PullPage struct {
	Pull   *Pull   `json:"pull"`
	Pulls  []int   `json:"pulls,omitempty"` // those its title names that are here too
	Body   string  `json:"body"`            // GitHub's own HTML, with links to what is here leading here
	Talk   []Said  `json:"talk"`
	Review *Review `json:"review,omitempty"` // by fresh agents: the last one, whichever commit it is of
	Run    *Detail `json:"run,omitempty"`    // of its last commit
}

func (s *Server) pull(_ http.ResponseWriter, r *http.Request) (PullPage, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return PullPage{}, err
	}
	number, err := strconv.Atoi(r.PathValue("number"))
	if err != nil {
		return PullPage{}, errNotThere
	}
	ctx := r.Context()
	p, err := s.watch.pull(ctx, repo.Name, number)
	if missing(err) {
		return PullPage{}, errNotThere
	} else if err != nil {
		return PullPage{}, err
	}
	var body struct {
		HTML string `json:"body_html"`
	}
	talk := []Said{}
	var review *Review
	var run *Detail
	if err := together(
		func() error { return s.gh.Get(asHTML(ctx), pullPath(p), &body) },
		func() (err error) { talk, review, err = s.conversation(ctx, p); return err },
		func() (err error) {
			for _, r := range s.watch.runsOf(repo.Name) {
				if r.Commit == p.Commit && r.State != "cancelled" {
					run, err = s.detail(ctx, r)
					break
				}
			}
			return err
		}); err != nil {
		return PullPage{}, err
	}
	return PullPage{p, s.watch.named(p.Repo, p.Title), s.ours(p.URL, body.HTML), talk, review, run}, nil
}

// File is one a pull request changes, as GitHub has it.
type File struct {
	Name    string `json:"filename"`
	Before  string `json:"previous_filename,omitempty"`
	State   string `json:"status" one:"added,removed,modified,renamed,copied,changed,unchanged"`
	Added   int    `json:"additions"`
	Removed int    `json:"deletions"`
	Patch   string `json:"patch"` // nothing for one that is no text, or too large for GitHub
}

// pullFiles is the change itself, asked for when somebody looks at it: it is most of a pull request's
// weight.
func (s *Server) pullFiles(_ http.ResponseWriter, r *http.Request) ([]File, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	number, err := strconv.Atoi(r.PathValue("number"))
	if err != nil {
		return nil, errNotThere
	}
	files, err := Pages[File](r.Context(), s.gh, "repos/"+repo.Name+"/pulls/"+itoa(int64(number))+"/files", "", 3000) // (GitHub's own limit)
	return append([]File{}, files...), err
}

func (s *Server) conversation(ctx context.Context, p *Pull) ([]Said, *Review, error) {
	var review *Review
	type note struct {
		User  person    `json:"user"`
		Body  string    `json:"body"`
		HTML  string    `json:"body_html"`
		State string    `json:"state"`
		Path  string    `json:"path"`
		Line  int       `json:"line"`
		By    string    `json:"author_association"`
		At    time.Time `json:"created_at"`
		Last  time.Time `json:"updated_at"`
		Sent  time.Time `json:"submitted_at"`
		URL   string    `json:"html_url"`
	}
	out := []Said{}
	kinds := []string{"comment", "review", "line"}
	paths := []string{"repos/" + p.Repo + "/issues/" + itoa(int64(p.Number)) + "/comments", pullPath(p) + "/reviews", pullPath(p) + "/comments"}
	notes, asks := make([][]note, len(kinds)), []func() error{}
	for i := range kinds {
		asks = append(asks, func() (err error) { notes[i], err = Pages[note](asHTML(ctx), s.gh, paths[i], "", 300); return err })
	}
	if err := together(asks...); err != nil {
		return nil, nil, err
	}
	for i, kind := range kinds {
		for _, n := range notes[i] {
			if r := reviewIn(n.Body, n.By); r != nil { // it has a place of its own on the page
				if r.At, r.URL = cmp.Or(n.Last, n.At), n.URL; r.said() {
					review = r
				}
				continue
			}
			k, text := kind, n.Body
			if rest, ok := strings.CutPrefix(text, "<!-- standards:report -->"); ok {
				k, text = "standards", rest
			}
			if k == "review" && text == "" && n.State == "COMMENTED" {
				continue // only the frame of its line comments
			}
			at := n.At
			if at.IsZero() {
				at = n.Sent
			}
			out = append(out, Said{n.User.Login, n.User.Avatar, k, strings.ToLower(n.State), s.ours(p.URL, n.HTML), n.Path, n.Line, at, n.URL})
		}
	}
	slices.SortStableFunc(out, func(a, b Said) int { return a.At.Compare(b.At) })
	if review != nil {
		var err error
		if review.Current, err = s.watch.covers(ctx, p.Repo, review.Commit, p.Commit); err != nil {
			return nil, nil, err
		}
		for i := range review.Findings {
			f := &review.Findings[i]
			at := pictured.FindStringSubmatch(f.Picture)
			if f.Picture = ""; at != nil {
				f.Picture = "/api/v1/pictures/" + p.Repo + "/" + at[1] + "/" + (&url.URL{Path: at[2]}).EscapedPath()
			}
		}
	}
	return out, review, nil
}

// Detail is a run with its jobs, what each suite of theirs did, and what failed.
type Detail struct {
	Run
	Pulls     []int     `json:"pulls,omitempty"` // the pull requests its title names that are here too
	Jobs      []Job     `json:"jobs"`
	Failures  []Failure `json:"failures"`
	Flakes    []Failure `json:"flakes"`
	Broken    []Step    `json:"broken"`
	Unplanned []string  `json:"unplanned,omitempty"` // why nothing of it ran: what is wrong in tests/ci.toml, as the plan said it
	After     *After    `json:"after,omitempty"`     // of a nightly that failed: how it stands since
}

func (s *Server) detail(ctx context.Context, run Run) (*Detail, error) {
	jobs := []Job{}
	parts := map[string]*JobRec{}
	if err := together(
		func() (err error) { jobs, err = s.watch.jobsOnce(ctx, run); return err },
		func() (err error) {
			if rec := s.store.Record(run.Repo, run.ID); rec != nil && !run.Ended.IsZero() {
				for i := range rec.Jobs {
					parts[rec.Jobs[i].ID] = &rec.Jobs[i]
				}
				return nil
			}
			parts, err = s.live(ctx, run)
			return err
		}); err != nil {
		return nil, err
	}
	d := &Detail{Run: run, Pulls: s.watch.named(run.Repo, run.Title), Jobs: jobs, Failures: []Failure{}, Flakes: []Failure{}, Broken: []Step{}}
	if r, err := s.known(run.Repo); err == nil && r.NightRun == run.ID {
		d.After = r.After
	} else if d.After = after(s.watch.runsOf(run.Repo), run, time.Now()); d.After != nil && d.After.State == "failed" {
		d.After.Off = "A newer nightly has run since." // it says how things are
	}
	if run.State == "failed" {
		for _, j := range jobs {
			if last(j.Name) == "plan" && j.State == "failed" {
				for _, a := range s.watch.failures(ctx, run.Repo, j.ID) {
					d.Unplanned = append(d.Unplanned, strings.TrimSpace(a.Message))
				}
			}
		}
	}
	ids := []string{}
	for id := range parts {
		ids = append(ids, id)
	}
	slices.SortFunc(ids, func(a, b string) int { return cmp.Or(cmp.Compare(parts[a].Tier, parts[b].Tier), cmp.Compare(a, b)) })
	for _, id := range ids {
		p := parts[id]
		for _, t := range p.Tests {
			switch t.Verdict {
			case "failed", "timed-out":
				d.Failures = append(d.Failures, Failure{p.Suite, t})
			case "flaky":
				d.Flakes = append(d.Flakes, Failure{p.Suite, t})
			}
		}
		for _, st := range p.Steps {
			if !st.OK {
				d.Broken = append(d.Broken, st)
			}
		}
		// A runner has the job's own name, or is the shared one of the quick suites.
		at := slices.IndexFunc(d.Jobs, func(j Job) bool { return last(j.Name) == id })
		if at < 0 {
			at = slices.IndexFunc(d.Jobs, func(j Job) bool { return strings.HasPrefix(last(j.Name), "quick") })
		}
		if at >= 0 {
			slim := *p
			slim.Tests = slices.Clone(p.Tests)
			for i := range slim.Tests {
				slim.Tests[i].Output = "" // it is in the failures, once
			}
			d.Jobs[at].Suites = append(d.Jobs[at].Suites, slim)
		}
	}
	return d, nil
}

// last is a job's name without the workflow it was called through: "ci / unit" is "unit".
func last(name string) string { return name[strings.LastIndex(name, " / ")+1:][offset(name):] }

func offset(name string) int {
	if strings.Contains(name, " / ") {
		return 2
	}
	return 0
}

// live is what the jobs that have ended left, while their run goes on.
func (s *Server) live(ctx context.Context, run Run) (map[string]*JobRec, error) {
	out := map[string]*JobRec{}
	if run.Ended.IsZero() || !run.Recorded {
		arts, err := Pages[struct {
			ID   int64  `json:"id"`
			Name string `json:"name"`
		}](ctx, s.gh, "repos/"+run.Repo+"/actions/runs/"+itoa(run.ID)+"/artifacts", "artifacts", 300)
		if err != nil {
			return nil, err
		}
		var adding sync.Mutex
		read := []func() error{}
		for _, a := range arts {
			if strings.HasPrefix(a.Name, "standards-job-") {
				read = append(read, func() error {
					if j := s.part(ctx, run, a.ID); j != nil {
						adding.Lock()
						defer adding.Unlock()
						out[j.ID] = j
					}
					return nil
				})
			}
		}
		for some := range slices.Chunk(read, atOnce) { // (a run can have forty, each a second of GitHub's)
			_ = together(some...)
		}
	}
	return out, nil
}

// part is what one job that has ended left. An artifact never changes, and the page asks after each job that
// ends: it is read once.
func (s *Server) part(ctx context.Context, run Run, artifact int64) *JobRec {
	s.tested.Lock()
	j, have := s.parts[artifact]
	s.tested.Unlock()
	if have {
		return j
	}
	files, err := s.gh.Artifact(ctx, run.Repo, artifact)
	if err != nil {
		slog.Warn("a job's record could not be read", "run", run.URL, "error", err)
		return nil
	}
	for _, data := range files {
		var one struct {
			JobRec
			Doubt []string `json:"doubt"` // failures a new machine has to say more of
			Only  []string `json:"only"`  // … and what it was asked: the run's record has both together
		}
		if json.Unmarshal(data, &one) == nil && one.ID != "" && one.Only == nil {
			for i, t := range one.Tests {
				if slices.Contains(one.Doubt, t.ID) && (t.Verdict == "failed" || t.Verdict == "timed-out") {
					one.Tests[i].Verdict = "flaky" // nobody is told of a failure that may be none
				}
			}
			j = &one.JobRec
		}
	}
	s.tested.Lock()
	defer s.tested.Unlock()
	if len(s.parts) > 500 || s.parts == nil {
		s.parts = map[int64]*JobRec{}
	}
	s.parts[artifact] = j
	return j
}

// Runs is a part of them.
type Runs struct {
	Total int   `json:"total"`
	Runs  []Run `json:"runs"`
}

func (s *Server) runList(_ http.ResponseWriter, r *http.Request) (Runs, error) {
	repo, state, out, most, total := r.URL.Query().Get("repo"), r.URL.Query().Get("state"), []Run{}, 200, 0
	if n, err := strconv.Atoi(r.URL.Query().Get("most")); err == nil {
		most = min(max(n, 1), 5000)
	}
	for _, x := range s.allRuns() {
		if (repo == "" || x.Repo == repo) && (state == "" || x.State == state) {
			if total++; len(out) < most {
				out = append(out, x)
			}
		}
	}
	return Runs{total, out}, nil
}

func (s *Server) runOf(r *http.Request) (Run, error) {
	id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
	for _, x := range s.watch.runsOf(repoOf(r)) {
		if x.ID == id {
			return x, nil
		}
	}
	return Run{}, errNotThere
}

func (s *Server) run(_ http.ResponseWriter, r *http.Request) (*Detail, error) {
	run, err := s.runOf(r)
	if err != nil {
		return nil, err
	}
	return s.detail(r.Context(), run)
}

const logTail = 400_000 // bytes of a job's log that are shown: its end, where it failed

// Log is the end of a job's.
type Log struct {
	Text string `json:"text"`
	Cut  bool   `json:"cut"` // there is more before it
}

func (s *Server) log(_ http.ResponseWriter, r *http.Request) (Log, error) {
	if _, err := s.runOf(r); err != nil {
		return Log{}, err
	}
	job, err := strconv.ParseInt(r.PathValue("job"), 10, 64)
	if err != nil {
		return Log{}, errNotThere
	}
	text, err := s.gh.Text(r.Context(), "repos/"+repoOf(r)+"/actions/jobs/"+itoa(job)+"/logs", 64<<20)
	if err != nil {
		return Log{}, err
	}
	cut := max(0, len(text)-logTail)
	return Log{text[cut:], cut > 0}, nil
}

const listed = 100 // tests in one answer; more are asked for

// TestPage is a part of the tests that were found.
type TestPage struct {
	Total int        `json:"total"`
	Held  int        `json:"held"` // of all that were found, how many are in quarantine
	Tests []TestLine `json:"tests"`
}

// testList is the tests that match, the ones worth looking at first. Every test of every repository is
// searched; without a word to look for and a repository to look in it is the ones that make trouble
// and the slowest.
func (s *Server) testList(_ http.ResponseWriter, r *http.Request) (TestPage, error) {
	q := r.URL.Query()
	words, most := strings.Fields(strings.ToLower(q.Get("find"))), listed
	if n, err := strconv.Atoi(q.Get("most")); err == nil {
		most = min(max(n, 1), 2000)
	}
	found := []TestLine{}
	for _, repo := range s.repoList() {
		if want := q.Get("repo"); want != "" && repo.Name != want {
			continue
		}
		all := s.index(repo.Name)
		slow := len(all.lines)
		if len(words) == 0 && q.Get("repo") == "" {
			slow = 8
		}
		for i, l := range all.lines {
			if all.slowness[i] >= slow && (l.Flakes+l.Failures == 0 || l.Clean >= steady) && l.Held == nil {
				continue
			}
			if !slices.ContainsFunc(words, func(w string) bool { return !strings.Contains(all.names[i], w) }) {
				found = append(found, l)
			}
		}
	}
	trouble := func(l TestLine) int {
		n := l.Flakes*3 + l.Failures
		if l.Clean >= steady {
			n = 0
		}
		if l.Held != nil {
			n += 1000
		}
		return n
	}
	slices.SortFunc(found, func(a, b TestLine) int {
		slower := cmp.Compare(b.Seconds, a.Seconds)
		if q.Get("order") == "slow" {
			return cmp.Or(slower, byName(a, b))
		}
		return cmp.Or(cmp.Compare(trouble(b), trouble(a)), slower, byName(a, b))
	})
	held := 0
	for _, l := range found {
		if l.Held != nil {
			held++
		}
	}
	return TestPage{len(found), held, found[:min(most, len(found))]}, nil
}

func (s *Server) test(_ http.ResponseWriter, r *http.Request) (TestLine, error) {
	lines := s.tests(repoOf(r), r.URL.Query().Get("test"))
	if r.URL.Query().Get("test") == "" || len(lines) == 0 {
		return TestLine{}, errNotThere
	}
	return lines[0], nil
}

func (s *Server) metrics(_ http.ResponseWriter, r *http.Request) (*Numbers, error) {
	repo, runs := r.URL.Query().Get("repo"), []Run{}
	for _, x := range s.allRuns() {
		if repo == "" || x.Repo == repo {
			runs = append(runs, x)
		}
	}
	// Days are the reader's: `zone` is how many minutes they are ahead of UTC.
	ahead, _ := strconv.Atoi(r.URL.Query().Get("zone"))
	days, _ := strconv.Atoi(r.URL.Query().Get("days"))
	return numbers(runs, days, time.Now().In(time.FixedZone("", max(-14*60, min(ahead, 14*60))*60))), nil
}

// Standing is how standards itself does.
type Standing struct {
	Channel    *Channel       `json:"channel"` // nothing where the tag is not there yet
	Incidents  []Run          `json:"incidents"`
	Repos      map[string]int `json:"repos"` // how many run it, and how many do not
	Repository string         `json:"repository"`
}

func (s *Server) standards(_ http.ResponseWriter, r *http.Request) (Standing, error) {
	c, err := s.channel(r.Context())
	if err != nil && !missing(err) {
		return Standing{}, err
	}
	broke := []Run{}
	for _, x := range s.allRuns() {
		if x.heldUp() && len(broke) < 50 {
			broke = append(broke, x)
		}
	}
	on := map[string]int{}
	for _, repo := range s.repoList() {
		on[repo.Pipeline]++
	}
	return Standing{c, broke, on, s.watch.whose()}, nil
}

// ---- what the owner does --------------------------------------------------------------------------

// cameFrom is the address a request came from, as the proxy in front says it.
func cameFrom(r *http.Request) string {
	from, _, _ := net.SplitHostPort(r.RemoteAddr)
	if f := r.Header.Get("X-Forwarded-For"); f != "" {
		from, _, _ = strings.Cut(f, ",")
	}
	return strings.TrimSpace(from)
}

func (s *Server) done(r *http.Request, action, target string, err error) {
	me, _ := s.who(r)
	s.did(me, r, action, target, err)
}

// did is the same where whoever did it is nobody any more: a token that stopped itself.
func (s *Server) did(me who, r *http.Request, action, target string, err error) {
	e := Entry{At: time.Now().UTC(), Action: action, Target: target, From: cameFrom(r)}
	switch {
	case me.token != nil:
		e.By = me.token.Name
	case me.agent != nil:
		e.By = me.agent.Name
	}
	if err != nil {
		e.Error = err.Error()
	}
	if err := s.store.audit(e); err != nil {
		slog.Error("the audit log could not be written", "error", err)
	}
	s.hub.tell("log")
}

// PullDo comes with what is done to a pull request.
type PullDo struct {
	Commit string `json:"commit,omitempty"` // what was shown: nothing is done where it is another one by now
}

func (s *Server) pullDo(_ http.ResponseWriter, r *http.Request) (*Pull, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	act, number := pullActions[r.PathValue("action")], 0
	if number, err = strconv.Atoi(r.PathValue("number")); err != nil || act == nil {
		return nil, errNotThere
	}
	var in PullDo
	if r.ContentLength != 0 {
		if err := read(r, &in); err != nil {
			return nil, err
		}
	}
	p, err := s.pullNow(r.Context(), repo.Name, number, strings.HasPrefix(r.PathValue("action"), "merge"))
	if err != nil {
		return nil, err
	}
	by, whoErr := s.who(r)
	switch {
	case whoErr != nil:
		err = whoErr
	case in.Commit != "" && in.Commit != p.Commit:
		err = errMoved
	case r.PathValue("action") == "merge-anyway" && (p.Review == "due" || p.Review == "open") && by.browser == nil:
		err = errors.New("No fresh agent has reviewed it, or a finding is open: only the owner can merge it so")
	default:
		err = act(r.Context(), s, p)
	}
	s.done(r, r.PathValue("action"), pullKey(repo.Name, number), err)
	if err != nil {
		s.watch.poke(pullKey(repo.Name, number)) // the page showed something that is not so
		return nil, refused(err)
	}
	return s.watch.after(r.PathValue("action"), p), nil
}

// pullNow is a pull request as it is known, or as GitHub has it at this moment: for a merge, and for one that
// is not open and so not kept.
func (s *Server) pullNow(ctx context.Context, repo string, number int, ask bool) (*Pull, error) {
	s.watch.state.mu.RLock()
	p := s.watch.state.Pulls[pullKey(repo, number)]
	s.watch.state.mu.RUnlock()
	if p == nil || ask {
		return s.watch.pull(ctx, repo, number)
	}
	return p, nil
}

// refused makes a plain error the owner's to read, and leaves GitHub's own as it is.
func refused(err error) error {
	var g *Refusal
	var e say
	if errors.As(err, &g) || errors.As(err, &e) || errors.Is(err, errNotThere) {
		return err
	}
	return say{409, err.Error(), 0}
}

func (s *Server) runDo(_ http.ResponseWriter, r *http.Request) (Run, error) {
	run, err := s.runOf(r)
	if err != nil {
		return Run{}, err
	}
	err = s.runAction(r.Context(), run, r.PathValue("action"))
	s.done(r, r.PathValue("action"), fmt.Sprintf("%s run %d", run.Repo, run.ID), err)
	if err != nil {
		s.watch.poke(run.Repo + keyRuns)
		return Run{}, refused(err)
	}
	return s.runOf(r) // as it is shown from now on
}

// TestDo is what becomes of a test.
type TestDo struct {
	Test string `json:"test"`
	Held bool   `json:"held"`
}

func (s *Server) testDo(_ http.ResponseWriter, r *http.Request) (Done, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return Done{}, err
	}
	var in TestDo
	if err := read(r, &in); err != nil {
		return Done{}, err
	}
	if in.Test == "" {
		return Done{}, say{400, "which test?", 0}
	}
	err = s.quarantine(r.Context(), repo.Name, in.Held, in.Test)
	action := "release from quarantine"
	if in.Held {
		action = "quarantine"
	}
	s.done(r, action, repo.Name+" "+in.Test, err)
	return Done{err == nil}, err
}

// TestsDo is where quarantined tests are let out: one repository, or none named for all.
type TestsDo struct {
	Repo string `json:"repo,omitempty"`
}

// testsDo lets every quarantined test decide again: after their causes were fixed, there is no reason to
// wait for twenty runs of each. One that still flakes is back after two.
func (s *Server) testsDo(_ http.ResponseWriter, r *http.Request) (Done, error) {
	var in TestsDo
	if err := read(r, &in); err != nil {
		return Done{}, err
	}
	var failed error
	for _, repo := range s.repoList() {
		if in.Repo != "" && repo.Name != in.Repo {
			continue
		}
		tests := []string{}
		for _, l := range s.index(repo.Name).lines {
			if l.Held != nil {
				tests = append(tests, l.Suite+"::"+l.ID)
			}
		}
		if len(tests) == 0 {
			continue
		}
		err := s.quarantine(r.Context(), repo.Name, false, tests...)
		s.done(r, "release from quarantine", fmt.Sprintf("%s, all %d", repo.Name, len(tests)), err)
		failed = cmp.Or(failed, err)
	}
	return Done{failed == nil}, failed
}

// RepoDo is what an action needs: `kind` for a release, `tag` for one that is withdrawn, the others for one suite.
type RepoDo struct {
	Kind   string `json:"kind,omitempty" one:"patch,minor,major,pre"`
	Tag    string `json:"tag,omitempty"`
	Suite  string `json:"suite,omitempty"`
	System string `json:"system,omitempty"`
	Ref    string `json:"ref,omitempty"`
}

func (s *Server) repoDo(_ http.ResponseWriter, r *http.Request) (Done, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return Done{}, err
	}
	var args RepoDo
	if r.ContentLength != 0 {
		if err := read(r, &args); err != nil {
			return Done{}, err
		}
	}
	err = s.repoAction(r.Context(), repo, r.PathValue("action"), args)
	s.done(r, r.PathValue("action"), strings.TrimSpace(repo.Name+" "+args.Kind+args.Tag+args.Suite), err)
	if err != nil {
		return Done{}, refused(err)
	}
	// GitHub makes the run in its own time, and does not say which it is.
	s.watch.soon(repo.Name+keyRuns, time.Second, 2*time.Second, 4*time.Second, 8*time.Second, 15*time.Second)
	return Done{true}, nil
}

// ChannelDo is the commit every repository is to run.
type ChannelDo struct {
	Commit string `json:"commit"`
}

func (s *Server) channelDo(_ http.ResponseWriter, r *http.Request) (*Channel, error) {
	var in ChannelDo
	if err := read(r, &in); err != nil {
		return nil, err
	}
	c, err := s.moveChannel(r.Context(), in.Commit)
	s.done(r, "move v2", in.Commit, err)
	s.hub.tell("standards")
	if err != nil {
		return nil, refused(err)
	}
	return c, nil
}

// Prefs is what the settings page shows and changes.
type Prefs struct {
	Notify    Notify `json:"notify"`
	AutoPatch bool   `json:"auto_patch"`
	AutoMinor bool   `json:"auto_minor"`
	// Whether the owner has "Merge anyway" on. It is changed on the dashboard's own page only.
	MergeAnyway bool `json:"merge_anyway"`
	// Whether a pull request is merged only once fresh agents have reviewed it. It is switched at an address of its own.
	Review  bool   `json:"review"`
	App     string `json:"app"`
	AppID   int64  `json:"app_id"`
	Address string `json:"address"`
}

// PrefsDo is what of them somebody changes. Whoever sends all of them, as they were read, may.
type PrefsDo struct {
	Notify      *Notify `json:"notify,omitempty"`
	AutoPatch   *bool   `json:"auto_patch,omitempty"`
	AutoMinor   *bool   `json:"auto_minor,omitempty"`
	MergeAnyway *bool   `json:"merge_anyway,omitempty"`
	Review      *bool   `json:"review,omitempty"`
	App         *string `json:"app,omitempty"`
	AppID       *int64  `json:"app_id,omitempty"`
	Address     *string `json:"address,omitempty"`
}

func (s *Server) settings(_ http.ResponseWriter, _ *http.Request) (Prefs, error) {
	v, err := s.store.Settings()
	if err != nil {
		return Prefs{}, err
	}
	p := Prefs{Notify: v.Notify, AutoPatch: v.AutoPatch, AutoMinor: v.AutoMinor, Review: v.Review, Address: s.address}
	if v.App != nil {
		p.App, p.AppID = v.App.Slug, v.App.ID
		p.MergeAnyway = v.MergeAnyway != nil && v.MergeAnyway.On
	}
	return p, nil
}

func (s *Server) changeSettings(w http.ResponseWriter, r *http.Request) (Prefs, error) {
	var in PrefsDo
	if err := read(r, &in); err != nil {
		return Prefs{}, err
	}
	if in.Notify != nil {
		if err := in.Notify.check(); err != nil {
			return Prefs{}, say{400, err.Error(), 0}
		}
	}
	err := s.store.Change(func(v *Settings) error {
		if in.Notify != nil {
			v.Notify = *in.Notify
		}
		if in.AutoPatch != nil {
			v.AutoPatch = *in.AutoPatch
		}
		if in.AutoMinor != nil {
			v.AutoMinor = *in.AutoMinor
		}
		return nil
	})
	s.done(r, "change settings", "the dashboard", err)
	s.hub.tell("settings", "machines")
	if err != nil {
		return Prefs{}, err
	}
	if in.AutoPatch != nil || in.AutoMinor != nil {
		s.watch.lookAgain()
	}
	s.watch.patches() // those that waited for the owner to say so
	return s.settings(w, r)
}

// Version is written in when the image is made: "2026.12.28-3967c81".
var Version string

// version names this very program: another deployment has another. The page is told which one it came from,
// and the live stream which one answers now.
var version = sync.OnceValue(func() string {
	if Version != "" {
		return Version
	}
	sum := sha256.New() // (one that somebody built: the file itself says which it is)
	if path, err := os.Executable(); err == nil {
		if f, err := os.Open(path); err == nil {
			defer f.Close()
			_, _ = io.Copy(sum, f)
		}
	}
	return hex.EncodeToString(sum.Sum(nil))[:12]
})

// demo is the interface over made-up data, all of it in the browser: nothing under /demo is of the owner's, so
// a sign-in in front of the dashboard can leave it open.
const demo = "/demo"

// asked is said of what has no name of its content: it is asked for each time. `private` is for Cloudflare: what it may
// keep itself it hands on as good for four hours, whatever this says.
const asked = "private, no-cache"

// page serves the built interface; every address the page itself routes gets index.html. What it is made of is
// there twice, under / and under /demo, because the one may be behind a sign-in that the other is not.
func page(files http.FileSystem) http.Handler {
	static, small := http.FileServer(files), smaller{}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path, root := r.URL.Path, "/"
		if path == demo || strings.HasPrefix(path, demo+"/") {
			path, root = "/"+strings.TrimPrefix(strings.TrimPrefix(path, demo), "/"), demo+"/"
		}
		if path == "/sw.js" { // it is of this version: another one, and the browser fetches everything anew
			if data, err := wholePage(files, path); err == nil {
				w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
				w.Header().Set("Cache-Control", asked)
				w.Header().Set("Service-Worker-Allowed", strings.TrimSuffix(root, "/")+map[bool]string{true: "/"}[root == "/"])
				small.write(w, r, "sw", bytes.Replace(data, []byte("__VERSION__"), []byte(version()), 1))
				return
			}
		}
		if f, err := files.Open(path); err == nil && path != "/" {
			_ = f.Close()
			if strings.HasPrefix(path, "/assets/") {
				w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
			} else { // its name says nothing of what is in it: what stands in front of the dashboard would hand out an old one
				w.Header().Set("Cache-Control", asked)
			}
			if kind := kinds[filepath.Ext(path)]; kind != "" && r.Header.Get("Range") == "" {
				if data, err := wholePage(files, path); err == nil {
					w.Header().Set("Content-Type", kind)
					small.write(w, r, path, data)
					return
				}
			}
			http.StripPrefix(strings.TrimSuffix(root, "/"), static).ServeHTTP(w, r)
			return
		}
		data, err := wholePage(files, "/index.html")
		if err != nil {
			plain(w, 500, "the interface was not built into this program")
			return
		}
		data = bytes.Replace(data, []byte("<head>"), []byte(`<head><meta name="version" content="`+version()+`">`), 1)
		data = bytes.ReplaceAll(data, []byte(`="./`), []byte(`="`+root)) // (an address several steps down is served it too)
		if root != "/" {
			data = bytes.Replace(data, []byte("manifest.webmanifest"), []byte("demo.webmanifest"), 1)
		}
		w.Header().Set("Cache-Control", asked)
		w.Header().Set("Content-Type", kinds[".html"])
		small.write(w, r, "index of "+root, data)
	})
}

// kinds are the files that gzip makes a third as large. What stands in front of the dashboard may do it too; at home
// nothing does.
var kinds = map[string]string{
	".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
	".svg": "image/svg+xml", ".json": "application/json", ".webmanifest": "application/manifest+json",
}

// smaller keeps each file as it goes over the wire: they are part of the program, so once is enough.
type smaller struct{ all sync.Map }

func (p *smaller) write(w http.ResponseWriter, r *http.Request, name string, data []byte) {
	w.Header().Set("Vary", "Accept-Encoding")
	if strings.Contains(r.Header.Get("Accept-Encoding"), "gzip") {
		had, ok := p.all.Load(name)
		if !ok {
			b := bytes.Buffer{}
			z, _ := gzip.NewWriterLevel(&b, gzip.BestCompression)
			_, _ = z.Write(data)
			_ = z.Close()
			had, _ = p.all.LoadOrStore(name, b.Bytes())
		}
		w.Header().Set("Content-Encoding", "gzip")
		data = had.([]byte)
	}
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	if r.Method != http.MethodHead {
		_, _ = w.Write(data)
	}
}

func wholePage(files http.FileSystem, name string) ([]byte, error) {
	f, err := files.Open(name)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(f)
}

// Instance is what anyone may know of this server, and all a client needs to begin from its address.
type Instance struct {
	Name       string   `json:"name"`        // always standards
	Version    string   `json:"version"`     // another one after each deployment
	APIVersion int      `json:"api_version"` // of /api/v1: it grows, and never takes away or changes a meaning
	Configured bool     `json:"configured"`  // it has been set up
	PushKey    string   `json:"push_key"`    // what an iPhone app names to its relay: only who signs with it rings the phone
	Proof      []string `json:"proof"`       // what a token may send for what it may not do alone
}

func (s *Server) instance(_ http.ResponseWriter, _ *http.Request) (Instance, error) {
	v, err := s.store.Settings()
	key, kerr := s.notify.pushPublic()
	return Instance{"standards", version(), 1, v.Passcode != "", key, []string{"passcode"}}, errors.Join(err, kerr)
}
