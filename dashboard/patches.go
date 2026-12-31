package main

import (
	"context"
	"errors"
	"log/slog"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// Dependabot's patch updates merge by themselves once everything passed, and its minor ones, each where the owner said
// so. It is done here and not by GitHub's own auto-merge, which private repositories do not have on the Free plan.

const dependabot = "dependabot[bot]"

var (
	updated       = regexp.MustCompile(`(?m)^\s*- dependency-name: *(.+?)\s*$`)
	updatedTo     = regexp.MustCompile(`(?m)^\s*dependency-version: *(.+?)\s*$`)
	updateType    = regexp.MustCompile(`(?m)^\s*update-type: version-update:semver-(\w+)\s*$`)
	bumps         = regexp.MustCompile(`(?i)\bbump (\S+) from (\S+) to (\S+)(?: in .*)?$`)
	fromTo        = regexp.MustCompile("(?m)^Updates `([^`\\s]+)` from (\\S+) to (\\S+?)\\.?\\s*$")
	threeNumbers  = regexp.MustCompile(`^v?(\d+)\.(\d+)\.(\d+)$`)
	belowOne      = regexp.MustCompile(`^v?0(\.|$)`)
	startsANumber = regexp.MustCompile(`^v?\d`)
)

// merging is one that is looked at, or was: at which commit, and whether it was merged, once `over` is closed.
type merging struct {
	commit string
	over   chan struct{}
	merged bool
	again  bool // the owner changed what may merge while it was looked at
}

// far is how far one version is from another: patch, minor or major, and nothing where that cannot be said: a digest, a
// tag's name, a version before its release, one that goes back.
func far(from, to string) string {
	a, b := threeNumbers.FindStringSubmatch(from), threeNumbers.FindStringSubmatch(to)
	if a == nil || b == nil {
		return ""
	}
	for i, kind := range []string{"major", "minor", "patch"} {
		x, err := strconv.Atoi(a[i+1])
		y, bad := strconv.Atoi(b[i+1])
		if err != nil || bad != nil {
			return ""
		}
		if x < y {
			return kind
		}
		if x > y {
			return ""
		}
	}
	return ""
}

// updates reads what Dependabot writes below each of its commits: how far it goes with each thing it updates. A title
// does not say it for a group. For what a repository uses only through something else (`dependency-type: indirect`)
// Dependabot leaves the kind out, and the two versions in the text say it. Below 1.0 a minor version may break what
// uses it, as a major one does later: it counts as `breaking`. What cannot be told is nothing.
//
// The versions of a single update are its first line's, and only without them there those of the lines that each member of
// a group has. The sentence "Bumps [name](address) from …" is never read: the address can be the package's own to choose,
// and a line break in it would put other versions there.
func updates(message string) []string {
	_, list, _ := strings.Cut(message, "\nupdated-dependencies:")
	at := updated.FindAllStringSubmatchIndex(list, -1)
	kinds := []string{}
	title, _, _ := strings.Cut(message, "\n")
	versions := fromTo.FindAllStringSubmatch(message, -1)
	if one := bumps.FindStringSubmatch(strings.TrimSpace(title)); one != nil {
		versions = [][]string{one}
	}
	for i, x := range at {
		end := len(list)
		if i+1 < len(at) {
			end = at[i+1][0]
		}
		name, about := strings.Trim(list[x[2]:x[3]], `"'`), list[x[1]:end]
		kind, from := "", []string{}
		if to := updatedTo.FindStringSubmatch(about); to != nil {
			for _, m := range versions {
				if m[1] == name && strings.TrimPrefix(m[3], "v") == strings.TrimPrefix(strings.Trim(to[1], `"'`), "v") {
					from = append(from, m[2])
					kind = further(kind, far(m[2], m[3]), len(from) == 1)
				}
			}
		}
		if said := updateType.FindStringSubmatch(about); said != nil {
			kind = said[1]
		}
		if kind == "minor" && (len(from) == 0 || slices.ContainsFunc(from, func(v string) bool { return belowOne.MatchString(v) || !startsANumber.MatchString(v) })) {
			kind = "breaking"
		}
		kinds = append(kinds, kind)
	}
	return kinds
}

// further is the larger of two kinds, for a thing that is there in several versions. One that cannot be told wins.
func further(a, b string, first bool) string {
	if first {
		return b
	}
	order := []string{"patch", "minor", "major", ""}
	return order[max(slices.Index(order, a), slices.Index(order, b))]
}

// mayMerge says how far a commit goes, `patch` or `minor`, where the owner lets everything in it merge by itself; else
// nothing.
func (v Settings) mayMerge(message string) string {
	kinds := updates(message)
	for _, k := range kinds {
		if !(k == "patch" && v.AutoPatch || k == "minor" && v.AutoMinor) {
			return ""
		}
	}
	switch {
	case len(kinds) == 0:
		return ""
	case slices.Contains(kinds, "minor"):
		return "minor"
	}
	return "patch"
}

// smallUpdate says of a pull request that is Dependabot's, holds nothing but its own commits, signed by GitHub, and
// updates nothing further than the owner lets it, how far it goes. Of any other it says nothing.
func (w *Watcher) smallUpdate(ctx context.Context, p *Pull, v Settings) (string, error) {
	if p.Author != dependabot {
		return "", nil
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
		return "", err
	}
	most := "patch"
	for _, c := range all {
		kind := v.mayMerge(c.Commit.Message)
		if c.Author.Login != dependabot || !c.Commit.Verification.Verified || kind == "" {
			return "", nil
		}
		most = further(most, kind, false)
	}
	return most, nil
}

// mergeSmall merges it if it is such an update, and says whether that was done. What cannot be merged stays open
// like any other, and the owner hears that it is ready.
func (w *Watcher) mergeSmall(p *Pull) bool {
	v, err := w.store.Settings()
	if err != nil || !v.AutoPatch && !v.AutoMinor || p.Author != dependabot || p.Merge != "ready" || p.CI != "passed" {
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
	defer func() {
		w.state.mu.Lock()
		if m.again && !m.merged && w.merging[key] == m {
			delete(w.merging, key)
		}
		w.state.mu.Unlock()
		close(m.over)
	}()
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	if v, err = w.store.Settings(); err != nil { // (again: from here on a change of them is heard of, by `again`)
		v = Settings{}
	}
	kind, err := w.smallUpdate(ctx, p, v)
	if err != nil {
		slog.Warn("what Dependabot updates could not be read", "pull", key, "error", err)
		w.state.mu.Lock()
		delete(w.merging, key) // the next round looks again
		w.state.mu.Unlock()
		return false
	}
	if kind == "" {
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
	e := Entry{At: time.Now().UTC(), Action: "merge (" + kind + " update, by itself)", Target: key}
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
	w.notify.merged(p)
	return true
}

// lookAgain forgets which were looked at and left open: the owner lets others merge now.
func (w *Watcher) lookAgain() {
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	for key, m := range w.merging {
		select {
		case <-m.over:
			if !m.merged {
				delete(w.merging, key)
			}
		default:
			m.again = true
		}
	}
}

// patches merges those that were ready before anybody looked: while the dashboard was away, or before the owner said
// that they may.
func (w *Watcher) patches() {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for key, p := range w.state.Pulls {
		if m := w.merging[key]; p.Author == dependabot && p.Merge == "ready" && (m == nil || m.commit != p.Commit) {
			go w.mergeSmall(p)
		}
	}
}
