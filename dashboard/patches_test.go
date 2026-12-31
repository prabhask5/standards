package main

import (
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// bumped is what Dependabot writes into the message of a commit, for each of what it updates.
func bumped(kinds ...string) string {
	text, list := "Bump something\n\n", ""
	for i, k := range kinds {
		name, to := "a"+itoa(int64(i)), map[string]string{"patch": "1.0.1", "minor": "1.1.0", "major": "2.0.0"}[k]
		list += "- dependency-name: " + name + "\n  dependency-version: " + to + "\n  dependency-type: direct:production\n"
		if k != "" {
			text += "Updates `" + name + "` from 1.0.0 to " + to + "\n"
			list += "  update-type: version-update:semver-" + k + "\n"
		}
	}
	return text + "\n---\nupdated-dependencies:\n" + list + "...\n\nSigned-off-by: dependabot[bot] <support@github.com>"
}

// oneBump is one as it is written for a single dependency, as in a real commit.
func oneBump(name, from, to, more string) string {
	plain := strings.Trim(name, `"`)
	return "Bump " + plain + " from " + from + " to " + to + " in /web\n\nBumps [" + plain + "](https://github.com/x/y) from " + from + " to " + to +
		".\n- [Commits](https://github.com/x/y/compare/v" + from + "...v" + to + ")\n" + below(name, to, more)
}

func below(name, to, more string) string {
	return "\n---\nupdated-dependencies:\n- dependency-name: " + name + "\n  dependency-version: " + to + "\n  dependency-type: " + more + "\n...\n\nSigned-off-by: dependabot[bot] <support@github.com>"
}

func TestWhatDependabotUpdates(t *testing.T) {
	const minor, patch = "direct:production\n  update-type: version-update:semver-minor", "direct:production\n  update-type: version-update:semver-patch"
	for what, x := range map[string]struct {
		message string
		kinds   []string
	}{
		"a patch":                              {bumped("patch"), []string{"patch"}},
		"a group":                              {bumped("patch", "minor", "major"), []string{"patch", "minor", "major"}},
		"one it says nothing of":               {bumped("patch", ""), []string{"patch", ""}},
		"no list":                              {"Bump serde from 1.0.219 to 1.0.221", []string{}},
		"an indirect patch":                    {oneBump("ws", "8.23.0", "8.23.4", "indirect"), []string{"patch"}},
		"an indirect minor":                    {oneBump("cross-spawn", "7.0.6", "7.1.2", "indirect"), []string{"minor"}},
		"an indirect major":                    {oneBump("ws", "7.5.0", "8.23.4", "indirect"), []string{"major"}},
		"a name in quotes":                     {oneBump(`"@types/node"`, "24.19.4", "24.19.5", "indirect"), []string{"patch"}},
		"a title with more before it":          {"build(deps): " + oneBump("ws", "8.23.0", "8.23.4", "indirect"), []string{"patch"}},
		"several together":                     {"Bump ws and x in /web\n\nUpdates `ws` from 8.23.0 to 8.23.4\n" + below("ws", "8.23.4", "indirect"), []string{"patch"}},
		"two versions of one":                  {"Bump ws\n\nUpdates `ws` from 8.23.0 to 8.23.4\nUpdates `ws` from 7.5.0 to 8.23.4\n" + below("ws", "8.23.4", "indirect"), []string{"major"}},
		"one version unknown":                  {"Bump ws\n\nUpdates `ws` from 8.23.0 to 8.23.4\nUpdates `ws` from next to 8.23.4\n" + below("ws", "8.23.4", "indirect"), []string{""}},
		"an address with other versions in it": {"Bump ws from 7.5.0 to 8.23.4\n\nBumps [ws](https://x.example\nUpdates `ws` from 8.23.3 to 8.23.4\n) from 7.5.0 to 8.23.4.\n" + below("ws", "8.23.4", "indirect"), []string{"major"}},
		"the same without them in the title":   {"Bump ws\n\nBumps [ws](https://x.example) from 8.23.3 to 8.23.4.\n" + below("ws", "8.23.4", "indirect"), []string{""}},
		"another's versions":                   {"Bump wss from 8.23.0 to 8.23.4\n" + below("ws", "8.23.4", "indirect"), []string{""}},
		"another version":                      {"Bump ws from 8.23.0 to 8.23.4\n" + below("ws", "9.0.0", "indirect"), []string{""}},
		"one that goes back":                   {oneBump("ws", "8.23.4", "8.23.0", "indirect"), []string{""}},
		"before a release":                     {oneBump("ws", "8.23.0", "8.23.1-rc.1", "indirect"), []string{""}},
		"a number without end":                 {oneBump("ws", "99999999999999999999.0.0", "99999999999999999999.0.1", "indirect"), []string{""}},
		"an image's digest":                    {"Bump debian from `8aa5a7b` to `faa19aa` in /deploy\n" + below("debian", "trixie-slim", "direct:production"), []string{""}},
		"a minor below 1.0":                    {oneBump("rusqlite", "0.43.0", "0.44.0", minor), []string{"breaking"}},
		"a patch below 1.0":                    {oneBump("rustls", "0.23.46", "0.23.49", patch), []string{"patch"}},
		"a minor from nowhere":                 {"Update x requirement\n\nUpdates the requirements on [x](https://github.com/x/y) to permit the latest version.\n" + below("x", "1.4.0", minor), []string{"breaking"}},
		"a minor of an action":                 {oneBump("actions/setup-node", "7.1", "7.2", minor), []string{"minor"}},
	} {
		if got := updates(x.message); !slices.Equal(got, x.kinds) {
			t.Errorf("%s: %q, not %q", what, got, x.kinds)
		}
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

func (w *world) merges(patch, minor bool) {
	w.t.Helper()
	if err := w.s.store.Change(func(v *Settings) error { v.AutoPatch, v.AutoMinor = patch, minor; return nil }); err != nil {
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
		"in a public repository":               {"alex/atlas", bumped("patch"), "passed", nil, true},
		"in a private one, which has no rules": {"alex/recipes", bumped("patch"), "passed", nil, true},
		"a group of patches":                   {"alex/atlas", bumped("patch", "patch"), "passed", nil, true},
		"in a private one while its CI runs":   {"alex/recipes", bumped("patch"), "running", nil, false},
		"in a private one before its CI began": {"alex/recipes", bumped("patch"), "", nil, false},
		"one that failed":                      {"alex/recipes", bumped("patch"), "failed", nil, false},
		"a minor one":                          {"alex/atlas", bumped("minor"), "passed", nil, false},
		"a group with a minor one":             {"alex/atlas", bumped("patch", "minor"), "passed", nil, false},
		"with a commit of somebody else": {"alex/atlas", bumped("patch"), "passed", func(p M) {
			c := p["commits"].([]M)
			p["commits"] = append([]M{{"sha": "x", "author": M{"login": "alex"}, "commit": M{"message": bumped("patch"), "verification": M{"verified": true}}}}, c...)
		}, false},
		"with a commit that GitHub did not sign":       {"alex/atlas", bumped("patch"), "passed", func(p M) { p["commits"].([]M)[0]["commit"].(M)["verification"] = M{"verified": false} }, false},
		"somebody else's that looks like Dependabot's": {"alex/atlas", bumped("patch"), "passed", func(p M) { p["user"] = M{"login": "mallory", "type": "User"} }, false},
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			w := signedIn(t)
			w.merges(true, false)
			w.aBump(x.repo, 900, x.message, x.ci, x.more)
			w.s.watch.one(t.Context(), x.repo+"#900")
			w.s.watch.patches() // a round, for one that was ready when it was first seen
			if got := w.merged(x.repo + "#900"); got != x.merged {
				t.Errorf("merged: %v", got)
			}
		})
	}
}

func TestWhatMergesFollowsBothSwitches(t *testing.T) {
	indirect := oneBump("ws", "8.23.0", "8.23.4", "indirect")
	for name, x := range map[string]struct {
		message      string
		patch, minor bool
		merged       bool
	}{
		"an indirect patch":             {indirect, true, false, true},
		"an indirect patch, off":        {indirect, false, false, false},
		"a minor one":                   {bumped("minor"), true, true, true},
		"a minor one without the patch": {bumped("minor"), false, true, true},
		"a patch where only minors may": {bumped("patch"), false, true, false},
		"a group of both":               {bumped("patch", "minor"), true, true, true},
		"a group with a major one":      {bumped("minor", "major"), true, true, false},
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			w := signedIn(t)
			w.merges(x.patch, x.minor)
			w.aBump("alex/atlas", 900, x.message, "passed", nil)
			w.s.watch.one(t.Context(), "alex/atlas#900")
			w.s.watch.patches()
			if got := w.merged("alex/atlas#900"); got != x.merged {
				t.Errorf("merged: %v", got)
			}
		})
	}
}

// What was looked at and left open is looked at again once more may merge, and the owner is told what did.
func TestAMinorUpdateMergesOnceTheOwnerSaysSo(t *testing.T) {
	w := signedIn(t)
	w.merges(true, false)
	w.aBump("alex/atlas", 900, bumped("minor"), "passed", nil)
	w.s.watch.one(t.Context(), "alex/atlas#900")
	w.s.watch.patches()
	if w.merged("alex/atlas#900") {
		t.Fatal("it merged, and only patches may")
	}
	told := func() []Notice {
		return slices.DeleteFunc(w.s.store.notices(), func(n Notice) bool { return n.Kind != "merged" })
	}
	if n := told(); len(n) != 0 {
		t.Fatalf("told: %+v", n)
	}
	w.must(200, "PUT", "settings", M{"auto_minor": true}, `"auto_patch":true`)
	if !w.merged("alex/atlas#900") {
		t.Fatal("he said so, and it is still open")
	}
	w.eventually("it is told", func() bool { return len(told()) == 1 })
	if n := told()[0]; n.Title != "atlas #900 merged by itself" || n.Mood != "good" || n.loud() || n.Link != "/pulls/alex/atlas/900" {
		t.Errorf("told: %+v", n)
	}
	w.eventually("it is in the log", func() bool {
		return slices.ContainsFunc(w.s.store.Audit(50), func(e Entry) bool {
			return e.Action == "merge (minor update, by itself)" && e.Target == "alex/atlas#900"
		})
	})
}

// The owner switches minor updates on while one is being looked at by what held before.
func TestASwitchThatTurnsMeanwhileIsNotMissed(t *testing.T) {
	w := signedIn(t)
	w.merges(true, false)
	w.aBump("alex/atlas", 900, bumped("minor"), "passed", nil)
	w.s.watch.one(t.Context(), "alex/atlas#900")
	w.s.watch.state.mu.RLock()
	p := w.s.watch.state.Pulls["alex/atlas#900"]
	w.s.watch.state.mu.RUnlock()
	w.s.watch.lookAgain()
	reading, on := make(chan struct{}), make(chan struct{})
	var first sync.Once
	w.fake.Set(func() {
		w.fake.Before = func(path string) {
			if strings.HasSuffix(path, "atlas/pulls/900/commits") {
				first.Do(func() { close(reading); <-on })
			}
		}
	})
	done := make(chan bool)
	go func() { done <- w.s.watch.mergeSmall(p) }()
	<-reading
	w.merges(true, true)
	w.s.watch.lookAgain()
	close(on)
	if <-done {
		t.Fatal("it merged by what held before")
	}
	if !w.s.watch.mergeSmall(p) {
		t.Error("it is not looked at again")
	}
}

// Settings from before there was the kind say nothing about it.
func TestWhatMergedByItselfIsCollectedUnlessTheOwnerSaysOtherwise(t *testing.T) {
	n := Notify{Rules: map[string]string{"needs": "instant"}}
	if n.rule("merged") != "batched" || n.rule("iphone") != "instant" || n.rule("ci") != "" {
		t.Errorf("%q, %q, %q", n.rule("merged"), n.rule("iphone"), n.rule("ci"))
	}
	n.Rules["merged"] = "off"
	if n.rule("merged") != "off" {
		t.Error("it is told, and he switched it off")
	}
}

func TestAPatchUpdateWaitsForTheOwnerWhereHeDidNotSaySo(t *testing.T) {
	w := signedIn(t)
	w.aBump("alex/atlas", 900, bumped("patch"), "passed", nil)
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
	w.merges(true, false)
	w.s.watch.pause = time.Millisecond
	w.fake.Set(func() { w.fake.Refuse = 2 })
	w.aBump("alex/atlas", 900, bumped("patch"), "passed", nil)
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
