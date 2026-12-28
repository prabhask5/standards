package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

// The owner runs commands on machines, on the page (command.go), and a machine outlives this program (remember.go).

func packed(files map[string]string) []byte {
	var out bytes.Buffer
	z := gzip.NewWriter(&out)
	t := tar.NewWriter(z)
	for name, text := range files {
		_ = t.WriteHeader(&tar.Header{Name: name, Mode: 0o600, Size: int64(len(text))})
		_, _ = t.Write([]byte(text))
	}
	_ = t.Close()
	_ = z.Close()
	return out.Bytes()
}

// comes is the machine of a run that was asked for, at its first word.
func (w *world) comes(run int64) (at, key string) {
	w.t.Helper()
	var asked map[string]string
	w.fake.Set(func() { asked = w.fake.Machines[len(w.fake.Machines)-1] })
	at = asked["address"][strings.Index(asked["address"], "/hooks/"):]
	var got struct{ Key string }
	if code, text := w.line("POST", at+"/hello", w.machineWord(M{"run_id": itoa(run)}), M{"session": asked["session"], "system": asked["system"], "attempt": 1}, &got); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	w.line("POST", at+"/state", got.Key, Stands{State: "ready"}, nil)
	return at, got.Key
}

func TestTheOwnerRunsACommand(t *testing.T) {
	w := signedIn(t)
	for says, in := range map[string]M{
		"nothing to run": {"repo": "alex/atlas", "system": "linux", "command": "  "}, "no system": {"repo": "alex/atlas", "command": "ls"},
		"a strange branch": {"repo": "alex/atlas", "system": "linux", "command": "ls", "branch": "x' ; rm -rf ~ '"}, "a branch with two dots": {"repo": "alex/atlas", "system": "linux", "command": "ls", "branch": "a..b"},
	} {
		if code, _ := w.ask("POST", "machines", in, nil); code != 400 {
			t.Errorf("%s: %d", says, code)
		}
	}
	if code, _ := w.ask("POST", "machines", M{"repo": "somebody/else", "system": "linux", "command": "ls"}, nil); code != 404 {
		t.Errorf("a repository that is not here: %d", code)
	}
	if len(w.fake.Machines) != 0 {
		t.Fatal("GitHub was asked all the same")
	}

	var at CommandAt
	if code, text := w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Branch: "faster-import", Command: "make fuzz\nmake report", Keep: []string{"found", " "}, Tell: true}, &at); code != 200 || !at.New || at.Run == 0 {
		t.Fatalf("%d %s", code, text)
	}
	page := "machines/alex/atlas/" + itoa(at.Run)
	see := func() (m MachinePage) {
		t.Helper()
		if code, text := w.ask("GET", page, nil, &m); code != 200 {
			t.Fatalf("%d %s", code, text)
		}
		return m
	}
	if m := see(); m.State != "waits" || m.Branch != "faster-import" || len(m.All) != 1 || m.All[0].State != "waits" || m.All[0].Run != "make fuzz …" {
		t.Errorf("before GitHub gives it: %+v", m)
	}
	// Nobody else becomes that machine.
	asked := w.fake.Machines[0]
	path := asked["address"][strings.Index(asked["address"], "/hooks/"):]
	if code, _ := w.line("POST", path+"/hello", w.machineWord(M{"run_id": itoa(at.Run)}), M{"session": fingerprint("FAKE-mine"), "system": "linux", "attempt": 1}, nil); code != 403 {
		t.Errorf("another session: %d", code)
	}
	if code, _ := w.line("POST", path+"/hello", w.machineWord(M{"run_id": "5"}), M{"session": asked["session"], "system": "linux", "attempt": 1}, nil); code != 409 {
		t.Errorf("another run: %d", code)
	}
	_, key := w.comes(at.Run)

	var next struct{ Work *Work }
	w.line("POST", path+"/next", key, M{}, &next)
	if next.Work == nil || !strings.Contains(next.Work.Run, "--detach 'refs/remotes/origin/faster-import'") || !strings.HasSuffix(next.Work.Run, "\nmake fuzz\nmake report") {
		t.Fatalf("it is given %+v", next.Work)
	}
	w.line("POST", path+"/said/1?at=0", key, []byte("\x1b[32mok\x1b[0m\r\n 10%\r 90%\rdone\nn\xff"), nil)
	var said Printed
	if w.ask("GET", page+"/commands/1", nil, &said); said.Text != "ok\ndone\nn�" || said.Lost {
		t.Errorf("it says %q", said.Text)
	}
	if m := see(); m.State != "works" || m.Commands != 1 || m.All[0].State != "runs" {
		t.Errorf("at work: %+v", m)
	}

	// Another for the same branch goes to the same machine, and does not move the files under the first.
	var second CommandAt
	w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Branch: "faster-import", Command: "sleep 9"}, &second)
	if second.New || second.Run != at.Run || second.Number != 2 || len(w.fake.Machines) != 1 {
		t.Errorf("the second: %+v", second)
	}
	if w.line("POST", path+"/next", key, M{}, &next); !strings.HasSuffix(next.Work.Run, "\nsleep 9") || !strings.Contains(next.Work.Run, "!= 1 ]") {
		t.Errorf("it is given %q", next.Work.Run)
	}
	var m MachinePage
	if code, _ := w.ask("POST", page+"/commands/2/stop", M{}, &m); code != 200 {
		t.Errorf("stop: %d", code)
	}
	if w.line("POST", path+"/next", key, M{}, &next); next.Work.Do != "stop" || next.Work.Of != 2 {
		t.Errorf("it is given %+v", next.Work)
	}
	w.line("POST", path+"/came/2", key, Came{Code: 143, Seconds: 2}, nil)
	if m = see(); m.All[0].State != "stopped" {
		t.Errorf("it was stopped, and is %+v", m.All[0])
	}
	w.ask("POST", page+"/commands/2/again", M{}, &m)
	if len(m.All) != 3 || m.All[0].Run != "sleep 9" || m.All[0].State != "waits" {
		t.Errorf("again: %+v", m.All)
	}
	w.line("POST", path+"/next", key, M{}, nil)
	w.line("POST", path+"/came/4", key, Came{}, nil)

	// The first ends: what it was to keep is asked for by itself, and stays.
	w.line("POST", path+"/came/1", key, Came{Code: 2, Seconds: 4000}, nil)
	next.Work = nil
	if w.line("POST", path+"/next", key, M{}, &next); next.Work == nil || next.Work.Do != "give" || strings.Join(next.Work.Paths, " ") != "found" {
		t.Fatalf("it is given %+v", next.Work)
	}
	files := packed(map[string]string{"found/a.png": "png", "found/notes.txt": "text", "found/b.svg": "<svg/>"})
	w.line("PUT", path+"/files?n="+strconv.Itoa(next.Work.N), key, files, nil)
	w.line("POST", path+"/came/"+strconv.Itoa(next.Work.N), key, Came{}, nil)
	m = see()
	if first := m.All[len(m.All)-1]; first.State != "failed" || first.Code != 2 {
		t.Errorf("the first is %+v", first)
	}
	if len(m.Kept) != 1 || m.Kept[0].Files != 3 || m.Kept[0].Of != 1 || len(m.Pictures) != 1 || m.Pictures[0].Path != "found/a.png" {
		t.Errorf("it left %+v and %+v", m.Kept, m.Pictures)
	}
	if code, got := w.ask("GET", page+"/files/1", nil, nil); code != 200 || got != string(files) {
		t.Errorf("the files: %d, %d bytes", code, len(got))
	}
	if code, got := w.ask("GET", page+"/pictures/0", nil, nil); code != 200 || got != "png" {
		t.Errorf("the picture: %d %q", code, got)
	}
	for _, path := range []string{"/files/2", "/pictures/1", "/pictures/-1", "/files/x"} {
		if code, _ := w.ask("GET", page+path, nil, nil); code != 404 {
			t.Errorf("%s: %d", path, code)
		}
	}
	var notices Notices
	for range 100 {
		if w.ask("GET", "notices", nil, &notices); len(notices.Notices) > 0 {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if n := notices.Notices; len(n) != 1 || n[0].Title != "atlas: make fuzz …" || n[0].Mood != "bad" || n[0].Text != "It failed after 67 min, with exit code 2." || n[0].Link != "/"+page {
		t.Errorf("the owner is told %+v", n)
	}

	// GitHub ends it without a word: it is over here too, and what it left stays for a week.
	w.s.machineGone("alex/atlas", itoa(at.Run))
	if m = see(); m.State != "ended" || m.Why != "GitHub ended it" || m.Until == nil || len(m.Kept) != 1 {
		t.Errorf("it is over: %+v", m)
	}
	if code, _ := w.ask("POST", page+"/commands/1/again", M{}, nil); code != 409 {
		t.Errorf("again on one that ended: %d", code)
	}
	var room Room
	if w.ask("GET", "machines", nil, &room); len(room.Ended) != 1 || room.Ended[0].Run != at.Run || !room.Ended[0].Page {
		t.Errorf("the list has %+v", room.Ended)
	}
	w.s.lines.mu.Lock()
	for _, l := range w.s.lines.all {
		l.ended = l.ended.Add(-leftFor - time.Hour)
	}
	w.s.lines.tidy(time.Now())
	w.s.lines.mu.Unlock()
	if left, _ := os.ReadDir(w.s.lines.dir); len(left) != 0 {
		t.Errorf("a week later %d files are left", len(left))
	}
}

// What a command on a machine of the page's does first, with a real git.
func TestACommandRunsOnItsBranch(t *testing.T) {
	dir := t.TempDir()
	sh := func(in, script string) string {
		t.Helper()
		c := exec.Command("bash", "-c", script)
		c.Dir, c.Env = in, append(os.Environ(), "GIT_CONFIG_NOSYSTEM=1", "HOME="+dir, "GIT_AUTHOR_NAME=alex", "GIT_AUTHOR_EMAIL=alex@example.com", "GIT_COMMITTER_NAME=alex", "GIT_COMMITTER_EMAIL=alex@example.com")
		out, err := c.CombinedOutput()
		if err != nil {
			return string(out) + err.Error()
		}
		return string(out)
	}
	sh(dir, `git init -qb main origin && cd origin && echo main >what && git add . && git commit -qm main && git checkout -qb rows && echo one >what && git commit -qam one && git checkout -q main && git clone -q . ../there`)
	there := dir + "/there"
	l := &line{}
	next := func(run string) *work {
		x := &work{Work: Work{N: len(l.all) + 1, Do: "run", Run: run, From: "rows"}, taken: true}
		l.all = append(l.all, x)
		return x
	}
	ended := func() {
		for _, x := range l.all {
			x.came = &Came{}
		}
	}
	// Two that are taken at once, the second first: both are on the branch, and the files are moved once.
	a := next("cat what")
	first := l.onBranch(a)
	second := l.onBranch(next("cat what; echo mine >made; cat made"))
	if got := sh(there, second); got != "one\nmine\n" {
		t.Errorf("the second says %q", got)
	}
	sh(there, "echo changed >what")
	if got := sh(there, first); got != "changed\n" {
		t.Errorf("the first moved the files under it: %q", got)
	}
	// Beside one that runs, a newer commit waits. After it, it comes.
	sh(dir+"/origin", "git checkout -q rows && echo two >what && git commit -qam two && git checkout -q main")
	if got := sh(there, l.onBranch(next("cat what"))); got != "changed\n" {
		t.Errorf("beside another: %q", got)
	}
	ended()
	if got := sh(there, l.onBranch(next("cat what"))); got != "two\n" {
		t.Errorf("alone: %q", got)
	}
	ended()
	sh(there, "git remote set-url origin /nowhere")
	if got := sh(there, l.onBranch(next("cat what"))); !strings.HasPrefix(got, "standards: rows could not be fetched") || !strings.HasSuffix(got, "two\n") {
		t.Errorf("without the right to fetch: %q", got)
	}
	ended()
	gone := next("echo never")
	gone.From = "nobodys"
	if got := sh(there, l.onBranch(gone)); strings.Contains(got, "never\n") || !strings.Contains(got, "exit status 1") {
		t.Errorf("a branch that is not there: %q", got)
	}
	if got := sh(there, "ls .git/standards-page.lock"); !strings.Contains(got, "No such file") {
		t.Errorf("the next one waits for ever: %q", got)
	}
}

func TestACommandHasEndedOnceItsFilesAreHere(t *testing.T) {
	w := signedIn(t)
	key := w.begins(1)
	w.line("POST", aLine+"/state", key, Stands{State: "ready"}, nil)
	do := func(keep ...string) string {
		var left struct{ N int }
		w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "make", "keep": keep}, &left)
		w.line("POST", aLine+"/next", key, M{}, nil)
		w.line("POST", aLine+"/came/"+itoa(int64(left.N)), key, Came{}, nil)
		return itoa(int64(left.N))
	}
	ended := func(n string) bool {
		var got heardOf
		w.line("GET", aLine+"/work/"+n, "FAKE-secret", nil, &got)
		return got.Came != nil
	}
	see := func() (m MachinePage) {
		w.ask("GET", "machines/alex/atlas/99001", nil, &m)
		return m
	}
	n := do("dist", "missing")
	if ended(n) {
		t.Error("it has ended, and its files are not here: whoever hears that may end the machine")
	}
	var next struct{ Work *Work }
	w.line("POST", aLine+"/next", key, M{}, &next)
	give := itoa(int64(next.Work.N))
	for range 2 { // the first answer was lost
		w.line("PUT", aLine+"/files?n="+give, key, packed(map[string]string{"dist/a": "a"}), nil)
	}
	w.line("POST", aLine+"/came/"+give, key, Came{Says: "missing was not there"}, nil)
	if !ended(n) {
		t.Error("its files are here, and it goes on")
	}
	if m := see(); len(m.Kept) != 1 || m.Kept[0].Files != 1 || m.Kept[0].Says != "missing was not there" {
		t.Errorf("it left %+v", m.Kept)
	}
	// The machine ends while the next one's are packed: that is said.
	n = do("dist")
	w.line("POST", aLine+"/next", key, M{}, nil)
	w.line("DELETE", aLine, "FAKE-secret", nil, nil)
	if m := see(); !ended(n) || len(m.Kept) != 2 || m.Kept[1].Size != 0 || !strings.Contains(m.Kept[1].Says, "ended before") {
		t.Errorf("it left %+v", m.Kept)
	}
	if left, _ := filepath.Glob(filepath.Join(w.s.lines.dir, "*-file-*")); len(left) != 1 {
		t.Errorf("%d files lie there", len(left))
	}
}

func TestThePagesMachineIsAskedForOnceAndOutlivesThisProgram(t *testing.T) {
	w := signedIn(t)
	at := make(chan CommandAt, 4)
	for range 4 {
		go func() {
			var a CommandAt
			w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Branch: "rows", Command: "make"}, &a)
			at <- a
		}()
	}
	run := int64(0)
	for range 4 {
		a := <-at
		if run != 0 && a.Run != run {
			t.Errorf("machines %d and %d", run, a.Run)
		}
		run = a.Run
	}
	w.replaced()
	path, key := w.comes(run)
	var next struct{ Work *Work }
	if w.line("POST", path+"/next", key, M{}, &next); next.Work == nil || !strings.HasSuffix(next.Work.Run, "\nmake") {
		t.Fatalf("it is given %+v", next.Work)
	}
	page := "machines/alex/atlas/" + itoa(run)
	w.ask("POST", page+"/commands/1/stop", M{}, nil)
	w.replaced()
	w.line("POST", path+"/came/1", key, Came{Code: 143}, nil)
	var m MachinePage
	if w.ask("GET", page, nil, &m); m.All[3].State != "stopped" {
		t.Errorf("it was stopped before the restart, and is %+v", m.All[3])
	}
}

func TestOldOutputsAndFilesGo(t *testing.T) {
	w := start(t)
	w.begins(1)
	w.s.lines.mu.Lock()
	l := w.s.lines.get(aLine[len("/hooks/machines/"):])
	for range outputsKept + 20 {
		l.adds(Work{Do: "take"})
		x := l.all[l.adds(Work{Do: "run", Run: "make"})-1]
		x.output, x.came = make([]byte, 2*saidLater), &Came{}
	}
	had := 0
	for _, x := range l.all {
		if x.output != nil {
			had++
		}
	}
	if had > outputsKept {
		t.Errorf("%d outputs are kept", had)
	}
	for i := range 9 {
		name := l.id + "-file-" + itoa(int64(i))
		_ = os.WriteFile(w.s.lines.at(name), nil, 0o600)
		l.kept = append(l.kept, Kept{Of: i, Name: name, Size: 80 << 20})
	}
	w.s.lines.fits(l)
	if n := l.size(); n > keptOfOne || l.kept[8].Name == "" || l.kept[0].Name != "" {
		t.Errorf("%d MB of one machine: %+v", n>>20, l.kept)
	}
	l.kept = nil
	l.over("exit", "")
	l.pictures = []MachineShot{{Path: "a.png"}}
	l.ended = time.Now().Add(-2 * keptAfter)
	w.s.lines.tidy(time.Now())
	if n := l.size(); n > outputsKept*saidLater {
		t.Errorf("%d bytes of output are kept for a week", n)
	}
	w.s.lines.mu.Unlock()
	// What a version before this one left on its way goes; what is new may be somebody's.
	for name, age := range map[string]time.Duration{"line-123": 2 * time.Hour, "fedcba9876543210-file-1": 2 * time.Hour, "fedcba9876543210-file-2": 0, "x.json.new": 2 * time.Hour} {
		_ = os.WriteFile(w.s.lines.at(name), nil, 0o600)
		_ = os.Chtimes(w.s.lines.at(name), time.Now(), time.Now().Add(-age))
	}
	w.replaced()
	for name, there := range map[string]bool{"line-123": false, "fedcba9876543210-file-1": false, "fedcba9876543210-file-2": true, "x.json.new": false} {
		if _, err := os.Stat(w.s.lines.at(name)); (err == nil) != there {
			t.Errorf("%s: %v", name, err)
		}
	}
}

// A machine that had only an agent's commands runs what the owner asks for in the agent's checkout as it is.
func TestTheOwnersCommandLeavesAnAgentsFilesAlone(t *testing.T) {
	w := signedIn(t)
	key := w.begins(1)
	w.line("POST", aLine+"/state", key, Stands{State: "ready"}, nil)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "true", "branch": "faster-import"}, nil)
	w.line("POST", aLine+"/next", key, M{}, nil)
	w.line("POST", aLine+"/came/1", key, Came{}, nil)
	var at CommandAt
	w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Branch: "faster-import", Command: "git diff"}, &at)
	var next struct{ Work *Work }
	w.line("POST", aLine+"/next", key, M{}, &next)
	if at.New || at.Run != 99001 || next.Work == nil || next.Work.Run != "git diff" {
		t.Errorf("%+v %+v", at, next.Work)
	}
}

func TestAMachineOutlivesThisProgram(t *testing.T) {
	w := signedIn(t)
	key := w.begins(1)
	w.line("POST", aLine+"/state", key, Stands{State: "ready"}, nil)
	w.line("PUT", aLine+"/files", "FAKE-secret", []byte("a checkout"), nil)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"id": "w1", "do": "run", "run": "make"}, nil)
	w.line("POST", aLine+"/next", key, M{}, nil)
	w.line("POST", aLine+"/said/1?at=0", key, []byte("one "), nil)
	w.replaced()
	if _, got := w.line("GET", aLine+"/files", key, nil, nil); got != "a checkout" {
		t.Errorf("the file on its way is %q", got)
	}
	var next struct{ Work *Work }
	if w.line("POST", aLine+"/next", key, M{}, &next); next.Work != nil {
		t.Errorf("it is given %+v a second time", next.Work)
	}
	var left struct{ N int }
	if w.line("POST", aLine+"/work", "FAKE-secret", M{"id": "w1", "do": "run", "run": "make"}, &left); left.N != 1 {
		t.Errorf("sent again it is work %d", left.N)
	}
	w.line("POST", aLine+"/said/1?at=4", key, []byte("two "), nil)
	var got heardOf
	if w.line("GET", aLine+"/work/1", "FAKE-secret", nil, &got); string(got.Output) != "one two " {
		t.Errorf("it said %q", got.Output)
	}
	// It ends without a word (no power): what was not on the disk is lost, and said to be, and the rest goes on.
	w.s.lines.outputs()
	w.line("POST", aLine+"/said/1?at=8", key, []byte("lost "), nil)
	w.s.lines.mu.Lock()
	for _, l := range w.s.lines.all {
		l.unsaved = false
	}
	w.s.lines.mu.Unlock()
	w.replaced()
	if code, text := w.line("POST", aLine+"/said/1?at=13", key, []byte("three"), nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	got = heardOf{}
	if w.line("GET", aLine+"/work/1?from=8", "FAKE-secret", nil, &got); string(got.Output) != "three" || got.Lost != 5 {
		t.Errorf("it said %q, and %d bytes are lost", got.Output, got.Lost)
	}
	if code, _ := w.line("POST", aLine+"/said/1?at=90", key, []byte("later"), nil); code != 400 {
		t.Errorf("a gap that no restart made: %d", code)
	}
	// The one before still answers for a moment: what it was told counts for the next.
	was := w.s
	w.replaced()
	next2 := w.s
	w.s = was
	w.serves()
	w.line("POST", aLine+"/came/1", key, Came{Code: 6}, nil)
	w.s = next2
	w.serves()
	got = heardOf{}
	if w.line("GET", aLine+"/work/1", "FAKE-secret", nil, &got); got.Came == nil || got.Came.Code != 6 {
		t.Errorf("it ended while two were there, and %+v", got.Came)
	}
	// And also once the next one has been asked already, while somebody waits there.
	heard := make(chan heardOf, 1)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "two"}, nil)
	go func() {
		var got heardOf
		w.line("GET", aLine+"/work/2?wait=9", "FAKE-secret", nil, &got)
		heard <- got
	}()
	time.Sleep(200 * time.Millisecond)
	was.lines.mu.Lock()
	x := was.lines.get(aLine[len("/hooks/machines/"):])
	x.all[1].came = &Came{Code: 7}
	was.lines.write(x)
	was.lines.mu.Unlock()
	w.line("GET", aLine, "FAKE-secret", nil, nil)
	if got := <-heard; got.Came == nil || got.Came.Code != 7 {
		t.Errorf("the one before was told, and whoever waits hears %+v", got.Came)
	}
}

func TestAHeldMachineIsNotTakenAndThereIsOneAtATime(t *testing.T) {
	w := signedIn(t)
	w.connected()
	key := w.begins(1)
	w.line("POST", aLine+"/state", key, Stands{State: "ready"}, nil)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "npm run dev", "serve": 3000}, nil)
	w.line("POST", aLine+"/next", key, M{}, nil)
	now := time.Now().UTC()
	w.webhook("workflow_run", M{"action": "in_progress", "workflow_run": aMachine(99001, "linux", "in_progress", now)})
	idle := func(ago time.Duration) {
		w.s.lines.mu.Lock()
		w.s.lines.all[aLine[len("/hooks/machines/"):]].last = time.Now().Add(-ago)
		w.s.lines.mu.Unlock()
	}
	var room Room
	w.ask("GET", "machines", nil, &room)
	if m := room.Linux.Going[0]; m.State != "idle" || len(m.Ports) != 1 || m.Ports[0] != 3000 || m.Held != nil {
		t.Errorf("a server alone: %+v", m)
	}
	hold := func(at, secret string, seconds int) (int, string) {
		return w.line("POST", at+"/work", secret, M{"do": "hold", "hold": seconds}, nil)
	}
	if code, text := hold(aLine, "FAKE-secret", 9999999); code != 200 || !strings.Contains(text, "3600") {
		t.Errorf("an hour is the most: %d %s", code, text)
	}
	hold(aLine, "FAKE-secret", 1800)
	// A second one is refused as long as the first is held.
	other := "/hooks/machines/abcdef0123456789abcdef01"
	w.line("POST", other+"/hello", w.machineWord(M{"run_id": "99002"}), M{"session": fingerprint("FAKE-two"), "system": "linux", "attempt": 1}, nil)
	if code, text := hold(other, "FAKE-two", 60); code != 409 || !strings.Contains(text, "one at a time") {
		t.Errorf("a second one: %d %s", code, text)
	}
	// CI waits.
	ci := w.s.watch.runsOf("alex/atlas")[0]
	w.s.watch.state.mu.Lock()
	run := w.s.watch.state.Runs["alex/atlas"]
	run[0].Ended, run[0].Created = time.Time{}, now
	w.s.watch.jobsSeen[runKey("alex/atlas", ci.ID)] = map[int64]ghJob{1: {ID: 1, Status: "queued", Created: now.Add(-time.Minute), Labels: []string{"ubuntu-24.04"}}}
	w.s.watch.state.mu.Unlock()
	idle(20 * time.Minute)
	var next struct{ Stay bool }
	if code, _ := w.line("POST", aLine+"/next", key, M{}, &next); code != 200 || !next.Stay {
		t.Errorf("held, twenty minutes after its last command: %d, stays: %t", code, next.Stay)
	}
	if w.ask("GET", "machines", nil, &room); room.Linux.Going[0].Held == nil {
		t.Errorf("the page does not say that it is held: %+v", room.Linux.Going[0])
	}
	idle(31 * time.Minute)
	w.line("POST", aLine+"/said/1?at=0", key, []byte("GET / 200\n"), nil) // (what the server prints changes nothing)
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 410 {
		t.Errorf("after half an hour it is CI's: %d", code)
	}
	if code, text := hold(other, "FAKE-two", 60); code != 200 {
		t.Errorf("now the other may be: %d %s", code, text)
	}
}

func TestAMachinesNameIsNoPath(t *testing.T) {
	w := start(t)
	for _, id := range []string{"..%2F..%2Fsettings0123456789", "0123456789abcdef*", "short"} {
		if code, _ := w.line("POST", "/hooks/machines/"+id+"/hello", w.machineWord(nil), M{"session": fingerprint("FAKE-secret"), "system": "linux", "attempt": 1}, nil); code != 400 {
			t.Errorf("%s: %d", id, code)
		}
		if code, _ := w.line("GET", "/hooks/machines/"+id, "FAKE-secret", nil, nil); code != 404 {
			t.Errorf("%s is there: %d", id, code)
		}
	}
}

func TestTwoThatAreWrittenInOneMomentAreTwo(t *testing.T) {
	at := filepath.Join(t.TempDir(), "x.json")
	last := time.Time{}
	for i := range 200 {
		if err := whole(at, []byte(strconv.Itoa(i))); err != nil {
			t.Fatal(err)
		}
		info, err := os.Stat(at)
		if err != nil || !info.ModTime().After(last) {
			t.Fatalf("number %d is no later than the one before: %v", i, err)
		}
		last = info.ModTime()
	}
}
