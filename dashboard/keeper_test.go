package main

import (
	"slices"
	"strings"
	"testing"
	"time"
)

// startedAt is what was started in which repository since the last look, as `repository workflow inputs`.
func (w *world) startedAt() []string {
	out := []string{}
	w.fake.Set(func() {
		for _, d := range w.fake.Dispatched {
			out = append(out, d)
		}
		w.fake.Dispatched = nil
	})
	slices.Sort(out)
	return out
}

func (w *world) starts(what string, wanted ...string) {
	w.t.Helper()
	got := []string{}
	for range 40 {
		if got = append(got, w.startedAt()...); len(got) >= len(wanted) && len(wanted) > 0 {
			break
		}
		time.Sleep(25 * time.Millisecond)
	}
	slices.Sort(got)
	if !slices.Equal(got, wanted) {
		w.t.Errorf("%s starts %q, not %q", what, got, wanted)
	}
}

func TestARepositoryIsHeldToTheStandardAsSoonAsItMoves(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.startedAt()
	repo := func(name string) M {
		return M{"name": name, "full_name": "alex/" + name, "default_branch": "main"}
	}
	w.webhook("repository", M{"action": "created", "repository": repo("orchard")})
	w.starts("a new repository", "alex/standards reconcile.yml repo=orchard")
	w.webhook("push", M{"ref": "refs/heads/main", "repository": repo("atlas")})
	w.starts("a push to main", "alex/standards reconcile.yml repo=atlas")
	w.webhook("installation_repositories", M{"action": "added", "repositories_added": []M{repo("a"), repo("b")}})
	w.starts("several at once", "alex/standards reconcile.yml repo=")
	w.webhook("push", M{"ref": "refs/tags/iphone-v1.4.0", "repository": repo("harbor")})
	w.starts("a version of an app", "alex/standards iphone.yml ")
	w.webhook("workflow_run", M{"action": "completed", "repository": repo("atlas"), "workflow_run": M{"id": 3, "head_branch": "standard/files", "conclusion": "success", "path": ".github/workflows/other.yml"}})
	w.starts("a pull request of the reconciler's that passed", "alex/standards reconcile.yml repo=atlas")
	for what, body := range map[string]M{"a push to a branch": {"ref": "refs/heads/x", "repository": repo("atlas")}, "a branch that goes": {"ref": "refs/heads/main", "deleted": true, "repository": repo("atlas")},
		"a push of standards": {"ref": "refs/heads/main", "repository": repo("standards")}, "what only carries questions": {"ref": "refs/heads/main", "repository": repo(postRepo)}} {
		w.webhook("push", body)
		w.starts(what)
	}
}

func TestACopyOfTheFrameworkIsUpdatedOnceThereIsAVersion(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.settles(ownText)
	has := func(sha string) {
		w.fake.Set(func() {
			w.fake.Framework, w.fake.Channel = `{"from": "alex/harbor", "commit": "`+sha+`", "version": "2026.10.30"}`, "abc1234"
		})
	}
	at := func(clock string) time.Time { return must(time.Parse(time.DateTime, "2026-11-02 "+clock)) }
	has("abc1234")
	w.s.due(t.Context(), at("01:00:00"))
	w.starts("the newest one", "alex/standards reconcile.yml repo=")
	has("0ld0ld0")
	w.s.due(t.Context(), at("01:05:00"))
	w.starts("a look too soon")
	w.s.due(t.Context(), at("01:11:00"))
	w.starts("a new version", "alex/standards update.yml ")
	w.s.due(t.Context(), at("01:22:00"))
	w.starts("the same one, which is on its way")
	var s Standard
	if w.ask("GET", "standard", nil, &s); s.Version != "2026.10.30" || s.Newer == "" {
		t.Errorf("%+v", s)
	}
}

func TestAPrivateRepositoryIsAskedForByItsNumber(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.startedAt()
	w.fake.Set(func() { w.fake.Secret = "harbor" })
	repo := func(name string) M { return M{"name": name, "full_name": "alex/" + name, "default_branch": "main"} }
	w.webhook("push", M{"ref": "refs/heads/main", "repository": repo("harbor")})
	w.starts("a private one", "alex/standards reconcile.yml repo=id:77")
	w.webhook("push", M{"ref": "refs/heads/main", "repository": repo("atlas")})
	w.starts("a public one", "alex/standards reconcile.yml repo=atlas")
}

func TestTheNightsBeginByThemselvesAndOnce(t *testing.T) {
	w := signedIn(t)
	w.connected()
	at := func(clock string) time.Time { return must(time.Parse(time.DateTime, "2026-11-02 "+clock)) }
	w.s.due(t.Context(), at("05:00:00"))
	w.starts("the first look", "alex/standards reconcile.yml repo=")
	w.s.due(t.Context(), at("07:20:00"))
	w.starts("too early")
	w.s.due(t.Context(), at("07:32:00"))
	got := w.startedAt()
	if len(got) < 3 || !slices.Contains(got, "alex/harbor ci.yml mode=nightly") || slices.ContainsFunc(got, func(s string) bool { return !strings.HasSuffix(s, " ci.yml mode=nightly") }) {
		t.Errorf("the night started %q", got)
	}
	w.s.due(t.Context(), at("07:33:00"))
	w.starts("a second look")
	w.s.due(t.Context(), at("11:01:00"))
	w.starts("six hours after the first", "alex/standards reconcile.yml repo=")
	// One it was off for is made up for in the morning, and not in the evening.
	w.s.due(t.Context(), at("11:02:00").Add(24*time.Hour))
	if got := w.startedAt(); !slices.Contains(got, "alex/harbor ci.yml mode=nightly") {
		t.Errorf("the next night started %q", got)
	}
	w.s.due(t.Context(), at("18:00:00").Add(48*time.Hour))
	w.starts("an evening after a night that was missed", "alex/standards reconcile.yml repo=")
}
