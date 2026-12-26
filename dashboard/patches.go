package main

import (
	"context"
	"errors"
	"log/slog"
	"regexp"
	"time"
)

// Dependabot's patch updates merge by themselves once everything passed, where the owner said so. It is done here and
// not by GitHub's own auto-merge, which private repositories do not have on the Free plan.

const dependabot = "dependabot[bot]"

var (
	updated    = regexp.MustCompile(`(?m)^\s*- dependency-name: `)
	updateType = regexp.MustCompile(`(?m)^\s*update-type: version-update:semver-(\w+)\s*$`)
)

// merging is one that is looked at, or was: at which commit, and whether it was merged, once `over` is closed.
type merging struct {
	commit string
	over   chan struct{}
	merged bool
}

// onlyPatches reads what Dependabot writes below each of its commits: what it updates, and how far. A title does not
// say it for a group of updates.
func onlyPatches(message string) bool {
	kinds := updateType.FindAllStringSubmatch(message, -1)
	for _, k := range kinds {
		if k[1] != "patch" {
			return false
		}
	}
	return len(kinds) > 0 && len(kinds) == len(updated.FindAllString(message, -1))
}

// patchUpdate says whether a pull request is Dependabot's, holds nothing but its own commits, signed by GitHub, and
// updates nothing further than to another patch version.
func (w *Watcher) patchUpdate(ctx context.Context, p *Pull) (bool, error) {
	if p.Author != dependabot {
		return false, nil
	}
	type commit struct {
		SHA    string `json:"sha"`
		Author person `json:"author"`
		Commit struct {
			Message      string `json:"message"`
			Verification struct {
				Verified bool `json:"verified"`
			} `json:"verification"`
		} `json:"commit"`
	}
	all, err := Pages[commit](ctx, w.gh, pullPath(p)+"/commits", "", 250)
	if err != nil || len(all) == 0 || all[len(all)-1].SHA != p.Commit {
		return false, err
	}
	for _, c := range all {
		if c.Author.Login != dependabot || !c.Commit.Verification.Verified || !onlyPatches(c.Commit.Message) {
			return false, nil
		}
	}
	return true, nil
}

// mergePatch merges it if it is such an update, and says whether that was done. What cannot be merged stays open
// like any other, and the owner hears that it is ready.
func (w *Watcher) mergePatch(p *Pull) bool {
	v, err := w.store.Settings()
	if err != nil || !v.AutoPatch || p.Author != dependabot || p.Merge != "ready" || p.CI != "passed" {
		return false
	}
	key := pullKey(p.Repo, p.Number)
	w.state.mu.Lock()
	if m := w.merging[key]; m != nil && m.commit == p.Commit { // by whoever else came upon it
		w.state.mu.Unlock()
		<-m.over
		return m.merged
	}
	m := &merging{commit: p.Commit, over: make(chan struct{})}
	w.merging[key] = m
	w.state.mu.Unlock()
	defer close(m.over)
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	is, err := w.patchUpdate(ctx, p)
	if err != nil {
		slog.Warn("what Dependabot updates could not be read", "pull", key, "error", err)
		w.state.mu.Lock()
		delete(w.merging, key) // the next round looks again
		w.state.mu.Unlock()
		return false
	}
	if !is {
		return false
	}
	for n := range 4 { // GitHub refuses while it works out what the last merge changed
		if n > 0 {
			select {
			case <-ctx.Done():
			case <-time.After(w.pause << n):
			}
		}
		err = w.gh.Send(ctx, "PUT", pullPath(p)+"/merge", map[string]string{"merge_method": "squash", "sha": p.Commit}, nil)
		if r := (*Refusal)(nil); err == nil || errors.As(err, &r) && r.Status != 405 && r.Status < 500 {
			break
		}
	}
	e := Entry{At: time.Now().UTC(), Action: "merge (patch update, by itself)", Target: key}
	if err != nil {
		e.Error = err.Error()
	}
	_ = w.store.audit(e)
	w.hub.tell("log")
	if err != nil {
		return false
	}
	m.merged = true
	w.after("merge", p)
	return true
}

// patches merges those that were ready before anybody looked: while the dashboard was away, or before the owner said
// that they may.
func (w *Watcher) patches() {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for key, p := range w.state.Pulls {
		if m := w.merging[key]; p.Author == dependabot && p.Merge == "ready" && (m == nil || m.commit != p.Commit) {
			go w.mergePatch(p)
		}
	}
}
