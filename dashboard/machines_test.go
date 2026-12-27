package main

import (
	"slices"
	"strings"
	"testing"
	"time"
)

func aMachine(id int64, system, status string, created time.Time) M {
	return M{"id": id, "run_attempt": 1, "display_title": "Machine (" + system + ")", "head_branch": "main", "head_sha": "abc", "event": "workflow_dispatch", "status": status, "path": ciFile,
		"created_at": created, "run_started_at": created, "updated_at": created, "html_url": "https://github.com/alex/atlas/actions/runs/" + itoa(id), "pull_requests": []M{}}
}

func TestAMachineIsNoCI(t *testing.T) {
	w := signedIn(t)
	w.connected()
	line := w.letIn().listen()
	before := w.s.watch.runsOf("alex/atlas")
	now := time.Now().UTC()
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": aMachine(99001, "linux", "queued", now)})
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": M{"id": 5, "run_id": 99001, "run_attempt": 1, "name": "machine / linux", "head_branch": "main", "status": "queued", "created_at": now, "labels": []string{"ubuntu-24.04"}}})
	var room Room
	w.ask("GET", "machines", nil, &room)
	if len(room.Linux.Going) != 1 || room.Linux.Going[0].Run != 99001 || !room.Linux.Room || len(room.MacOS.Going) != 0 {
		t.Errorf("there is room for %+v", room)
	}
	// GitHub's own list has it too.
	w.fake.Set(func() { w.fake.Began("alex/atlas", aMachine(99002, "macos", "in_progress", now)) })
	w.s.gh.reconnect()
	if err := w.s.watch.runs(t.Context(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if after := w.s.watch.runsOf("alex/atlas"); len(after) != len(before) || after[0].ID != before[0].ID {
		t.Errorf("a machine is among the runs: %+v", after[0])
	}
	if room = (Room{}); true {
		w.ask("GET", "machines", nil, &room)
	}
	if len(room.MacOS.Going) != 1 {
		t.Errorf("the Mac is not known: %+v", room.MacOS)
	}
	w.webhook("workflow_run", M{"action": "completed", "workflow_run": aMachine(99001, "linux", "completed", now)})
	time.Sleep(200 * time.Millisecond)
	line.within(time.Second, time.Time{}, "machines")
	for _, name := range line.since(time.Time{}) {
		if strings.Contains(name, "9900") {
			t.Errorf("a page was told of %s", name)
		}
	}
	room = Room{}
	w.ask("GET", "machines", nil, &room)
	if len(room.Linux.Going) != 0 {
		t.Errorf("it is over, and still there: %+v", room.Linux)
	}
}

// GitHub announces a run by its workflow's name and gives it its own a moment later.
func TestARunThatTurnsOutToBeAMachineLeavesTheList(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := time.Now().UTC()
	is := func(id int64) bool {
		return slices.ContainsFunc(w.s.watch.runsOf("alex/atlas"), func(r Run) bool { return r.ID == id })
	}
	run := aMachine(99030, "linux", "queued", now)
	run["display_title"] = "CI"
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": run})
	if !is(99030) {
		t.Fatal("it is a run of CI as far as anybody knows")
	}
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": aMachine(99030, "linux", "in_progress", now)})
	if is(99030) {
		t.Error("a machine is among the runs")
	}
}

// The word that a run ended can be lost, and GitHub's last sixty may not have it any more.
func TestARunNobodyHearsOfAnyMoreIsAskedFor(t *testing.T) {
	w := signedIn(t)
	w.connected()
	long := time.Now().UTC().Add(-16 * time.Hour)
	for _, id := range []int64{99040, 99041} {
		run := aMachine(id, "", "queued", long)
		run["display_title"], run["event"] = "Something", "push"
		w.webhook("workflow_run", M{"action": "requested", "workflow_run": run})
	}
	ended := aMachine(99040, "", "completed", long)
	ended["display_title"], ended["event"], ended["conclusion"] = "Something", "push", "cancelled"
	w.fake.Set(func() { w.fake.Old("alex/atlas", ended) })
	w.s.gh.reconnect()
	if err := w.s.watch.runs(t.Context(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	state := map[int64]string{}
	for _, r := range w.s.watch.runsOf("alex/atlas") {
		state[r.ID] = r.State
	}
	if state[99040] != "cancelled" {
		t.Errorf("it was cancelled, and is %q", state[99040])
	}
	if at, there := state[99041]; there {
		t.Errorf("GitHub has none such, and it is %q", at)
	}
}

func TestAPullRequestComesFirst(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := time.Now().UTC()
	run := aMachine(99010, "", "in_progress", now)
	run["display_title"], run["event"] = "Something", "pull_request"
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": run})
	job := M{"id": 6, "run_id": 99010, "run_attempt": 1, "name": "ci / iphone-build", "head_branch": "x", "status": "queued", "created_at": now.Add(-time.Minute), "labels": []string{"xcode-27"}}
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": job})
	var room Room
	w.ask("GET", "machines", nil, &room)
	if room.MacOS.Room || room.MacOS.Waits != 1 || room.MacOS.Why != "CI waits for a runner" || !room.Linux.Room {
		t.Errorf("while a job waits for a Mac: %+v", room)
	}
	job["status"] = "in_progress"
	w.webhook("workflow_job", M{"action": "in_progress", "workflow_job": job})
	room = Room{}
	w.ask("GET", "machines", nil, &room)
	if !room.MacOS.Room {
		t.Errorf("nothing waits any more: %+v", room.MacOS)
	}
	for id := range int64(2) {
		w.webhook("workflow_run", M{"action": "requested", "workflow_run": aMachine(99020+id, "macos", "queued", now)})
	}
	room = Room{}
	w.ask("GET", "machines", nil, &room)
	if room.MacOS.Room || len(room.MacOS.Going) != 2 {
		t.Errorf("two Macs are there: %+v", room.MacOS)
	}
}

func TestWhatWaitedBeforeTheDashboardStartedIsKnown(t *testing.T) {
	w := signedIn(t)
	now := time.Now().UTC()
	run := aMachine(99040, "", "in_progress", now)
	run["display_title"], run["event"] = "Something", "pull_request"
	w.fake.Set(func() {
		w.fake.Began("alex/atlas", run, M{"id": int64(7), "run_id": 99040, "run_attempt": 1, "name": "ci / iphone-build", "status": "queued", "created_at": now.Add(-time.Minute), "labels": []string{"xcode-27"}})
	})
	w.s.gh.reconnect()
	if err := w.s.watch.runs(t.Context(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	var room Room
	w.ask("GET", "machines", nil, &room)
	if room.MacOS.Room || room.MacOS.Waits != 1 {
		t.Errorf("no webhook has told of it: %+v", room.MacOS)
	}
}

func TestTheFreeMinutesOfPrivateRepositories(t *testing.T) {
	w := signedIn(t)
	now := time.Now().UTC()
	month := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	at := func(d time.Duration) *time.Time { x := month.Add(d); return &x }
	job := func(from, to time.Duration, more M) M {
		j := M{"id": 1, "status": "completed", "started_at": at(from), "completed_at": at(to), "runner_name": "GitHub Actions 7", "runner_group_name": "GitHub Actions", "labels": []string{"ubuntu-24.04"}}
		for k, v := range more {
			j[k] = v
		}
		return j
	}
	w.fake.Set(func() {
		w.fake.Began("alex/recipes", aMachine(99030, "linux", "completed", month),
			job(0, 61*time.Second, nil),                                // two minutes
			job(0, 90*time.Second, M{"labels": []string{"xcode-27"}}),  // two of a Mac's: twenty
			job(-time.Hour, -time.Minute, nil),                         // the month before
			job(0, time.Hour, M{"runner_name": ""}),                    // never had a runner
			job(0, time.Hour, M{"runner_group_name": "my own server"})) // costs nothing
		w.fake.Began("alex/atlas", aMachine(99031, "linux", "completed", month), job(0, time.Hour, nil)) // public
	})
	var room Room
	w.ask("GET", "machines", nil, &room)
	m := room.Minutes
	if m.Used != 22 || m.Included != 2000 || m.Left != 1978 || !m.Again.Equal(month.AddDate(0, 1, 0)) || m.MacIs != 10 {
		t.Errorf("counted %+v", m)
	}
	if w.s.watch.state.Spent.Runs["alex/recipes/99030/1"] != 22 {
		t.Errorf("what has ended is not kept: %+v", w.s.watch.state.Spent)
	}
	// A new month begins at nothing.
	m, err := w.s.watch.spent(t.Context(), month.AddDate(0, 1, 0).Add(time.Hour))
	if err != nil || m.Used != 0 || !m.Again.Equal(month.AddDate(0, 2, 0)) {
		t.Errorf("a month later: %+v %v", m, err)
	}
}

func TestTheOwnerSeesWhoHasAMachineAndEndsIt(t *testing.T) {
	w := signedIn(t)
	w.connected()
	page := w.letIn().listen()
	now := time.Now().UTC()
	one := func() Machine {
		t.Helper()
		var room Room
		w.ask("GET", "machines", nil, &room)
		if len(room.Linux.Going) != 1 {
			t.Fatalf("there are %+v", room.Linux.Going)
		}
		return room.Linux.Going[0]
	}
	is := func(state, what string) {
		t.Helper()
		page.within(time.Second, time.Time{}, "machines")
		if m := one(); m.State != state || m.What != what {
			t.Errorf("it is %q, %q, not %q, %q", m.State, m.What, state, what)
		}
	}
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": aMachine(99001, "linux", "queued", now)})
	is("waits", "")
	w.fake.Set(func() { w.fake.Began("alex/atlas", aMachine(99001, "linux", "in_progress", now)) })
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": aMachine(99001, "linux", "in_progress", now)})
	is("elsewhere", "") // until it calls here
	key := w.begins(1)
	is("preparing", "")
	w.line("POST", aLine+"/state", key, Stands{State: "preparing", Doing: "crates"}, nil)
	is("preparing", "crates")
	w.line("POST", aLine+"/state", key, Stands{State: "ready"}, nil)
	is("idle", "")
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "take", "commit": "abc"}, nil)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "make all\nmake try", "branch": "faster-import"}, nil)
	is("works", "make all …")
	if m := one(); m.Branch != "faster-import" || m.Repo != "alex/atlas" || !strings.HasSuffix(m.URL, "/actions/runs/99001") {
		t.Errorf("who has it: %+v", m)
	}
	w.line("POST", aLine+"/came/1", key, Came{}, nil)
	is("idle", "make all …")
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "exec 3<>/dev/tcp", "name": "port 3000"}, nil)
	is("works", "port 3000")

	// A run of CI is not ended here, and nothing is that is not there.
	ci := w.s.watch.runsOf("alex/atlas")[0]
	for _, id := range []string{itoa(ci.ID), "5"} {
		if code, _ := w.ask("POST", "machines/alex/atlas/"+id+"/stop", M{}, nil); code != 404 {
			t.Errorf("run %s: %d", id, code)
		}
	}
	var room Room
	if code, _ := w.ask("POST", "machines/alex/atlas/99001/stop", M{}, &room); code != 200 || len(room.Linux.Going) != 1 || room.Linux.Going[0].State != "stopping" {
		t.Fatalf("%d %+v", code, room.Linux)
	}
	var got heardOf
	if w.line("GET", aLine+"/work/2", "FAKE-secret", nil, &got); got.Came == nil || !strings.Contains(got.Came.Says, "the owner ended it") {
		t.Errorf("the agent hears %+v", got.Came)
	}
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 410 {
		t.Errorf("the machine goes on: %d", code)
	}
	w.webhook("workflow_run", M{"action": "completed", "workflow_run": aMachine(99001, "linux", "completed", now)})
	room = Room{}
	if w.ask("GET", "machines", nil, &room); len(room.Linux.Going) != 0 {
		t.Errorf("it is over, and still there: %+v", room.Linux.Going)
	}
	var log []Entry
	if w.ask("GET", "audit", nil, &log); log[0].Action != "stop a machine" || log[0].Target != "alex/atlas run 99001" {
		t.Errorf("the log says %+v", log[0])
	}
}

func TestTheAgentsHaveOneAlwaysWhereTheOwnerWantsIt(t *testing.T) {
	w := signedIn(t)
	w.connected()
	now := time.Now().UTC().Add(-time.Minute)
	run := aMachine(99010, "", "in_progress", now)
	run["display_title"], run["event"] = "Something", "pull_request"
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": run})
	for i, label := range []string{"xcode-27", "ubuntu-24.04"} {
		w.webhook("workflow_job", M{"action": "queued", "workflow_job": M{"id": 6 + i, "run_id": 99010, "run_attempt": 1, "name": "ci / " + label, "head_branch": "x", "status": "queued", "created_at": now, "labels": []string{label}}})
	}
	is := func(linux, mac bool) {
		t.Helper()
		var room Room
		if w.ask("GET", "machines", nil, &room); room.Linux.Room != linux || room.MacOS.Room != mac || room.Linux.Kept != linux || room.MacOS.Kept != mac || room.Linux.Waits != 1 {
			t.Errorf("Linux %+v, macOS %+v", room.Linux, room.MacOS)
		}
	}
	is(false, false)
	var p Prefs
	w.ask("GET", "settings", nil, &p)
	yes := true
	p.AgentsFirst = &yes
	page := w.letIn().listen()
	w.must(200, "PUT", "settings", p, `"agents_first":true`)
	page.within(time.Second, time.Time{}, "machines")
	is(true, true)
	p.AgentsFirst = nil // an app that knows nothing of it
	w.must(200, "PUT", "settings", p, `"agents_first":true`)

	// The first is asked for and stays though it does nothing; a second is neither.
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": aMachine(99001, "linux", "queued", now)})
	is(false, false)
	key := w.begins(1)
	idle := func() {
		w.s.lines.mu.Lock()
		w.s.lines.all[strings.TrimPrefix(aLine, "/hooks/machines/")].last = time.Now().Add(-5 * time.Minute)
		w.s.lines.mu.Unlock()
	}
	idle()
	if code, text := w.line("POST", aLine+"/next", key, M{}, nil); code != 200 {
		t.Errorf("the one they may always have was sent away: %d %s", code, text)
	}
	w.s.lines.mu.Lock()
	w.s.lines.all["another"] = &line{began: time.Now().Add(-time.Hour), changed: make(chan struct{})}
	w.s.lines.mu.Unlock()
	idle()
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 410 {
		t.Errorf("a second one without work stays while CI waits: %d", code)
	}
}
