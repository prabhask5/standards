package main

import (
	"reflect"
	"slices"
	"time"
	"unsafe"
)

// The stream of events gives names, and a client reads again what a name stands for. It is only worth
// something if nothing changes without one. So the names of what is known of GitHub do not hang on every place
// that changes it: they come from the state itself, by comparing it with what was last told of it (show). What
// is read from GitHub when a client asks (a conversation, a run's jobs) is named by the webhook that says so.

// A name and what to read again for it: this is the description in openapi.json too, and the test that
// nothing changes unnamed goes by it (covers).
var nameList = []struct{ name, says string }{
	{"pull:owner/name#7", "that pull request, its conversation, changes and run; the lists of open and of past ones; home"},
	{"run:owner/name/123", "that run, its jobs, their steps and tests, and logs; the runs; home, tests, metrics and standards"},
	{"live:owner/name/123", "what the tests of that running run have done so far (its `live`)"},
	{"repo:owner/name", "that repository in the list and at home; its runs and tests; the list of tests; standards"},
	{"notice", "the notices"},
	{"settings", "the settings"},
	{"devices", "the apps that were let in"},
	{"log", "what was done here (`audit`)"},
	{"standards", "which commit of standards every repository runs"},
	{"github", "how GitHub is read: when it was last (home, to the minute) and whether its webhooks arrive (home, `settings/hooks`)"},
	{"first", "how far the first reading of GitHub is (home)"},
	{"all", "everything: too much changed at once, or this client did not keep up"},
}

// told is what the names that were sent stand for.
type told struct {
	repos       map[string]Repo
	pulls, past map[string]*Pull
	runs        map[string][]Run
	first       []ReadRepo
	github      heard
	standard    string
}

type heard struct {
	synced, last time.Time // to the minute, as they are answered
	deaf         string
	every        int
}

// show tells what is not as it was told. Call it after every change of the state, with the state unlocked;
// once a second it runs by itself, for what only time changes.
func (w *Watcher) show() {
	w.telling.Lock()
	defer w.telling.Unlock()
	every := w.every() // (asks the hub, which must not wait for the state)
	was, names := w.told, []string{}
	now := told{repos: map[string]Repo{}, pulls: map[string]*Pull{}, past: map[string]*Pull{}, runs: map[string][]Run{}}
	w.state.mu.RLock()
	for k, r := range w.state.Repos {
		one := *r
		one.Releasing = r.releasing()
		now.repos[k] = one
		if had, there := was.repos[k]; !there || !reflect.DeepEqual(had, one) {
			names = append(names, "repo:"+k)
		}
	}
	pulls := func(had, have, keep map[string]*Pull) {
		for k, p := range have {
			keep[k] = p // (a new one takes its place when something changes: none is changed where it is)
			if old := had[k]; old != p && (old == nil || !reflect.DeepEqual(old, p)) {
				names = append(names, "pull:"+k)
			}
		}
		for k := range had {
			if have[k] == nil {
				names = append(names, "pull:"+k)
			}
		}
	}
	pulls(was.pulls, w.state.Pulls, now.pulls)
	pulls(was.past, w.state.Past, now.past)
	for repo, runs := range w.state.Runs {
		now.runs[repo] = runs
		had := was.runs[repo]
		if len(had) == len(runs) && unsafe.SliceData(had) == unsafe.SliceData(runs) {
			continue // (a list is made anew for every change)
		}
		old := make(map[int64]Run, len(had))
		for _, r := range had {
			old[r.ID] = r
		}
		for _, r := range runs {
			if x, there := old[r.ID]; there && reflect.DeepEqual(x, r) {
				delete(old, r.ID)
				continue
			}
			delete(old, r.ID)
			names = append(append(names, "run:"+runKey(repo, r.ID)), w.shownBy(r)...)
		}
		for id, r := range old {
			names = append(append(names, "run:"+runKey(repo, id)), w.shownBy(r)...)
		}
	}
	for k := range was.repos {
		if w.state.Repos[k] == nil {
			names = append(names, "repo:"+k)
		}
	}
	now.first = slices.Clone(w.first)
	if (w.first == nil) != (was.first == nil) || !slices.Equal(w.first, was.first) {
		names = append(names, "first")
	}
	now.github = heard{w.state.Synced.Truncate(time.Minute), w.state.Heard.Truncate(time.Minute), w.deaf, every}
	if now.github != was.github {
		names = append(names, "github")
	}
	if now.standard = w.standard; now.standard != was.standard {
		names = append(names, "standards")
	}
	w.state.mu.RUnlock()
	w.told = now
	w.hub.tell(names...)
}

// shownBy are the pull requests whose pages show a run: those whose last commit it is of. Call it with the
// state locked.
func (w *Watcher) shownBy(r Run) (names []string) {
	for _, all := range []map[string]*Pull{w.state.Pulls, w.state.Past} {
		for k, p := range all {
			if p.Commit == r.Commit && p.Repo == r.Repo {
				names = append(names, "pull:"+k)
			}
		}
	}
	return names
}

const behindBy = 2 * time.Second // how far GitHub's answers can be behind its own webhooks

// twice tells names now, and once more when GitHub's answers have it for sure: for what is read from GitHub
// when a client asks, which it may do before GitHub's own copies have caught up.
func (w *Watcher) twice(names ...string) {
	w.hub.tell(names...)
	time.AfterFunc(behindBy, func() { w.hub.tell(names...) })
}

// every is how many seconds lie between two looks at GitHub, which is how old anything can be without webhooks.
func (w *Watcher) every() int {
	w.state.mu.RLock()
	last := w.state.Heard
	w.state.mu.RUnlock()
	return int(pace(max(1, w.hub.pages()), time.Since(last) < 10*time.Minute, w.gh.left()) / time.Second)
}
