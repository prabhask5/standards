package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// A machine and whoever wants one, over this program (line.go).

const aLine = "/hooks/machines/0123456789abcdef01234567"

func (w *world) machineWord(change M) string {
	c := M{"iss": w.s.gh.api + "/_services/token", "aud": "https://ci.example.com", "exp": time.Now().Add(time.Hour).Unix(), "repository": "alex/atlas", "run_id": "99001",
		"event_name": "workflow_dispatch", "job_workflow_ref": "alex/standards/.github/workflows/machine.yml@refs/tags/v2"}
	for k, v := range change {
		c[k] = v
	}
	return fakegithub.Sign(c)
}

func (w *world) line(method, path, bearer string, body any, into any) (int, string) {
	w.t.Helper()
	raw, is := body.([]byte)
	if !is && body != nil {
		raw, _ = json.Marshal(body)
	}
	req, _ := http.NewRequest(method, w.web.URL+path, bytes.NewReader(raw))
	req.Header.Set("Authorization", "Bearer "+bearer)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	if into != nil && json.Unmarshal(data, into) != nil {
		w.t.Fatalf("%s %s: %d %s", method, path, res.StatusCode, data)
	}
	return res.StatusCode, string(data)
}

func (w *world) begins(attempt int) string {
	w.t.Helper()
	var got struct{ Key string }
	if code, text := w.line("POST", aLine+"/hello", w.machineWord(nil), M{"session": fingerprint("FAKE-secret"), "system": "linux", "attempt": attempt}, &got); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return got.Key
}

func TestOnlyAMachineOfStandardsIsLetIn(t *testing.T) {
	w := start(t)
	hello := M{"session": fingerprint("FAKE-secret"), "system": "linux", "attempt": 1}
	for says, change := range map[string]M{
		"another repository": {"repository": "somebody/else"}, "another workflow": {"job_workflow_ref": "alex/atlas/.github/workflows/machine.yml@refs/heads/main"},
		"a run nobody asked for": {"event_name": "pull_request"}, "a word for somebody else": {"aud": "standards-dashboard"}, "an old word": {"exp": time.Now().Add(-time.Minute).Unix()},
	} {
		if code, _ := w.line("POST", aLine+"/hello", w.machineWord(change), hello, nil); code != 401 && code != 403 {
			t.Errorf("%s was let in: %d", says, code)
		}
	}
	for _, session := range []string{"", "my session", strings.Repeat("a", 63)} {
		if code, _ := w.line("POST", aLine+"/hello", w.machineWord(nil), M{"session": session, "system": "linux", "attempt": 1}, nil); code != 400 {
			t.Errorf("%q is no fingerprint, and was answered %d", session, code)
		}
	}
	key := w.begins(1)
	if code, _ := w.line("POST", aLine+"/hello", w.machineWord(nil), hello, nil); code != 409 {
		t.Errorf("a second one for the same place: %d", code)
	}
	// The key is the machine's and the secret the agent's: neither does what the other does, and nobody else does anything.
	for path, bearer := range map[string]string{"GET " + aLine: key, "POST " + aLine + "/work": key, "DELETE " + aLine: "FAKE-other", "POST " + aLine + "/next": "FAKE-secret", "POST " + aLine + "/state": "", "GET " + aLine + "/work/1": key} {
		method, path, _ := strings.Cut(path, " ")
		if code, _ := w.line(method, path, bearer, M{}, nil); code != 401 {
			t.Errorf("%s %s with another's word: %d", method, path, code)
		}
	}
	if code, _ := w.line("GET", aLine+"/files", "FAKE-other", nil, nil); code != 404 {
		t.Error("a stranger asks for the files")
	}
	if code, _ := w.line("GET", "/hooks/machines/anything", "FAKE-secret", nil, nil); code != 404 {
		t.Error("a machine that is not there")
	}
	w.begins(2) // GitHub ran it again: the first is forgotten
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 401 {
		t.Error("the first attempt's key still counts")
	}
}

type heardOf struct {
	Output []byte
	Next   int
	Lost   int
	Came   *Came
}

func TestWhatIsSaidArrivesOnceAndInOrder(t *testing.T) {
	w := start(t)
	key := w.begins(1)
	var left struct{ N int }
	work := M{"id": "w1", "do": "run", "run": "make"}
	w.line("POST", aLine+"/work", "FAKE-secret", work, &left)
	w.line("POST", aLine+"/work", "FAKE-secret", work, &left) // sent again: it is the same
	if left.N != 1 {
		t.Fatalf("it is work %d", left.N)
	}
	var next struct{ Work *Work }
	if w.line("POST", aLine+"/next", key, M{}, &next); next.Work == nil || next.Work.Run != "make" {
		t.Fatalf("the machine is given %+v", next.Work)
	}
	next.Work = nil
	if w.line("POST", aLine+"/next", key, M{}, &next); next.Work != nil {
		t.Fatalf("it is given %+v a second time", next.Work)
	}
	// Whoever waits hears it at once.
	heard := make(chan heardOf, 1)
	go func() {
		var got heardOf
		w.line("GET", aLine+"/work/1?from=0&wait=10", "FAKE-secret", nil, &got)
		heard <- got
	}()
	time.Sleep(100 * time.Millisecond)
	began := time.Now()
	w.line("POST", aLine+"/said/1?at=0", key, []byte("one "), nil)
	if got := <-heard; string(got.Output) != "one " || got.Came != nil || time.Since(began) > 2*time.Second {
		t.Errorf("heard %+v after %s", got, time.Since(began))
	}
	w.line("POST", aLine+"/said/1?at=0", key, []byte("one "), nil) // the answer was lost, so it comes again
	w.line("POST", aLine+"/said/1?at=2", key, []byte("e two"), nil)
	if code, _ := w.line("POST", aLine+"/said/1?at=90", key, []byte("later"), nil); code != 400 {
		t.Errorf("something is missing before it, and it was answered %d", code)
	}
	w.line("POST", aLine+"/came/1", key, Came{Code: 7}, nil)
	var got heardOf
	w.line("GET", aLine+"/work/1?from=4", "FAKE-secret", nil, &got)
	if string(got.Output) != "two" || got.Next != 7 || got.Came == nil || got.Came.Code != 7 {
		t.Errorf("the rest is %+v", got)
	}
}

func TestOfVeryMuchOutputTheNewestIsKept(t *testing.T) {
	w := start(t)
	key := w.begins(1)
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "make"}, nil)
	part, at := bytes.Repeat([]byte("x"), 1<<20), 0
	for range 6 {
		w.line("POST", aLine+"/said/1?at="+itoa(int64(at)), key, part, nil)
		at += len(part)
	}
	w.line("POST", aLine+"/came/1", key, Came{}, nil)
	from, lost, all := 0, 0, 0
	for {
		var got heardOf
		w.line("GET", aLine+"/work/1?from="+itoa(int64(from)), "FAKE-secret", nil, &got)
		from, lost, all = got.Next, lost+got.Lost, all+len(got.Output)
		if got.Came != nil {
			break
		}
	}
	if lost != 2<<20 || all != outputKept {
		t.Errorf("%d are lost and %d are there", lost, all)
	}
}

func TestAMachineGivesWayToAPullRequest(t *testing.T) {
	w := signedIn(t)
	w.connected()
	key := w.begins(1)
	var room struct {
		Room bool
		Why  string
	}
	if w.line("GET", "/hooks/machines?system=linux", "", nil, &room); !room.Room {
		t.Fatalf("there is room, and it says %q", room.Why)
	}
	now := time.Now().UTC().Add(-time.Minute)
	w.webhook("workflow_run", M{"action": "requested", "workflow_run": M{"id": 98001, "run_attempt": 1, "display_title": "x", "head_branch": "x", "head_sha": "abc", "event": "pull_request", "status": "queued", "path": ciFile,
		"created_at": now, "run_started_at": now, "updated_at": now, "html_url": "https://github.com/alex/atlas/actions/runs/98001", "pull_requests": []M{}}})
	w.webhook("workflow_job", M{"action": "queued", "workflow_job": M{"id": 8, "run_id": 98001, "run_attempt": 1, "name": "ci / unit", "head_branch": "x", "status": "queued", "created_at": now, "labels": []string{"ubuntu-24.04"}}})
	if w.line("GET", "/hooks/machines?system=linux", "", nil, &room); room.Room || room.Why != "CI waits for a runner" {
		t.Errorf("a job waits, and it says %+v", room)
	}
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 200 {
		t.Errorf("it had work a moment ago, and was sent away: %d", code)
	}
	idle := func() {
		w.s.lines.mu.Lock()
		w.s.lines.all[strings.TrimPrefix(aLine, "/hooks/machines/")].last = time.Now().Add(-2 * time.Minute)
		w.s.lines.mu.Unlock()
	}
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "make"}, nil)
	w.line("POST", aLine+"/next", key, M{}, nil)
	idle()
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 200 {
		t.Errorf("it is at work, and was sent away: %d", code)
	}
	w.line("POST", aLine+"/came/1", key, Came{}, nil)
	idle()
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 410 {
		t.Errorf("it has had nothing to do for two minutes, and stays: %d", code)
	}
	var how struct{ Stands Stands }
	if w.line("GET", aLine, "FAKE-secret", nil, &how); how.Stands.Why != "full" {
		t.Errorf("the agent hears %+v", how.Stands)
	}
}

// What was long in the making is not taken from whoever thinks for a moment.
func TestAMachineIsKeptForAsLongAsItTookToGetItReady(t *testing.T) {
	now := time.Now()
	for _, c := range []struct {
		ready time.Duration
		took  float64
		want  time.Duration
	}{{0, 0, time.Minute}, {20 * time.Second, 3, time.Minute}, {3 * time.Minute, 3, 3 * time.Minute}, {time.Minute, 400, 400 * time.Second}, {time.Minute, 4000, patienceMost}} {
		l := &line{began: now, all: []*work{{came: &Came{Seconds: c.took}}, {}}}
		if c.ready > 0 {
			l.ready = now.Add(c.ready)
		}
		if got := l.patience(); got != c.want {
			t.Errorf("ready after %s, and the longest command took %v s: it may be idle for %s, not %s", c.ready, c.took, got, c.want)
		}
	}
}

func TestWhatACommandReadsArrivesWhole(t *testing.T) {
	w := start(t)
	key := w.begins(1)
	bytes := []byte("GET / HTTP/1.1\r\n\x00\xff")
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "cat", "input": bytes}, nil)
	var next struct{ Work *Work }
	if w.line("POST", aLine+"/next", key, M{}, &next); next.Work == nil || string(next.Work.Input) != string(bytes) {
		t.Errorf("it got %+v", next.Work)
	}
}

func TestWhatWasSaidLongAgoIsLetGo(t *testing.T) {
	w := start(t)
	key := w.begins(1)
	n := outputsKept + 3
	for i := range n {
		at := itoa(int64(i + 1))
		w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "curl"}, nil)
		w.line("POST", aLine+"/next", key, M{}, nil)
		w.line("POST", aLine+"/said/"+at+"?at=0", key, []byte("an answer"), nil)
		w.line("POST", aLine+"/came/"+at, key, Came{}, nil)
	}
	var first, last heardOf
	w.line("GET", aLine+"/work/1", "FAKE-secret", nil, &first)
	w.line("GET", aLine+"/work/"+itoa(int64(n)), "FAKE-secret", nil, &last)
	if len(first.Output) != 0 || first.Lost != len("an answer") || first.Came == nil || string(last.Output) != "an answer" {
		t.Errorf("the first: %+v, the last: %+v", first, last)
	}
}

func TestNothingIsLeftOfAMachineThatEnded(t *testing.T) {
	w := start(t)
	key := w.begins(1)
	w.line("PUT", aLine+"/files", "FAKE-secret", []byte("a checkout"), nil)
	if _, got := w.line("GET", aLine+"/files", key, nil, nil); got != "a checkout" {
		t.Errorf("the machine got %q", got)
	}
	if code, _ := w.line("GET", aLine+"/files", "FAKE-secret", nil, nil); code != 404 {
		t.Errorf("the agent gets its own file back: %d", code)
	}
	w.line("POST", aLine+"/work", "FAKE-secret", M{"do": "run", "run": "make"}, nil)
	w.line("DELETE", aLine, "FAKE-secret", nil, nil)
	w.s.lines.outputs()
	if left, _ := os.ReadDir(w.s.lines.dir); len(left) != 1 { // what became of it, for whoever asks
		t.Errorf("%d files are left", len(left))
	}
	if code, _ := w.line("POST", aLine+"/next", key, M{}, nil); code != 410 {
		t.Errorf("the machine is told %d", code)
	}
	var got heardOf
	if w.line("GET", aLine+"/work/1", "FAKE-secret", nil, &got); got.Came == nil || got.Came.Code != -1 {
		t.Errorf("its command never ends: %+v", got)
	}
	w.s.lines.mu.Lock()
	for _, l := range w.s.lines.all {
		l.ended = l.ended.Add(-2 * keptAfter)
	}
	w.s.lines.mu.Unlock()
	if code, _ := w.line("GET", aLine, "FAKE-secret", nil, nil); code != 404 {
		t.Errorf("two hours later: %d", code)
	}
	if left, _ := os.ReadDir(w.s.lines.dir); len(left) != 0 {
		t.Errorf("two hours later %d files are left", len(left))
	}
}

// The real command and the real machine's side, with this program between them. GitHub is the invented one.
func TestACommandRunsOnAMachine(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("Python is not here")
	}
	w := start(t)
	w.s.address = w.web.URL
	signs := httptest.NewServer(http.HandlerFunc(func(a http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(a).Encode(M{"value": w.machineWord(M{"aud": r.URL.Query().Get("audience")})})
	}))
	defer signs.Close()
	program, _ := filepath.Abs("../ci/standards.py")
	home := t.TempDir()
	in := func(dir string, env []string, name string, words ...string) (string, string, int) {
		t.Helper()
		c := exec.Command(name, words...)
		c.Dir, c.Env = dir, append(append([]string{"PATH=" + os.Getenv("PATH"), "HOME=" + home, "GIT_CONFIG_NOSYSTEM=1"}, "GIT_AUTHOR_NAME=alex", "GIT_AUTHOR_EMAIL=alex@example.com", "GIT_COMMITTER_NAME=alex", "GIT_COMMITTER_EMAIL=alex@example.com"), env...)
		var out, bad bytes.Buffer
		c.Stdout, c.Stderr = &out, &bad
		_ = c.Run()
		return out.String(), bad.String(), c.ProcessState.ExitCode()
	}
	git := func(dir string, words ...string) string {
		t.Helper()
		out, bad, code := in(dir, nil, "git", words...)
		if code != 0 {
			t.Fatalf("git %v: %s", words, bad)
		}
		return strings.TrimRight(out, "\n")
	}
	write := func(path, text string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	origin, here := filepath.Join(home, "alex", "atlas.git"), filepath.Join(home, "here")
	git(home, "init", "-q", "-b", "main", here)
	write(here+"/kept", "one\n")
	write(here+"/goes", "x\n")
	write(here+"/.gitignore", "secret\n")
	git(here, "add", "-A")
	git(here, "commit", "-qm", "first")
	git(home, "clone", "-q", "--bare", here, origin)
	git(here, "remote", "add", "origin", origin)
	git(here, "fetch", "-q")
	// What GitHub does: it starts a runner with a clone for each machine that is asked for.
	var runners sync.WaitGroup
	over := make(chan struct{})
	runner := func(n int) {
		defer runners.Done()
		for {
			var asked map[string]string
			w.fake.Set(func() {
				if len(w.fake.Machines) > n {
					asked = w.fake.Machines[n]
				}
			})
			if asked == nil {
				select {
				case <-over:
					return
				case <-time.After(50 * time.Millisecond):
					continue
				}
			}
			there, temp := filepath.Join(home, "there"+itoa(int64(n))), filepath.Join(home, "temp"+itoa(int64(n)))
			git(home, "clone", "-q", origin, there)
			_ = os.MkdirAll(temp, 0o700)
			env := []string{"RUNNER_TEMP=" + temp, "GITHUB_REPOSITORY=alex/atlas", "GITHUB_RUN_ID=99001", "GITHUB_RUN_ATTEMPT=1", "GH_TOKEN=FAKE-runner", "STANDARDS_X=FAKE",
				"ACTIONS_ID_TOKEN_REQUEST_URL=" + signs.URL + "/?x=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN=FAKE"}
			if _, bad, code := in(there, env, "python3", program, "on-machine", "hello", "--system", asked["system"], "--address", asked["address"], "--session", asked["session"]); code != 0 {
				t.Errorf("hello: %s", bad)
			}
			out, bad, _ := in(there, env, "python3", program, "on-machine", "run")
			if strings.Contains(out+bad, "hello from there") {
				t.Errorf("the run's log says what the command printed: %s", out)
			}
			return
		}
	}
	runners.Add(1)
	go runner(0)
	mine := []string{"GITHUB_API_URL=" + w.s.gh.api, "GH_TOKEN=FAKE", "STANDARDS_DASHBOARD=" + w.web.URL, "GITHUB_REPOSITORY=alex/atlas"}
	run := func(dir string, words ...string) (string, string, int) {
		t.Helper()
		return in(dir, mine, "python3", append([]string{program, "machine"}, words...)...)
	}
	defer func() { // also where something failed
		close(over)
		run(here, "stop")
		runners.Wait()
	}()

	write(here+"/kept", "two\n")
	write(here+"/new", "not committed\n")
	write(here+"/secret", "FAKE\n")
	if err := os.Remove(here + "/goes"); err != nil {
		t.Fatal(err)
	}
	before := git(here, "status", "--porcelain")
	out, bad, code := run(here, "run", "--", "echo hello from there; cat kept new; ls secret goes 2>&1 | grep -c 'No such'; git log --format=%s -1; git status --porcelain; env | grep -c 'FAKE\\|MACHINE_KEY'; exit 5")
	if want := "hello from there\ntwo\nnot committed\n2\nfirst\n" + before + "\n0\n"; code != 5 || strings.TrimSpace(out) != strings.TrimSpace(want) {
		t.Fatalf("code %d, said:\n%s\nand:\n%s\nnot:\n%s", code, out, bad, want)
	}
	if now := git(here, "status", "--porcelain"); now != before || git(here, "for-each-ref", "refs/standards") != "" {
		t.Errorf("the checkout here is not as it was: %s", now)
	}

	// The same machine has the next one: what was built stays, what went here is gone there, and a new commit comes too.
	_ = os.Remove(here + "/new")
	_ = os.MkdirAll(here+"/sub", 0o700)
	write(here+"/sub/file", "deep\n")
	git(here, "add", "-A")
	git(here, "commit", "-qm", "second")
	out, bad, code = run(here+"/sub", "run", "cat", "file", "../kept")
	if code != 0 || out != "deep\ntwo\n" {
		t.Errorf("code %d: %s%s", code, out, bad)
	}
	out, bad, _ = run(here, "run", "git log --format=%s -2; ls; echo result > secret; mkdir made; echo p > made/picture")
	if out != "second\nfirst\nkept\nsub\n" {
		t.Errorf("there is %q %s", out, bad)
	}
	if _, bad, code = run(here, "get", "made", "secret", "--to", home+"/got"); code != 0 {
		t.Errorf("get: %s", bad)
	}
	if got, _ := os.ReadFile(home + "/got/made/picture"); string(got) != "p\n" {
		t.Errorf("the picture is %q", got)
	}
	if out, _, _ = run(here, "list"); !strings.Contains(out, "linux: ready") || !strings.Contains(out, "macos: none") {
		t.Errorf("the list is %q", out)
	}
	if n := len(w.fake.Machines); n != 1 {
		t.Errorf("%d machines were asked for", n)
	}
	// A command that nobody waits for goes on while a new version of the dashboard takes the place of this one, and what
	// it leaves is there afterwards.
	out, bad, code = run(here, "run", "--detach", "--keep", "shots", "--", "echo begins; until [ -e go ]; do sleep 0.1; done; mkdir shots; printf 'not really' > shots/home.png; echo ends; exit 4")
	number, _, _ := strings.Cut(strings.TrimPrefix(out, "command "), " ")
	if code != 0 || !strings.Contains(out, "machine follow "+number) {
		t.Fatalf("code %d: %s%s", code, out, bad)
	}
	time.Sleep(500 * time.Millisecond)
	w.replaced()
	if out, bad, code = run(here, "run", "--no-files", "touch go"); code != 0 {
		t.Fatalf("after the new version: %d %s%s", code, out, bad)
	}
	if out, bad, code = run(here, "follow", number); code != 4 || out != "begins\nends\n" {
		t.Errorf("code %d: %q %s", code, out, bad)
	}
	w.s.lines.mu.Lock()
	for i := 0; i < 50 && len(w.s.lines.theLine("alex/atlas", "99001").kept) == 0; i++ {
		w.s.lines.mu.Unlock()
		time.Sleep(100 * time.Millisecond)
		w.s.lines.mu.Lock()
	}
	if l := w.s.lines.theLine("alex/atlas", "99001"); len(l.kept) != 1 || l.kept[0].Files != 1 || len(l.pictures) != 1 || l.pictures[0].Path != "shots/home.png" {
		t.Errorf("it left %+v and %+v", l.kept, l.pictures)
	}
	w.s.lines.mu.Unlock()

	// A server: it opens here once it answers, and is ended with the door.
	taken, _ := net.Listen("tcp", "127.0.0.1:0")
	_, there, _ := net.SplitHostPort(taken.Addr().String())
	_ = taken.Close()
	if _, bad, code = run(here, "run", "--serve", there, "--", "echo no; exit 3"); code != 3 || !strings.Contains(bad, "the server ended before anything answered") {
		t.Errorf("a server that does not start: %d %s", code, bad)
	}
	if out, bad, code = run(here, "run", "--serve", there, "--detach", "--hold", "20m", "--", "exec python3 -m http.server --bind 127.0.0.1 "+there); code != 0 {
		t.Errorf("a server: %d %s%s", code, out, bad)
	}
	w.s.lines.mu.Lock()
	if l := w.s.lines.theLine("alex/atlas", "99001"); l.works() || !l.held(time.Now()) || l.hold != 20*time.Minute {
		t.Errorf("with a server alone it works: %t, held: %t, for %s", l.works(), l.held(time.Now()), l.hold)
	}
	w.s.lines.mu.Unlock()

	// A port of it at an address here: what a page asks goes there, and what streams streams.
	at := make(chan http.Header, 9)
	page := httptest.NewServer(http.HandlerFunc(func(a http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		r.Header.Set("Host", r.Host)
		at <- r.Header
		if r.URL.Path == "/events" {
			_, _ = a.Write([]byte("data: one\n\n"))
			a.(http.Flusher).Flush()
			<-r.Context().Done()
			return
		}
		a.Header().Set("X-Here", "yes")
		a.WriteHeader(201)
		_, _ = a.Write(append([]byte(r.Method+" "+r.URL.String()+" "), body...))
	}))
	defer page.Close()
	_, port, _ := net.SplitHostPort(page.Listener.Addr().String())
	free, _ := net.Listen("tcp", "127.0.0.1:0")
	_, mineToo, _ := net.SplitHostPort(free.Addr().String())
	_ = free.Close()
	door := exec.Command("python3", program, "machine", "open", port, "--at", mineToo, "--host", "app.example.com")
	door.Dir, door.Env = here, append([]string{"PATH=" + os.Getenv("PATH"), "HOME=" + home}, mine...)
	said, _ := door.StdoutPipe()
	if err := door.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = door.Process.Kill(); _ = door.Wait() }()
	if line, _ := bufio.NewReader(said).ReadString('\n'); !strings.Contains(line, "http://127.0.0.1:"+mineToo+" is port "+port) {
		t.Fatalf("it says %q", line)
	}
	big := strings.Repeat("a line of a form\x00\xff", 5000)
	res, err := http.Post("http://127.0.0.1:"+mineToo+"/save?x=1", "text/plain", strings.NewReader(big))
	if err != nil {
		t.Fatal(err)
	}
	got, _ := io.ReadAll(res.Body)
	if res.StatusCode != 201 || res.Header.Get("X-Here") != "yes" || string(got) != "POST /save?x=1 "+big || (<-at).Get("Host") != "app.example.com" {
		t.Errorf("%d, %d bytes", res.StatusCode, len(got))
	}
	if res, err = http.Get("http://127.0.0.1:" + mineToo + "/events"); err != nil {
		t.Fatal(err)
	}
	if line, _ := bufio.NewReader(res.Body).ReadString('\n'); line != "data: one\n" {
		t.Errorf("the stream begins with %q", line)
	}
	_ = res.Body.Close()
	page.CloseClientConnections()
	_ = page.Listener.Close()
	if res, err = http.Get("http://127.0.0.1:" + mineToo + "/"); err != nil || res.StatusCode != 502 {
		t.Errorf("with nobody there: %v %v", res, err)
	}
	if _, bad, code = run(here, "up", "nothing"); code != 3 || !strings.Contains(bad, "no suite with virtual machines") {
		t.Errorf("up: %d %s", code, bad)
	}
	// It ends by itself, and what a command said can still be asked for; not once its owner ended it.
	w.s.machineGone("alex/atlas", "99001")
	if out, bad, code = run(here, "follow", number); code != 4 || out != "begins\nends\n" {
		t.Errorf("after its end: code %d: %q %s", code, out, bad)
	}
	if _, bad, code = run(here, "follow"); code != 3 || !strings.Contains(bad, "say the number") {
		t.Errorf("follow without a number: %d %s", code, bad)
	}
	if out, bad, code = run(here, "stop"); code != 0 {
		t.Errorf("stop: %s%s", out, bad)
	}
	runners.Wait()
	if files, _ := filepath.Glob(home + "/.local/state/standards/machines/*"); len(files) != 0 {
		t.Errorf("its secret is still here: %v", files)
	}
	// Where there is none to be had, that is said, and nothing is started.
	w.s.watch.state.mu.Lock()
	for n := range machinesAtOnce["macos"] {
		w.s.watch.state.Machines[itoa(int64(n))] = machineRun{Repo: "alex/atlas", Run: int64(n), System: "macos", Created: time.Now()}
	}
	w.s.watch.state.mu.Unlock()
	if _, bad, code = run(here, "run", "--no-wait", "--mac", "true"); code != 3 || !strings.Contains(bad, "no machine now: as many as there may be") || len(w.fake.Machines) != 1 {
		t.Errorf("code %d: %s", code, bad)
	}
}
