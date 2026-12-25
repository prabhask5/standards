package main

import (
	"context"
	"encoding/json"
	"os"
	"slices"
	"strings"
	"testing"
	"time"
)

const reconcileCall = "POST repos/alex/standards/actions/workflows/reconcile.yml/dispatches"

// through has the checklist of atlas say which Apps its rule lets through, as the reconciler leaves it, and
// that the reconciler is done.
func (w *world) through(apps string) {
	w.t.Helper()
	w.fake.SetVariable("alex/atlas", "STANDARD_CHECKLIST", `[{"name":"What the default branch takes","ok":true,"says":"","apps":`+apps+`}]`)
	w.webhook("workflow_run", M{"repository": M{"full_name": "alex/standards"},
		"workflow_run": M{"id": 5, "run_attempt": 1, "path": ".github/workflows/reconcile.yml", "status": "completed", "conclusion": "success"}})
	waitFor(w.t, "how the rule stands is read when the reconciler is done", func() bool {
		return slices.ContainsFunc(w.repo("alex/atlas").Standard, func(a Asked) bool {
			said, _ := json.Marshal(a.Apps)
			return string(said) == strings.ReplaceAll(apps, " ", "")
		})
	})
}

func (w *world) said() (v struct {
	App  int64
	Slug string
	On   bool
}) {
	_ = json.Unmarshal([]byte(w.fake.Variable("alex/standards", anywayVariable)), &v)
	return v
}

func (w *world) anyway() bool {
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	return p.MergeAnyway
}

func TestMergeAnywayIsASwitch(t *testing.T) {
	w := signedIn(t)
	w.must(409, "PUT", "/auth/merge-anyway", M{"on": true}, "no GitHub App yet")
	w.connected()
	if w.anyway() {
		t.Fatal("it is on before anybody turned it on")
	}
	w.must(409, "POST", "pulls/alex/atlas/211/merge-anyway", nil, "it is turned on in the dashboard's Settings")
	w.must(400, "PUT", "/auth/merge-anyway", M{}, "say whether it is on")

	w.must(200, "PUT", "/auth/merge-anyway", M{"on": true}, `"merge_anyway":true`)
	if v := w.said(); v.App != 1 || v.Slug != "dash" || !v.On || !w.fake.Did(reconcileCall) {
		t.Errorf("the reconciler is told %+v, started: %v", v, w.fake.Did(reconcileCall))
	}
	w.must(200, "GET", "audit", nil, `"turn on","target":"Merge anyway"`)
	// Saving the other settings leaves it, whatever they say of it.
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	p.MergeAnyway = false
	w.must(200, "PUT", "settings", p, `"merge_anyway":true`)
	// What failed of the change itself is not merged by it.
	w.must(409, "POST", "pulls/alex/atlas/212/merge-anyway", nil, "")
	w.must(200, "POST", "pulls/alex/atlas/211/merge-anyway", nil, `"merged"`)

	w.must(200, "PUT", "/auth/merge-anyway", M{"on": false}, `"merge_anyway":false`)
	if v := w.said(); v.On || v.App != 1 {
		t.Errorf("off is told as %+v", v)
	}
}

// An app has the API, and what may be merged at all is not in it.
func TestOnlyThePageTurnsMergeAnywayOn(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := w.letIn()
	a.gets(401, "PUT", "/auth/merge-anyway", M{"on": true}, "")
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	p.MergeAnyway = true
	a.gets(200, "PUT", "settings", p, `"merge_anyway":false`)
	if w.anyway() || w.fake.Variable("alex/standards", anywayVariable) != "" {
		t.Error("an app turned it on")
	}
}

func TestADashboardThatIsLetThroughAlreadyFindsTheSwitchOn(t *testing.T) {
	w := signedIn(t)
	w.connected()
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	go w.s.watch.run(ctx) // it reads what a webhook says has changed
	w.through("[]")
	w.s.keepAnyway(context.Background())
	w.through("[12]") // another's
	w.s.keepAnyway(context.Background())
	if w.anyway() || w.fake.Did(reconcileCall) {
		t.Fatal("it turned itself on")
	}
	w.through("[12,1]")
	w.s.keepAnyway(context.Background())
	if v := w.said(); !w.anyway() || !v.On || v.App != 1 {
		t.Fatalf("on %v, told %+v", w.anyway(), v)
	}
	// Turned off, it stays off, though the rule still has it for a minute.
	w.must(200, "PUT", "/auth/merge-anyway", M{"on": false}, `"merge_anyway":false`)
	w.s.keepAnyway(context.Background())
	if w.anyway() || w.said().On {
		t.Error("it came back by itself")
	}
}

func TestAnotherAppNeedsNothingOfTheOwner(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.must(200, "PUT", "/auth/merge-anyway", M{"on": true}, "true")
	w.fake.SetVariable("alex/standards", anywayVariable, "by hand")
	w.s.keepAnyway(context.Background())
	if w.fake.Variable("alex/standards", anywayVariable) != "by hand" {
		t.Error("it is said again and again: two dashboards would never agree")
	}
	_ = w.s.store.Change(func(v *Settings) error { v.App.ID, v.App.Slug = 2, "dash-2"; return nil })
	w.s.keepAnyway(context.Background())
	if v := w.said(); v.App != 2 || v.Slug != "dash-2" || !v.On {
		t.Errorf("told %+v", v)
	}
	// Where GitHub does not answer, it is not kept as said, and said the next time.
	_ = w.s.store.Change(func(v *Settings) error { v.App.ID = 3; return nil })
	w.fake.Set(func() { w.fake.Broken = true })
	w.s.keepAnyway(context.Background())
	w.fake.Set(func() { w.fake.Broken = false })
	w.s.keepAnyway(context.Background())
	if v := w.said(); v.App != 3 {
		t.Errorf("told %+v", v)
	}
	kept, _ := os.ReadFile(w.s.store.dir + "/settings.json")
	if !strings.Contains(string(kept), `"merge_anyway"`) {
		t.Error("it is not kept")
	}
}

func waitFor(t *testing.T, what string, is func() bool) {
	t.Helper()
	for end := time.Now().Add(5 * time.Second); !is(); time.Sleep(20 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("not so: " + what)
		}
	}
}
