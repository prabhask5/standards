package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"log/slog"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

const (
	keptRuns  = 400             // of each repository, in memory and on the disk
	fullEvery = 5 * time.Minute // everything is read again, whatever the webhooks said
	keptDays  = 90
)

// State is what the dashboard knows of GitHub. It is read whole every few minutes, and at once where a
// webhook says that something changed, so a webhook that is lost costs minutes and nothing else.
type State struct {
	mu     sync.RWMutex
	Repos  map[string]*Repo `json:"repos"`
	Pulls  map[string]*Pull `json:"pulls"` // "owner/name#7"
	Runs   map[string][]Run `json:"runs"`  // newest first
	Synced time.Time        `json:"synced"`
}

func newState() *State {
	return &State{Repos: map[string]*Repo{}, Pulls: map[string]*Pull{}, Runs: map[string][]Run{}}
}

func pullKey(repo string, n int) string { return fmt.Sprintf("%s#%d", repo, n) }

// Watcher keeps the state current and tells who listens.
type Watcher struct {
	gh       *GitHub
	store    *Store
	state    *State
	hub      *Hub
	notify   *Notifier
	standard string // the standards repository, owner/name
	wake     chan string
	first    []ReadRepo // while all of it is read for the first time; guarded by state.mu
}

// ReadRepo is one repository of the first round, and whether it has been read.
type ReadRepo struct {
	Name string `json:"name"`
	Read bool   `json:"read"`
}

func (w *Watcher) run(ctx context.Context) {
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
		case what := <-w.wake:
			// Events come in bursts: what else is waiting is taken with it, each thing once.
			todo := map[string]bool{what: true}
			time.Sleep(300 * time.Millisecond)
			for more := true; more; {
				select {
				case x := <-w.wake:
					todo[x] = true
				default:
					more = false
				}
			}
			for x := range todo {
				w.one(ctx, x)
			}
			w.keep()
		}
	}
}

// poke asks for one thing to be read again: "*", "owner/name", or "owner/name#7".
func (w *Watcher) poke(what string) {
	select {
	case w.wake <- what:
	default: // the queue is full: the next full round has it
	}
}

func (w *Watcher) one(ctx context.Context, what string) {
	if what == "*" {
		w.everything(ctx)
		return
	}
	repo, number, isPull := strings.Cut(what, "#")
	var err error
	if isPull {
		var n int
		_, _ = fmt.Sscan(number, &n)
		_, err = w.pull(ctx, repo, n)
	} else {
		err = w.repo(ctx, repo)
	}
	if err != nil {
		slog.Warn("GitHub could not be read", "what", what, "error", err)
	}
}

// everything reads all of it, and says whether GitHub answered.
func (w *Watcher) everything(ctx context.Context) bool {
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
	good := true
	w.begin(repos)
	for i, r := range repos {
		names[r] = true
		if err := w.repo(ctx, r); err != nil {
			good = false
			slog.Warn("a repository could not be read", "repository", r, "error", err)
		}
		w.passed(i)
	}
	w.state.mu.Lock()
	w.first = nil
	for r := range w.state.Repos {
		if !names[r] {
			delete(w.state.Repos, r)
			delete(w.state.Runs, r)
		}
	}
	for k, p := range w.state.Pulls {
		if !names[p.Repo] {
			delete(w.state.Pulls, k)
		}
	}
	if good || len(repos) > 0 {
		w.state.Synced = time.Now()
	}
	w.state.mu.Unlock()
	w.keep()
	w.store.forget(time.Now().AddDate(0, 0, -keptDays))
	w.hub.tell("all")
	return good
}

// begin and passed say how far the first round is, which reads the runs of three months and takes a
// minute or two. Later rounds are not told of: what was read before is on the page meanwhile.
func (w *Watcher) begin(repos []string) {
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	if !w.state.Synced.IsZero() {
		return
	}
	w.first = make([]ReadRepo, len(repos))
	for i, r := range repos {
		w.first[i].Name = r
	}
	w.hub.tell("first")
}

func (w *Watcher) passed(i int) {
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	if w.first != nil {
		w.first[i].Read = true
		w.hub.tell("first")
	}
}

func (w *Watcher) keep() {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	if err := w.store.save("cache.json", w.state); err != nil {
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
	names := []string{}
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	for _, r := range all {
		if r.Fork || r.Archived {
			continue
		}
		names = append(names, r.Full)
		have := w.state.Repos[r.Full]
		if have == nil {
			have = &Repo{Name: r.Full, Issues: []Issue{}, Suites: []Suite{}}
			w.state.Repos[r.Full] = have
		}
		have.Private, have.Default, have.Pushed = r.Private, r.Default, r.Pushed
	}
	slices.Sort(names)
	return names, nil
}

// repo reads one repository: its runs, open pull requests, release and issues.
func (w *Watcher) repo(ctx context.Context, name string) error {
	w.state.mu.RLock()
	known := w.state.Repos[name]
	branch := "main"
	if known != nil && known.Default != "" {
		branch = known.Default
	}
	w.state.mu.RUnlock()
	next := Repo{Name: name, Issues: []Issue{}, Suites: []Suite{}, Pipeline: "none"}

	var file struct {
		Content string `json:"content"`
	}
	if err := w.gh.Get(ctx, "repos/"+name+"/contents/.github/workflows/ci.yml", &file); err == nil {
		text, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(file.Content, "\n", ""))
		if m := calls.FindStringSubmatch(string(text)); m != nil && w.standard == "" {
			w.standard = m[1] // whose standards these repositories run
		}
		if strings.Contains(string(text), "/workflows/standards.yml") {
			next.Pipeline = "standards"
		}
	} else if !missing(err) {
		return err
	}
	if next.Pipeline == "standards" {
		var ci struct {
			Content string `json:"content"`
		}
		if w.gh.Get(ctx, "repos/"+name+"/contents/tests/ci.toml", &ci) == nil {
			text, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(ci.Content, "\n", ""))
			next.Releases = regexp.MustCompile(`(?m)^\[release\]`).Match(text)
		}
	}

	runs, err := w.runs(ctx, name, branch)
	if err != nil {
		return err
	}
	for _, r := range runs {
		if r.Mode == "main" && next.Main == "" && r.State != "cancelled" {
			next.Main, next.MainRun = r.State, r.ID
		}
		if r.Mode == "nightly" && next.Nightly == "" && r.State != "cancelled" {
			next.Nightly, next.NightRun = r.State, r.ID
		}
	}
	whole := func(mode ...string) *Record { // the last run of a kind that ran everything it has
		for _, r := range runs {
			if r.Recorded && slices.Contains(mode, r.Mode) {
				if rec := w.store.Record(name, r.ID); rec != nil {
					return rec
				}
			}
		}
		return nil
	}
	if rec := whole("main", "nightly", "release"); rec != nil {
		next.Suites = suitesOf(rec)
	}
	if rec := whole("nightly"); rec != nil {
		for _, s := range suitesOf(rec) { // what runs only at night, and on which systems
			if at := slices.IndexFunc(next.Suites, func(x Suite) bool { return x.Name == s.Name }); at < 0 {
				next.Suites = append(next.Suites, s)
			} else {
				next.Suites[at].Systems = s.Systems
			}
		}
	}
	next.Standard = []Asked{}
	var kept struct {
		Value string `json:"value"`
	}
	if w.gh.Get(ctx, "repos/"+name+"/actions/variables/STANDARD_CHECKLIST", &kept) == nil {
		_ = json.Unmarshal([]byte(kept.Value), &next.Standard)
	}

	if err := w.pulls(ctx, name); err != nil {
		return err
	}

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

	issues, err := Pages[struct {
		Number  int       `json:"number"`
		Title   string    `json:"title"`
		Body    string    `json:"body"`
		URL     string    `json:"html_url"`
		Created time.Time `json:"created_at"`
		Pull    *struct{} `json:"pull_request"`
	}](ctx, w.gh, "repos/"+name+"/issues?state=open", "", 300)
	if err != nil && !missing(err) {
		return err
	}
	for _, i := range issues {
		if i.Pull == nil && (strings.HasPrefix(i.Body, "<!-- standards:") || i.Title == "Repository standards") {
			next.Issues = append(next.Issues, Issue{name, i.Number, i.Title, i.URL, i.Created})
		}
	}

	w.state.mu.Lock()
	if have := w.state.Repos[name]; have != nil {
		next.Private, next.Default, next.Pushed = have.Private, have.Default, have.Pushed
		was := have.Main
		*have = next
		for _, p := range w.state.Pulls {
			if p.Repo == name && p.State == "open" {
				have.OpenPulls++
			}
		}
		if was != "" && was != next.Main {
			defer w.notify.main(name, next.Main, next.MainRun)
		}
	}
	w.state.mu.Unlock()
	w.hub.tell("repo:" + name)
	return nil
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

func (w *Watcher) runs(ctx context.Context, repo, branch string) ([]Run, error) {
	var got struct {
		Runs []ghRun `json:"workflow_runs"`
	}
	if err := w.gh.Get(ctx, "repos/"+repo+"/actions/workflows/ci.yml/runs?per_page=60", &got); err != nil {
		if missing(err) {
			return nil, nil
		}
		return nil, err
	}
	w.state.mu.RLock()
	before := map[int64]Run{}
	for _, r := range w.state.Runs[repo] {
		before[r.ID] = r
	}
	w.state.mu.RUnlock()
	fresh := []Run{}
	for _, g := range got.Runs {
		if strings.HasPrefix(g.Branch, "standards/run-canary-") {
			continue // a new version of standards is tried: nothing of the repository's
		}
		r := runOf(repo, branch, g)
		was, known := before[r.ID]
		if known && was.Attempt == r.Attempt && was.Recorded {
			r = withRecord(r, was)
		} else if !r.Ended.IsZero() && r.State != "cancelled" && time.Since(r.Ended) < keptDays*24*time.Hour {
			r = w.record(ctx, r)
		}
		if known && was.Attempt == r.Attempt && was.State != r.State || !known && len(before) > 0 {
			w.hub.tell(fmt.Sprintf("run:%s/%d", repo, r.ID))
			if !r.Ended.IsZero() {
				w.notify.run(r)
			}
		}
		fresh = append(fresh, r)
		delete(before, r.ID)
	}
	for _, r := range before {
		fresh = append(fresh, r)
	}
	slices.SortFunc(fresh, func(a, b Run) int { return b.Created.Compare(a.Created) })
	fresh = fresh[:min(len(fresh), keptRuns)]
	w.state.mu.Lock()
	w.state.Runs[repo] = fresh
	w.state.mu.Unlock()
	return fresh, nil
}

func runOf(repo, branch string, g ghRun) Run {
	r := Run{Repo: repo, ID: g.ID, Attempt: g.Attempt, Title: g.Title, Branch: g.Branch, Commit: g.Commit, Event: g.Event, Created: g.Created, Started: g.Started, URL: g.URL}
	switch {
	case strings.HasPrefix(g.Title, "One suite, ") || strings.HasPrefix(g.Branch, "standards/run-"):
		r.Mode = "one"
	case g.Event == "pull_request":
		r.Mode = "pr"
	case g.Event == "schedule":
		r.Mode = "nightly"
	case g.Event == "push" && g.Branch != branch:
		r.Mode = "release" // a tag: only the default branch and tags are pushed to
	default:
		r.Mode = "main"
	}
	if len(g.Pulls) > 0 {
		r.Pull = g.Pulls[0].Number
	}
	r.State = stateOf(g.Status, g.Conclusion)
	if g.Status == "completed" {
		r.Ended = g.Updated
	}
	return r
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
	r.Mode, r.Sums = was.Mode, was.Sums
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
		var got struct {
			Artifacts []struct {
				ID      int64  `json:"id"`
				Name    string `json:"name"`
				Expired bool   `json:"expired"`
			} `json:"artifacts"`
		}
		if err := w.gh.Get(ctx, "repos/"+r.Repo+"/actions/runs/"+itoa(r.ID)+"/artifacts?name=standards-record", &got); err != nil {
			return r
		}
		for _, a := range got.Artifacts {
			if a.Expired {
				continue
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
	if r.Mode == "pr" && rec.Outcome == "failed" {
		r.FirstFail = w.firstFailure(ctx, r)
	}
	switch rec.Outcome {
	case "failed":
		r.State = "failed"
	case "pending": // (one that passed is as GitHub has it: a release can stop after its checks)
		r.State = "standards"
	}
	return r
}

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
	return first.Sub(r.Created).Minutes()
}

func (w *Watcher) jobs(ctx context.Context, repo string, run int64) ([]Job, error) {
	got, err := Pages[struct {
		ID         int64      `json:"id"`
		Name       string     `json:"name"`
		Status     string     `json:"status"`
		Conclusion string     `json:"conclusion"`
		Created    time.Time  `json:"created_at"`
		Started    *time.Time `json:"started_at"`
		Ended      *time.Time `json:"completed_at"`
		Runner     string     `json:"runner_name"`
		Group      string     `json:"runner_group_name"`
		URL        string     `json:"html_url"`
	}](ctx, w.gh, "repos/"+repo+"/actions/runs/"+itoa(run)+"/jobs", "jobs", 500)
	if err != nil {
		return nil, err
	}
	out := []Job{}
	for _, g := range got {
		j := Job{ID: g.ID, Name: g.Name, State: stateOf(g.Status, g.Conclusion), Queued: g.Created, URL: g.URL}
		if j.State == "skipped" {
			continue
		}
		if g.Started != nil && j.State != "queued" {
			j.Started = *g.Started
		}
		if g.Ended != nil {
			j.Ended = *g.Ended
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
	MergeCommit string `json:"merge_commit_sha"`
}

func (w *Watcher) pulls(ctx context.Context, repo string) error {
	open, err := Pages[ghPull](ctx, w.gh, "repos/"+repo+"/pulls?state=open", "", 200)
	if err != nil {
		return err
	}
	now := map[string]bool{}
	for _, p := range open {
		now[pullKey(repo, p.Number)] = true
		if _, err := w.pull(ctx, repo, p.Number); err != nil {
			return err
		}
	}
	w.state.mu.Lock()
	for k, p := range w.state.Pulls {
		if p.Repo == repo && !now[k] {
			delete(w.state.Pulls, k)
		}
	}
	w.state.mu.Unlock()
	return nil
}

type ghCheck struct {
	ID         int64     `json:"id"`
	Name       string    `json:"name"`
	Status     string    `json:"status"`
	Conclusion string    `json:"conclusion"`
	URL        string    `json:"html_url"`
	Ended      time.Time `json:"completed_at"`
	App        struct {
		Slug string `json:"slug"`
	} `json:"app"`
}

// pull reads one pull request with its checks, and says in one word whether it can merge.
func (w *Watcher) pull(ctx context.Context, repo string, number int) (*Pull, error) {
	var g ghPull
	if err := w.gh.Get(ctx, "repos/"+repo+"/pulls/"+itoa(int64(number)), &g); err != nil {
		return nil, err
	}
	p := &Pull{Repo: repo, Number: g.Number, Title: g.Title, Author: g.User.Login, Bot: g.User.Type == "Bot", Draft: g.Draft, State: g.State,
		Branch: g.Head.Ref, Base: g.Base.Ref, Commit: g.Head.SHA, Created: g.Created, Updated: g.Updated, Added: g.Added, Removed: g.Removed,
		Files: g.Files, URL: g.URL, CI: "none", Review: "none", MergeInto: g.MergeCommit}
	if g.Merged {
		p.State = "merged"
	}
	checks, err := Pages[ghCheck](ctx, w.gh, "repos/"+repo+"/commits/"+g.Head.SHA+"/check-runs", "check_runs", 500)
	if err != nil {
		return nil, err
	}
	for _, c := range checks {
		s := stateOf(c.Status, c.Conclusion)
		if s != "skipped" {
			p.Checks = append(p.Checks, Check{c.Name, s, c.URL, c.Ended})
		}
	}
	var said struct {
		Statuses []struct {
			Context string `json:"context"`
			State   string `json:"state"`
		} `json:"statuses"`
	}
	if err := w.gh.Get(ctx, "repos/"+repo+"/commits/"+g.Head.SHA+"/status", &said); err == nil {
		for _, s := range said.Statuses {
			if s.Context == "standards/review" {
				p.Review = map[string]string{"success": "reviewed"}[s.State]
				if p.Review == "" {
					p.Review = "due"
				}
			}
		}
	}
	p.CI = w.ci(repo, p)
	p.Merge = mergeWord(p, g.How)
	w.state.mu.Lock()
	was := w.state.Pulls[pullKey(repo, number)]
	if p.State == "open" {
		w.state.Pulls[pullKey(repo, number)] = p
	} else {
		delete(w.state.Pulls, pullKey(repo, number))
	}
	w.state.mu.Unlock()
	if was == nil || was.Merge != p.Merge || was.CI != p.CI || was.State != p.State || was.Review != p.Review || was.Commit != p.Commit {
		w.hub.tell("pull:" + pullKey(repo, number))
	}
	if was != nil && was.Merge != "ready" && p.Merge == "ready" && p.State == "open" {
		w.ready(ctx, p)
	}
	return p, nil
}

// ready is told once for each commit of a pull request that becomes ready: Dependabot's patch bumps merge
// by themselves where the owner chose that, and for the rest the owner hears of it.
func (w *Watcher) ready(ctx context.Context, p *Pull) {
	if v, err := w.store.Settings(); err == nil && v.AutoPatch && patchBump(p) {
		err := w.gh.Send(ctx, "PUT", pullPath(p)+"/merge", map[string]string{"merge_method": "squash", "sha": p.Commit}, nil)
		e := Entry{At: time.Now().UTC(), Action: "merge (patch bump, by itself)", Target: pullKey(p.Repo, p.Number)}
		if err != nil {
			e.Error = err.Error()
		}
		_ = w.store.audit(e)
		if err == nil {
			return
		}
	}
	w.notify.ready(p)
}

// ci is the state of the pull request's gate. A gate that is red though nothing of the change failed is
// standards'.
func (w *Watcher) ci(repo string, p *Pull) string {
	gate, any := "", false
	for _, c := range p.Checks {
		any = true
		if strings.HasSuffix(c.Name, "/ required") {
			gate = c.State
		}
	}
	switch {
	case gate == "passed":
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

func mergeWord(p *Pull, how string) string {
	switch {
	case p.State != "open":
		return p.State
	case p.Draft:
		return "draft"
	case how == "dirty":
		return "conflicts"
	case p.CI == "failed":
		return "failing"
	case p.CI == "standards":
		return "standards"
	case how == "behind":
		return "behind"
	case how == "clean" || how == "unstable" || how == "has_hooks":
		return "ready"
	}
	return "waiting"
}
