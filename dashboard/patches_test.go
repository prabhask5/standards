package main

import (
	"slices"
	"strings"
	"testing"
	"time"
)

// updates is what Dependabot writes into the message of a commit.
func updates(kinds ...string) string {
	out := "Bump something\n\nBumps it.\n\n---\nupdated-dependencies:\n"
	for i, k := range kinds {
		out += "- dependency-name: a" + itoa(int64(i)) + "\n  dependency-version: 1.0.1\n  dependency-type: direct:production\n"
		if k != "" {
			out += "  update-type: version-update:semver-" + k + "\n"
		}
	}
	return out + "...\n\nSigned-off-by: dependabot[bot] <support@github.com>"
}

func TestWhatDependabotUpdates(t *testing.T) {
	for _, x := range []struct {
		is    bool
		kinds []string
	}{{true, []string{"patch"}}, {true, []string{"patch", "patch"}}, {false, []string{"minor"}}, {false, []string{"patch", "major"}}, {false, []string{"patch", ""}}, {false, nil}} {
		if got := onlyPatches(updates(x.kinds...)); got != x.is {
			t.Errorf("%v: %v", x.kinds, got)
		}
	}
	if onlyPatches("Bump serde from 1.0.219 to 1.0.221") {
		t.Error("a message that does not say what is updated counts as a patch")
	}
}

// aBump is a pull request of Dependabot's in a repository, which has no rule of its own where it is private.
func (w *world) aBump(repo string, number int, message, ci string, more func(M)) {
	w.t.Helper()
	w.fake.Set(func() {
		w.fake.Open(repo, number, "Bump something from 1.0.0 to 1.0.1", dependabot, "dependabot/something", ci)
		p := w.fake.Pull(repo, number)
		p["commits"] = []M{{"sha": p["head"].(M)["sha"], "author": M{"login": dependabot}, "commit": M{"message": message, "verification": M{"verified": true}}}}
		if more != nil {
			more(p)
		}
	})
}

func (w *world) merges(yes bool) {
	w.t.Helper()
	if err := w.s.store.Change(func(v *Settings) error { v.AutoPatch = yes; return nil }); err != nil {
		w.t.Fatal(err)
	}
}

func (w *world) merged(key string) bool {
	for end := time.Now().Add(1500 * time.Millisecond); time.Now().Before(end); time.Sleep(20 * time.Millisecond) {
		var calls []string
		w.fake.Set(func() { calls = slices.Clone(w.fake.Calls) })
		repo, number, _ := strings.Cut(key, "#")
		if slices.ContainsFunc(calls, func(c string) bool { return strings.HasSuffix(c, repo+"/pulls/"+number+"/merge") }) {
			return true
		}
	}
	return false
}

func TestAPatchUpdateMergesByItself(t *testing.T) {
	for name, x := range map[string]struct {
		repo, message, ci string
		more              func(M)
		merged            bool
	}{
		"in a public repository":               {"alex/atlas", updates("patch"), "passed", nil, true},
		"in a private one, which has no rules": {"alex/recipes", updates("patch"), "passed", nil, true},
		"a group of patches":                   {"alex/atlas", updates("patch", "patch"), "passed", nil, true},
		"in a private one while its CI runs":   {"alex/recipes", updates("patch"), "running", nil, false},
		"in a private one before its CI began": {"alex/recipes", updates("patch"), "", nil, false},
		"one that failed":                      {"alex/recipes", updates("patch"), "failed", nil, false},
		"a minor one":                          {"alex/atlas", updates("minor"), "passed", nil, false},
		"a group with a minor one":             {"alex/atlas", updates("patch", "minor"), "passed", nil, false},
		"with a commit of somebody else": {"alex/atlas", updates("patch"), "passed", func(p M) {
			c := p["commits"].([]M)
			p["commits"] = append([]M{{"sha": "x", "author": M{"login": "alex"}, "commit": M{"message": updates("patch"), "verification": M{"verified": true}}}}, c...)
		}, false},
		"with a commit that GitHub did not sign":       {"alex/atlas", updates("patch"), "passed", func(p M) { p["commits"].([]M)[0]["commit"].(M)["verification"] = M{"verified": false} }, false},
		"somebody else's that looks like Dependabot's": {"alex/atlas", updates("patch"), "passed", func(p M) { p["user"] = M{"login": "mallory", "type": "User"} }, false},
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			w := signedIn(t)
			w.merges(true)
			w.aBump(x.repo, 900, x.message, x.ci, x.more)
			w.s.watch.one(t.Context(), x.repo+"#900")
			w.s.watch.patches() // a round, for one that was ready when it was first seen
			if got := w.merged(x.repo + "#900"); got != x.merged {
				t.Errorf("merged: %v", got)
			}
		})
	}
}

func TestAPatchUpdateWaitsForTheOwnerWhereHeDidNotSaySo(t *testing.T) {
	w := signedIn(t)
	w.aBump("alex/atlas", 900, updates("patch"), "passed", nil)
	w.s.watch.one(t.Context(), "alex/atlas#900")
	w.s.watch.patches()
	if w.merged("alex/atlas#900") {
		t.Error("it merged, and nobody had said so")
	}
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	p.AutoPatch = true
	w.must(200, "PUT", "settings", p, `"auto_patch":true`)
	if !w.merged("alex/atlas#900") {
		t.Error("he said so, and it is still open")
	}
}

// A page of notifications that stood open on a computer put back what had been switched off on the phone.
func TestWhatIsNotSentStaysAsAnotherDeviceMadeIt(t *testing.T) {
	w := signedIn(t)
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	w.must(200, "PUT", "settings", M{"auto_patch": true}, `"auto_patch":true`)
	p.Notify.Minute = 42
	w.must(200, "PUT", "settings", M{"notify": p.Notify}, `"auto_patch":true`)
	w.must(200, "PUT", "settings", M{"auto_patch": false}, `"minutes":42`)
	p.Notify.Minute = 0
	if code, text := w.ask("PUT", "settings", M{"notify": p.Notify}, nil); code != 400 {
		t.Errorf("%d %s", code, text)
	}
}

func TestAMergeThatIsRefusedForTheMomentIsTriedAgain(t *testing.T) {
	w := signedIn(t)
	w.merges(true)
	w.s.watch.pause = time.Millisecond
	w.fake.Set(func() { w.fake.Refuse = 2 })
	w.aBump("alex/atlas", 900, updates("patch"), "passed", nil)
	w.s.watch.one(t.Context(), "alex/atlas#900")
	w.s.watch.patches()
	for end := time.Now().Add(2 * time.Second); time.Now().Before(end) && !w.fake.Merged("alex/atlas", 900); time.Sleep(10 * time.Millisecond) {
	}
	if !w.fake.Merged("alex/atlas", 900) {
		t.Error("it was given up")
	}
	entries := w.s.store.Audit(5)
	if len(entries) == 0 || entries[0].Action != "merge (patch update, by itself)" || entries[0].Error != "" {
		t.Errorf("the log has %+v", entries)
	}
}

func TestAPrivateRepositorysPullRequestWaitsForItsCI(t *testing.T) {
	p := &Pull{State: "open", CI: "running", How: "unstable"} // what GitHub says where no rule asks for a check
	if got := mergeWord(p); got != "waiting" {
		t.Errorf("while its CI runs it is %s", got)
	}
	if p.CI = "passed"; mergeWord(p) != "ready" {
		t.Errorf("when it passed it is %s", mergeWord(p))
	}
}
