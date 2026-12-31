package main

import (
	"bytes"
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

// ciWaits has a job of CI wait for a Linux runner, or not any more.
func (w *world) ciWaits(does bool) {
	w.t.Helper()
	now, status := time.Now().UTC(), "in_progress"
	if does {
		w.jobs++ // (one that began does not wait again)
		status = "queued"
		run := aMachine(99010, "", "in_progress", now)
		run["display_title"], run["event"] = "Something", "pull_request"
		w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": run})
	}
	w.webhook("workflow_job", M{"action": status, "workflow_job": M{"id": 600 + w.jobs, "run_id": 99010, "run_attempt": 1, "name": "ci / rust", "head_branch": "x", "status": status, "created_at": now.Add(-time.Minute), "labels": []string{"ubuntu-24.04"}}})
}

func (w *world) waiting() []Place {
	w.t.Helper()
	var room Room
	if code, text := w.ask("GET", "machines", nil, &room); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return room.Line
}

// place gives somebody a place in line, as lineWaits does once the right to it was shown.
func (w *world) place(repo, what string, since time.Duration, more ...func(*Wants)) string {
	w.s.lines.mu.Lock()
	defer w.s.lines.mu.Unlock()
	id := fingerprint(repo + what)[:24]
	l := w.s.lines.new(id, fingerprint("FAKE-"+id), repo, "linux", "main")
	x := Wants{What: what, Since: time.Now().Add(-since)}
	for _, f := range more {
		f(&x)
	}
	w.s.waitsInLine(l, x)
	return id
}

func (w *world) hired() (n int) {
	w.fake.Set(func() { n = len(w.fake.Machines) })
	return n
}

func inTurn(all []Place) string {
	out := []string{}
	for _, p := range all {
		out = append(out, p.What)
	}
	return strings.Join(out, " ")
}

func TestWhoeverFindsNoMachineWaitsAndGetsOneInTurn(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ciWaits(true)
	// The owner's own command is not refused: it has a place, and a page to look at.
	var at CommandAt
	if code, text := w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "make fuzz"}, &at); code != 200 || !at.New || at.Run == 0 {
		t.Fatalf("%d %s", code, text)
	}
	w.s.gives(context.Background())
	line := w.waiting()
	if len(line) != 1 || line[0].Run != at.Run || line[0].Number != 1 || line[0].What != "make fuzz" || len(line[0].For) != 1 || line[0].For[0] != "GitHub: 0 of 10 in use, and a CI job goes first" {
		t.Fatalf("%+v", line)
	}
	if m := w.machineAt(at); m.State != "queued" || m.Place == nil || m.Place.Number != 1 || m.URL != "" || len(m.All) != 1 || m.All[0].State != "waits" {
		t.Errorf("its page: %+v", m)
	}
	if w.hired() != 0 {
		t.Fatal("GitHub was asked though CI waits")
	}
	// Whoever comes now asks nobody past those who wait.
	var room struct {
		Room, Never bool
		Why         string
	}
	w.ciWaits(false)
	if w.line("GET", "/hooks/machines?system=linux&private=false&away=true", "", nil, &room); room.Room || room.Never || room.Why != "atlas waits for the next one" {
		t.Errorf("%+v", room)
	}
	w.s.gives(context.Background())
	if len(w.waiting()) != 0 || w.hired() != 1 {
		t.Fatalf("it was its turn: %+v, %d asked for", w.waiting(), w.hired())
	}
	m := w.machineAt(at) // (the page is where it was, whatever GitHub calls the run)
	if m.State != "waits" || m.Place != nil || m.Run == at.Run || !strings.Contains(m.URL, itoa(m.Run)) {
		t.Fatalf("%+v", m)
	}
	where, key := w.comes(m.Run)
	var next struct{ Work *Work }
	if w.line("POST", where+"/next", key, M{}, &next); next.Work == nil || !strings.HasSuffix(next.Work.Run, "make fuzz") || !strings.Contains(next.Work.Run, "git fetch") {
		t.Errorf("its command is there, on its branch: %+v", next.Work)
	}
}

func TestOneRepositoryHoldsUpNobody(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ciWaits(true)
	w.place("alex/atlas", "a1", 9*time.Minute)
	w.place("alex/atlas", "a2", 8*time.Minute)
	w.place("alex/atlas", "a3", 7*time.Minute)
	w.place("alex/beacon", "b1", 6*time.Minute)
	last := w.place("alex/beacon", "b2", 5*time.Minute)
	if got := inTurn(w.waiting()); got != "a1 b1 a2 b2 a3" {
		t.Fatalf("the line is %s", got)
	}
	place := w.waiting()[3]
	var room Room
	if code, text := w.ask("POST", "machines/line/"+place.ID+"/front", nil, &room); code != 200 || inTurn(room.Line) != "b2 a1 b1 a2 a3" || !room.Line[0].Moved {
		t.Fatalf("%d %s: %s", code, text, inTurn(room.Line))
	}
	if code, _ := w.ask("POST", "machines/line/"+place.ID+"/out", nil, &room); code != 200 || inTurn(room.Line) != "a1 b1 a2 a3" {
		t.Fatalf("%d %s", code, inTurn(room.Line))
	}
	if code, text := w.ask("POST", "machines/line/"+place.ID+"/front", nil, nil); code != 409 || !strings.Contains(text, "does not wait any more") {
		t.Errorf("one that is gone: %d %s", code, text)
	}
	var stands struct{ Stands Stands }
	if w.line("GET", "/hooks/machines/"+last, "FAKE-"+last, nil, &stands); stands.Stands.State != "ended" || stands.Stands.Says != "the owner took it out of the line" {
		t.Errorf("whoever waited hears: %+v", stands)
	}
}

func TestAPrivateRepositoryInLineIsNotNamed(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ciWaits(true)
	w.place("alex/atlas", "one", time.Minute)
	var room struct{ Why string }
	w.ciWaits(false)
	w.s.watch.state.mu.Lock()
	w.s.watch.state.Repos["alex/atlas"].Private = true
	w.s.watch.state.mu.Unlock()
	if w.line("GET", "/hooks/machines?system=linux&private=false&away=true", "", nil, &room); room.Why != "a private repository waits for the next one" {
		t.Errorf("anybody hears %q", room.Why)
	}
}

func TestAMacsPlaceIsKeptWhileOtherWorkGoesOn(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ciWaits(true)
	id := w.place("alex/atlas", "mac", time.Minute)
	w.s.lines.mu.Lock()
	w.s.lines.all[id].system = "macos"
	w.s.lines.mu.Unlock()
	w.s.lines.mu.Lock()
	w.s.lines.all[id].last = time.Now().Add(-34 * time.Minute)
	w.s.lines.mu.Unlock()
	if w.waiting(); !w.s.lines.all[id].queued() {
		t.Error("it is gone after 34 minutes")
	}
	w.s.lines.mu.Lock()
	w.s.lines.all[id].last = time.Now().Add(-36 * time.Minute)
	w.s.lines.mu.Unlock()
	if w.waiting(); w.s.lines.all[id].queued() {
		t.Error("it is there after 36 minutes")
	}
}

func TestAPlaceNobodyAsksForGoes(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.ciWaits(true)
	left, asks := w.place("alex/atlas", "left", time.Hour), w.place("alex/beacon", "asks", time.Minute)
	for _, id := range []string{left, asks} {
		w.s.lines.mu.Lock()
		w.s.lines.all[id].last = time.Now().Add(-placeKept - time.Second)
		w.s.lines.mu.Unlock()
		if id == left {
			if w.waiting(); w.s.lines.all[left].queued() {
				t.Error("it still has a place")
			}
			continue
		}
		var got struct {
			Stands Stands
			Place  *Place
		}
		w.s.lines.mu.Lock()
		w.s.lines.all[asks].last = time.Now().Add(-placeKept + 5*time.Second)
		w.s.lines.mu.Unlock()
		if w.line("GET", "/hooks/machines/"+asks, "FAKE-"+asks, nil, &got); got.Place == nil || got.Place.Number != 1 {
			t.Fatalf("whoever asks again goes on: %+v", got)
		}
		w.s.lines.mu.Lock()
		if since := time.Since(w.s.lines.all[asks].last); since > time.Minute {
			t.Errorf("it was asked for %s ago", since)
		}
		w.s.lines.mu.Unlock()
	}
	// And the next version of this program knows who waits.
	again, err := remembered(w.s.lines.dir)
	if err != nil || len(again.inLine()) != 1 || again.inLine()[0].wants.What != "asks" {
		t.Fatalf("%v %+v", err, again.inLine())
	}
}

func TestWhatGitHubDropsKeepsItsPlace(t *testing.T) {
	w := signedIn(t)
	w.connected()
	id := w.place("alex/atlas", "drops", 20*time.Minute)
	w.s.gives(context.Background())
	if w.hired() != 1 {
		t.Fatal("GitHub was not asked")
	}
	var got struct{ Stands Stands }
	w.line("GET", "/hooks/machines/"+id, "FAKE-"+id, nil, &got)
	if got.Stands.State != "asked" {
		t.Fatalf("%+v", got)
	}
	w.s.lines.mu.Lock()
	run := w.s.lines.all[id].run
	w.s.lines.mu.Unlock()
	w.ciWaits(true)
	w.s.machineGone("alex/atlas", run)
	line := w.waiting()
	if len(line) != 1 || time.Since(line[0].Since) < 19*time.Minute {
		t.Fatalf("it waits since it did: %+v", line)
	}
	w.ciWaits(false)
	w.s.gives(context.Background())
	if w.hired() != 2 {
		t.Error("it is not asked for again")
	}
	// Once there, it is a machine like any other: what ends then has ended.
	w.s.lines.mu.Lock()
	run = w.s.lines.all[id].run
	w.s.lines.mu.Unlock()
	w.s.lines.mu.Lock()
	w.s.lines.all[id].stands.State = "ready"
	w.s.lines.mu.Unlock()
	w.s.machineGone("alex/atlas", run)
	if len(w.waiting()) != 0 {
		t.Error("one that was there does not wait again")
	}
}

// A machine that came and was turned away is not one that GitHub did not have: whoever waits hears so at once, and none
// is asked for again.
func TestAMachineThatWasTurnedAwayIsNotWaitedFor(t *testing.T) {
	w := signedIn(t)
	w.connected()
	id := w.place("alex/atlas", "turned away", time.Minute)
	w.s.gives(context.Background())
	w.s.lines.mu.Lock()
	run := w.s.lines.all[id].run
	w.s.lines.mu.Unlock()
	hello := func(secret string) int {
		code, _ := w.line("POST", "/hooks/machines/"+id+"/hello", w.machineWord(M{"job_workflow_ref": "somebody/else/.github/workflows/machine.yml@refs/tags/v2"}),
			M{"session": fingerprint(secret), "system": "linux", "attempt": 1}, nil)
		return code
	}
	var got struct{ Stands Stands }
	stands := func() Stands { w.line("GET", "/hooks/machines/"+id, "FAKE-"+id, nil, &got); return got.Stands }
	if code := hello("FAKE-not-it"); code != 403 || stands().State != "asked" {
		t.Fatalf("a stranger ended it: %d %+v", code, got.Stands)
	}
	if code := hello("FAKE-" + id); code != 403 || stands().Why != "refused" || !strings.Contains(got.Stands.Says, "turned it away") {
		t.Fatalf("%d %+v", code, got.Stands)
	}
	w.s.machineGone("alex/atlas", run)
	w.s.gives(context.Background())
	if w.hired() != 1 || len(w.waiting()) != 0 {
		t.Errorf("it is asked for again: %d", w.hired())
	}
}

func TestWhereNoWaitingHelpsNobodyWaits(t *testing.T) {
	w := signedIn(t)
	w.connected()
	id := w.place("alex/atlas", "mac for days", time.Minute, func(x *Wants) { x.Long = true })
	w.s.gives(context.Background())
	w.s.lines.mu.Lock()
	l := w.s.lines.all[id]
	if l.queued() || !strings.Contains(l.stands.Says, "5 hours 50") {
		t.Errorf("%+v", l.stands)
	}
	w.s.lines.mu.Unlock()
	if code, text := w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "x", Long: true}, nil); code != 409 || !strings.Contains(text, "no other service is connected") {
		t.Errorf("%d %s", code, text)
	}
	var room struct{ Room, Never bool }
	if w.line("GET", "/hooks/machines?system=linux&away=true&long=true", "", nil, &room); room.Room || !room.Never {
		t.Errorf("%+v", room)
	}
}

// The whole of it with the real command: it waits, is cut off, goes on with its place, and is told of its turn.
func TestACommandWaitsInLine(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("Python is not here")
	}
	w := signedIn(t)
	w.connected()
	f := services(t, w)
	here := f.aRepository(w)
	w.shows(filepath.Join(f.dir, "hub", "alex", "atlas"))
	w.ciWaits(true)
	start := func(words ...string) (*exec.Cmd, *bytes.Buffer) {
		c := exec.Command("python3", append([]string{must(filepath.Abs("../ci/standards.py")), "machine"}, words...)...)
		c.Dir = here
		c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + f.dir, "GITHUB_API_URL=" + w.s.gh.api, "GH_TOKEN=FAKE", "STANDARDS_DASHBOARD=" + w.web.URL, "GITHUB_REPOSITORY=alex/atlas"}
		said := &bytes.Buffer{}
		c.Stdout, c.Stderr = said, said
		if err := c.Start(); err != nil {
			t.Fatal(err)
		}
		return c, said
	}
	ends := func(c *exec.Cmd) int { _ = c.Wait(); return c.ProcessState.ExitCode() }
	c, said := start("run", "--no-wait", "--", "make")
	if code := ends(c); code != 3 || !strings.Contains(said.String(), "no machine now: CI waits for a runner") || len(w.waiting()) != 0 {
		t.Fatalf("code %d: %s", code, said)
	}
	c, _ = start("run", "--", "cargo build --release")
	w.eventually("it has a place", func() bool { l := w.waiting(); return len(l) == 1 && l[0].What == "cargo build --release" })
	time.Sleep(300 * time.Millisecond)
	_ = c.Process.Kill() // (what a time limit does)
	_ = c.Wait()
	if len(w.waiting()) != 1 {
		t.Fatal("the place went with whoever asked")
	}
	c, said = start("start")
	time.Sleep(1500 * time.Millisecond)
	w.ciWaits(false)
	w.s.gives(context.Background())
	if w.hired() != 1 {
		t.Fatal("GitHub was not asked when it was its turn")
	}
	w.s.lines.mu.Lock()
	run := int64(0)
	for _, l := range w.s.lines.all {
		run = must(strconv.ParseInt(l.run, 10, 64))
	}
	w.s.lines.mu.Unlock()
	w.comes(run)
	if code := ends(c); code != 0 || !strings.Contains(said.String(), "Your place was kept: you are next") || !strings.Contains(said.String(), "it is your turn") || !strings.Contains(said.String(), "A machine of GitHub's is yours") {
		t.Fatalf("code %d: %s", code, said)
	}
	// Whoever gives up takes the place along, and the owner's word is heard.
	c, _ = start("stop")
	ends(c)
	w.ciWaits(true)
	c, said = start("run", "--", "make bench")
	w.eventually("it waits", func() bool { return len(w.waiting()) == 1 })
	w.ask("POST", "machines/line/"+w.waiting()[0].ID+"/out", nil, nil)
	time.Sleep(300 * time.Millisecond)
	if code := ends(c); code != 3 || !strings.Contains(said.String(), "no machine: the owner took it out of the line. Ask before you try again") {
		t.Fatalf("code %d: %s", code, said)
	}
	c, _ = start("run", "--", "make bench")
	w.eventually("it waits", func() bool { return len(w.waiting()) == 1 })
	time.Sleep(300 * time.Millisecond)
	_ = c.Process.Signal(os.Interrupt)
	_ = c.Wait()
	w.eventually("nobody waits", func() bool { return len(w.waiting()) == 0 })
}
