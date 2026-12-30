package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

// The services other than GitHub (services.go, sources.go, away.go), as each says it answers. A machine there is a
// folder here, and what runs on it are real programs, which are held still while it sleeps. What the real ones do is
// tried when the owner connects one.

type fakeVM struct {
	name, home, state string
}

type fakeServices struct {
	t      *testing.T
	mu     sync.Mutex
	dir    string
	env    []string
	next   int
	vms    map[string]*fakeVM
	tier   string           // InstaBox's plan
	works  map[string]error // an operation of its, by id
	wakes  int              // how many times one was woken
	cools  int              // InstaBox: how often it says "later" before it wakes one
	breaks string           // a command of which the machine knows nothing
	down   map[string]int   // what answers 503, and how often
	slow   chan struct{}    // one is made only once this is closed
}

func services(t *testing.T, w *world) *fakeServices {
	f := &fakeServices{t: t, dir: t.TempDir(), vms: map[string]*fakeVM{}, tier: "free", works: map[string]error{}}
	bin := filepath.Join(f.dir, "bin")
	_ = os.MkdirAll(bin, 0o700)
	for name, text := range map[string]string{ // (a machine there has them; the one the tests run on may not)
		"sudo":       "[ \"$1\" = -n ] && shift; [ \"$1\" = env ] && exit 0; exec \"$@\"",
		"systemctl":  "exit 0",
		"docker":     "[ \"$1\" = --version ] && echo 'Docker version 29.0.0'; exit 0",
		"dpkg-query": "for p; do echo \"installed $p\"; done",
		"chmod":      "case \"$*\" in *docker.sock) exit 0;; esac; exec /bin/chmod \"$@\"",
	} {
		if err := os.WriteFile(filepath.Join(bin, name), []byte("#!/bin/bash\n"+text+"\n"), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	f.env = []string{"PATH=" + bin + ":" + os.Getenv("PATH"), "GIT_CONFIG_NOSYSTEM=1"}
	web := httptest.NewServer(f)
	t.Cleanup(func() {
		web.Close()
		f.mu.Lock()
		defer f.mu.Unlock()
		for _, vm := range f.vms {
			f.signal(vm, syscall.SIGKILL)
		}
	})
	w.serviceAt = func(name, key string) service { return offered(name).with(web.URL+"/"+name, key) }
	w.s.sources.open = w.serviceAt
	was, look := awayEvery, lookEvery
	awayEvery, lookEvery = 50*time.Millisecond, 20*time.Millisecond
	t.Cleanup(func() { awayEvery, lookEvery = was, look })
	return f
}

// signal is for everything that runs on a machine.
func (f *fakeServices) signal(vm *fakeVM, sig syscall.Signal) {
	all, _ := filepath.Glob("/proc/[0-9]*/environ")
	for _, at := range all {
		if env, err := os.ReadFile(at); err == nil && bytes.Contains(env, []byte("HOME="+vm.home+"\x00")) {
			pid, _ := strconv.Atoi(strings.Split(at, "/")[2])
			_ = syscall.Kill(pid, sig)
		}
	}
}

func (f *fakeServices) make(name string) string {
	f.next++
	id := fmt.Sprintf("vm-%d", f.next)
	home := filepath.Join(f.dir, id)
	_ = os.MkdirAll(home, 0o700)
	if data, err := os.ReadFile(filepath.Join(f.dir, "gitconfig")); err == nil {
		_ = os.WriteFile(filepath.Join(home, ".gitconfig"), data, 0o600)
	}
	f.vms[id] = &fakeVM{name, home, "running"}
	return id
}

func (f *fakeServices) runs(vm *fakeVM, script string) (string, string, int) {
	if f.breaks != "" && strings.Contains(script, f.breaks) {
		return "", "bash: no such thing", 127
	}
	c := exec.Command("bash", "-s")
	c.Dir, c.Env, c.Stdin = vm.home, append(f.env, "HOME="+vm.home), strings.NewReader(script)
	var out, bad bytes.Buffer
	c.Stdout, c.Stderr = &out, &bad
	f.mu.Unlock()
	_ = c.Run()
	f.mu.Lock()
	return out.String(), bad.String(), c.ProcessState.ExitCode()
}

func (f *fakeServices) sets(vm *fakeVM, state string) {
	switch state {
	case "running":
		f.signal(vm, syscall.SIGCONT)
		f.wakes++
	default:
		f.signal(vm, syscall.SIGSTOP)
	}
	vm.state = state
}

func (f *fakeServices) all(state string) (n int) {
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, vm := range f.vms {
		if state == "" || vm.state == state {
			n++
		}
	}
	return n
}

func (f *fakeServices) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	answer := func(status int, v any) {
		w.WriteHeader(status)
		if v != nil {
			_ = json.NewEncoder(w).Encode(v)
		}
	}
	var in M
	_ = json.NewDecoder(r.Body).Decode(&in)
	parts := strings.Split(strings.Trim(r.URL.Path, "/"), "/")
	which, path := parts[0], parts[2:]
	box := which == "instabox"
	no := func(status int, code, text string) {
		if box {
			answer(status, M{"error": M{"code": code, "message": text, "retryable": status == 409, "retryAfterSeconds": map[bool]int{true: 1}[code == "machine_cooldown"]}})
			return
		}
		answer(status, M{"code": code, "message": text})
	}
	if r.Header.Get("Authorization") != "Bearer FAKE-key" && r.Header.Get("Authorization") != "Bearer FAKE-other" {
		no(401, "unauthorized", "invalid api key")
		return
	}
	changes := box && (r.Method == "POST" || r.Method == "DELETE") && path[len(path)-1] != "exec" && !slices.Contains(path, "activity-leases")
	if changes && r.Header.Get("Idempotency-Key") == "" {
		no(400, "bad_request", "Idempotency-Key is required")
		return
	}
	var vm *fakeVM
	if len(path) > 1 && (path[0] == "vms" || path[0] == "machines") {
		if vm = f.vms[path[1]]; vm == nil {
			no(404, "not_found", "no such machine")
			return
		}
	}
	about := func(id string) M {
		vm := f.vms[id]
		if box {
			return M{"id": id, "name": vm.name, "state": map[string]string{"running": "running", "paused": "suspended"}[vm.state]}
		}
		return M{"id": id, "displayName": vm.name, "state": vm.state}
	}
	doing := r.Method + " " + strings.Join(append(path[:1:1], path[min(len(path), 2):]...), "/")
	if f.down[doing] > 0 {
		f.down[doing]--
		no(503, "down", "it is down")
		return
	}
	list := []M{}
	for id := range f.vms {
		list = append(list, about(id))
	}
	work := func(id string, err error) {
		op := fmt.Sprintf("op-%d", len(f.works)+1)
		f.works[op] = err
		answer(202, M{"id": op, "machineId": id, "state": "running"})
	}
	switch doing {
	// Freestyle
	case "GET vms":
		if vm != nil {
			answer(200, about(path[1]))
			return
		}
		answer(200, M{"vms": list, "totalCount": len(list)})
	case "POST vms":
		if in["firewall"] == nil || in["maxRunTotalSeconds"].(float64) < 3600 && in["displayName"] != nil && !strings.Contains(in["displayName"].(string), "-check-") {
			no(400, "INVALID", "firewall is required")
			return
		}
		id := f.make(in["displayName"].(string))
		if slow := f.slow; slow != nil {
			f.mu.Unlock()
			<-slow
			f.mu.Lock()
		}
		answer(200, about(id))
	case "POST vms/exec-await":
		script, _ := base64.StdEncoding.DecodeString(in["stdin"].(string))
		out, bad, code := f.runs(vm, string(script))
		answer(200, M{"stdout": out, "stderr": bad, "statusCode": code})
	case "POST vms/pause":
		if vm.state == "paused" {
			no(409, "NOT_RUNNING", "it is paused")
			return
		}
		f.sets(vm, "paused")
		answer(200, about(path[1]))
	case "POST vms/start":
		f.sets(vm, "running")
		answer(200, about(path[1]))
	case "DELETE vms":
		f.signal(vm, syscall.SIGKILL)
		delete(f.vms, path[1])
		answer(204, nil)
	// InstaBox
	case "GET orgs":
		answer(200, M{"orgs": []M{{"id": "o1", "tier": f.tier, "limits": M{"freeSandboxHours": 0}, "usage": M{"freeSandboxHours": 3.5}}}})
	case "GET machines":
		if vm != nil {
			answer(200, about(path[1]))
			return
		}
		answer(200, M{"machines": list, "nextCursor": nil})
	case "POST machines":
		if len(f.vms) > 0 {
			no(429, "quota_exceeded", "your plan allows one machine")
			return
		}
		work(f.make(in["name"].(string)), nil)
	case "POST machines/exec":
		out, bad, code := f.runs(vm, in["stdin"].(string))
		answer(200, M{"stdout": out, "stderr": bad, "exitCode": code})
	case "POST machines/suspend":
		f.sets(vm, "paused")
		work(path[1], nil)
	case "POST machines/resume":
		if f.cools > 0 {
			f.cools--
			no(409, "machine_cooldown", "it rests")
			return
		}
		f.sets(vm, "running")
		work(path[1], nil)
	case "PUT machines/activity-leases/standards", "DELETE machines/activity-leases/standards":
		answer(200, M{})
	case "DELETE machines":
		if r.Header.Get("X-Confirm-Delete") != path[1] {
			no(409, "delete_confirmation_required", "confirm it")
			return
		}
		f.signal(vm, syscall.SIGKILL)
		delete(f.vms, path[1])
		answer(202, M{"id": "op-0", "machineId": path[1], "state": "succeeded"})
	case "GET operations":
		answer(200, M{"id": path[1], "state": "succeeded"})
	default:
		f.t.Errorf("%s is asked for %s %s", which, r.Method, r.URL.Path)
		answer(404, nil)
	}
}

func (w *world) source(name string) Source {
	w.t.Helper()
	var all []Source
	w.ask("GET", "sources", nil, &all)
	return all[slices.IndexFunc(all, func(s Source) bool { return s.Name == name })]
}

func (w *world) eventually(says string, is func() bool) {
	w.t.Helper()
	for range 1200 {
		if is() {
			return
		}
		time.Sleep(25 * time.Millisecond)
	}
	w.t.Fatalf("it never came to this: %s", says)
}

// connects one and waits until it was tried.
func (w *world) connects(name string) Source {
	w.t.Helper()
	w.s.address = w.web.URL
	if code, text := w.ask("POST", "sources/"+name, M{"key": " FAKE-key\n"}, nil); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	w.eventually(name+" is tried", func() bool { return !w.source(name).Trying })
	return w.source(name)
}

func how(checks []SourceCheck) string {
	out := []string{}
	for _, c := range checks {
		out = append(out, strings.TrimSpace(c.Name+" "+c.State))
	}
	return strings.Join(out, ", ")
}

func TestAServiceIsUsedOnlyOnceEverythingWasTriedThere(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	kvm := "without"
	if _, err := os.Stat("/dev/kvm"); err == nil {
		kvm = "passed"
	}
	for _, name := range []string{"freestyle", "instabox"} {
		if x := w.source(name); x.Connected || x.Room {
			t.Errorf("before anything: %+v", x)
		}
		if x := w.connects(name); !x.Ready || !x.Room || x.Private || how(x.Checks) != "key passed, start passed, reach passed, tools passed, kvm "+kvm+", sleep passed, remove passed" {
			t.Errorf("%s: %s, %+v", name, how(x.Checks), x)
		}
		if n := f.all(""); n != 0 {
			t.Errorf("%s: %d machines are left", name, n)
		}
	}
	if h := w.source("freestyle").Hours; h == nil || h.Of != 50 || h.Left > 47.5 || h.Left < 47 {
		t.Errorf("its hours are %+v", h)
	}
	if h := w.source("instabox").Hours; h != nil {
		t.Errorf("it has no limit, and says %+v", h)
	}
	for _, path := range []string{"sources", "machines", "settings", "audit"} {
		if _, text := w.ask("GET", path, nil, nil); strings.Contains(text, "FAKE-key") {
			t.Errorf("%s says the key", path)
		}
	}
	info, err := os.Stat(filepath.Join(w.s.store.dir, accountsFile))
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Errorf("the keys lie there as %v, %v", info, err)
	}
	// A plan that costs money is none for this.
	f.tier = "pro"
	w.ask("POST", "sources/instabox/check", M{}, nil)
	w.eventually("it is tried again", func() bool { return !w.source("instabox").Trying })
	if x := w.source("instabox"); x.Ready || x.Room || !strings.Contains(x.Checks[0].Says, `"pro"`) || f.all("") != 0 {
		t.Errorf("a plan with a price: %+v", x)
	}
	// What a service lacks is said, and nothing is left there.
	f.breaks = "docker"
	w.ask("POST", "sources/freestyle/check", M{}, nil)
	w.eventually("it is tried again", func() bool { return !w.source("freestyle").Trying })
	if x := w.source("freestyle"); x.Ready || how(x.Checks) != "key passed, start passed, reach passed, tools failed, kvm skipped, sleep skipped, remove passed" || f.all("") != 0 {
		t.Errorf("without Docker: %s", how(x.Checks))
	}
	for says, in := range map[string]any{"nothing": M{}, "two lines": M{"key": "a\nb"}, "something else": M{"token": "x"}} {
		if code, _ := w.ask("POST", "sources/freestyle", in, nil); code != 400 {
			t.Errorf("%s: %d", says, code)
		}
	}
	if code, _ := w.ask("POST", "sources/elsewhere", M{"key": "x"}, nil); code != 404 {
		t.Errorf("a service nobody knows: %d", code)
	}
	if code, _ := w.ask("DELETE", "sources/freestyle", nil, nil); code != 200 || w.source("freestyle").Connected {
		t.Errorf("it is not forgotten: %d", code)
	}
}

func TestAWrongKeyIsSaidAndStartsNothing(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.ask("POST", "sources/freestyle", M{"key": "FAKE-wrong"}, nil)
	w.eventually("it is tried", func() bool { return !w.source("freestyle").Trying })
	if x := w.source("freestyle"); x.Ready || x.Checks[0].State != "failed" || x.Checks[0].Says != "the key is not accepted" || f.next != 0 {
		t.Errorf("%+v", x)
	}
}

// aRepository is alex/atlas and standards as GitHub would give them to a machine of a service.
func (f *fakeServices) aRepository(w *world) (here string) {
	t := w.t
	git := func(dir string, words ...string) {
		t.Helper()
		c := exec.Command("git", words...)
		c.Dir = dir
		c.Env = append(os.Environ(), "GIT_AUTHOR_NAME=alex", "GIT_AUTHOR_EMAIL=alex@example.com", "GIT_COMMITTER_NAME=alex", "GIT_COMMITTER_EMAIL=alex@example.com")
		if out, err := c.CombinedOutput(); err != nil {
			t.Fatalf("git %v: %s", words, out)
		}
	}
	hub := filepath.Join(f.dir, "hub")
	_ = os.MkdirAll(filepath.Join(hub, "alex"), 0o700)
	here = filepath.Join(f.dir, "here")
	git(f.dir, "init", "-q", "-b", "main", here)
	_ = os.WriteFile(filepath.Join(here, "kept"), []byte("one\n"), 0o600)
	git(here, "add", "-A")
	git(here, "commit", "-qm", "first")
	git(here, "branch", "faster-import")
	git(f.dir, "clone", "-q", "--bare", here, filepath.Join(hub, "alex", "atlas"))
	git(here, "remote", "add", "origin", filepath.Join(hub, "alex", "atlas"))
	kit, root := filepath.Join(f.dir, "kit"), must(filepath.Abs(".."))
	git(f.dir, "init", "-q", "-b", "main", kit)
	for _, x := range []string{"ci", "defaults.toml", "agents"} {
		if out, err := exec.Command("cp", "-r", filepath.Join(root, x), kit).CombinedOutput(); err != nil {
			t.Fatalf("%s", out)
		}
	}
	git(kit, "add", "-A")
	git(kit, "commit", "-qm", "standards")
	git(kit, "tag", "v2")
	git(f.dir, "clone", "-q", "--bare", kit, filepath.Join(hub, "alex", "standards"))
	config := fmt.Sprintf("[url \"%s/\"]\n\tinsteadOf = https://github.com/\n[user]\n\tname = alex\n\temail = alex@example.com\n", hub)
	if err := os.WriteFile(filepath.Join(f.dir, "gitconfig"), []byte(config), 0o600); err != nil {
		t.Fatal(err)
	}
	w.s.watch.state.mu.Lock()
	w.s.watch.standard = "alex/standards"
	w.s.watch.state.mu.Unlock()
	return here
}

func (w *world) machineAt(at CommandAt) (m MachinePage) {
	w.t.Helper()
	if code, text := w.ask("GET", "machines/"+at.Repo+"/"+itoa(at.Run), nil, &m); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return m
}

// tended has this program look after the machines of the services, as main does.
func (w *world) tended() {
	stop := make(chan struct{})
	var over sync.WaitGroup
	over.Add(1)
	go func() {
		defer over.Done()
		for {
			select {
			case <-stop:
				return
			case <-time.After(awayEvery):
				w.s.tendsAway(time.Now())
				w.s.sweeps(context.Background(), time.Now())
			}
		}
	}()
	w.t.Cleanup(func() { close(stop); over.Wait() })
}

// ages has the last work on a machine have been this long ago.
func (w *world) ages(at CommandAt, long time.Duration) {
	w.s.lines.mu.Lock()
	defer w.s.lines.mu.Unlock()
	l := w.s.lines.theLine(at.Repo, itoa(at.Run))
	l.last = l.last.Add(-long)
}

func TestACommandRunsOnAMachineOfAServiceWhichSleepsAfterwards(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("Python is not here")
	}
	for _, name := range []string{"freestyle", "instabox"} {
		t.Run(name, func(t *testing.T) {
			w := signedIn(t)
			f := services(t, w)
			f.aRepository(w)
			w.tended()
			long := CommandIn{Repo: "alex/atlas", System: "linux", Branch: "faster-import", Command: "echo from there; cat kept; env | grep -c MACHINE_KEY; echo built >made", Long: true}
			if code, text := w.ask("POST", "machines", long, nil); code != 409 || !strings.Contains(text, "no other service is connected") {
				t.Errorf("before one is connected: %d %s", code, text)
			}
			if x := w.connects(name); !x.Ready {
				t.Fatalf("%s", how(x.Checks))
			}
			var at CommandAt
			if code, text := w.ask("POST", "machines", long, &at); code != 200 || !at.New {
				t.Fatalf("%d %s", code, text)
			}
			if len(w.fake.Machines) != 0 {
				t.Error("GitHub was asked for one")
			}
			w.eventually("it has run", func() bool { m := w.machineAt(at); return m.State == "ended" || m.All[0].State == "passed" })
			m := w.machineAt(at)
			var said Printed
			w.ask("GET", "machines/alex/atlas/"+itoa(at.Run)+"/commands/1", nil, &said)
			if m.State != "idle" || m.On != name || m.URL != "" || said.Text != "from there\none\n0\n" {
				t.Fatalf("it is %+v and said %q", m, said.Text)
			}

			// Two minutes without work and it sleeps, which uses no hours; the next command wakes it, and all is there.
			w.ages(at, dozeAfter)
			w.eventually("it sleeps", func() bool { return w.machineAt(at).State == "asleep" && f.all("paused") == 1 })
			if x := w.source(name); !x.Room || len(x.Going) != 1 || x.Going[0].State != "asleep" {
				t.Errorf("one that sleeps keeps nobody away: %+v", x)
			}
			if name == "instabox" {
				f.mu.Lock()
				f.cools = 1
				f.mu.Unlock()
			}
			next := long
			next.Command = "cat made"
			var second CommandAt
			w.ask("POST", "machines", next, &second)
			if second.New || second.Run != at.Run || second.Number != 2 {
				t.Errorf("the second goes to %+v", second)
			}
			w.eventually("it woke up and ran", func() bool { return w.machineAt(at).All[0].State == "passed" })
			if w.ask("GET", "machines/alex/atlas/"+itoa(at.Run)+"/commands/2", nil, &said); said.Text != "built\n" {
				t.Errorf("after it slept it says %q", said.Text)
			}

			// A service may put one to sleep that works: it is woken again.
			f.mu.Lock()
			for _, vm := range f.vms {
				f.sets(vm, "paused")
			}
			had := f.wakes
			f.mu.Unlock()
			next.Command = "echo again"
			w.ask("POST", "machines", next, nil)
			w.s.lines.mu.Lock()
			w.s.lines.theLine("alex/atlas", itoa(at.Run)).looked = time.Time{}
			w.s.lines.mu.Unlock()
			w.eventually("it goes on", func() bool { return w.machineAt(at).All[0].State == "passed" })
			if f.wakes == had {
				t.Error("it was not woken")
			}

			// Another takes the place of one that sleeps, where there is no place besides. The end of one is its end there.
			w.ages(at, dozeAfter)
			w.eventually("it sleeps again", func() bool { return w.machineAt(at).State == "asleep" })
			other := CommandIn{Repo: "alex/atlas", System: "linux", Command: "true", On: name, New: true}
			var third CommandAt
			if code, text := w.ask("POST", "machines", other, &third); code != 200 {
				t.Fatalf("%d %s", code, text)
			}
			w.eventually("the other has run", func() bool { return w.machineAt(third).All[0].State == "passed" })
			if m := w.machineAt(at); (m.State == "ended") != (name == "instabox") {
				t.Errorf("the first is %s: %s", m.State, m.Why)
			}
			w.ask("POST", "machines/alex/atlas/"+itoa(third.Run)+"/stop", M{}, nil)
			w.eventually("it is gone there", func() bool { return f.all("") == map[string]int{"freestyle": 1}[name] })
			w.ask("DELETE", "sources/"+name, nil, nil)
			w.eventually("nothing is left there", func() bool { return f.all("") == 0 })
		})
	}
}

func TestAPrivateRepositoryGoesToAServiceOnlyWhereTheOwnerSaysSo(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	f.aRepository(w)
	w.tended()
	w.connects("freestyle")
	w.fake.Set(func() { w.fake.Tarball = packed(map[string]string{"alex-recipes-1/soup": "leek\n"}) })
	in := CommandIn{Repo: "alex/recipes", System: "linux", Command: "cat soup; git log --format=%s", On: "freestyle"}
	if code, text := w.ask("POST", "machines", in, nil); code != 409 || !strings.Contains(text, "private repositories do not go there") {
		t.Fatalf("%d %s", code, text)
	}
	w.ask("POST", "sources/freestyle", M{"private": true}, nil)
	if x := w.source("freestyle"); !x.Private || !x.Ready || x.Trying {
		t.Errorf("only that was changed: %+v", x)
	}
	var at CommandAt
	if code, text := w.ask("POST", "machines", in, &at); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	w.eventually("it has run", func() bool { m := w.machineAt(at); return m.State == "ended" || m.All[0].State == "passed" })
	var said Printed
	if w.ask("GET", "machines/alex/recipes/"+itoa(at.Run)+"/commands/1", nil, &said); !strings.HasSuffix(said.Text, "leek\nThe files of main\n") {
		t.Errorf("it says %q, and why: %s", said.Text, w.machineAt(at).Why)
	}
	// An agent's branch that is not at GitHub yet: the machine comes with what it builds on. (Two dots lead nowhere.)
	ask := M{"repository": "alex/recipes", "session": fingerprint("FAKE-secret"), "system": "linux", "on": "freestyle", "branch": "../../atlas"}
	if code, _ := w.line("POST", aLine+"/away", "", ask, nil); code != 400 {
		t.Errorf("a strange branch: %d", code)
	}
	ask["branch"] = "mine"
	w.fake.Set(func() { // (a branch, as of a session that may push nothing else)
		w.fake.Refs = map[string]string{"alex/recipes/refs/heads/standards/run-machine-" + strings.TrimPrefix(aLine, "/hooks/machines/") + "-" + fingerprint("FAKE-secret"): "abc"}
	})
	if code, text := w.line("POST", aLine+"/away", "", ask, nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	var is struct{ Stands Stands }
	w.eventually("it is ready", func() bool {
		w.line("GET", aLine, "FAKE-secret", nil, &is)
		return is.Stands.State == "ready" || is.Stands.State == "ended"
	})
	if is.Stands.State != "ready" {
		t.Errorf("it is %+v", is.Stands)
	}
	w.eventually("the branch is gone again", func() (gone bool) { w.fake.Set(func() { gone = len(w.fake.Refs) == 0 }); return })
	// What is not allowed any more ends.
	w.ask("POST", "sources/freestyle", M{"private": false}, nil)
	w.eventually("nothing is left there", func() bool { return f.all("") == 0 })
}

func TestTheHoursAreCountedAndNothingStartsWithoutAny(t *testing.T) {
	w := signedIn(t)
	services(t, w)
	w.connects("freestyle")
	w.s.sources.ran("freestyle", 47*time.Hour)
	x := w.source("freestyle")
	if !x.Room || x.Hours.Left > 0.6 {
		t.Errorf("%+v %+v", x, x.Hours)
	}
	w.s.sources.ran("freestyle", time.Hour)
	if x = w.source("freestyle"); x.Room || x.Hours.Left != 0 || !strings.Contains(x.Why, "begin again on 1 ") {
		t.Errorf("%+v %+v", x, x.Hours)
	}
	if code, text := w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "true", Long: true}, nil); code != 409 || !strings.Contains(text, "Freestyle: this month's free hours are used up") {
		t.Errorf("%d %s", code, text)
	}
	_ = w.s.sources.change("freestyle", func(a *account) { a.Month = "2020-01" })
	if x = w.source("freestyle"); x.Hours.Used != 0 || !x.Room {
		t.Errorf("in a new month: %+v", x.Hours)
	}
}

func TestAnAgentGetsOneOnlyIfItMayWriteToTheRepository(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("Python is not here")
	}
	w := signedIn(t)
	f := services(t, w)
	here := f.aRepository(w)
	w.tended()
	w.connects("freestyle")
	ask := M{"repository": "alex/atlas", "session": fingerprint("FAKE-secret"), "system": "linux", "on": "freestyle"}
	for says, change := range map[string]M{"nothing in the repository": {}, "another's repository": {"repository": "somebody/else"}, "no fingerprint": {"session": "mine"}} {
		in := M{}
		for k, v := range ask {
			in[k] = v
		}
		for k, v := range change {
			in[k] = v
		}
		if code, _ := w.line("POST", aLine+"/away", "", in, nil); code != 403 && code != 400 {
			t.Errorf("%s: %d", says, code)
		}
	}
	if f.next != 1 { // (the one it was tried with)
		t.Fatal("one was made all the same")
	}
	// The real command: what it pushes is what GitHub would show the dashboard.
	w.shows(filepath.Join(f.dir, "hub", "alex", "atlas"))
	run := func(words ...string) (string, string, int) {
		t.Helper()
		c := exec.Command("python3", append([]string{must(filepath.Abs("../ci/standards.py")), "machine"}, words...)...)
		c.Dir = here
		c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + f.dir, "GITHUB_API_URL=" + w.s.gh.api, "GH_TOKEN=FAKE", "STANDARDS_DASHBOARD=" + w.web.URL, "GITHUB_REPOSITORY=alex/atlas"}
		var out, bad bytes.Buffer
		c.Stdout, c.Stderr = &out, &bad
		_ = c.Run()
		return out.String(), bad.String(), c.ProcessState.ExitCode()
	}
	_ = os.WriteFile(filepath.Join(here, "kept"), []byte("not committed\n"), 0o600)
	out, bad, code := run("run", "--long", "--", "cat kept; echo built >made; exit 6")
	if code != 6 || out != "not committed\n" || !strings.Contains(bad, "Freestyle's is asked for") {
		t.Fatalf("code %d: %q\n%s", code, out, bad)
	}
	if out, _, _ = run("list"); !strings.Contains(out, "linux: ready, of Freestyle") || !strings.Contains(out, "/machines") {
		t.Errorf("the list is %q", out)
	}
	if _, bad, code = run("run", "--on", "github", "--", "true"); code != 3 || !strings.Contains(bad, "has a machine of Freestyle already") {
		t.Errorf("code %d: %s", code, bad)
	}
	w.eventually("the name is taken away again", func() (gone bool) { w.fake.Set(func() { gone = len(w.fake.Refs) == 0 }); return gone })
	if out, bad, code = run("run", "cat", "made"); code != 0 || out != "built\n" {
		t.Errorf("code %d: %q %s", code, out, bad)
	}
	run("stop")
	w.eventually("nothing is left there", func() bool { return f.all("") == 0 })
}

// shows has GitHub know the names that are pushed to a repository, as an agent does to show that it may write there.
func (w *world) shows(hub string) {
	stop := make(chan struct{})
	var seen sync.WaitGroup
	seen.Add(1)
	pushed := map[string]string{}
	go func() {
		defer seen.Done()
		for {
			out, _ := exec.Command("git", "-C", hub, "for-each-ref", "--format=%(refname) %(objectname)", "refs/standards").Output()
			w.fake.Set(func() {
				for line := range strings.Lines(string(out)) {
					name, at, _ := strings.Cut(strings.TrimSpace(line), " ")
					if pushed[name] == "" {
						pushed[name] = at
						w.fake.Refs = map[string]string{"alex/atlas/" + name: at}
					}
				}
			})
			select {
			case <-stop:
				return
			case <-time.After(20 * time.Millisecond):
			}
		}
	}()
	w.t.Cleanup(func() { close(stop); seen.Wait() })
}

// aLine is a machine of Freestyle's that is ready and has nothing to do, without a program on it.
func (f *fakeServices) aLine(w *world, id string) (*line, CommandAt) {
	f.mu.Lock()
	l := &line{id: id, own: true, away: "freestyle", repo: "alex/atlas", system: "linux", branch: "main", run: itoa(int64(1000 + f.next)), stands: Stands{State: "ready"}, files: map[string]string{}, last: time.Now(), began: time.Now(), counted: time.Now(), looked: time.Now(), changed: make(chan struct{})}
	l.vm = f.make(w.s.namedAs() + l.called())
	f.mu.Unlock()
	w.s.lines.mu.Lock()
	defer w.s.lines.mu.Unlock()
	w.s.lines.all[id] = l
	w.s.lines.write(l)
	run, _ := strconv.ParseInt(l.run, 10, 64)
	return l, CommandAt{Repo: l.repo, Run: run}
}

const oneLine = "FAKE-line-0123456789"

func TestAServiceThatIsDisconnectedKeepsNothing(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	w.tended()
	// While one is made: it is removed with the key it was made with.
	f.mu.Lock()
	f.slow = make(chan struct{})
	f.mu.Unlock()
	var at CommandAt
	w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "true", On: "freestyle"}, &at)
	w.eventually("it is being made", func() bool { return f.all("") == 1 })
	f.mu.Lock()
	f.down = map[string]int{"GET vms": 3, "DELETE vms": 1} // and the service is down at first
	f.mu.Unlock()
	if code, _ := w.ask("DELETE", "sources/freestyle", nil, nil); code != 200 || w.source("freestyle").Connected {
		t.Errorf("it is still connected: %d", code)
	}
	close(f.slow)
	w.eventually("it has ended", func() bool { return w.machineAt(at).State == "ended" })
	leftNow := func() { // (a minute later)
		w.s.sources.mu.Lock()
		clear(w.s.sources.swept)
		w.s.sources.mu.Unlock()
	}
	w.eventually("nothing is left there", func() bool { leftNow(); return f.all("") == 0 })
	// Its key goes once nothing can come any more, and not before.
	kept := func() bool {
		data, _ := os.ReadFile(filepath.Join(w.s.store.dir, accountsFile))
		return bytes.Contains(data, []byte("FAKE-key"))
	}
	if !kept() {
		t.Error("the key was forgotten while it could still be needed")
	}
	_ = w.s.sources.change("freestyle", func(a *account) { a.Left[0].At = time.Now().Add(-time.Hour) })
	w.eventually("the key is gone", func() bool { leftNow(); return !kept() })
}

func TestAnotherKeyEndsWhatRanWithTheOneBefore(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	w.tended()
	_, at := f.aLine(w, oneLine)
	w.ask("POST", "sources/freestyle", M{"key": "FAKE-other"}, nil)
	if m := w.machineAt(at); m.State != "ended" || !strings.Contains(m.Why, "another key") {
		t.Errorf("it is %s: %s", m.State, m.Why)
	}
	w.eventually("only what is tried is there, and then nothing", func() bool { return !w.source("freestyle").Trying && f.all("") == 0 })
	if !w.source("freestyle").Ready {
		t.Errorf("%s", how(w.source("freestyle").Checks))
	}
}

func TestNobodysMachineIsSweptAwayWithAnothers(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	f.aLine(w, oneLine)
	f.mu.Lock()
	f.make(w.s.namedAs() + "nobodys")
	f.make("somebody-elses")
	f.mu.Unlock()
	// The program that is started anew knows it from the disk, whenever it was written.
	w.s.lines.mu.Lock()
	delete(w.s.lines.all, oneLine)
	w.s.lines.mu.Unlock()
	if err := w.s.sweep(context.Background(), offered("freestyle"), w.s.sources.service("freestyle"), false); err != nil || f.all("") != 2 {
		t.Errorf("%d are there, %v", f.all(""), err)
	}
}

func TestOneThatWasToSleepWhenTheProgramEndedDoes(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	l, _ := f.aLine(w, oneLine)
	w.s.lines.mu.Lock()
	l.asleep, l.last, l.counted = true, time.Now().Add(-time.Hour), time.Now().Add(-time.Hour)
	w.s.lines.write(l)
	w.s.lines.mu.Unlock()
	w.replaced()
	w.tended()
	w.eventually("it sleeps", func() bool { return f.all("paused") == 1 })
	w.eventually("the hour is counted", func() bool { return w.source("freestyle").Hours.Used >= 1 })
}

func TestTheVersionBeforeWritesNothingOver(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	_, at := f.aLine(w, oneLine)
	was := w.s
	w.replaced()
	w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "make", Branch: "main"}, nil)
	was.lines.mu.Lock()
	was.lines.all[oneLine].counted = time.Now().Add(-time.Hour) // it is due there
	was.lines.mu.Unlock()
	was.tendsAway(time.Now())
	was.lines.outputs()
	w.replaced()
	if m := w.machineAt(at); len(m.All) != 1 || m.All[0].Run != "make" {
		t.Errorf("the command is lost: %+v", m.All)
	}
}

func TestAServiceThatIsDownForAWhileLosesNothing(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	l, at := f.aLine(w, oneLine)
	f.mu.Lock()
	for _, vm := range f.vms {
		f.sets(vm, "paused")
	}
	f.down = map[string]int{"POST vms/start": 7}
	f.mu.Unlock()
	w.s.lines.mu.Lock()
	l.asleep, l.slept = true, true
	w.s.lines.mu.Unlock()
	w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "make", Branch: "main"}, nil)
	now := time.Now()
	w.eventually("it is awake", func() bool {
		now = now.Add(awayLater)
		w.s.tendsAway(now)
		return f.all("running") == 1
	})
	if m := w.machineAt(at); m.State == "ended" {
		t.Errorf("it was given up: %s", m.Why)
	}
	// One that has ended is kept in mind until it is gone there too, however long that takes.
	f.mu.Lock()
	f.down = map[string]int{"DELETE vms": 2}
	f.mu.Unlock()
	w.ask("POST", "machines/alex/atlas/"+itoa(at.Run)+"/stop", M{}, nil)
	w.s.lines.mu.Lock()
	l.ended = l.ended.Add(-2 * leftFor)
	w.s.lines.tidy(now)
	there := w.s.lines.all[oneLine] != nil
	w.s.lines.mu.Unlock()
	if !there {
		t.Error("it is forgotten, and still there")
	}
	w.eventually("it is gone", func() bool { now = now.Add(awayLater); w.s.tendsAway(now); return f.all("") == 0 })
}

func TestAPlaceIsWaitedFor(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("instabox")
	l, at := f.aLine(w, oneLine)
	w.s.lines.mu.Lock()
	l.away = "instabox"
	l.adds(Work{Do: "run", Run: "make"})
	w.s.lines.write(l)
	w.s.lines.mu.Unlock()
	if code, text := w.ask("POST", "sources/instabox/check", M{}, nil); code != 409 || !w.source("instabox").Ready {
		t.Errorf("checked while its only machine is taken: %d %s", code, text)
	}
	if code, _ := w.ask("POST", "sources/instabox", M{"key": "FAKE-key"}, nil); code != 409 || !w.source("instabox").Ready {
		t.Errorf("the same key once more is a check too: %d", code)
	}
	f.aRepository(w)
	w.tended()
	w.ask("POST", "machines/alex/atlas/"+itoa(at.Run)+"/stop", M{}, nil)
	var next CommandAt
	if code, text := w.ask("POST", "machines", CommandIn{Repo: "alex/atlas", System: "linux", Command: "true", On: "instabox", New: true}, &next); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	w.eventually("the next has run", func() bool { m := w.machineAt(next); return m.State == "ended" || m.All[0].State == "passed" })
	if m := w.machineAt(next); m.State == "ended" {
		t.Errorf("it did not come: %s", m.Why)
	}
}

func TestAWrongKeyInItsPlaceLeavesNothingBehind(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	w.tended()
	f.aLine(w, oneLine)
	w.ask("POST", "sources/freestyle", M{"key": "FAKE-wrong"}, nil)
	w.eventually("the key before removes it", func() bool { return f.all("") == 0 })
}

func TestWhatTheVersionBeforeWasDoingUndoesNothing(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	l, at := f.aLine(w, oneLine)
	was, goes, done := w.s, make(chan struct{}), make(chan struct{})
	was.lines.mu.Lock()
	was.acts(l, func(context.Context, service, string) error { <-goes; return nil }, func(*line, error) { close(done) })
	was.lines.mu.Unlock()
	w.replaced()
	w.ask("POST", "machines/alex/atlas/"+itoa(at.Run)+"/stop", M{}, nil)
	close(goes)
	<-done
	was.lines.mu.Lock() // (it has written it down by then)
	was.lines.mu.Unlock()
	w.replaced()
	if m := w.machineAt(at); m.State != "ended" {
		t.Errorf("it was ended, and is %s", m.State)
	}
}

func TestOneThatSleepsAlreadyIsNotCounted(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	l, at := f.aLine(w, oneLine)
	f.mu.Lock()
	for _, vm := range f.vms { // the answer to its pause was lost
		f.sets(vm, "paused")
	}
	f.mu.Unlock()
	w.s.lines.mu.Lock()
	l.last = l.last.Add(-dozeAfter)
	w.s.lines.mu.Unlock()
	w.s.tendsAway(time.Now())
	w.eventually("that is seen", func() bool { w.s.lines.mu.Lock(); defer w.s.lines.mu.Unlock(); return l.slept && !l.acts })
	if m := w.machineAt(at); m.State != "asleep" {
		t.Errorf("it is %s", m.State)
	}
}

func TestACheckAndAJobDoNotTakeEachOthersPlace(t *testing.T) {
	w := signedIn(t)
	f := services(t, w)
	w.connects("freestyle")
	for _, id := range []string{oneLine, oneLine + "0"} {
		l, _ := f.aLine(w, id)
		w.s.lines.mu.Lock()
		l.asleep, l.slept = true, true
		w.s.lines.mu.Unlock()
	}
	w.s.sources.mu.Lock()
	w.s.sources.trying["freestyle"] = true
	w.s.sources.mu.Unlock()
	if x := w.source("freestyle"); x.Room {
		t.Errorf("two sleep and it is being checked: another gets the last place: %+v", x)
	}
	w.s.sources.mu.Lock()
	delete(w.s.sources.trying, "freestyle")
	w.s.sources.mu.Unlock()
	if x := w.source("freestyle"); !x.Room {
		t.Errorf("two sleep, and there is room: %+v", x)
	}
	w.ask("POST", "sources/freestyle/check", M{}, nil)
	w.eventually("it is checked", func() bool { return !w.source("freestyle").Trying })
	if x := w.source("freestyle"); !x.Ready || len(x.Going) != 2 {
		t.Errorf("beside two that sleep: %s, %d", how(x.Checks), len(x.Going))
	}
}
