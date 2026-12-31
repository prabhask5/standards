package main

import (
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"slices"
	"strings"
	"testing"
	"time"
)

func TestWhatARunHasComeTo(t *testing.T) {
	jobs := func(said string) (out []Job) {
		for _, x := range strings.Split(said, ", ") {
			name, state, _ := strings.Cut(x, "=")
			out = append(out, Job{Name: "ci / " + name, State: state})
		}
		return out
	}
	const good = "plan=passed, unit=passed, e2e-1of2=passed, "
	for said, want := range map[string]string{
		good + "required=queued":  "success", // nothing is left to find
		good + "required=running": "success",
		good + "required=passed":  "success",
		good + "required=failed":  "failure", // the job knows better
		good + "required=queued, pictures=failed, app version=queued":                    "success", // no part of it
		good + "required=cancelled":                                                      "",
		"plan=passed, unit=passed, e2e=running":                                          "", // it has not come to its end
		"plan=passed, unit=failed, required=queued":                                      "",
		"plan=passed, unit=cancelled, required=queued":                                   "",
		"plan=passed, unit=failed, collect=passed, again (unit)=passed, required=queued": "", // the job says whether that was enough
		"plan=passed, unit=passed, collect=passed, required=queued":                      "",
		"plan=passed, unit=passed, app=failed, required=queued":                          "",
		"unit=passed, required=queued":                                                   "", // no run of standards'
		"plan=passed, unit=failed, required=failed":                                      "failure",
	} {
		if got := verdict(jobs(said)); got != want {
			t.Errorf("%s: %q, not %q", said, got, want)
		}
	}
}

// asApp has the dashboard speak as its App, which may write checks or not.
func (w *world) asApp(checks string) {
	w.t.Helper()
	w.connected()
	w.fake.Set(func() {
		w.fake.Permissions = M{"contents": "write", "issues": "write", "pull_requests": "write", "checks": checks}
	})
	w.s.gh.token = ""
	w.s.gh.reconnect()
}

// runs gives a pull request of the fake's a run whose jobs stand like that, and has the dashboard read both.
func (w *world) ci(number int, id int64, change M, jobs ...string) (commit string) {
	w.t.Helper()
	now := time.Now().UTC().Add(-10 * time.Minute)
	w.fake.Set(func() {
		if w.fake.Pull("alex/atlas", number) == nil {
			w.fake.Open("alex/atlas", number, "A change", "alex", fmt.Sprint("change-", number), "")
		}
		p := w.fake.Pull("alex/atlas", number)
		commit = p["head"].(M)["sha"].(string)
		run := M{"id": id, "run_attempt": 1, "display_title": "A change", "head_branch": p["head"].(M)["ref"], "head_sha": commit, "event": "pull_request", "status": "in_progress", "path": ciFile,
			"created_at": now, "run_started_at": now, "updated_at": now, "html_url": "https://github.com/alex/atlas/actions/runs/" + itoa(id), "pull_requests": []M{{"number": number}}}
		for k, v := range change {
			run[k] = v
		}
		all := []M{}
		for _, x := range jobs {
			name, state, _ := strings.Cut(x, "=")
			all = append(all, aJob(id, name, state))
		}
		w.fake.Began("alex/atlas", run, all...)
	})
	if err := w.s.watch.repo(context.Background(), "alex/atlas"); err != nil {
		w.t.Fatal(err)
	}
	return commit
}

var jobIDs int64 = 700000

func aJob(run int64, name, state string) M {
	jobIDs++
	now := time.Now().UTC().Add(-time.Minute)
	j := M{"id": jobIDs, "run_id": run, "run_attempt": 1, "name": "ci / " + name, "status": "completed", "conclusion": state, "created_at": now, "started_at": now, "completed_at": now.Add(time.Second),
		"runner_name": "GitHub Actions 4", "runner_group_name": "GitHub Actions", "labels": []string{"ubuntu-24.04"}}
	if state == "queued" {
		j["status"], j["conclusion"], j["started_at"], j["completed_at"], j["runner_name"] = "queued", nil, nil, nil, ""
	}
	return j
}

func TestAPullRequestIsGreenBeforeItsLastJobHasAMachine(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	commit := w.ci(301, 81001, nil, "plan=success", "unit=success", "required=queued")
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": aJob(81001, "required", "queued")})
	waitFor(t, "the App's check", func() bool { return slices.Equal(w.fake.Checks(commit, gateCheck), []string{"success"}) })
	// GitHub tells of it like of any other, while the job still waits.
	w.webhook("check_run", M{"action": "created", "check_run": M{"id": 1, "name": "ci / required", "status": "queued", "conclusion": nil, "head_sha": commit}})
	w.webhook("check_run", M{"action": "created", "check_run": M{"id": 2, "name": gateCheck, "status": "completed", "conclusion": "success", "head_sha": commit, "completed_at": time.Now().UTC()}})
	if p := w.known("alex/atlas#301"); p.CI != "passed" {
		t.Errorf("the pull request is %s", p.CI)
	}
	// It is said once, whoever comes upon it again; and what the job says in the end goes before.
	w.s.watch.gates(context.Background())
	w.webhook("check_run", M{"action": "completed", "check_run": M{"id": 1, "name": "ci / required", "status": "completed", "conclusion": "failure", "head_sha": commit, "completed_at": time.Now().UTC()}})
	if p := w.known("alex/atlas#301"); p.CI != "failed" {
		t.Errorf("the job failed, and the pull request is %s", p.CI)
	}
	if all := w.fake.Checks(commit, gateCheck); len(all) != 1 {
		t.Errorf("said %v", all)
	}
}

// The rules ask for the check of the App there is now. What the one before said of a pull request that was green already
// does not count any more, and nothing else would ever say it again.
func TestAnotherAppSaysAgainWhatTheOneBeforeSaid(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	speaks := func(id int64) {
		w.fake.Set(func() { w.fake.Speaks = id })
		if err := w.s.store.Change(func(v *Settings) error { was := *v.App; was.ID = id; v.App = &was; return nil }); err != nil {
			t.Fatal(err)
		}
	}
	speaks(41)
	commit := w.ci(305, 81005, nil, "plan=success", "unit=success", "required=queued")
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": aJob(81005, "required", "queued")})
	waitFor(t, "the first App's check", func() bool { return len(w.fake.Checks(commit, gateCheck)) == 1 })
	round := func() {
		if err := w.s.watch.repo(context.Background(), "alex/atlas"); err != nil {
			t.Fatal(err)
		}
		w.webhook("check_run", M{"action": "created", "check_run": M{"id": 1, "name": "ci / required", "status": "queued", "conclusion": nil, "head_sha": commit}})
		w.s.watch.gates(context.Background())
	}
	round()
	if all := w.fake.Checks(commit, gateCheck); len(all) != 1 {
		t.Fatalf("one App said %v", all)
	}
	speaks(42)
	round()
	round()
	if all := w.fake.Checks(commit, gateCheck); !slices.Equal(all, []string{"success", "success"}) {
		t.Errorf("after the change of App they said %v", all)
	}
	if p := w.known("alex/atlas#305"); p.CI != "passed" {
		t.Errorf("the pull request is %s", p.CI)
	}
}

// All that is left of such a run is a job that adds up. It is no run that is waited for, merged or not, and it has begun
// long ago, whatever GitHub calls it.
func TestARunThatHasPassedButForItsReport(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	run := func() (r Run) {
		for _, x := range w.s.watch.runsOf("alex/atlas") {
			if x.ID == 81006 {
				r = x
			}
		}
		return r
	}
	shown := func() bool {
		var home Home
		w.ask("GET", "home", nil, &home)
		return slices.ContainsFunc(home.Going, func(r Run) bool { return r.ID == 81006 })
	}
	w.ci(306, 81006, M{"status": "queued"}, "plan=success", "unit=queued")
	if r := run(); r.State != "queued" || r.Adding || !shown() {
		t.Fatalf("before its first machine: %+v", r)
	}
	unit := M{}
	w.fake.Set(func() {
		maps.Copy(unit, w.fake.LastJob(81006))
		unit["status"], unit["started_at"] = "in_progress", time.Now().UTC()
	})
	w.webhook("workflow_job", M{"action": "in_progress", "workflow_job": unit})
	if err := w.s.watch.repo(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if r := run(); r.State != "running" || !shown() {
		t.Errorf("it has begun, and is %s", r.State)
	}
	last := aJob(81006, "required", "queued")
	w.fake.Set(func() {
		for _, j := range w.fake.Jobs(81006) {
			j["status"], j["conclusion"], j["completed_at"] = "completed", "success", time.Now().UTC()
		}
		w.fake.Job(81006, last)
	})
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": last})
	waitFor(t, "that only its report is to come", func() bool { return run().Adding })
	if err := w.s.watch.repo(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if r := run(); !r.Adding || r.State != "running" || shown() {
		t.Errorf("read again it is %+v, on Home: %v", r, shown())
	}
	w.fake.Set(func() {
		r := w.fake.Run("alex/atlas", 81006)
		r["status"], r["conclusion"], r["updated_at"] = "completed", "success", time.Now().UTC()
	})
	if err := w.s.watch.repo(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if r := run(); r.Adding || r.State != "passed" {
		t.Errorf("when it has ended it is %+v", r)
	}
}

func TestTheGatePassesTheJobsWordOn(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	failed := w.ci(302, 81002, nil, "plan=success", "unit=failure", "required=queued")
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": aJob(81002, "required", "queued")})
	time.Sleep(100 * time.Millisecond)
	if all := w.fake.Checks(failed, gateCheck); len(all) != 0 {
		t.Fatalf("a run with a failed test is %v before its report", all)
	}
	w.webhook("workflow_job", M{"action": "completed", "workflow_job": func() M { j := aJob(81002, "required", "failure"); j["id"] = jobIDs + 1; return j }()})
	waitFor(t, "its failure", func() bool { return slices.Equal(w.fake.Checks(failed, gateCheck), []string{"failure"}) })

	// What no webhook told of is found by the round, by the job's own check.
	quiet := w.ci(303, 81003, M{"status": "completed", "conclusion": "success"}, "plan=success", "unit=success", "required=success")
	w.webhook("check_run", M{"action": "completed", "check_run": M{"id": 3, "name": "ci / required", "status": "completed", "conclusion": "success", "head_sha": quiet, "completed_at": time.Now().UTC()}})
	w.s.watch.gates(context.Background())
	if all := w.fake.Checks(quiet, gateCheck); !slices.Equal(all, []string{"success"}) {
		t.Errorf("the round said %v", all)
	}

	// A workflow of the pull request's own that only has jobs of these names is none of standards'.
	other := w.ci(304, 81004, M{"referenced_workflows": []M{{"path": "somebody/else/.github/workflows/standards.yml@v2"}}}, "plan=success", "required=success")
	w.webhook("workflow_job", M{"action": "completed", "workflow_job": aJob(81004, "required", "success")})
	time.Sleep(100 * time.Millisecond)
	if all := w.fake.Checks(other, gateCheck); len(all) != 0 {
		t.Errorf("a workflow of somebody else's passed the gate: %v", all)
	}
}

func TestWhoseCheckTheRulesAskForIsSaidToTheReconciler(t *testing.T) {
	w := signedIn(t)
	w.asApp("read")
	up := func(status int) {
		t.Helper()
		if got, text := w.ask("GET", "/hooks/gate", nil, nil); got != status {
			t.Errorf("/hooks/gate answers %d %s", got, text)
		}
	}
	up(503)
	w.s.keepGate(context.Background())
	if v := w.fake.Variable("alex/standards", gateVariable); v != "" || w.fake.Did(reconcileCall) {
		t.Errorf("an App that may not write checks is offered: %s", v)
	}
	w.fake.Set(func() { w.fake.Permissions["checks"] = "write" })
	w.webhook("installation", M{"action": "new_permissions_accepted"})
	up(200)
	w.s.keepGate(context.Background())
	var said struct {
		App   int64
		Repos []string
	}
	_ = json.Unmarshal([]byte(w.fake.Variable("alex/standards", gateVariable)), &said)
	if said.App != 1 || !slices.Contains(said.Repos, "alex/atlas") || slices.Contains(said.Repos, "alex/standards") || !w.fake.Did(reconcileCall) {
		t.Errorf("the reconciler is told %+v", said)
	}
	n := 0
	calls := func() (n int) {
		w.fake.Set(func() {
			for _, c := range w.fake.Calls {
				if c == reconcileCall {
					n++
				}
			}
		})
		return n
	}
	n = calls()
	if w.s.keepGate(context.Background()); calls() != n {
		t.Error("it is said again though nothing changed")
	}
	// The owner takes it back: the rules ask for the job's again.
	w.fake.Set(func() { w.fake.Permissions["checks"] = "read" })
	w.s.gh.reconnect()
	if w.s.keepGate(context.Background()); w.fake.Variable("alex/standards", gateVariable) != `{"app":1,"repos":[]}` {
		t.Errorf("then it is told %s", w.fake.Variable("alex/standards", gateVariable))
	}
}

// The owner has a standards of their own, which everybody calls. The one it was copied from is one of the watched
// repositories still, and mends the dashboard: its rule asks for the job's check, and its runs count as they did.
func TestTheFrameworkBesideAStandardsOfTheOwnersOwn(t *testing.T) {
	w := signedIn(t)
	w.asApp("write")
	w.s.watch.state.mu.Lock()
	w.s.watch.standard, w.s.watch.called = "alex/my-standards", nil
	w.s.watch.state.mu.Unlock()
	w.fake.Set(func() {
		w.fake.File("alex/standards", ".github/workflows/ci.yml", "jobs:\n  ci:\n    uses: ./.github/workflows/standards.yml\n")
	})
	w.s.watch.one(t.Context(), "alex/standards"+keyAbout)
	if !w.s.watch.runsOurs("alex/standards/.github/workflows/standards.yml@refs/heads/x", "standards.yml") {
		t.Error("its own runs are somebody else's")
	}
	w.s.keepGate(t.Context())
	if said := w.fake.Variable("alex/my-standards", gateVariable); !strings.Contains(said, `"alex/atlas"`) || strings.Contains(said, `"alex/standards"`) {
		t.Errorf("the reconciler is told %s", said)
	}
}

func TestAReplacedRunHoldsNobodyUp(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ci(305, 81005, nil, "plan=success", "unit=cancelled", "required=queued")
	w.ci(305, 81006, M{"status": "pending"})
	end := "POST repos/alex/atlas/actions/runs/81005/force-cancel"
	w.fake.Set(func() { w.fake.Run("alex/atlas", 81006)["created_at"] = time.Now().UTC().Add(-time.Second) })
	_ = w.s.watch.runs(context.Background(), "alex/atlas")
	if w.s.watch.replaced(context.Background(), time.Now()); w.fake.Did(end) {
		t.Error("GitHub had no time to end it by itself")
	}
	w.s.watch.replaced(context.Background(), time.Now().Add(replaceIn))
	if !w.fake.Did(end) {
		t.Error("the old run still holds the new one up")
	}
	// On main no run replaces another: the one that waits, waits.
	w.ci(306, 81007, M{"event": "push", "head_branch": "main"}, "plan=success", "unit=queued")
	w.ci(306, 81008, M{"event": "push", "head_branch": "main", "status": "pending"})
	w.s.watch.replaced(context.Background(), time.Now().Add(time.Hour))
	for _, id := range []string{"81006", "81007"} {
		if w.fake.Did("POST repos/alex/atlas/actions/runs/" + id + "/force-cancel") {
			t.Errorf("run %s was ended", id)
		}
	}
}

func TestWhatNothingCouldFinishIsStartedAgain(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := time.Now()
	record := func(id int64, mode string) {
		w.fake.Set(func() {
			w.fake.Record(id, M{"repository": "alex/atlas", "run_id": itoa(id), "mode": mode, "outcome": "pending", "jobs": []M{}})
			x := w.fake.Run("alex/atlas", id)
			x["status"], x["conclusion"], x["updated_at"] = "completed", "failure", now.UTC()
		})
		if err := w.s.watch.runs(context.Background(), "alex/atlas"); err != nil {
			t.Fatal(err)
		}
	}
	again := func(id int64) bool {
		return w.fake.Did("POST repos/alex/atlas/actions/runs/" + itoa(id) + "/rerun-failed-jobs")
	}
	night := M{"event": "workflow_dispatch", "display_title": "Nightly", "head_branch": "main", "pull_requests": []M{}}
	w.ci(307, 81010, night, "plan=success", "mac=cancelled", "required=failure")
	record(81010, "nightly")
	w.ci(308, 81011, nil, "plan=success", "mac=cancelled", "required=failure")
	record(81011, "pr")
	if r := w.theRun(81010); r.State != "standards" || !r.Again {
		t.Fatalf("the night is %+v", r)
	}
	if slices.ContainsFunc(w.s.store.notices(), func(n Notice) bool { return n.Run == 81010 || n.Run == 81011 }) {
		t.Error("the owner is told of what goes on by itself")
	}
	w.s.watch.unfinished(context.Background(), now.Add(time.Minute))
	if again(81010) || again(81011) {
		t.Error("it was not given any time")
	}
	w.s.watch.unfinished(context.Background(), now.Add(againAfter+time.Second))
	if !again(81010) || !again(81011) {
		t.Error("they were not started again")
	}
	w.must(200, "GET", "audit", nil, `"run failed jobs again (nothing failed, by itself)"`)
	if r := w.theRun(81010); r.State != "queued" || r.Attempt != 2 || r.Again {
		t.Errorf("after that it is %+v", r)
	}

	// Nobody waits for what an older night or an old commit would say, and a day is enough.
	w.ci(309, 81012, nil, "plan=success", "mac=cancelled", "required=failure")
	record(81012, "pr")
	w.webhook("pull_request", M{"action": "synchronize", "pull_request": w.payload("alex/atlas", 309, M{"head": M{"ref": "change-309", "sha": strings.Repeat("a", 40)}})})
	w.ci(310, 81013, nil, "plan=success", "mac=cancelled", "required=failure")
	record(81013, "pr")
	w.s.watch.unfinished(context.Background(), now.Add(againFor))
	if again(81012) || again(81013) {
		t.Error("they were started again though nobody waits, or for ever")
	}
	if r := w.theRun(81013); r.Again || r.State != "standards" {
		t.Errorf("given up, it is %+v", r)
	}
	if !slices.ContainsFunc(w.s.store.notices(), func(n Notice) bool { return n.Run == 81013 }) {
		t.Error("the owner does not hear that it was given up")
	}
}

// GitHub names a run's pull request while it is open, and not a moment longer.
func TestTheRunOfAClosedPullRequest(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ci(311, 81021, nil, "plan=success", "unit=in_progress")
	w.ci(312, 81022, nil, "plan=success", "unit=in_progress")
	run := func(id string) (r Run) {
		w.ask("GET", "runs/alex/atlas/"+id, nil, &r)
		return r
	}
	did := func(id string) bool { return w.fake.Did("POST repos/alex/atlas/actions/runs/" + id + "/cancel") }
	if w.s.watch.closed(t.Context()); run("81021").Pull != 311 || run("81021").PullIs != "" || did("81021") {
		t.Fatalf("while it is open: %+v", run("81021"))
	}
	w.webhook("pull_request", M{"action": "closed", "pull_request": w.payload("alex/atlas", 311, M{"state": "closed"})})
	w.webhook("pull_request", M{"action": "closed", "pull_request": w.payload("alex/atlas", 312, M{"state": "closed", "merged": true})})
	w.fake.Set(func() {
		for _, id := range []int64{81021, 81022} {
			delete(w.fake.Run("alex/atlas", id), "pull_requests")
		}
	})
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": w.fake.Run("alex/atlas", 81021)})
	_ = w.s.watch.runs(t.Context(), "alex/atlas")
	if a, b := run("81021"), run("81022"); a.Pull != 311 || a.PullIs != "closed" || b.Pull != 312 || b.PullIs != "merged" {
		t.Errorf("closed: %d %q, merged: %d %q", a.Pull, a.PullIs, b.Pull, b.PullIs)
	}
	if w.s.watch.closed(t.Context()); !did("81021") || did("81022") || !run("81021").Stopping {
		t.Errorf("nobody waits for the closed one's: %+v", run("81021"))
	}

	// One the dashboard never saw with its number is found by its branch.
	w.s.watch.state.mu.Lock()
	for i := range w.s.watch.state.Runs["alex/atlas"] {
		if r := &w.s.watch.state.Runs["alex/atlas"][i]; r.ID == 81022 {
			r.Pull, r.Commit = 0, "an earlier one"
		}
	}
	for _, p := range w.s.watch.state.Past {
		if p.Number == 312 {
			p.Created = time.Now().Add(-time.Hour)
		}
	}
	w.s.watch.tie("alex/atlas")
	w.s.watch.state.mu.Unlock()
	if r := run("81022"); r.Pull != 312 || r.PullIs != "merged" {
		t.Errorf("by its branch: %d %q", r.Pull, r.PullIs)
	}
}
