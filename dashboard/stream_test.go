package main

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"maps"
	"net"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// The stream of events, as an app's gateway holds it: one connection for hours, which has to say everything.

type said struct {
	name string
	at   time.Time
}

// listener is one open stream.
type listener struct {
	t    *testing.T
	head http.Header
	end  context.CancelFunc
	mu   sync.Mutex
	all  []said
	over bool
}

func (a *app) listen() *listener {
	a.t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	req, _ := http.NewRequestWithContext(ctx, "GET", a.web.URL+"/api/v1/events", nil)
	req.Header.Set("Authorization", "Bearer "+a.token)
	req.Header.Set("Accept-Encoding", "gzip, br")
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		cancel()
		a.t.Fatal(err)
	}
	if res.StatusCode != 200 {
		cancel()
		a.t.Fatalf("the stream was answered %d", res.StatusCode)
	}
	l := &listener{t: a.t, head: res.Header, end: cancel}
	a.t.Cleanup(cancel)
	go func() {
		defer res.Body.Close()
		lines := bufio.NewScanner(res.Body)
		for lines.Scan() {
			if name, is := strings.CutPrefix(lines.Text(), "data: "); is {
				l.mu.Lock()
				l.all = append(l.all, said{name, time.Now()})
				l.mu.Unlock()
			}
		}
		l.mu.Lock()
		l.over = true
		l.mu.Unlock()
	}()
	l.within(2*time.Second, time.Time{}, "build:"+build())
	return l
}

func (l *listener) since(from time.Time) (names []string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	for _, x := range l.all {
		if !x.at.Before(from) {
			names = append(names, x.name)
		}
	}
	return names
}

// within is how long after `from` a name came; the test fails if that is too long.
func (l *listener) within(most time.Duration, from time.Time, name string) time.Duration {
	l.t.Helper()
	for end := time.Now().Add(most + 2*time.Second); time.Now().Before(end); time.Sleep(time.Millisecond) {
		l.mu.Lock()
		at := slices.IndexFunc(l.all, func(x said) bool { return !x.at.Before(from) && x.name == name })
		var took time.Duration
		if at >= 0 && !from.IsZero() {
			took = l.all[at].at.Sub(from)
		}
		l.mu.Unlock()
		if at >= 0 {
			if took > most {
				l.t.Errorf("%s came after %s", name, took)
			}
			return took
		}
	}
	l.t.Errorf("%s did not come: %q", name, l.since(from))
	return 0
}

func (l *listener) ends(most time.Duration, why string) {
	l.t.Helper()
	from := time.Now()
	for time.Since(from) < most+3*time.Second {
		l.mu.Lock()
		over := l.over
		l.mu.Unlock()
		if over {
			if took := time.Since(from); took > most {
				l.t.Errorf("%s: the stream ended after %s", why, took)
			}
			return
		}
		time.Sleep(time.Millisecond)
	}
	l.t.Errorf("%s: the stream goes on", why)
}

// covers says whether a name stands for what a path answers: nameList, as code.
func covers(name, path string) bool {
	path, _, _ = strings.Cut(path, "?")
	kind, what, _ := strings.Cut(name, ":")
	is := func(all ...string) bool { return slices.Contains(all, path) }
	repo := what
	if at := strings.LastIndex(what, "/"); kind == "run" || kind == "live" {
		repo = what[:max(at, 0)]
	}
	switch kind {
	case "all":
		return true
	case "pull":
		page := "pulls/" + strings.Replace(what, "#", "/", 1)
		return is("home", "pulls", "pulls/past", page, page+"/files", page+"/iphone")
	case "run":
		return is("home", "runs", "tests", "metrics", "standards", "runs/"+what) || strings.HasPrefix(path, "tests/"+repo)
	case "live":
		return is("runs/" + what + "/live")
	case "repo":
		return is("home", "repos", "runs", "tests", "standards") || strings.HasPrefix(path, "tests/"+repo)
	case "iphone":
		return is("home", "iphone") || strings.HasPrefix(path, "pulls/") && strings.HasSuffix(path, "/iphone")
	case "github":
		return is("home", "settings/hooks")
	case "notice":
		return is("notices")
	case "log":
		return is("audit")
	case "settings", "standards":
		return is(kind)
	case "first":
		return is("home")
	}
	return false
}

// mirror is a client that reads something again only when a name says so.
type mirror struct {
	*app
	l    *listener
	mu   sync.Mutex
	kept map[string]string
	read int // of the names that came
}

func (m *mirror) fetch(path string) string {
	status, _, text := m.send("GET", path, nil, "", nil)
	if status != 200 {
		return fmt.Sprintf("%d", status)
	}
	if strings.HasPrefix(path, "metrics") { // it is measured up to the minute of the answer
		var v map[string]any
		_ = json.Unmarshal([]byte(text), &v)
		delete(v, "until")
		for _, k := range []string{"now", "before"} { // the last seven days, by the clock
			if week, is := v[k].(map[string]any); is {
				delete(week, "start")
			}
		}
		out, _ := json.Marshal(v)
		return string(out)
	}
	return text
}

func (m *mirror) follow(ctx context.Context) {
	for ctx.Err() == nil {
		m.l.mu.Lock()
		names := []string{}
		for _, x := range m.l.all[min(m.read, len(m.l.all)):] {
			names = append(names, x.name)
		}
		m.l.mu.Unlock()
		for path := range m.paths() {
			if slices.ContainsFunc(names, func(n string) bool { return covers(n, path) }) {
				text := m.fetch(path)
				m.mu.Lock()
				m.kept[path] = text
				m.mu.Unlock()
			}
		}
		m.mu.Lock()
		m.read += len(names)
		m.mu.Unlock()
		time.Sleep(5 * time.Millisecond)
	}
}

func (m *mirror) paths() map[string]string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return maps.Clone(m.kept)
}

// same waits until the names have stopped, and says which answers are not what the client has of them.
func (m *mirror) same(step string) {
	m.t.Helper()
	wrong := ""
	for range 60 { // (GitHub is read behind some steps, and a name may come twice)
		time.Sleep(100 * time.Millisecond)
		wrong = ""
		for path, had := range m.paths() {
			if now := m.fetch(path); now != had {
				m.mu.Lock()
				had = m.kept[path] // (it may have been read again meanwhile)
				m.mu.Unlock()
				if now != had {
					at := 0
					for at < min(len(had), len(now)) && had[at] == now[at] {
						at++
					}
					at = max(0, at-150)
					wrong = fmt.Sprintf("%s\n has …%.400s\n not …%.400s", path, had[min(at, len(had)):], now[min(at, len(now)):])
				}
			}
		}
		if wrong == "" {
			return
		}
	}
	m.t.Fatalf("after %s the client does not know of a change: %s\nthe last names: %q", step, wrong, m.l.since(time.Now().Add(-8*time.Second)))
}

// jobToken lets a run of alex/atlas send its tests.
func (w *world) jobToken(run int64) string {
	w.t.Helper()
	word := fakegithub.Sign(M{"iss": w.s.gh.api + "/_services/token", "aud": "standards-dashboard", "exp": time.Now().Add(time.Hour).Unix(), "repository": "alex/atlas",
		"run_id": itoa(run), "job_workflow_ref": "alex/standards/.github/workflows/standards.yml@refs/tags/v2"})
	var got struct{ Token string }
	if code, text := letterOf(w.t, w, "/hooks/run", word, nil); code != 200 || json.Unmarshal([]byte(text), &got) != nil {
		w.t.Fatalf("%d %s", code, text)
	}
	return got.Token
}

// letter is one of a job's.
func (w *world) letter(token string, body M) {
	w.t.Helper()
	if code, text := letterOf(w.t, w, "/hooks/progress", token, body); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
}

func (w *world) tests(token string, run int64, ended bool, tests ...[]any) {
	w.t.Helper()
	w.letter(token, M{"repository": "alex/atlas", "run_id": run, "job": "unit", "suite": "unit", "tests": tests, "ended": ended})
}

func ciRun(id int64, attempt int, status string, conclusion any, more M) M {
	run := M{"id": id, "run_attempt": attempt, "path": ".github/workflows/ci.yml", "display_title": "Roads have names", "head_branch": "main", "head_sha": strings.Repeat("0", 38) + "bb",
		"event": "push", "status": status, "conclusion": conclusion, "created_at": time.Now().UTC().Truncate(time.Second), "run_started_at": time.Now().UTC().Truncate(time.Second), "updated_at": time.Now().UTC().Truncate(time.Second)}
	maps.Copy(run, more)
	return M{"action": status, "workflow_run": run}
}

// Nothing the API answers changes without a name: a client that reads again only what is named always has what
// a client has that reads everything. Whatever is new in the API or in what changes it belongs in here.
func TestAClientThatReadsOnlyWhatIsNamedMissesNothing(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := w.letIn()
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	go w.s.watch.run(ctx) // as it lives: webhooks, looks and rounds side by side
	w.s.looks = 300 * time.Millisecond
	go w.s.follow(ctx)
	going := w.fake.Going
	m := &mirror{app: a, l: a.listen(), kept: map[string]string{}}
	for _, p := range []string{"home", "repos", "pulls", "pulls/past?most=100", "runs?most=400", "tests?most=5000", "standards", "settings", "settings/hooks", "audit", "notices",
		"metrics?days=7", "metrics?repo=alex/atlas&days=30", "pulls/alex/atlas/212", "pulls/alex/atlas/212/files", "pulls/alex/atlas/213", "pulls/alex/harbor/41", "iphone", "pulls/alex/harbor/41/iphone", "pulls/alex/atlas/300",
		"runs/alex/atlas/" + itoa(going), "runs/alex/atlas/" + itoa(going) + "/live", "runs/alex/atlas/99001", "runs/alex/atlas/99002",
		"tests/alex/atlas?test=unit::import::keeps_the_order"} {
		m.kept[p] = m.fetch(p)
	}
	go m.follow(ctx)
	m.same("the first round")

	number := func(n int, change M) M {
		return M{"action": "edited", "pull_request": w.payload("alex/atlas", n, change)}
	}
	token := w.jobToken(going)
	var hands string
	steps := []struct {
		what string
		do   func()
	}{
		{"a title was edited", func() {
			w.fake.Set(func() { w.fake.Pull("alex/atlas", 212)["title"] = "Rows on every core" })
			w.webhook("pull_request", number(212, nil))
		}},
		{"a description was edited, and nothing else", func() {
			w.fake.Set(func() { w.fake.Pull("alex/atlas", 212)["body_html"] = "<p>Other words.</p>" })
			w.webhook("pull_request", number(212, M{"updated_at": time.Now().UTC()}))
		}},
		{"a comment", func() {
			w.fake.Set(func() { w.fake.Say("alex/atlas", 212, "And now?") })
			w.webhook("issue_comment", M{"action": "created", "issue": M{"number": 212, "pull_request": M{}}})
		}},
		{"a new pull request", func() {
			w.fake.Set(func() {
				p := maps.Clone(w.fake.Pull("alex/atlas", 213))
				p["number"], p["title"], p["created_at"], p["updated_at"] = 300, "The newest", time.Now().UTC(), time.Now().UTC()
				w.fake.Add("alex/atlas", p)
			})
			w.webhook("pull_request", M{"action": "opened", "pull_request": w.payload("alex/atlas", 300, nil)})
		}},
		{"a check", func() {
			w.webhook("check_run", M{"action": "created", "check_run": M{"id": 990500, "name": "ci / unit", "status": "in_progress", "head_sha": w.known("alex/harbor#41").Commit}, "repository": M{"full_name": "alex/harbor"}})
		}},
		{"an agent's review", func() {
			w.webhook("status", M{"sha": w.known("alex/atlas#212").Commit, "context": reviewContext, "state": "success"})
		}},
		{"a run begins", func() { w.webhook("workflow_run", ciRun(99001, 1, "queued", nil, nil)) }},
		{"a run of a pull request begins", func() {
			w.webhook("workflow_run", ciRun(99002, 1, "queued", nil, M{"event": "pull_request", "head_branch": "faster-import", "head_sha": w.known("alex/atlas#212").Commit}))
		}},
		{"its job begins", func() {
			w.webhook("workflow_job", M{"action": "in_progress", "workflow_job": M{"id": 1, "run_id": 99002, "name": "ci / unit", "status": "in_progress", "created_at": time.Now().UTC(), "started_at": time.Now().UTC(), "runner_name": "x"}})
		}},
		{"its job ends", func() {
			w.webhook("workflow_job", M{"action": "completed", "workflow_job": M{"id": 1, "run_id": 99002, "name": "ci / unit", "status": "completed", "conclusion": "success", "created_at": time.Now().UTC(), "started_at": time.Now().UTC(), "completed_at": time.Now().UTC(), "runner_name": "x"}})
		}},
		{"a job ends, and no webhook says so", func() {
			w.fake.Set(func() {
				w.fake.Job(going, M{"name": "ci / unsaid", "status": "completed", "conclusion": "success", "created_at": time.Now().UTC(), "started_at": time.Now().UTC(), "completed_at": time.Now().UTC(), "runner_name": "x"})
			})
		}},
		{"a run ends", func() { w.webhook("workflow_run", ciRun(99001, 1, "completed", "success", nil)) }},
		{"tests end", func() { w.tests(token, going, false, []any{"a", "passed", 0.1}, []any{"b", "failed", 2}) }},
		{"another test a moment later", func() { w.tests(token, going, false, []any{"c", "passed", 0.1}) }},
		{"the job of the tests ends", func() { w.tests(token, going, true) }},
		{"main is pushed to", func() { w.webhook("push", M{"ref": "refs/heads/main"}) }},
		{"a release is out", func() {
			w.fake.Set(func() { w.fake.Released("alex/atlas", "v1.5.0") })
			w.webhook("release", M{"action": "published"})
		}},
		{"the tag every repository follows is moved elsewhere", func() {
			w.fake.Set(func() { w.fake.Channel = strings.Repeat("0", 40) })
			w.webhook("push", M{"ref": "refs/tags/v2", "repository": M{"full_name": "alex/standards"}})
		}},
		{"a pull request is closed on GitHub", func() {
			w.fake.Set(func() {
				p := w.fake.Pull("alex/atlas", 300)
				p["state"], p["closed_at"], p["updated_at"] = "closed", time.Now().UTC(), time.Now().UTC()
			})
			w.webhook("pull_request", M{"action": "closed", "pull_request": w.payload("alex/atlas", 300, nil)})
		}},
		{"one that waits for standards is closed, and no webhook says so", func() {
			w.fake.Set(func() { w.fake.Pull("alex/atlas", 211)["state"] = "closed" })
			w.s.watch.poke("alex/atlas" + keyLook)
		}},
		{"one is closed here", func() { a.gets(200, "POST", "pulls/alex/atlas/213/close", nil, "closed") }},
		{"and reopened", func() { a.gets(200, "POST", "pulls/alex/atlas/213/reopen", nil, "open") }},
		{"a run is cancelled here", func() { a.gets(200, "POST", "runs/alex/atlas/"+itoa(going)+"/cancel", nil, "stopping") }},
		{"a merge", func() { a.gets(200, "POST", "pulls/alex/harbor/41/merge", nil, "merged") }},
		{"one suite is started", func() { a.gets(200, "POST", "repos/alex/atlas/suite", M{"suite": "unit"}, "true") }},
		{"a release is asked for", func() { a.gets(200, "POST", "repos/alex/atlas/release", M{"kind": "minor"}, "true") }},
		{"a release is withdrawn", func() { a.gets(200, "POST", "repos/alex/atlas/withdraw", M{"tag": "v1.5.0"}, "true") }},
		{"a test is quarantined", func() {
			a.gets(200, "POST", "tests/alex/atlas", M{"test": "unit::import::keeps_the_order", "held": true}, "true")
			hands = w.fake.Variable("alex/atlas", holdVariable)
		}},
		{"every test is let out", func() { a.gets(200, "POST", "tests", M{}, "true") }},
		{"standards is moved here", func() {
			var s Standing
			w.ask("GET", "standards", nil, &s)
			a.gets(200, "POST", "standards/channel", M{"commit": s.Channel.Past[1].SHA}, s.Channel.Past[1].SHA)
		}},
		{"an app is signed", func() {
			w.board(func(b M) {
				appOf(b, 0)["making"] = M{"version": "1.4.0", "step": 9, "of": 26, "word": "signing", "at": time.Now().UnixMilli()}
			})
		}},
		{"its icon comes", func() { w.icon("harbor") }},
		{"what changed it is merged", func() {
			w.fake.Set(func() { w.fake.App["alex/lantern"] = []M{{"sha": "one"}} })
			w.webhook("push", M{"ref": "refs/heads/main", "repository": M{"full_name": "alex/lantern"}})
		}},
		{"an app is quiet", func() { a.gets(200, "POST", "iphone/lantern/pushes", M{"on": false}, `"pushes":false`) }},
		{"a pull request is wanted on the iPhone", func() {
			w.board(nil)
			a.gets(200, "POST", "iphone/harbor/try", M{"pull": 41}, "harbor")
		}},
		{"a setting", func() {
			var p Prefs
			w.ask("GET", "settings", nil, &p)
			p.Notify.Minute++
			a.gets(200, "PUT", "settings", p, "")
		}},
		{"merge anyway is turned on", func() { w.must(200, "PUT", "/auth/merge-anyway", M{"on": true}, "true") }},
		{"and the reconciler has done it", func() { w.through("[1]") }},
		{"an app is let in", func() { w.letIn() }},
		{"what no webhook said", func() {
			w.fake.Set(func() {
				p := w.fake.Pull("alex/atlas", 212)
				p["title"], p["updated_at"] = "Said by nobody", time.Now().UTC().Add(time.Minute)
			})
			w.s.watch.poke("alex/atlas" + keyLook)
		}},
		{"a repository is gone, and a whole round", func() { w.fake.Set(func() { w.fake.Leave("alex/recipes") }); w.s.watch.poke("*") }},
	}
	for _, s := range steps {
		s.do()
		m.same(s.what)
	}
	if hands == "" {
		t.Error("nothing was quarantined")
	}
	// A quiet dashboard is quiet: a whole round in which nothing changed names nothing.
	time.Sleep(behindBy + 500*time.Millisecond) // (what the last step told twice)
	from := time.Now()
	w.s.watch.everything(ctx)
	time.Sleep(200 * time.Millisecond)
	for _, n := range m.l.since(from) {
		if n != "github" && n != "here" {
			t.Errorf("nothing changed, and %s was told", n)
		}
	}
}

func TestANameComesWithinAFifthOfASecond(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := w.letIn()
	l := a.listen()
	token := w.jobToken(99001)
	const most = 200 * time.Millisecond
	run := func(status string, conclusion any) {
		w.webhook("workflow_run", ciRun(99001, 1, status, conclusion, nil))
	}
	job := func(status string) {
		w.webhook("workflow_job", M{"action": status, "workflow_job": M{"id": 5, "run_id": 99001, "name": "ci / unit", "status": status}})
	}
	for _, x := range []struct {
		what, name string
		do         func()
	}{
		{"a pull request", "pull:alex/atlas#212", func() {
			w.webhook("pull_request", M{"action": "edited", "pull_request": w.payload("alex/atlas", 212, M{"title": "Another"})})
		}},
		{"a review", "pull:alex/atlas#212", func() { w.webhook("pull_request_review", M{"action": "submitted", "pull_request": M{"number": 212}}) }},
		{"a run", "run:alex/atlas/99001", func() { run("queued", nil) }},
		{"a job that waits", "run:alex/atlas/99001", func() { job("queued") }},
		{"a job that begins", "run:alex/atlas/99001", func() { job("in_progress") }},
		{"a test", "live:alex/atlas/99001", func() { w.tests(token, 99001, false, []any{"a", "passed", 0.1}) }},
		{"the next test at once", "live:alex/atlas/99001", func() { w.tests(token, 99001, false, []any{"b", "failed", 0.1}) }},
		{"a job that ends", "run:alex/atlas/99001", func() { job("completed") }},
		{"a run that fails, whose record is not read yet", "run:alex/atlas/99001", func() { run("completed", "failure") }},
		{"a notice", "notice", func() { p := w.known("alex/harbor#41"); w.s.notify.ready(&p) }},
	} {
		time.Sleep(120 * time.Millisecond) // (so that it is not the one before that is heard)
		from := time.Now()
		x.do()
		t.Logf("%s: %s", x.what, l.within(most, from, x.name))
	}
}

func TestABurstIsJoined(t *testing.T) {
	w := signedIn(t)
	l := w.letIn().listen()
	from := time.Now()
	for i := range 40 {
		w.s.hub.tell("live:alex/atlas/7", fmt.Sprintf("run:alex/atlas/%d", i%3))
	}
	l.within(120*time.Millisecond, from, "run:alex/atlas/2")
	time.Sleep(150 * time.Millisecond)
	if got := l.since(from); !slices.Equal(got, []string{"live:alex/atlas/7", "run:alex/atlas/0", "run:alex/atlas/1", "run:alex/atlas/2"}) {
		t.Errorf("80 names in a burst came as %q", got)
	}
	from = time.Now()
	for i := range most + 50 {
		w.s.hub.tell(fmt.Sprintf("run:alex/atlas/%d", i))
	}
	l.within(120*time.Millisecond, from, "all")
	time.Sleep(100 * time.Millisecond)
	if got := l.since(from); !slices.Equal(got, []string{"all"}) {
		t.Errorf("far too many names came as %d, not as one that says everything", len(got))
	}
}

// What stands between (Cloudflare, a reverse proxy) must neither hold the stream back nor end it.
func TestNothingBetweenMayHoldTheStreamBack(t *testing.T) {
	w := signedIn(t)
	w.s.hub.beat = 30 * time.Millisecond
	l := w.letIn().listen()
	if got := l.head.Get("Cache-Control"); got != "no-cache, no-transform" {
		t.Errorf("Cache-Control is %q", got)
	}
	if l.head.Get("Content-Encoding") != "" || l.head.Get("Content-Length") != "" || !strings.HasPrefix(l.head.Get("Content-Type"), "text/event-stream") || l.head.Get("X-Accel-Buffering") != "no" {
		t.Errorf("the stream's head is %v", l.head)
	}
	time.Sleep(200 * time.Millisecond)
	if n := len(l.since(time.Time{})); n < 4 {
		t.Errorf("a quiet stream said only %d things", n)
	}
	if beat := newHub().beat; beat > 30*time.Second {
		t.Errorf("it is silent for %s: Cloudflare ends a stream after 100 s", beat)
	}
}

// A gateway: a program no browser comes back to, with one token and one stream for months.
func TestAGatewayIsLetInAndStaysIn(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := &app{world: w}
	a.gets(409, "POST", "pair", PairIn{Verifier: secret}, "not_yet")
	w.must(200, "POST", "/auth/pair", PairAsk{Name: "The gateway", Challenge: hashed(secret), Yes: true}, "")
	var in Paired
	if status, _, text := a.send("POST", "pair", PairIn{Verifier: secret}, "", &in); status != 200 {
		t.Fatalf("%d %s", status, text)
	}
	a.token = in.Token
	w.s.hub.beat = 20 * time.Millisecond
	// It was let in long ago and has asked for nothing since: it only listens.
	age := func(by time.Duration) {
		t.Helper()
		if err := w.s.store.Change(func(v *Settings) error {
			for i := range v.Devices {
				v.Devices[i].Seen = time.Now().Add(-by)
			}
			return nil
		}); err != nil {
			t.Fatal(err)
		}
	}
	l := a.listen()
	for range 3 {
		age(deviceLife - time.Hour)
		time.Sleep(100 * time.Millisecond)
		v, _ := w.s.store.Settings()
		if since := time.Since(v.Devices[0].Seen); since > time.Hour {
			t.Fatalf("while it listens it was last seen %s ago", since)
		}
	}
	from := time.Now()
	w.s.hub.tell("run:alex/atlas/7")
	l.within(150*time.Millisecond, from, "run:alex/atlas/7")
	a.gets(200, "GET", "home", nil, "needs")

	// Removed, it hears nothing more, not even what happens in the same moment. Others go on.
	w.s.hub.beat = time.Hour
	b := w.letIn()
	other := b.listen()
	l = a.listen()
	from = time.Now()
	w.must(200, "DELETE", "/auth/devices/"+in.ID, nil, "")
	w.s.hub.tell("run:alex/atlas/8")
	l.ends(100*time.Millisecond, "a removed app")
	if got := l.since(from); slices.Contains(got, "run:alex/atlas/8") {
		t.Errorf("after it was removed it heard %q", got)
	}
	other.within(150*time.Millisecond, from, "run:alex/atlas/8")
	other.within(150*time.Millisecond, from, "devices")
	a.gets(401, "GET", "events", nil, "signed_out")
	// One that signs itself out.
	b.gets(200, "DELETE", "device", nil, "true")
	other.ends(100*time.Millisecond, "an app that left")
}

// slowly is a client that takes nothing for a while.
func TestAClientThatDoesNotKeepUpHoldsNobodyBack(t *testing.T) {
	w := signedIn(t)
	a := w.letIn()
	c, err := net.Dial("tcp", strings.TrimPrefix(w.web.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	fmt.Fprintf(c, "GET /api/v1/events HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\n\r\n", a.token)
	l := a.listen()
	from := time.Now()
	for i := range 20000 {
		w.s.hub.tell(fmt.Sprintf("run:alex/atlas/%d", i))
	}
	if took := time.Since(from); took > 5*time.Second {
		t.Errorf("telling took %s", took)
	}
	from = time.Now()
	w.s.hub.tell("notice")
	time.Sleep(200 * time.Millisecond)
	if got := l.since(from); !slices.Contains(got, "notice") && !slices.Contains(got, "all") {
		t.Errorf("the other one heard %q", got)
	}
}

func TestTheProgramEndsAtOnceThoughSomebodyListens(t *testing.T) {
	w := signedIn(t)
	server := httptest.NewUnstartedServer(w.s.routes())
	server.Config.RegisterOnShutdown(w.s.hub.close)
	server.Start()
	defer server.Close()
	w.web = server
	l := w.letIn().listen()
	from := time.Now()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	if err := server.Config.Shutdown(ctx); err != nil || time.Since(from) > time.Second {
		t.Errorf("it took %s: %v", time.Since(from), err)
	}
	l.ends(100*time.Millisecond, "a program that ended")
}

// GitHub's answers can be behind its webhooks: a job is shown as the later of the two has it.
func TestAJobIsAsFarAsTheWebhookSaid(t *testing.T) {
	w := signedIn(t)
	w.connected()
	id := w.fake.Going
	read := func() map[string]string {
		jobs, err := w.s.watch.jobs(context.Background(), "alex/atlas", id)
		if err != nil {
			t.Fatal(err)
		}
		out := map[string]string{}
		for _, j := range jobs {
			out[j.Name] = j.State
		}
		return out
	}
	now := time.Now().UTC()
	job := func(id_ int64, name, status string, conclusion any) {
		w.webhook("workflow_job", M{"action": status, "workflow_job": M{"id": id_, "run_id": id, "run_attempt": 1, "name": name, "status": status, "conclusion": conclusion, "created_at": now, "started_at": now, "completed_at": now, "runner_name": "x"}})
	}
	job(1, "ci / new", "in_progress", nil)
	if got := read()["ci / new"]; got != "running" {
		t.Errorf("a job GitHub does not list yet is %q", got)
	}
	job(1, "ci / new", "completed", "success")
	job(1, "ci / new", "in_progress", nil) // out of order
	if got := read()["ci / new"]; got != "passed" {
		t.Errorf("it ended, and is %q", got)
	}
	var listed M
	w.fake.Set(func() {
		w.fake.Job(id, M{"name": "ci / behind", "status": "in_progress", "conclusion": nil, "created_at": now, "started_at": now, "runner_name": "x"})
		listed = w.fake.LastJob(id)
	})
	job(listed["id"].(int64), "ci / behind", "completed", "failure")
	if got := read()["ci / behind"]; got != "failed" {
		t.Errorf("GitHub's answer is behind, and it is shown as %q", got)
	}
}

// GitHub sends no webhook for everything a run shows: one may be lost, and none says that a job has written down
// what it did. So a run that goes on is looked at, for as long as somebody listens.
func TestWhatNoWebhookSaysOfARunIsNamedToo(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.s.looks = 50 * time.Millisecond
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	go w.s.follow(ctx)
	id := w.fake.Going
	name := "run:alex/atlas/" + itoa(id)
	l := w.letIn().listen()
	time.Sleep(400 * time.Millisecond) // (the first look)
	from := time.Now()
	time.Sleep(300 * time.Millisecond)
	if got := l.since(from); len(got) > 0 {
		t.Errorf("nothing happened, and %q was told", got)
	}
	now := time.Now().UTC()
	from = time.Now()
	w.fake.Set(func() {
		w.fake.Job(id, M{"name": "ci / unsaid", "status": "in_progress", "conclusion": nil, "created_at": now, "started_at": now, "runner_name": "x"})
	})
	l.within(time.Second, from, name)
	time.Sleep(200 * time.Millisecond)
	from = time.Now()
	w.fake.Set(func() {
		j := w.fake.LastJob(id)
		j["status"], j["conclusion"], j["completed_at"] = "completed", "success", now
	})
	l.within(time.Second, from, name)

	// With nobody there GitHub is not asked.
	l.end()
	time.Sleep(200 * time.Millisecond)
	before := w.asked()
	time.Sleep(300 * time.Millisecond)
	if n := w.asked() - before; n > 0 {
		t.Errorf("nobody listens, and GitHub was asked %d times", n)
	}
}

// What a job does before its first test is told as it happens, like its tests.
func TestAJobsStepsAreTold(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := w.letIn()
	l := a.listen()
	token := w.jobToken(99001)
	send := func(more M) time.Time {
		t.Helper()
		time.Sleep(120 * time.Millisecond)
		from := time.Now()
		body := M{"repository": "alex/atlas", "run_id": 99001, "job": "unit", "suite": "unit", "tests": []any{}, "ended": false}
		maps.Copy(body, more)
		w.letter(token, body)
		l.within(200*time.Millisecond, from, "live:alex/atlas/99001")
		return from
	}
	read := func() Tests {
		t.Helper()
		var all []Tests
		if status, _, text := a.send("GET", "runs/alex/atlas/99001/live", nil, "", &all); status != 200 || len(all) != 1 {
			t.Fatalf("%d %s", status, text)
		}
		return all[0]
	}
	send(M{"doing": "Rust toolchain"})
	if got := read(); got.Doing != "Rust toolchain" || got.Steps == nil || len(got.Steps) != 0 {
		t.Errorf("a job that sets up its machine is told as %+v", got)
	}
	send(M{"doing": "crates", "steps": []any{[]any{"Rust toolchain", 12.5, true, 2}, "nonsense"}})
	if got := read(); got.Doing != "crates" || !slices.Equal(got.Steps, []Step{{Name: "Rust toolchain", Seconds: 12.5, OK: true, Tries: 2}}) {
		t.Errorf("the next step is told as %+v", got)
	}
	send(M{"ended": true, "doing": "crates", "steps": []any{[]any{"crates", 3, false, 3}}})
	if got := read(); got.Doing != "" || len(got.Steps) != 2 || got.Steps[1].OK {
		t.Errorf("a job that ended is told as %+v", got)
	}
	send(M{"doing": "Rust toolchain"}) // tried again: from nothing
	if got := read(); got.Doing != "Rust toolchain" || len(got.Steps) != 0 {
		t.Errorf("the second try begins as %+v", got)
	}
	send(M{}) // by a job of a standards from before there were steps
	if got := read(); got.Doing != "" {
		t.Errorf("a letter without a step left %q", got.Doing)
	}
}

// Only so many runs are remembered. The one that makes way changes too.
func TestARunThatIsForgottenIsNamed(t *testing.T) {
	w := signedIn(t)
	w.connected()
	l := w.letIn().listen()
	for i := range int64(keptRunsOf) {
		w.tests(w.jobToken(5000+i), 5000+i, false, []any{"a", "passed", 0.1})
	}
	time.Sleep(200 * time.Millisecond)
	from := time.Now()
	w.tests(w.jobToken(6000), 6000, false, []any{"a", "passed", 0.1})
	l.within(200*time.Millisecond, from, "live:alex/atlas/5000")
	l.within(200*time.Millisecond, from, "live:alex/atlas/6000")
}

// Settings says when each app was last there.
func TestAnAppThatWasThereAgainIsNamed(t *testing.T) {
	w := signedIn(t)
	a, b := w.letIn(), w.letIn()
	l := b.listen()
	if err := w.s.store.Change(func(v *Settings) error { v.Devices[0].Seen = time.Now().Add(-3 * time.Hour); return nil }); err != nil {
		t.Fatal(err)
	}
	time.Sleep(120 * time.Millisecond)
	from := time.Now()
	a.gets(200, "GET", "words", nil, "")
	l.within(200*time.Millisecond, from, "devices")
}

// The same fifth of a second when there is much of everything and all of it happens at once.
func TestANameIsNotLateInABusyHour(t *testing.T) {
	w := signedIn(t)
	w.connected()
	w.s.watch.state.mu.Lock()
	long := time.Now().UTC().Add(-48 * time.Hour)
	for r := range 30 {
		repo := fmt.Sprintf("alex/more-%d", r)
		w.s.watch.state.Repos[repo] = &Repo{Name: repo, Default: "main", Pushed: long, Issues: []Issue{}, Suites: []Suite{}}
		for i := range 400 {
			w.s.watch.state.Runs[repo] = append(w.s.watch.state.Runs[repo], Run{ID: int64(r*1000 + i), Repo: repo, State: "passed", Commit: fmt.Sprintf("%040d", i), Created: long, Ended: long.Add(time.Minute)})
			k := pullKey(repo, i+1)
			w.s.watch.state.Past[k] = &Pull{Repo: repo, Number: i + 1, Commit: fmt.Sprintf("%040d", i), Updated: long}
		}
	}
	w.s.watch.state.mu.Unlock()
	began := time.Now()
	w.s.watch.show()
	if took := time.Since(began); took > time.Second { // (nothing else is told meanwhile)
		t.Errorf("12,000 runs were told of in %s", took)
	}
	l := w.letIn().listen()
	time.Sleep(200 * time.Millisecond)
	token := w.jobToken(99001)
	worst := time.Duration(0)
	for i := range 40 { // a release of standards starts everything at once
		repo, id := fmt.Sprintf("alex/more-%d", i%30), int64(i%30*1000+399)
		go w.tests(token, 99001, false, []any{fmt.Sprint(i), "passed", 0.1})
		from := time.Now()
		w.webhook("workflow_job", M{"action": "in_progress", "workflow_job": M{"id": 7000 + i, "run_id": id, "name": "ci / unit", "status": "in_progress"}, "repository": M{"full_name": repo}})
		worst = max(worst, l.within(200*time.Millisecond, from, "run:"+runKey(repo, id)))
	}
	t.Logf("the latest came after %s", worst)
}

// An answer that nothing changed in is the same to the byte, also where many things have the same time.
func TestAnAnswerStaysInItsOrder(t *testing.T) {
	w := signedIn(t)
	w.connected()
	a := w.letIn()
	same := time.Now().UTC().Add(-time.Hour).Truncate(time.Second)
	w.s.watch.state.mu.Lock()
	id := int64(70000)
	for name, r := range w.s.watch.state.Repos {
		r.Pushed = same
		for i := range 12 {
			id++
			state, ended := "running", time.Time{}
			if i > 2 {
				state, ended = "passed", same.Add(time.Minute)
			}
			w.s.watch.state.Runs[name] = append(w.s.watch.state.Runs[name], Run{ID: id, Repo: name, State: state, Mode: "main", Created: same, Ended: ended})
		}
	}
	for k, p := range w.s.watch.state.Pulls {
		next := *p
		next.Updated = same
		w.s.watch.state.Pulls[k] = &next
	}
	w.s.watch.state.mu.Unlock()
	for _, path := range []string{"home", "repos", "pulls", "pulls/past", "runs?most=5000", "tests?most=2000", "tests?most=2000&order=slow"} {
		_, _, first := a.send("GET", path, nil, "", nil)
		for range 12 {
			w.s.tested.Lock()
			clear(w.s.indexes)
			w.s.tested.Unlock()
			if _, _, again := a.send("GET", path, nil, "", nil); again != first {
				t.Errorf("%s is in another order the next time", path)
				break
			}
		}
	}
}
