package main

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"slices"
	"strings"
	"time"
)

// What the dashboard does for a run by itself, because GitHub gives machines to whatever asks, in no order one can
// set, and what is left to do is no work for a machine:
//
//   - The gate. The last job of a run, `ci / required`, reads what the others did, for some seconds, and waits for a
//     machine as long as any test. When it is the only one left and all the others went well, there is nothing for it
//     to find: the dashboard says so at once, in a check of its App's, and the repositories' rule asks for that check
//     (reconcile.py, step_ruleset). In every other case the job decides, and its word is passed on.
//   - The run that a newer push replaced. GitHub ends its jobs but for that last one, which has to say that nothing
//     passed; and the new run waits for the old one's end.
//   - The run that standards or GitHub could not finish, a Mac that was never given above all. Nothing in it failed, so
//     what is missing is asked for again, until it was there.

const (
	gateCheck = "standards / required"
	gateJob   = "/ required"

	tendEvery  = 15 * time.Second
	replaceIn  = 15 * time.Second // what GitHub has to end a replaced run by itself
	againAfter = 5 * time.Minute  // between the end of a run nothing could finish and its next attempt
	againFor   = 24 * time.Hour
	againMost  = 60 // attempts; GitHub takes many more
)

// aside are the jobs the gate does not wait for.
var aside = []string{gateJob, "/ pictures", "/ app version", "/ publish"}

// verdict is what a pull request's run has come to, as GitHub's words for a check: what the gate said, or that there is
// nothing left for it to find. "" is while neither is known.
func verdict(jobs []Job) string {
	gate, planned, all := "", false, true
	for _, j := range jobs { // (without those that were skipped: `collect` is only there when something is run again)
		switch {
		case strings.HasSuffix(j.Name, gateJob):
			gate = j.State
		case slices.ContainsFunc(aside, func(s string) bool { return strings.HasSuffix(j.Name, s) }), strings.Contains(j.Name, "/ release "):
		case strings.HasSuffix(j.Name, "/ collect"), strings.HasSuffix(j.Name, "/ if cancelled"), strings.Contains(j.Name, "/ again ("):
			all = false
		default:
			planned = planned || strings.HasSuffix(j.Name, "/ plan")
			all = all && j.State == "passed"
		}
	}
	switch {
	case gate == "passed":
		return "success"
	case gate == "failed":
		return "failure"
	case (gate == "queued" || gate == "running") && planned && all: // it begins when everything it needs has ended
		return "success"
	}
	return ""
}

// says is the check of the App's on a pull request's last commit, in GitHub's words.
func (p *Pull) says() string {
	for _, c := range p.Checks {
		if c.Name == gateCheck {
			return map[string]string{"passed": "success", "failed": "failure"}[c.State]
		}
	}
	return ""
}

// ofPull is the run of a pull request's last commit.
func (w *Watcher) ofPull(p *Pull) (Run, bool) {
	for _, r := range w.runsOf(p.Repo) { // the newest first
		if r.Commit == p.Commit && r.Mode == "pr" && r.Event == "pull_request" {
			return r, true
		}
	}
	return Run{}, false
}

// gate says on a commit how its run stands, where that is known and was not said yet.
func (w *Watcher) gate(ctx context.Context, repo string, r Run, said string) {
	if r.Mode != "pr" && r.Mode != "main" { // (after the last job of a release there is more)
		return
	}
	w.gating.Lock() // a webhook and a round may come upon the same one
	defer w.gating.Unlock()
	jobs, err := w.jobs(ctx, repo, r.ID)
	if err != nil {
		slog.Warn("a run's jobs could not be read for its gate", "run", r.URL, "error", err)
		return
	}
	now, key := verdict(jobs), runKey(repo, r.ID)+" "+itoa(w.ownApp())
	if now == "success" && !slices.ContainsFunc(jobs, func(j Job) bool { return strings.HasSuffix(j.Name, gateJob) && j.State == "passed" }) {
		w.adds(repo, r.ID)
	}
	if !w.gh.may(ctx, "checks") || r.Event != "pull_request" {
		return
	}
	if now == "" || now == said || w.gated[key] == now {
		return
	}
	// A run has the names of its jobs from the pull request's own workflow. It counts when it is one of standards'.
	var from struct {
		Used []struct {
			Path string `json:"path"`
		} `json:"referenced_workflows"`
	}
	if err := w.gh.Get(ctx, "repos/"+repo+"/actions/runs/"+itoa(r.ID), &from); err != nil {
		return
	}
	if !slices.ContainsFunc(from.Used, func(u struct {
		Path string `json:"path"`
	}) bool {
		return w.runsOurs(u.Path, "standards.yml")
	}) {
		return
	}
	title := map[string]string{"success": "Everything passed", "failure": "Not everything passed"}[now]
	err = w.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/check-runs", map[string]any{
		"name": gateCheck, "head_sha": r.Commit, "status": "completed", "conclusion": now, "details_url": w.address + "/runs/" + repo + "/" + itoa(r.ID),
		"output": map[string]string{"title": title, "summary": "What the [run](" + r.URL + ") came to. The run's report has each test."},
	}, nil)
	if err != nil {
		slog.Warn("a run's gate could not be said", "run", r.URL, "error", err)
		return
	}
	if len(w.gated) > 1000 {
		clear(w.gated)
	}
	w.gated[key] = now
}

// adds has a run whose suites have all passed say so, while its last job still waits for a machine.
func (w *Watcher) adds(repo string, id int64) {
	for _, r := range w.runsOf(repo) {
		if r.ID == id && r.Ended.IsZero() && !r.Adding {
			r.State, r.Adding = "running", true
			w.putRun(r)
		}
	}
}

// tend does all three, for what no webhook told of and for what needs some time to pass.
func (w *Watcher) tend(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(tendEvery):
		}
		w.gates(ctx)
		w.replaced(ctx, time.Now())
		w.closed(ctx)
		w.unfinished(ctx, time.Now())
		w.waited()
		w.overdue(time.Now())
	}
}

// gates looks at the pull requests whose last job is there, and whose check is not, or says something else.
func (w *Watcher) gates(ctx context.Context) {
	w.state.mu.RLock()
	those := []*Pull{}
	for _, p := range w.state.Pulls {
		last := slices.IndexFunc(p.Checks, func(c Check) bool { return c.Name != gateCheck && strings.HasSuffix(c.Name, gateJob) })
		if last < 0 {
			continue
		}
		job := map[string]string{"passed": "success", "failed": "failure"}[p.Checks[last].State]
		if said := p.says(); said == "" || job != "" && job != said {
			those = append(those, p)
		}
	}
	w.state.mu.RUnlock()
	for _, p := range those {
		if r, there := w.ofPull(p); there {
			w.gate(ctx, p.Repo, r, p.says())
		}
	}
}

// replaced ends what is left of a pull request's run that a newer push has replaced, so that the new one begins.
func (w *Watcher) replaced(ctx context.Context, now time.Time) {
	for _, repo := range w.names() {
		all := w.runsOf(repo)
		for _, next := range all {
			if !next.Held || next.Event != "pull_request" || now.Sub(next.Created) < replaceIn {
				continue
			}
			for _, old := range all {
				key := runKey(repo, old.ID)
				if old.ID == next.ID || old.Event != "pull_request" || old.Branch != next.Branch || !old.Created.Before(next.Created) || !old.Ended.IsZero() || old.Held || w.pressed[key] {
					continue
				}
				w.pressed[key] = true
				if err := w.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/actions/runs/"+itoa(old.ID)+"/force-cancel", nil, nil); err != nil {
					slog.Warn("a replaced run could not be ended", "run", old.URL, "error", err)
				}
				w.soon(repo+keyRuns, 2*time.Second)
			}
		}
	}
}

// closed stops the run of a pull request that was closed without being merged: nobody waits for what it says, and it
// takes machines from those that somebody does wait for. Opened again, GitHub starts a new one.
func (w *Watcher) closed(ctx context.Context) {
	for _, repo := range w.names() {
		for _, r := range w.runsOf(repo) {
			key := runKey(repo, r.ID)
			if r.PullIs != "closed" || !r.Ended.IsZero() || r.Stopping || w.pressed[key] {
				continue
			}
			w.pressed[key] = true
			err := w.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/actions/runs/"+itoa(r.ID)+"/cancel", nil, nil)
			e := Entry{At: time.Now().UTC(), Action: "run cancelled (its pull request was closed, by itself)", Target: key}
			if err != nil {
				e.Error = err.Error()
			} else {
				w.afterRun("cancel", r)
			}
			_ = w.store.audit(e)
			w.hub.tell("log")
		}
	}
}

// goesAgain says whether a run that standards or GitHub could not finish is started again by itself: for a day, and
// only while somebody waits for what it says.
func (w *Watcher) goesAgain(r Run, now time.Time) bool {
	if r.State != "standards" || r.Ended.IsZero() || now.Sub(r.Created) > againFor || r.Attempt >= againMost || strings.HasPrefix(r.Branch, "standards/run-") {
		return false // (one an agent started from its own checkout has told that agent already)
	}
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	if r.Mode == "pr" {
		for _, p := range w.state.Pulls {
			if p.Repo == r.Repo && p.Commit == r.Commit {
				return true
			}
		}
		return false
	}
	// A newer one of its kind says the same, and more.
	return r.Mode == "release" || !slices.ContainsFunc(w.state.Runs[r.Repo], func(x Run) bool {
		return x.Mode == r.Mode && x.Created.After(r.Created) && x.State != "cancelled" && (r.Mode != "one" || r.checksNight() && x.checksNight() || x.Title == r.Title && x.Branch == r.Branch)
	})
}

// unfinished starts them again, and tells the owner of one that it gives up.
func (w *Watcher) unfinished(ctx context.Context, now time.Time) {
	for _, repo := range w.names() {
		for _, r := range w.runsOf(repo) {
			if r.State != "standards" || !r.Again {
				continue
			}
			if !w.goesAgain(r, now) {
				r.Again = false
				if w.putRun(r) {
					w.notify.run(r)
				}
				continue
			}
			if now.Sub(r.Ended) < againAfter {
				continue
			}
			err := w.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/actions/runs/"+itoa(r.ID)+"/rerun-failed-jobs", nil, nil)
			e := Entry{At: now.UTC(), Action: "run failed jobs again (nothing failed, by itself)", Target: runKey(repo, r.ID)}
			if err != nil {
				e.Error = err.Error()
			}
			_ = w.store.audit(e)
			w.hub.tell("log")
			if no := (*Refusal)(nil); errors.As(err, &no) && no.Status < 500 {
				r.Again = false // GitHub keeps no run for ever
				w.putRun(r)
			} else if err == nil {
				w.afterRun("rerun-failed", r)
			}
		}
	}
}

func (w *Watcher) names() []string {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	out := make([]string, 0, len(w.state.Repos))
	for r := range w.state.Repos {
		out = append(out, r)
	}
	slices.Sort(out)
	return out
}

// ---- which check the rule asks for -----------------------------------------------------------------

// The reconciler, which holds every repository's rule, asks for the App's check in the repositories this variable of the
// standards repository names, as long as the dashboard answers at /hooks/gate. Else it asks for the job's.
const gateVariable = "STANDARDS_GATE"

// keepGate says it when it has changed, and starts the reconciler.
func (s *Server) keepGate(ctx context.Context) {
	v, err := s.store.Settings()
	standards := s.watch.whose()
	if err != nil || v.App == nil || standards == "" {
		return
	}
	repos := []string{}
	if s.gh.may(ctx, "checks") {
		s.watch.state.mu.RLock()
		for name, r := range s.watch.state.Repos {
			if r.Pipeline == "standards" && name != standards && !s.watch.itself[name] { // (the framework's own gate must not need the program it mends)
				repos = append(repos, name)
			}
		}
		s.watch.state.mu.RUnlock()
		slices.Sort(repos)
	}
	said := map[string]any{"app": v.App.ID, "repos": repos}
	if v.Review {
		said["review"] = true // the rules ask for the App's word on that, too (review.go)
	}
	value, err := json.Marshal(said)
	if err != nil || v.Gate == string(value) || v.Gate == "" && len(repos) == 0 {
		return
	}
	if err := s.gh.setVariable(ctx, standards, gateVariable, string(value)); err != nil {
		slog.Warn("standards was not told whose check the rules may ask for", "error", err)
		return
	}
	if err := s.store.Change(func(v *Settings) error { v.Gate = string(value); return nil }); err != nil {
		return
	}
	if err := s.dispatch(ctx, standards, "reconcile.yml", "main", map[string]string{}); err != nil {
		slog.Warn("the reconciler was not started; it comes to it on its next round", "error", err)
	}
}

// gateUp answers the reconciler that somebody is here to say it.
func (s *Server) gateUp(w http.ResponseWriter, r *http.Request) {
	if !s.gh.may(r.Context(), "checks") {
		plain(w, 503, "the dashboard's App may not write checks")
		return
	}
	plain(w, 200, "ok")
}
