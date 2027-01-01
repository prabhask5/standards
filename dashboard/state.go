package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"log/slog"
	"maps"
	"reflect"
	"regexp"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	keptRuns  = 400             // of each repository, in memory and on the disk
	fullEvery = 5 * time.Minute // everything is read again, whatever the webhooks said
	keptDays  = 90
	readers   = 6 // that take from the queue
	atOnce    = 4 // repositories of a full round that are read side by side
)

// What of a repository is to be read, behind its name in the queue. The name alone is all of it.
const (
	keyAbout = "!about" // its files, checklist, release and issues
	keyRuns  = "!runs"
	keyPast  = "!past" // its merged and closed pull requests
	keyLook  = "!look" // whether its runs or its pull requests changed: two questions, mostly free
)

const canaries = "standards/run-canary-" // branches a new version of standards is tried on: nothing of the repository's

// State is what the dashboard knows of GitHub: what the webhooks said (events.go), what was done here, and
// what GitHub answered. A look every few seconds and a full round every few minutes catch what no webhook
// said.
type State struct {
	mu     sync.RWMutex
	Repos  map[string]*Repo `json:"repos"`
	Pulls  map[string]*Pull `json:"pulls"` // "owner/name#7"
	Runs   map[string][]Run `json:"runs"`  // newest first
	Past   map[string]*Pull `json:"past"`  // the merged and closed ones, as Pulls
	Whole  map[string]bool  `json:"whole"` // of which repositories Past has all
	Synced time.Time        `json:"synced"`
	Heard  time.Time        `json:"heard,omitzero"` // the last webhook

	Machines map[string]machineRun `json:"machines"`        // those of sessions that are there, by run
	Spent    *Spent                `json:"spent,omitempty"` // of this month's free minutes
	Post     string                `json:"post,omitempty"`  // "private" or "public": the repository questions come over (post.go), where there is one

	// iPhone apps (iphone.go). Each is made anew for every change, and never changed where it is.
	Board      *phoneBoard    `json:"-"`           // what stands in apps.json, for the page
	AppChanges map[string]int `json:"app_changes"` // by repository: what no version has yet
}

func newState() *State {
	return &State{Repos: map[string]*Repo{}, Pulls: map[string]*Pull{}, Runs: map[string][]Run{}, Past: map[string]*Pull{}, Whole: map[string]bool{}, Machines: map[string]machineRun{}, AppChanges: map[string]int{}}
}

func pullKey(repo string, n int) string { return fmt.Sprintf("%s#%d", repo, n) }

// Watcher keeps the state current and tells who listens.
type Watcher struct {
	gh       *GitHub
	store    *Store
	state    *State
	hub      *Hub
	notify   *Notifier
	standard string          // the standards repository, owner/name; guarded by state.mu
	itself   map[string]bool // the ones whose CI is standards' own from their own tree: the framework
	called   map[string]bool // every one that a watched repository calls: two, while they move from one to the other
	queue    *Queue
	dirty    atomic.Bool            // the state is not on the disk as it is
	telling  sync.Mutex             // one comparison at a time
	told     told                   // guarded by telling
	rounds   sync.Mutex             // one full round at a time
	broken   sync.Mutex             // what was told of the reconciler
	taking   sync.Mutex             // one webhook or action at a time
	counting sync.Mutex             // the free minutes once at a time
	recounts atomic.Bool            // they are counted again while somebody looks at the last count
	gone     func(repo, run string) // the run of a machine has ended

	// Guarded by state.mu.
	first   []ReadRepo           // while all of it is read for the first time
	touched map[string]time.Time // when a pull request or run was last changed: what was asked before that is late
	did     map[string]did       // what was done here to a pull request, until GitHub's answers have it
	tries   map[string]tried     // how often GitHub was asked again whether one can merge
	looked  time.Time
	merging map[string]*merging // Dependabot's pull requests that were looked at, to merge by themselves
	pause   time.Duration       // before a merge GitHub refused for the moment is tried again
	deaf    string              // why GitHub's webhooks do not arrive, where that is known
	// The jobs of the last runs as webhooks had them, and those runs in the order they came.
	jobsSeen map[string]map[int64]ghJob
	jobsOf   []string
	// review.go: what was found out of a commit, and what was said and told of it; those the owner merges at this moment.
	weighed, letIn sync.Map
	saying         sync.Mutex
	over           sync.Map // the jobs of runs that ended a while ago, for as long as the program runs: jobsOnce
	// gate.go: what was said of a run's gate, under a lock of its own, and the replaced runs that were ended.
	address string
	gating  sync.Mutex
	gated   map[string]string
	pressed map[string]bool
}

func newWatcher(gh *GitHub, store *Store, state *State, hub *Hub, notify *Notifier, standard string) *Watcher {
	for name, r := range state.Repos {
		if r.Framework {
			standard = name
		}
	}
	return &Watcher{gh: gh, store: store, state: state, hub: hub, notify: notify, standard: standard, queue: newQueue(),
		gated: map[string]string{}, pressed: map[string]bool{}, touched: map[string]time.Time{}, did: map[string]did{}, tries: map[string]tried{}, jobsSeen: map[string]map[int64]ghJob{}, merging: map[string]*merging{}, pause: 2 * time.Second}
}

// whose is the standards repository that the watched ones call: the owner's own, where they have one.
func (w *Watcher) whose() string {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	return w.standard
}

// runsOurs says whether a run that GitHub names so ran a workflow of standards.
func (w *Watcher) runsOurs(ref, file string) bool {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	repo, rest, _ := strings.Cut(ref, "/.github/workflows/")
	return (w.standard == "" || repo == w.standard || w.called[repo] || w.itself[repo]) && strings.HasPrefix(rest, file+"@")
}

// ReadRepo is one repository of the first round, and whether it has been read.
type ReadRepo struct {
	Name string `json:"name"`
	Read bool   `json:"read"`
}

func (w *Watcher) run(ctx context.Context) {
	ctx = behind(ctx)
	for range readers {
		go func() {
			for {
				what, ok := w.queue.take(ctx)
				if !ok {
					return
				}
				w.one(ctx, what)
				w.queue.done(what)
			}
		}()
	}
	go w.look(ctx)
	go func() { // the disk
		for {
			select {
			case <-ctx.Done():
				return
			case <-time.After(5 * time.Second):
				if w.dirty.Swap(false) {
					w.keep()
				}
			}
		}
	}()
	next := time.NewTimer(0)
	defer next.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-next.C:
			if w.everything(ctx) {
				next.Reset(fullEvery)
			} else {
				next.Reset(30 * time.Second) // GitHub is down, or this server's network is not up yet
			}
		}
	}
}

// look asks for each repository every few seconds whether something changed. GitHub answers "nothing" at no
// cost to the hourly limit, so this is what makes a dashboard current that no webhook reaches, and what
// finds the one webhook that was lost.
func (w *Watcher) look(ctx context.Context) {
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
		w.show()
		w.state.mu.Lock()
		heard := time.Since(w.state.Heard) < 10*time.Minute
		names := []string{}
		if w.first == nil && time.Since(w.looked) >= pace(w.hub.pages(), heard, w.gh.left()) {
			w.looked = time.Now()
			for r := range w.state.Repos {
				names = append(names, r)
			}
		}
		w.state.mu.Unlock()
		for _, r := range names {
			w.poke(r + keyLook)
		}
	}
}

// pace is how long to leave between two looks: seconds while somebody has a page open and no webhook
// arrives, less often otherwise, and hardly at all once most of the hour's requests are used, which are
// then kept for what is pressed.
func pace(pages int, heard bool, left int) time.Duration {
	switch {
	case left < 1000:
		return 5 * time.Minute
	case left < 2500 || pages == 0:
		return time.Minute
	case heard:
		return 20 * time.Second
	}
	return 7 * time.Second
}

// poke asks for something to be read again: "*", "owner/name", with one of the keys behind it for a part of
// it, or "owner/name#7".
func (w *Watcher) poke(what string) { w.queue.add(what) }

func (w *Watcher) one(ctx context.Context, what string) {
	if what == "*" {
		w.everything(ctx)
		return
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	repo, number, isPull := strings.Cut(what, "#")
	repo, part, _ := strings.Cut(repo, "!")
	var err error
	switch {
	case isPull:
		var n int
		_, _ = fmt.Sscan(number, &n)
		_, err = w.pull(ctx, repo, n)
	case "!"+part == keyAbout:
		err = w.about(ctx, repo)
	case "!"+part == keyPast:
		err = w.past(ctx, repo)
	case "!"+part == keyRuns:
		err = w.runs(ctx, repo)
	case "!"+part == keyLook:
		err = together(func() error { return w.runs(ctx, repo) }, func() error { return w.pulls(ctx, repo, false) })
		if err == nil {
			w.state.mu.Lock()
			w.state.Synced = time.Now()
			w.state.mu.Unlock()
			w.show()
		}
	default:
		err = w.repo(ctx, repo)
	}
	if err != nil {
		slog.Warn("GitHub could not be read", "what", what, "error", err)
	}
}

// everything reads all of it, and says whether GitHub answered.
func (w *Watcher) everything(ctx context.Context) bool {
	w.rounds.Lock()
	defer w.rounds.Unlock()
	ctx, cancel := context.WithTimeout(ctx, 4*time.Minute)
	defer cancel()
	repos, err := w.repos(ctx)
	if err != nil {
		if err != errNoApp {
			slog.Warn("GitHub could not be read", "error", err)
		}
		return err == errNoApp // it is read as soon as it is connected
	}
	names := map[string]bool{}
	var bad atomic.Bool
	w.begin(repos)
	var wait sync.WaitGroup
	free := make(chan struct{}, atOnce)
	for i, r := range repos {
		names[r] = true
		free <- struct{}{}
		wait.Add(1)
		go func() {
			defer func() { <-free; wait.Done() }()
			if err := w.repo(ctx, r); err != nil {
				bad.Store(true)
				slog.Warn("a repository could not be read", "repository", r, "error", err)
			}
			w.passed(i)
		}()
	}
	wait.Wait()
	good := !bad.Load()
	deaf := w.hooks(ctx).Trouble
	w.state.mu.Lock()
	w.first, w.deaf = nil, deaf
	for r := range w.state.Repos {
		if !names[r] {
			delete(w.state.Repos, r)
			delete(w.state.Runs, r)
			delete(w.state.Whole, r)
		}
	}
	for _, some := range []map[string]*Pull{w.state.Pulls, w.state.Past} {
		for k, p := range some {
			if !names[p.Repo] {
				delete(some, k)
			}
		}
	}
	if good || len(repos) > 0 {
		w.state.Synced = time.Now()
	}
	w.state.mu.Unlock()
	w.keep()
	w.patches()
	w.lookAtReconciler(ctx)
	w.store.forget(time.Now().AddDate(0, 0, -keptDays))
	w.show()
	return good
}

// begin and passed say how far the first round is, which reads the runs of three months and takes a
// minute or two. Later rounds are not told of: what was read before is on the page meanwhile.
func (w *Watcher) begin(repos []string) {
	defer w.show()
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	if !w.state.Synced.IsZero() {
		return
	}
	w.first = make([]ReadRepo, len(repos))
	for i, r := range repos {
		w.first[i].Name = r
	}
}

func (w *Watcher) passed(i int) {
	defer w.show()
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	if w.first != nil {
		w.first[i].Read = true
	}
}

func (w *Watcher) keep() {
	w.state.mu.RLock()
	data, err := json.Marshal(w.state)
	w.state.mu.RUnlock()
	if err == nil {
		err = w.store.write("cache.json", data)
	}
	if err != nil {
		slog.Error("what was read could not be kept", "error", err)
	}
}

var calls = regexp.MustCompile(`(?m)uses:\s*([\w.-]+/[\w.-]+)/\.github/workflows/standards\.yml@`)

type ghRepo struct {
	Full     string    `json:"full_name"`
	Private  bool      `json:"private"`
	Fork     bool      `json:"fork"`
	Archived bool      `json:"archived"`
	Default  string    `json:"default_branch"`
	Pushed   time.Time `json:"pushed_at"`
	About    string    `json:"description"`
}

func (w *Watcher) repos(ctx context.Context) ([]string, error) {
	path, key := "installation/repositories", "repositories"
	if w.gh.token != "" {
		path, key = "user/repos?affiliation=owner", ""
	}
	all, err := Pages[ghRepo](ctx, w.gh, path, key, 500)
	if err != nil {
		return nil, err
	}
	names, post := []string{}, false
	defer w.show()
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	for _, r := range all {
		if r.Fork || r.Archived {
			continue
		}
		if short(r.Full) == postRepo { // it carries what sessions say, and has nothing to show
			w.state.Post = map[bool]string{true: "private", false: "public"}[r.Private]
			post = true
			continue
		}
		names = append(names, r.Full)
		have := w.state.Repos[r.Full]
		if have == nil {
			have = &Repo{Name: r.Full, Issues: []Issue{}, Suites: []Suite{}}
			w.state.Repos[r.Full] = have
		}
		have.Private, have.Default, have.Pushed, have.About = r.Private, r.Default, r.Pushed, inShort(r.About, 90)
	}
	if !post {
		w.state.Post = ""
	}
	slices.Sort(names)
	return names, nil
}

// repo reads one repository, its parts side by side. Each is shown as soon as it is there.
func (w *Watcher) repo(ctx context.Context, name string) error {
	return together(
		func() error { return w.about(ctx, name) },
		func() error { return w.runs(ctx, name) },
		func() error { return w.pulls(ctx, name, true) },
		func() error { return w.past(ctx, name) })
}

// about reads what changes seldom: what its files say, its checklist, its release and standards' issues.
func (w *Watcher) about(ctx context.Context, name string) error {
	w.state.mu.RLock()
	branch := "main"
	if known := w.state.Repos[name]; known != nil && known.Default != "" {
		branch = known.Default
	}
	w.state.mu.RUnlock()
	next := Repo{Issues: []Issue{}, Standard: []Asked{}, Pipeline: "none"}

	files := func() error {
		var file struct {
			Content string `json:"content"`
		}
		if err := w.gh.Get(ctx, "repos/"+name+"/contents/"+ciFile, &file); err == nil {
			text, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(file.Content, "\n", ""))
			w.state.mu.Lock()
			if w.itself == nil {
				w.itself = map[string]bool{}
			}
			w.itself[name] = strings.Contains(string(text), "uses: ./.github/workflows/standards.yml")
			w.state.mu.Unlock()
			if m := calls.FindStringSubmatch(string(text)); m != nil {
				w.state.mu.Lock()
				if w.standard == "" {
					w.standard = m[1] // whose standards these repositories run
				}
				if w.called == nil {
					w.called = map[string]bool{}
				}
				w.called[m[1]] = true
				w.state.mu.Unlock()
			}
			if strings.Contains(string(text), "/workflows/standards.yml") {
				next.Pipeline = "standards"
			}
		} else if !missing(err) {
			return err
		} else if w.gh.Get(ctx, "repos/"+name+"/contents/framework.json", &file) == nil { // it is a copy of standards, of the owner's own
			w.state.mu.Lock()
			w.standard = name
			w.state.mu.Unlock()
			next.Framework = true
		}
		if next.Pipeline == "standards" {
			var ci struct {
				Content string `json:"content"`
			}
			if w.gh.Get(ctx, "repos/"+name+"/contents/tests/ci.toml", &ci) == nil {
				text, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(ci.Content, "\n", ""))
				next.Releases = regexp.MustCompile(`(?m)^\[release\]`).Match(text)
				next.OnMerge = next.Releases && regexp.MustCompile(`(?m)^when\s*=\s*"merge"`).Match(text)
			}
		}
		return nil
	}

	checklist := func() error {
		var kept struct {
			Value string `json:"value"`
		}
		if w.gh.Get(ctx, "repos/"+name+"/actions/variables/STANDARD_CHECKLIST", &kept) == nil {
			_ = json.Unmarshal([]byte(kept.Value), &next.Standard)
		}
		return nil
	}

	released := func() error {
		var release struct {
			Release
			Name      string    `json:"tag_name"`
			Address   string    `json:"html_url"`
			Published time.Time `json:"published_at"`
		}
		if err := w.gh.Get(ctx, "repos/"+name+"/releases/latest", &release); err == nil {
			next.Release = &Release{ID: release.ID, Tag: release.Name, Published: release.Published, URL: release.Address}
			var ahead struct {
				By int `json:"ahead_by"`
			}
			if w.gh.Get(ctx, "repos/"+name+"/compare/"+release.Name+"..."+branch, &ahead) == nil {
				next.Since = ahead.By
			}
		} else if !missing(err) {
			return err
		}
		return nil
	}

	issues := func() error {
		all, err := Pages[struct {
			Number  int       `json:"number"`
			Title   string    `json:"title"`
			Body    string    `json:"body"`
			URL     string    `json:"html_url"`
			Created time.Time `json:"created_at"`
			Pull    *struct{} `json:"pull_request"`
			User    struct {
				Type string `json:"type"`
			} `json:"user"`
		}](ctx, w.gh, "repos/"+name+"/issues?state=open", "", 300)
		if err != nil && !missing(err) {
			return err
		}
		for _, i := range all {
			if i.Pull == nil && (strings.HasPrefix(i.Body, "<!-- standards:") || i.Title == "Repository standards") {
				next.Issues = append(next.Issues, Issue{name, i.Number, i.Title, i.URL, i.Created})
				if strings.HasPrefix(i.Body, "<!-- standards:issue nightly -->") && i.User.Type == "Bot" { // (anybody may write one that looks like it)
					next.Judged = judged(i.Body)
				}
			}
		}
		return nil
	}

	app := func() error {
		w.appChanges(ctx, name, branch)
		return nil
	}

	asked := time.Now()
	if err := together(files, checklist, released, issues, app); err != nil {
		return err
	}
	w.state.mu.Lock()
	if r := w.state.Repos[name]; r != nil && !w.late(name+keyAbout, asked) {
		if had := r.Release; had != nil && next.Release != nil && had.Tag != next.Release.Tag && time.Since(next.Release.Published) < news {
			defer w.notify.released(name, *next.Release)
		}
		if r.Pipeline == "none" && next.Pipeline != "none" {
			defer w.poke(name + keyRuns) // it was taken in, and its runs are looked at from now on
		}
		r.Pipeline, r.Releases, r.OnMerge, r.Standard, r.Release, r.Since, r.Issues, r.Judged = next.Pipeline, next.Releases, next.OnMerge, next.Standard, next.Release, next.Since, next.Issues, next.Judged
		if w.leftOut(name) {
			delete(w.state.Runs, name)
			r.Suites = []Suite{}
		}
		w.headline(name) // whether a merge is a release is known now
	}
	w.state.mu.Unlock()
	w.dirty.Store(true)
	w.show()
	return nil
}

// leftOut says whether standards has nothing to do with a repository: its runs are its own, those from before too,
// and one that goes on or waits there is nobody's business here. Call it with the state locked.
func (w *Watcher) leftOut(repo string) bool {
	r := w.state.Repos[repo]
	return r != nil && r.Pipeline == "none" // ("" is one that nobody has read yet)
}

func missing(err error) bool {
	r, ok := err.(*Refusal)
	return ok && (r.Status == 404 || r.Status == 410)
}

type ghRun struct {
	ID         int64     `json:"id"`
	Attempt    int       `json:"run_attempt"`
	Title      string    `json:"display_title"`
	Branch     string    `json:"head_branch"`
	Commit     string    `json:"head_sha"`
	Event      string    `json:"event"`
	Status     string    `json:"status"`
	Conclusion string    `json:"conclusion"`
	Path       string    `json:"path"`
	Created    time.Time `json:"created_at"`
	Started    time.Time `json:"run_started_at"`
	Updated    time.Time `json:"updated_at"`
	URL        string    `json:"html_url"`
	Pulls      []struct {
		Number int `json:"number"`
	} `json:"pull_requests"`
}

// runs reads the last runs of a repository, and the records of those that have ended.
func (w *Watcher) runs(ctx context.Context, repo string) error {
	asked := time.Now()
	w.state.mu.RLock()
	out := w.leftOut(repo)
	w.state.mu.RUnlock()
	if out {
		return nil
	}
	var got struct {
		Runs []ghRun `json:"workflow_runs"`
	}
	if err := w.gh.Get(ctx, "repos/"+repo+"/actions/workflows/ci.yml/runs?per_page=60", &got); err != nil {
		if missing(err) {
			return nil
		}
		return err
	}
	w.state.mu.RLock()
	branch := "main"
	main, known := "", w.state.Repos[repo]
	if known != nil {
		if main = known.Main; known.Default != "" {
			branch = known.Default
		}
	}
	before := map[int64]Run{}
	for _, r := range w.state.Runs[repo] {
		before[r.ID] = r
	}
	w.state.mu.RUnlock()
	// One that goes on here and is in GitHub's last ones no more is asked for by itself: nothing goes on for ever.
	for id, r := range before {
		if !r.Ended.IsZero() || slices.ContainsFunc(got.Runs, func(g ghRun) bool { return g.ID == id }) || asked.Sub(r.Created) < time.Minute {
			continue
		}
		var one ghRun
		switch err := w.gh.Get(ctx, "repos/"+repo+"/actions/runs/"+itoa(id), &one); {
		case missing(err):
			w.dropRuns(repo, id)
		case err != nil:
			return err
		default:
			got.Runs = append(got.Runs, one)
		}
	}
	next, news, recorded, any := map[int64]Run{}, []Run{}, false, len(before) > 0
	for _, g := range got.Runs {
		if w.apart(repo, g) {
			continue
		}
		r := runOf(repo, branch, g)
		was, known := before[r.ID]
		if known {
			r = stillIs(r, was)
		}
		if r.Pull == 0 {
			r.Pull = was.Pull
		}
		// (One that GitHub calls passed and an old record failed is read again.)
		if known && was.Attempt == r.Attempt && was.Recorded && !(r.Attempt > 1 && r.State == "passed" && was.State == "failed") {
			r = withRecord(r, was)
		} else if !r.Ended.IsZero() && r.State != "cancelled" && time.Since(r.Ended) < keptDays*24*time.Hour {
			r = w.record(ctx, r)
			r.Again = w.goesAgain(r, time.Now())
			recorded = recorded || r.Recorded
		}
		if known && (was.Attempt != r.Attempt || was.State != r.State || was.Recorded != r.Recorded || was.Stopping != r.Stopping) || !known && any {
			news = append(news, r)
		}
		next[r.ID] = r
	}

	w.state.mu.Lock()
	if w.leftOut(repo) { // its files were read meanwhile
		w.state.mu.Unlock()
		return nil
	}
	fresh := []Run{}
	for _, now := range w.state.Runs[repo] { // which may be more than there was when GitHub was asked
		if r, ok := next[now.ID]; ok && !w.late(runKey(repo, now.ID), asked) && !w.before(r, now) {
			now = r
		} else if ok {
			news = slices.DeleteFunc(news, func(x Run) bool { return x.ID == now.ID })
		}
		delete(next, now.ID)
		fresh = append(fresh, now)
	}
	for _, r := range next {
		fresh = append(fresh, r)
	}
	slices.SortFunc(fresh, newest)
	fresh = fresh[:min(len(fresh), keptRuns)]
	w.state.Runs[repo] = fresh
	w.tie(repo)
	w.headline(repo)
	bare := known != nil && len(known.Suites) == 0
	w.state.mu.Unlock()
	if recorded || bare {
		suites := w.suites(repo, fresh)
		w.state.mu.Lock()
		if r := w.state.Repos[repo]; r != nil {
			r.Suites = suites
		}
		w.state.mu.Unlock()
	}
	w.show()

	w.judge(repo)
	if len(news) == 0 && !recorded {
		return nil
	}
	w.dirty.Store(true)
	for _, r := range news {
		if r.Ended.IsZero() || r.Again { // (one that goes on by itself is nothing to tell)
			continue
		}
		w.notify.run(r)
		w.state.mu.RLock()
		var now *After
		if x := w.state.Repos[repo]; x != nil && r.Settled != nil && x.NightRun == r.Settled.Of {
			now = x.After
		}
		w.state.mu.RUnlock()
		w.notify.settled(r, now)
	}
	w.state.mu.RLock()
	last, was := lastOf(w.state.Runs[repo], "main")
	now := ""
	if r := w.state.Repos[repo]; r != nil {
		now = r.Main
	}
	w.state.mu.RUnlock()
	if main != "" && main != now && last != nil && last.State == now {
		w.notify.main(*last, was)
	}
	return nil
}

// lastOf is the newest run of a kind, and how the one before it that said something had ended.
func lastOf(all []Run, mode string) (last *Run, was string) {
	for i, r := range all {
		if r.Mode != mode || r.State == "cancelled" {
			continue
		}
		if last == nil {
			last = &all[i]
		} else if r.State == "passed" || r.State == "failed" {
			return last, r.State
		}
	}
	return last, ""
}

// suites is what a repository's suites are, from the last run of each kind that ran all it has.
func (w *Watcher) suites(name string, all []Run) []Suite {
	whole := func(mode ...string) *Record {
		for _, r := range all {
			if r.Recorded && slices.Contains(mode, r.Mode) {
				if rec := w.store.Record(name, r.ID); rec != nil {
					return rec
				}
			}
		}
		return nil
	}
	out := []Suite{}
	if rec := whole("main", "nightly", "release"); rec != nil {
		out = suitesOf(rec)
	}
	if rec := whole("nightly"); rec != nil {
		for _, s := range suitesOf(rec) { // what runs only at night, and on which systems
			if at := slices.IndexFunc(out, func(x Suite) bool { return x.Name == s.Name }); at < 0 {
				out = append(out, s)
			} else {
				out[at].Systems = s.Systems
			}
		}
	}
	return out
}

// stillIs has a run that goes on keep what GitHub does not say of it. And one that has begun does not wait to begin:
// GitHub calls it queued again whenever none of its jobs has a machine at the moment.
func stillIs(r, was Run) Run {
	if was.Attempt != r.Attempt || !r.Ended.IsZero() {
		return r
	}
	r.Stopping, r.Adding = r.Stopping || was.Stopping, r.Adding || was.Adding
	if r.State == "queued" && was.State == "running" {
		r.State = "running"
	}
	return r
}

func runOf(repo, branch string, g ghRun) Run {
	r := Run{Repo: repo, ID: g.ID, Attempt: g.Attempt, Title: g.Title, Branch: g.Branch, Commit: g.Commit, Event: g.Event, Created: g.Created, Started: g.Started, URL: g.URL}
	switch {
	case strings.HasPrefix(g.Title, "One suite, ") || strings.HasPrefix(g.Title, checkTitle) || strings.HasPrefix(g.Branch, "standards/run-"):
		r.Mode = "one"
	case g.Event == "pull_request":
		r.Mode = "pr"
	case g.Event == "schedule" || g.Event == "workflow_dispatch" && g.Title == "Nightly":
		r.Mode = "nightly"
	case g.Event == "workflow_dispatch" && strings.HasPrefix(g.Title, "Release ("): // (templates/ci.yml, run-name)
		r.Mode = "release"
	case g.Event == "push" && g.Branch != branch:
		r.Mode = "release" // a tag: only the default branch and tags are pushed to
	default:
		r.Mode = "main"
	}
	// GitHub calls a run that nobody pushed for by its workflow's name, which says nothing in a list.
	if name := map[string]string{"nightly": "Nightly", "main": "Everything, started by hand", "one": "One suite"}[r.Mode]; g.Title == "CI" && g.Event != "push" && name != "" {
		r.Title = name
	}
	if len(g.Pulls) > 0 {
		r.Pull = g.Pulls[0].Number
	}
	r.State, r.Held = stateOf(g.Status, g.Conclusion), g.Status == "pending"
	if g.Status == "completed" {
		r.Ended = g.Updated
	}
	return r
}

// tie says of a repository's runs which pull request each is of, and what became of that one: GitHub names it only while
// it is open. Call it with the state locked, on a list nobody else holds.
func (w *Watcher) tie(repo string) {
	byNumber, byCommit, byBranch := map[int]*Pull{}, map[string]*Pull{}, map[string][]*Pull{}
	for _, some := range []map[string]*Pull{w.state.Pulls, w.state.Past} {
		for _, p := range some {
			if p.Repo == repo {
				byNumber[p.Number], byBranch[p.Branch] = p, append(byBranch[p.Branch], p)
				if was := byCommit[p.Commit]; was == nil || was.Number < p.Number {
					byCommit[p.Commit] = p
				}
			}
		}
	}
	for i := range w.state.Runs[repo] {
		r := &w.state.Runs[repo][i]
		if r.Mode != "pr" {
			continue
		}
		if r.Pull == 0 {
			of := byCommit[r.Commit]
			if of == nil { // a commit before the last: of the pull request from that branch which there was then
				for _, p := range byBranch[r.Branch] {
					if !p.Created.After(r.Created) && (of == nil || of.Number < p.Number) {
						of = p
					}
				}
			}
			if of == nil {
				continue
			}
			r.Pull = of.Number
		}
		r.PullIs = ""
		if p := byNumber[r.Pull]; p != nil && p.State != "open" {
			r.PullIs = p.State
		}
	}
}

// stateOf puts GitHub's two words into one.
func stateOf(status, conclusion string) string {
	if status != "completed" {
		if status == "in_progress" {
			return "running"
		}
		return "queued"
	}
	switch conclusion {
	case "success", "neutral":
		return "passed"
	case "skipped":
		return "skipped"
	case "cancelled", "stale":
		return "cancelled"
	}
	return "failed"
}

func withRecord(r, was Run) Run {
	state := r.State
	r.Recorded, r.Tests, r.Failed, r.Flaky, r.Minutes, r.Incidents, r.FirstFail, r.State = true, was.Tests, was.Failed, was.Flaky, was.Minutes, was.Incidents, was.FirstFail, was.State
	r.Mode, r.Sums, r.Again, r.Checks, r.Settled, r.Ours = was.Mode, was.Sums, was.Again, was.Checks, was.Settled, was.Ours
	if state == "running" || state == "queued" {
		r.State = state
	}
	return r
}

// record fetches what standards left for the run and puts its numbers on it. A run whose
// record has gone stays as GitHub has it.
func (w *Watcher) record(ctx context.Context, r Run) Run {
	rec := w.store.Record(r.Repo, r.ID)
	if rec == nil || r.Attempt > 1 {
		type artifact struct {
			ID      int64     `json:"id"`
			Expired bool      `json:"expired"`
			Created time.Time `json:"created_at"`
		}
		var got struct {
			Artifacts []artifact `json:"artifacts"`
		}
		if err := w.gh.Get(ctx, "repos/"+r.Repo+"/actions/runs/"+itoa(r.ID)+"/artifacts?name=standards-record", &got); err != nil {
			return r
		}
		// Each attempt leaves a record of its own, and GitHub keeps them all. An earlier one says nothing of
		// how the run stands now.
		slices.SortFunc(got.Artifacts, func(a, b artifact) int { return b.Created.Compare(a.Created) })
		for _, a := range got.Artifacts {
			if a.Expired {
				continue
			}
			if r.Attempt > 1 && a.Created.Before(r.Started) {
				rec = nil
				break
			}
			files, err := w.gh.Artifact(ctx, r.Repo, a.ID)
			if err != nil {
				slog.Warn("a run's record could not be read", "run", r.URL, "error", err)
				return r
			}
			var next Record
			if json.Unmarshal(files["record.json"], &next) == nil && next.Outcome != "" {
				if err := w.store.keepRecord(r.Repo, r.ID, files["record.json"]); err != nil {
					slog.Error("a record could not be kept", "error", err)
				}
				rec = &next
			}
			break
		}
	}
	if rec == nil {
		return r
	}
	r.Recorded, r.Tests, r.Failed, r.Flaky, r.Minutes, r.Incidents = true, 0, 0, 0, 0, nil
	r.Sums = &Sums{Again: map[string]int{}, Suites: map[string]float64{}, Tiers: map[int]float64{}}
	for _, j := range rec.Jobs {
		r.Minutes += j.Seconds / 60
		r.Sums.Queue = max(r.Sums.Queue, j.Queue)
		r.Sums.Hits += j.Hits
		r.Sums.Misses += j.Misses
		r.Sums.Suites[j.Suite] += j.Seconds / 60
		if j.EndedAt > 0 {
			r.Sums.Tiers[j.Tier] = max(r.Sums.Tiers[j.Tier], j.EndedAt/60)
		}
		for _, t := range j.Tests {
			r.Tests++
			switch t.Verdict {
			case "failed", "timed-out":
				r.Failed++
			case "flaky":
				r.Flaky++
			}
		}
		for _, s := range j.Steps {
			if !s.OK || s.Tries > 1 {
				r.Sums.Again[s.Name]++
			}
			if !s.OK {
				r.Incidents = append(r.Incidents, s.Name)
			}
		}
	}
	if rec.Mode != "" { // a nightly started by hand looks like main to GitHub
		r.Mode = rec.Mode
	}
	r.Settled = rec.Night
	switch {
	case r.Mode == "nightly" && rec.Outcome == "failed" && r.Settled == nil: // one that nothing was merged after yet
		r.Settled = &Settled{Of: r.ID, Left: failedUnits(rec), Fixed: []Proof{}, Gone: []string{}}
	case r.checksNight() && r.Settled != nil:
		r.Checks = r.Settled.Of
	}
	if r.Mode == "pr" && rec.Outcome == "failed" {
		r.FirstFail = w.firstFailure(ctx, r)
	}
	switch rec.Outcome {
	case "failed":
		r.State = "failed"
	case "pending":
		r.State = "standards"
	case "passed": // as GitHub has it, for a release can stop after its checks; but not for a job that only was lost
		if r.State == "failed" && w.onlyLost(ctx, r) {
			r.State = "passed"
		}
	}
	return r
}

// onlyLost says whether nothing in a run failed that GitHub calls failed: a job it lost, or never found a machine
// for, was tried again on another and passed there, which GitHub does not count.
func (w *Watcher) onlyLost(ctx context.Context, r Run) bool {
	jobs, err := w.jobs(ctx, r.Repo, r.ID)
	return err == nil && len(jobs) > 0 && !slices.ContainsFunc(jobs, func(j Job) bool { return j.State == "failed" })
}

// began is when what a run shows began: one that was started again is timed from then on, not from its first
// attempt, which may have been days ago.
func (r Run) began() time.Time {
	if r.Attempt > 1 && !r.Started.IsZero() {
		return r.Started
	}
	return r.Created
}

func (r Run) took() time.Duration { return r.Ended.Sub(r.began()) }

// firstFailure is how many minutes it took until the first job said that something failed.
func (w *Watcher) firstFailure(ctx context.Context, r Run) float64 {
	jobs, err := w.jobs(ctx, r.Repo, r.ID)
	if err != nil {
		return 0
	}
	var first time.Time
	for _, j := range jobs {
		if j.State == "failed" && !strings.HasSuffix(j.Name, "/ required") && (first.IsZero() || j.Ended.Before(first)) {
			first = j.Ended
		}
	}
	if first.IsZero() {
		return 0
	}
	return first.Sub(r.began()).Minutes()
}

type ghJob struct {
	ID         int64      `json:"id"`
	Run        int64      `json:"run_id"`
	Attempt    int        `json:"run_attempt"`
	Name       string     `json:"name"`
	Status     string     `json:"status"`
	Conclusion string     `json:"conclusion"`
	Created    time.Time  `json:"created_at"`
	Started    *time.Time `json:"started_at"`
	Ended      *time.Time `json:"completed_at"`
	Runner     string     `json:"runner_name"`
	Group      string     `json:"runner_group_name"`
	Labels     []string   `json:"labels"`
	Branch     string     `json:"head_branch"`
	URL        string     `json:"html_url"`
}

// further says whether j is the same job later on than k.
func (j ghJob) further(k ghJob) bool {
	at := func(status string) int { return slices.Index([]string{"in_progress", "completed"}, status) }
	return at(j.Status) > at(k.Status)
}

// jobsOnce is the jobs of a run. Nothing changes in those of one that is over, and GitHub takes seconds for a run that
// was started again often, so they are asked for once. (Just after its end GitHub may not have the last of them yet.)
func (w *Watcher) jobsOnce(ctx context.Context, r Run) ([]Job, error) {
	key := runKey(r.Repo, r.ID) + "/" + itoa(int64(r.Attempt))
	if had, ok := w.over.Load(key); ok {
		return slices.Clone(had.([]Job)), nil
	}
	jobs, err := w.jobs(ctx, r.Repo, r.ID)
	if err == nil && !r.Ended.IsZero() && time.Since(r.Ended) > 5*time.Minute {
		w.over.Store(key, slices.Clone(jobs))
	}
	return jobs, err
}

func (w *Watcher) jobs(ctx context.Context, repo string, run int64) ([]Job, error) {
	got, err := Pages[ghJob](ctx, w.gh, "repos/"+repo+"/actions/runs/"+itoa(run)+"/jobs", "jobs", 500)
	if err != nil {
		return nil, err
	}
	w.state.mu.RLock()
	seen := maps.Clone(w.jobsSeen[runKey(repo, run)])
	w.state.mu.RUnlock()
	attempt := 0
	for i, g := range got {
		if s, there := seen[g.ID]; there && s.further(g) {
			got[i] = s
		}
		delete(seen, g.ID)
		attempt = max(attempt, g.Attempt)
	}
	for _, id := range slices.Sorted(maps.Keys(seen)) {
		if seen[id].Attempt >= attempt { // (one of an attempt before this is over)
			got = append(got, seen[id])
		}
	}
	out := []Job{}
	for _, g := range got {
		j := Job{ID: g.ID, Name: g.Name, State: stateOf(g.Status, g.Conclusion), Queued: g.Created, URL: g.URL}
		if j.State == "skipped" {
			continue
		}
		if g.Ended != nil {
			j.Ended = *g.Ended
		}
		// GitHub gives a job that never got a machine the time it was made as its start.
		never := g.Runner == "" && (j.State == "cancelled" || j.State == "failed")
		if never && !j.Ended.After(j.Queued) {
			continue // and lists what a cancelled run had not come to yet, under names nobody has filled in
		}
		if g.Started != nil && j.State != "queued" && !never {
			j.Started = *g.Started
		}
		if g.Group != "" && g.Group != "GitHub Actions" {
			j.Runner = g.Runner
		}
		out = append(out, j)
	}
	return out, nil
}

// A job's id is its suite's, with the system it is for, or a number where a suite is split.
var onSystem = regexp.MustCompile(`^(ubuntu|debian|fedora|rocky|arch|opensuse)`)

func suitesOf(rec *Record) []Suite {
	by := map[string]*Suite{}
	order := []string{}
	for _, j := range rec.Jobs {
		s := by[j.Suite]
		if s == nil {
			s = &Suite{Name: j.Suite, Tier: j.Tier}
			by[j.Suite] = s
			order = append(order, j.Suite)
		}
		s.Seconds += j.Seconds
		if system, ok := strings.CutPrefix(j.ID, j.Suite+"-"); ok && onSystem.MatchString(system) {
			s.Systems = append(s.Systems, system)
		}
		for _, t := range j.Tests {
			if t.Verdict != "skipped" {
				s.Tests++
			}
		}
	}
	out := []Suite{}
	for _, n := range order {
		out = append(out, *by[n])
	}
	return out
}

type ghPull struct {
	Number    int        `json:"number"`
	Title     string     `json:"title"`
	Body      string     `json:"body"`
	State     string     `json:"state"`
	Draft     bool       `json:"draft"`
	Merged    bool       `json:"merged"`
	MergedAt  *time.Time `json:"merged_at"`
	Ended     *time.Time `json:"closed_at"`
	Created   time.Time  `json:"created_at"`
	Updated   time.Time  `json:"updated_at"`
	URL       string     `json:"html_url"`
	Mergeable *bool      `json:"mergeable"`
	How       string     `json:"mergeable_state"`
	Added     int        `json:"additions"`
	Removed   int        `json:"deletions"`
	Files     int        `json:"changed_files"`
	User      struct {
		Login string `json:"login"`
		Type  string `json:"type"`
	} `json:"user"`
	Head struct {
		Ref string `json:"ref"`
		SHA string `json:"sha"`
	} `json:"head"`
	Base struct {
		Ref string `json:"ref"`
		SHA string `json:"sha"`
	} `json:"base"`
}

// pulls reads the open pull requests of a repository: all of them, or those that changed or are not settled.
func (w *Watcher) pulls(ctx context.Context, repo string, all bool) error {
	asked := time.Now()
	open, err := Pages[ghPull](ctx, w.gh, "repos/"+repo+"/pulls?state=open", "", 200)
	if err != nil {
		return err
	}
	now, todo := map[string]bool{}, []func() error{}
	w.state.mu.RLock()
	for _, g := range open {
		key := pullKey(repo, g.Number)
		now[key] = true
		p := w.state.Pulls[key]
		if all || p == nil || p.Commit != g.Head.SHA || !p.Updated.Equal(g.Updated) || p.Draft != g.Draft ||
			p.CI == "running" || p.Merge == "checking" || p.CI == "none" && time.Since(p.Updated) < 10*time.Minute {
			todo = append(todo, func() error { _, err := w.pull(ctx, repo, g.Number); return err })
		}
	}
	w.state.mu.RUnlock()
	for len(todo) > 0 {
		n := min(len(todo), atOnce)
		if err := together(todo[:n]...); err != nil {
			return err
		}
		todo = todo[n:]
	}
	gone := []string{}
	w.state.mu.Lock()
	for k, p := range w.state.Pulls {
		if p.Repo == repo && !now[k] && !w.late(k, asked) {
			delete(w.state.Pulls, k)
			w.touch(k) // whoever still holds it as it was must not put it back
			gone = append(gone, k)
		}
	}
	if r := w.state.Repos[repo]; r != nil {
		w.count(r)
	}
	w.state.mu.Unlock()
	w.show()
	if len(gone) > 0 {
		w.poke(repo + keyPast) // whether they were merged, and when
	}
	return nil
}

const pastMost = 5000 // of one repository

// past reads a repository's merged and closed pull requests: all of them once, and afterwards only as far
// back as something changed. GitHub cannot put them in the order they ended in, so they are kept here.
func (w *Watcher) past(ctx context.Context, repo string) error {
	asked := time.Now()
	w.state.mu.RLock()
	whole := w.state.Whole[repo]
	w.state.mu.RUnlock()
	all := []*Pull{}
	for page, more := 1, true; more && len(all) < pastMost; page++ {
		var some []ghPull
		if err := w.gh.Get(ctx, "repos/"+repo+"/pulls?state=closed&sort=updated&direction=desc&per_page=100&page="+itoa(int64(page)), &some); err != nil {
			return err // nothing is taken of a part: the next time would stop at it
		}
		more = len(some) == 100
		w.state.mu.RLock()
		for _, g := range some {
			p := ended(pullOf(repo, g))
			if whole && reflect.DeepEqual(w.state.Past[pullKey(repo, p.Number)], p) {
				more = false // from here on back it is as it was
			}
			all = append(all, p)
		}
		w.state.mu.RUnlock()
	}
	changed := false
	w.state.mu.Lock()
	for _, p := range all {
		key := pullKey(repo, p.Number)
		if !w.late(key, asked) && !reflect.DeepEqual(w.state.Past[key], p) {
			w.state.Past[key], changed = p, true
		}
	}
	w.state.Whole[repo] = true
	if changed {
		w.state.Runs[repo] = slices.Clone(w.state.Runs[repo])
		w.tie(repo)
	}
	w.state.mu.Unlock()
	if changed {
		w.dirty.Store(true)
		w.show()
	}
	return nil
}

// ended is what is kept of a pull request that is not open any more.
func ended(p *Pull) *Pull {
	return &Pull{Repo: p.Repo, Number: p.Number, Title: p.Title, Author: p.Author, Bot: p.Bot, State: p.State, Branch: p.Branch, Base: p.Base,
		Commit: p.Commit, Created: p.Created, Updated: p.Updated, Ended: p.Ended, URL: p.URL}
}

type ghCheck struct {
	ID         int64     `json:"id"`
	Name       string    `json:"name"`
	Status     string    `json:"status"`
	Conclusion string    `json:"conclusion"`
	URL        string    `json:"html_url"`
	Ended      time.Time `json:"completed_at"`
	App        struct {
		ID   int64  `json:"id"`
		Slug string `json:"slug"`
	} `json:"app"`
}

// others is whether a check of the gate's name is another App's: of the one the dashboard had before, above all. The
// rules ask for the one it has now, so such a check says nothing.
func (w *Watcher) others(g ghCheck) bool {
	own := w.ownApp()
	return (g.Name == gateCheck || g.Name == reviewCheck) && own != 0 && g.App.ID != 0 && g.App.ID != own
}

func (w *Watcher) ownApp() int64 {
	if v, err := w.store.Settings(); err == nil && v.App != nil {
		return v.App.ID
	}
	return 0
}

func checkOf(g ghCheck) Check {
	return Check{g.ID, g.Name, stateOf(g.Status, g.Conclusion), g.URL, g.Ended}
}

func pullOf(repo string, g ghPull) *Pull {
	p := &Pull{Repo: repo, Number: g.Number, Title: g.Title, Author: g.User.Login, Bot: g.User.Type == "Bot", Draft: g.Draft, State: g.State,
		Branch: g.Head.Ref, Base: g.Base.Ref, Commit: g.Head.SHA, Created: g.Created, Updated: g.Updated, Added: g.Added, Removed: g.Removed,
		Files: g.Files, URL: g.URL, CI: "none", Review: "none", How: g.How}
	if g.Merged || g.MergedAt != nil { // (a list has only the time)
		p.State = "merged"
	}
	if g.Ended != nil && p.State != "open" {
		p.Ended = *g.Ended
	}
	return p
}

// pull reads one pull request with its checks. Where its last commit is known all of it is asked for at
// once, and only a commit that turns out to be another is asked about again.
func (w *Watcher) pull(ctx context.Context, repo string, number int) (*Pull, error) {
	asked := time.Now()
	w.state.mu.RLock()
	commit := ""
	if p := w.state.Pulls[pullKey(repo, number)]; p != nil {
		commit = p.Commit
	}
	w.state.mu.RUnlock()
	var g ghPull
	var checks []Check
	var said *Review
	head := func() error { return w.gh.Get(ctx, "repos/"+repo+"/pulls/"+itoa(int64(number)), &g) }
	rest := func(commit string) func() error {
		return func() error {
			return together(func() (err error) { checks, err = w.checks(ctx, repo, commit); return err },
				func() (err error) { said, err = w.reviewed(ctx, repo, number); return err })
		}
	}
	if commit != "" {
		if err := together(head, rest(commit)); err != nil {
			return nil, err
		}
	} else if err := head(); err != nil {
		return nil, err
	}
	if g.Head.SHA != commit {
		if err := rest(g.Head.SHA)(); err != nil {
			return nil, err
		}
	}
	p := pullOf(repo, g)
	p.Checks = checks
	var err error
	if p.Review, p.Findings, err = w.weigh(ctx, p, said); err != nil {
		return nil, err
	}
	now := w.put(p, asked)
	go func() {
		ctx, done := context.WithTimeout(context.Background(), time.Minute)
		defer done()
		w.sayReview(ctx, p)
	}()
	return now, nil
}

func (w *Watcher) checks(ctx context.Context, repo, commit string) ([]Check, error) {
	all, err := Pages[ghCheck](ctx, w.gh, "repos/"+repo+"/commits/"+commit+"/check-runs", "check_runs", 500)
	if err != nil {
		return nil, err
	}
	var out []Check
	for _, g := range all {
		if c := checkOf(g); c.State != "skipped" && !w.others(g) {
			out = append(out, c)
		}
	}
	return out, nil
}

// ready is told once for each commit of a pull request that becomes ready: Dependabot's small updates merge
// by themselves where the owner chose that (patches.go), and for the rest the owner hears of it.
func (w *Watcher) ready(p *Pull) {
	if !w.mergeSmall(p) {
		w.notify.ready(p)
	}
}

// ci is the state of the pull request's gate. A gate that is red though nothing of the change failed is
// standards'.
func (w *Watcher) ci(repo string, p *Pull) string {
	gate, any := "", false
	for _, c := range p.Checks {
		if c.Name == reviewCheck { // (it is no part of CI)
			continue
		}
		if any = true; c.Name == gateCheck {
			continue
		}
		if strings.HasSuffix(c.Name, "/ required") {
			gate = c.State
		}
	}
	switch {
	case gate == "passed", gate != "failed" && p.says() == "success": // (the job may still wait for a machine)
		return "passed"
	case gate == "failed":
		w.state.mu.RLock()
		defer w.state.mu.RUnlock()
		for _, r := range w.state.Runs[repo] {
			if r.Commit == p.Commit && r.State == "standards" {
				return "standards"
			}
		}
		return "failed"
	case any:
		for _, c := range p.Checks {
			if c.State == "failed" {
				return "failed" // the run goes on, and it is known already
			}
		}
		return "running"
	}
	return "none"
}

// mergeWord says in one word whether it can merge. `checking` is while GitHub works it out, which it does
// anew after each push to the base.
func mergeWord(p *Pull) string {
	switch {
	case p.State != "open":
		return p.State
	case p.Draft:
		return "draft"
	case p.How == "dirty":
		return "conflicts"
	case p.CI == "failed":
		return "failing"
	case p.CI == "standards":
		return "standards"
	case p.How == "behind":
		return "behind"
	case p.CI == "running": // (a private repository on GitHub's Free plan has no rule that says to wait for it)
		return "waiting"
	case p.CI == "passed" && p.Review == "due":
		return "review"
	case p.CI == "passed" && p.Review == "open":
		return "finding"
	case p.How == "clean" || p.How == "unstable" || p.How == "has_hooks":
		return "ready"
	case p.CI == "passed" && (p.How == "" || p.How == "unknown" || slices.ContainsFunc(p.Checks, func(c Check) bool { return c.Name == reviewCheck && c.State == "running" })):
		return "checking"
	}
	return "waiting"
}
