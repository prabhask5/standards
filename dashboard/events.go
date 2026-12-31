package main

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"slices"
	"strings"
	"time"
)

// What GitHub's webhooks say is taken as it is said: a webhook carries the thing that changed, so the pages
// have it before GitHub is asked anything. What a webhook does not carry (whether a pull request can merge
// now, a run's record) is asked for right after.

const ciFile = ".github/workflows/ci.yml"

// take is one webhook. It only touches memory, so GitHub is answered at once.
func (w *Watcher) take(kind string, body []byte) error {
	var e struct {
		Repository struct {
			Full string `json:"full_name"`
		} `json:"repository"`
		Pull  json.RawMessage `json:"pull_request"`
		Issue *struct {
			Number int       `json:"number"`
			Pull   *struct{} `json:"pull_request"`
		} `json:"issue"`
		Check *struct {
			ghCheck
			SHA string `json:"head_sha"`
		} `json:"check_run"`
		Job *ghJob `json:"workflow_job"`
		Run *ghRun `json:"workflow_run"`
		SHA string `json:"sha"` // of a status
		At  string `json:"context"`
		Is  string `json:"state"`
		Ref string `json:"ref"` // of a push
	}
	if err := json.Unmarshal(body, &e); err != nil {
		return err
	}
	w.taking.Lock() // one after the other: each builds on what the one before left
	defer w.taking.Unlock()
	w.state.mu.Lock()
	w.state.Heard = time.Now()
	w.deaf = ""
	defer w.show()
	known := w.state.Repos[e.Repository.Full]
	branch := "main"
	if known != nil && known.Default != "" {
		branch = known.Default
	}
	w.state.mu.Unlock()
	repo := e.Repository.Full
	switch {
	case kind == "installation" || kind == "installation_repositories" || kind == "repository":
		if kind == "installation" {
			w.gh.reconnect() // it may be allowed something new, which the token it has does not know
			w.hub.tell("github")
		}
		w.poke("*")
	case known == nil: // the first round has not come to it, or it is none of ours (a fork, an archive)
	case kind == "pull_request":
		var g ghPull
		if err := json.Unmarshal(e.Pull, &g); err != nil {
			return err
		}
		w.sawPull(repo, g)
		w.twice("pull:" + pullKey(repo, g.Number)) // whatever it was: its description is read when it is shown
		w.poke(pullKey(repo, g.Number))
	case len(e.Pull) > 0: // a review, a comment on a line
		var g struct {
			Number int `json:"number"`
		}
		_ = json.Unmarshal(e.Pull, &g)
		w.twice("pull:" + pullKey(repo, g.Number))
		w.poke(pullKey(repo, g.Number))
	case e.Issue != nil && e.Issue.Pull != nil:
		w.twice("pull:" + pullKey(repo, e.Issue.Number))
	case e.Run != nil:
		if strings.HasPrefix(e.Run.Path, ciFile) {
			w.sawRun(repo, branch, *e.Run)
		} else if e.Run.Path == ".github/workflows/reconcile.yml" && e.Run.Status == "completed" && repo == w.whose() {
			w.reconciled()
			go w.lookAtReconciler(context.Background())
		}
	case e.Job != nil:
		w.sawJob(repo, *e.Job)
	case e.Check != nil:
		w.sawCheck(repo, e.Check.SHA, e.Check.ghCheck)
	case kind == "status":
		if e.At == reviewContext {
			w.change(repo, e.SHA, func(p *Pull) { p.Review = reviewWord(e.Is) })
		}
	case kind == "push":
		if repo == w.whose() { // its main moved, or the tag every repository follows
			w.twice("standards")
		}
		if e.Ref == "refs/heads/"+branch {
			w.pushed(repo)
		}
	case kind == "release" || kind == "issues":
		w.poke(repo + keyAbout)
	case kind == "ping":
	default:
		w.poke(repo)
	}
	return nil
}

// sawPull is a pull request as a webhook has it: everything but its checks, and often not whether it can
// merge.
func (w *Watcher) sawPull(repo string, g ghPull) {
	p := pullOf(repo, g)
	w.state.mu.RLock()
	was := w.state.Pulls[pullKey(repo, g.Number)]
	w.state.mu.RUnlock()
	if was != nil {
		if g.Updated.Before(was.Updated) {
			return // webhooks do not always come in order
		}
		if was.Commit == p.Commit {
			p.Checks, p.Review = was.Checks, was.Review
			if p.How == "" || p.How == "unknown" {
				p.How = was.How
			}
		}
	}
	w.put(p, time.Now())
}

// change applies something to the open pull requests whose last commit it is about.
func (w *Watcher) change(repo, commit string, how func(*Pull)) {
	asked := time.Now()
	w.state.mu.RLock()
	those := []*Pull{}
	for _, p := range w.state.Pulls {
		if p.Repo == repo && p.Commit == commit {
			next := *p
			next.Checks = slices.Clone(p.Checks)
			those = append(those, &next)
		}
	}
	w.state.mu.RUnlock()
	for _, p := range those {
		how(p)
		w.put(p, asked)
	}
}

// judge says anew of a repository's pull requests whose failure theirs is, which the runs' records say.
func (w *Watcher) judge(repo string) {
	w.taking.Lock()
	defer w.taking.Unlock()
	w.state.mu.RLock()
	those := []string{}
	for _, p := range w.state.Pulls {
		if p.Repo == repo && (p.CI == "failed" || p.CI == "standards") {
			those = append(those, p.Commit)
		}
	}
	w.state.mu.RUnlock()
	for _, commit := range those {
		w.change(repo, commit, func(*Pull) {})
	}
}

// sawCheck puts one check on the pull requests it belongs to. Once the last one is there GitHub is asked
// whether it can merge, which no webhook says.
func (w *Watcher) sawCheck(repo, commit string, g ghCheck) {
	if w.others(g) {
		return
	}
	c := checkOf(g)
	w.change(repo, commit, func(p *Pull) {
		at := slices.IndexFunc(p.Checks, func(x Check) bool { return x.Name == c.Name })
		switch {
		case at < 0 && c.State != "skipped":
			p.Checks = append(p.Checks, c)
		case at < 0 || p.Checks[at].ID > c.ID || p.Checks[at].ID == c.ID && !p.Checks[at].Ended.IsZero() && c.Ended.IsZero():
			return // the run before's, or late
		case c.State == "skipped":
			p.Checks = slices.Delete(p.Checks, at, at+1)
		default:
			p.Checks[at] = c
		}
		if !c.Ended.IsZero() && (strings.HasSuffix(c.Name, "/ required") || w.ci(repo, p) != "running") {
			w.poke(pullKey(repo, p.Number))
		}
	})
}

// sawRun is a run as a webhook has it. One that failed is not said to have failed yet: whether it was the
// change or standards itself is in its record, which is read at once.
func (w *Watcher) sawRun(repo, branch string, g ghRun) {
	if w.apart(repo, g) {
		return
	}
	r := runOf(repo, branch, g)
	if r.State == "failed" {
		w.twice("run:" + runKey(repo, r.ID)) // its jobs have ended
		w.poke(repo + keyRuns)
		return
	}
	if w.putRun(r) && !r.Ended.IsZero() {
		w.poke(repo + keyRuns)
	}
}

// sawJob is a job as a webhook has it. It is kept: whoever reads the run now must not get what GitHub's answers
// still say of it.
func (w *Watcher) sawJob(repo string, j ghJob) {
	if strings.HasPrefix(j.Branch, canaries) || strings.HasPrefix(j.Name, "machine / ") {
		return // no page shows the run
	}
	key := runKey(repo, j.Run)
	w.state.mu.Lock()
	if w.jobsSeen[key] == nil {
		w.jobsSeen[key] = map[int64]ghJob{}
		if w.jobsOf = append(w.jobsOf, key); len(w.jobsOf) > 200 {
			delete(w.jobsSeen, w.jobsOf[0])
			w.jobsOf = w.jobsOf[1:]
		}
	}
	if had, there := w.jobsSeen[key][j.ID]; !there || j.further(had) {
		w.jobsSeen[key][j.ID] = j
		defer w.hub.tell("machines")
	}
	w.state.mu.Unlock()
	w.twice("run:" + key)
	for _, r := range w.runsOf(repo) {
		if r.ID != j.Run {
			continue
		}
		w.state.mu.RLock()
		by := w.shownBy(r)
		w.state.mu.RUnlock()
		w.twice(by...)
		if strings.HasSuffix(j.Name, gateJob) {
			go func() {
				ctx, done := context.WithTimeout(context.Background(), time.Minute)
				defer done()
				w.gate(ctx, repo, r, "")
			}()
		}
		if j.Status == "in_progress" && r.State == "queued" {
			r.State, r.Held = "running", false
			w.putRun(r)
		}
	}
}

// pushed: the default branch has moved, so its open pull requests may be behind it or conflict now. GitHub
// works that out when it is asked.
func (w *Watcher) pushed(repo string) {
	w.state.mu.Lock()
	if r := w.state.Repos[repo]; r != nil {
		r.Pushed = time.Now().UTC()
	}
	those := []string{}
	for k, p := range w.state.Pulls {
		if p.Repo == repo {
			those = append(those, k)
		}
	}
	w.state.mu.Unlock()
	w.show()
	w.poke(repo + keyAbout)
	for _, k := range those {
		w.soon(k, time.Second)
	}
}

// ---- what is known, changed ------------------------------------------------------------------------

func runKey(repo string, id int64) string { return repo + "/" + itoa(id) }

// late says whether something known from the time `asked` is older than what was put there since. Call it
// with the state locked.
func (w *Watcher) late(key string, asked time.Time) bool { return w.touched[key].After(asked) }

func (w *Watcher) touch(key string) {
	if len(w.touched) > 5000 {
		for k, at := range w.touched {
			if time.Since(at) > time.Hour {
				delete(w.touched, k)
			}
		}
	}
	w.touched[key] = time.Now()
}

// put is the one place a pull request's state is changed: by an answer of GitHub's that was asked for at
// `asked`, a webhook, or something that was done here. It works out the two words, tells the pages, and
// asks again where GitHub does not know yet whether it can merge.
func (w *Watcher) put(p *Pull, asked time.Time) *Pull {
	key := pullKey(p.Repo, p.Number)
	p.CI = w.ci(p.Repo, p)
	p.Merge = mergeWord(p)
	w.state.mu.Lock()
	was := w.state.Pulls[key]
	if d, ok := w.did[key]; ok { // GitHub's own copies are behind for a moment after a change
		if time.Now().After(d.until) {
			delete(w.did, key)
		} else if p.State != d.state {
			p.State = d.state
			p.Merge = mergeWord(p)
		}
	}
	if w.late(key, asked) {
		w.state.mu.Unlock()
		w.poke(key)
		if was == nil {
			return p
		}
		return was
	}
	if was == nil || !reflect.DeepEqual(was, p) {
		w.touch(key)
	}
	if p.State == "open" {
		p.Ended = time.Time{}
		w.state.Pulls[key] = p
		delete(w.state.Past, key)
	} else {
		had := w.state.Past[key]
		if p.Ended.IsZero() { // it ended here, a moment ago
			if p.Ended = time.Now().UTC(); had != nil {
				p.Ended = had.Ended
			}
		}
		w.state.Past[key] = ended(p)
		delete(w.state.Pulls, key)
	}
	if (was == nil) != (p.State != "open") { // it was opened, or it ended
		w.state.Runs[p.Repo] = slices.Clone(w.state.Runs[p.Repo])
		w.tie(p.Repo)
	}
	if r := w.state.Repos[p.Repo]; r != nil && (was == nil) != (p.State != "open") {
		w.count(r)
	}
	unsure := p.State == "open" && !p.Draft && (p.How == "unknown" || p.How == "" || p.CI == "passed" && p.Merge == "waiting")
	try := 0
	if unsure {
		if w.tries[key].commit != p.Commit {
			w.tries[key] = tried{commit: p.Commit}
		}
		t := w.tries[key]
		try = t.n
		if time.Since(t.at) > 500*time.Millisecond<<try { // (one ladder, whoever else asks meanwhile)
			w.tries[key] = tried{p.Commit, try + 1, time.Now()}
		} else {
			try = 99
		}
	} else {
		delete(w.tries, key)
	}
	w.state.mu.Unlock()
	w.dirty.Store(true)
	w.show()
	if unsure && try < 6 {
		w.soon(key, time.Second<<try)
	}
	if was != nil && was.Merge != "ready" && p.Merge == "ready" {
		go w.ready(p)
	}
	return p
}

// count is how many pull requests a repository has open. Call it with the state locked.
func (w *Watcher) count(r *Repo) {
	r.OpenPulls = 0
	for _, p := range w.state.Pulls {
		if p.Repo == r.Name {
			r.OpenPulls++
		}
	}
}

// putRun changes or adds one run, and says whether it did: what is older than what is known is left out.
func (w *Watcher) putRun(r Run) bool {
	w.state.mu.Lock()
	if w.leftOut(r.Repo) {
		w.state.mu.Unlock()
		return false
	}
	all := slices.Clone(w.state.Runs[r.Repo])
	at := slices.IndexFunc(all, func(x Run) bool { return x.ID == r.ID })
	if at >= 0 {
		was := all[at]
		if w.before(r, was) {
			w.state.mu.Unlock()
			return false
		}
		if was.Attempt == r.Attempt && r.Ended.IsZero() {
			r.Stopping = r.Stopping || was.Stopping
		}
		if was.Attempt == r.Attempt && was.Recorded && !r.Recorded {
			r = withRecord(r, was)
		}
		if r.Pull == 0 {
			r.Pull = was.Pull
		}
		all[at] = r
	} else {
		all = append(all, r)
		slices.SortFunc(all, newest)
		all = all[:min(len(all), keptRuns)]
	}
	w.touch(runKey(r.Repo, r.ID))
	w.state.Runs[r.Repo] = all
	w.tie(r.Repo)
	w.headline(r.Repo)
	w.state.mu.Unlock()
	w.dirty.Store(true)
	w.show()
	return true
}

// dropRuns takes runs out of a repository's list.
func (w *Watcher) dropRuns(repo string, ids ...int64) {
	gone := func(r Run) bool { return slices.Contains(ids, r.ID) }
	w.state.mu.Lock()
	had := slices.ContainsFunc(w.state.Runs[repo], gone)
	if had {
		w.state.Runs[repo] = slices.DeleteFunc(slices.Clone(w.state.Runs[repo]), gone)
		w.headline(repo)
	}
	w.state.mu.Unlock()
	if had {
		w.dirty.Store(true)
		w.show()
	}
}

// before says whether what is said of a run is from earlier than what is known: an attempt that has ended
// does not go on, and an attempt before the one that was just asked for is GitHub being a moment behind.
// Call it with the state locked.
func (w *Watcher) before(said, known Run) bool {
	switch {
	case said.Attempt < known.Attempt:
		return time.Since(w.touched[runKey(known.Repo, known.ID)]) < time.Minute
	case said.Attempt == known.Attempt:
		return !known.Ended.IsZero() && said.Ended.IsZero()
	}
	return false
}

// headline is how a repository's default branch and night stand, from its runs. Call it with the state
// locked.
func (w *Watcher) headline(repo string) {
	r := w.state.Repos[repo]
	if r == nil {
		return
	}
	r.Main, r.MainRun, r.Nightly, r.NightRun, r.MakingRun, r.After = "", 0, "", 0, 0, nil
	nights(w.state.Runs[repo])
	newest := ""
	for i, x := range w.state.Runs[repo] {
		if x.State == "cancelled" {
			continue
		}
		if newest == "" && x.Event == "push" && x.Branch == r.Default {
			newest = x.Commit
		}
		if x.Mode == "main" && r.Main == "" {
			r.Main, r.MainRun = x.State, x.ID
		}
		if x.Mode == "nightly" && r.Nightly == "" {
			r.Nightly, r.NightRun = x.State, x.ID
			r.After = after(w.state.Runs[repo], x, time.Now())
			r.After.judge(x.ID, r.Judged)
			if r.After != nil && r.After.State == "standards" && !x.Ours {
				w.state.Runs[repo][i].Ours = true
				go w.notify.ours(repo, x, *r.After) // (the state is locked here)
			}
			if r.After != nil && r.After.State == "failed" && (newest == "" || newest == x.Commit) {
				r.After.Off = "Nothing was merged since. The same code passing now would be a flaky test, not a fix."
			}
		}
		if x.Mode == "release" || x.Mode == "main" && r.OnMerge {
			if x.Ended.IsZero() {
				r.MakingRun = x.ID // the first of them, where one waits for another
			}
			if x.Mode == "release" && x.Created.After(r.Asked.Add(-time.Minute)) {
				r.Asked = time.Time{} // it is the one that was asked for
			}
		}
	}
}

// askedFor is how long a release that was asked for may take to show up among GitHub's runs.
const askedFor = 2 * time.Minute

func (r *Repo) releasing() bool { return r.MakingRun != 0 || time.Since(r.Asked) < askedFor }

// claim takes a repository's release for one press of the button: a second press, here or in an app, is
// refused until that release has ended. GitHub would take both, and make the same thing twice under two numbers.
func (w *Watcher) claim(ctx context.Context, repo string) error {
	if err := w.runs(ctx, repo); err != nil { // one may have been started somewhere else
		return err
	}
	defer w.show()
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	r := w.state.Repos[repo]
	if r == nil {
		return errNotThere
	}
	if r.releasing() {
		return errors.New("a release of " + short(repo) + " is being made already: wait until it has ended")
	}
	r.Asked = time.Now()
	return nil
}

// unclaim gives it back when GitHub did not take it.
func (w *Watcher) unclaim(repo string) { w.set(repo, func(r *Repo) { r.Asked = time.Time{} }) }

// ---- what was done here ----------------------------------------------------------------------------

// after is what the pages show of a pull request once GitHub has taken what was asked: they do not wait
// until GitHub is read again, which happens behind it.
func (w *Watcher) after(action string, p *Pull) *Pull {
	w.taking.Lock()
	defer w.taking.Unlock()
	next := *p
	next.Checks = slices.Clone(p.Checks)
	key := pullKey(p.Repo, p.Number)
	look := []time.Duration{time.Second, 4 * time.Second}
	switch action {
	case "merge", "merge-anyway":
		next.State = "merged"
		w.soon(p.Repo+keyLook, 2*time.Second, 6*time.Second) // the default branch's run
	case "close":
		next.State = "closed"
	case "reopen":
		next.State, next.How = "open", ""
	case "update": // a new commit is on its way
		next.How = "unknown"
	case "rerun":
		for i := range next.Checks {
			if next.Checks[i].State == "failed" {
				next.Checks[i].State, next.Checks[i].Ended = "queued", time.Time{}
			}
		}
	case "revert":
		w.soon(p.Repo+keyLook, 500*time.Millisecond, 3*time.Second)
		return p
	default:
		return p
	}
	if next.State != p.State {
		w.state.mu.Lock()
		w.did[key] = did{next.State, time.Now().Add(15 * time.Second)}
		w.state.mu.Unlock()
	}
	w.soon(key, look...)
	return w.put(&next, time.Now())
}

// afterRun is the same for a run that was asked to go again or to stop.
func (w *Watcher) afterRun(action string, r Run) Run {
	if action == "cancel" {
		r.Stopping = true
	} else {
		r = Run{Repo: r.Repo, ID: r.ID, Attempt: r.Attempt + 1, Title: r.Title, Branch: r.Branch, Commit: r.Commit, Event: r.Event, Mode: r.Mode,
			State: "queued", Created: r.Created, Started: time.Now().UTC(), URL: r.URL, Pull: r.Pull}
	}
	w.putRun(r)
	w.soon(r.Repo+keyRuns, 2*time.Second, 6*time.Second, 15*time.Second)
	return r
}

// set changes what is known of a repository, once GitHub has taken it.
func (w *Watcher) set(repo string, change func(*Repo)) {
	w.state.mu.Lock()
	if r := w.state.Repos[repo]; r != nil {
		change(r)
		w.touch(repo + keyAbout)
	}
	w.state.mu.Unlock()
	w.dirty.Store(true)
	w.show()
	w.soon(repo+keyAbout, 5*time.Second)
}

type did struct {
	state string
	until time.Time
}

type tried struct {
	commit string
	n      int
	at     time.Time
}
