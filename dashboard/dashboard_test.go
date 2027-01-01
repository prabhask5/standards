package main

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"io"
	"net/http"
	"net/http/cookiejar"
	"net/http/httptest"
	"net/url"
	"os"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

type world struct {
	t    *testing.T
	fake *fakegithub.GitHub
	s    *Server
	web  *httptest.Server
	c    *http.Client

	answers   *atomic.Pointer[http.Handler]
	serviceAt func(name, key string) service // where the services other than GitHub are
	jobs      int                            // of CI that waited (waiting_test.go)
}

func (w *world) serves() {
	h := w.s.routes()
	w.answers.Store(&h)
}

// replaced puts the next version of the program in the place of this one, as a deployment does: over the same data,
// and with a moment in which a proxy says that nobody is there.
func (w *world) replaced() {
	w.t.Helper()
	nobody := http.Handler(http.NotFoundHandler())
	w.answers.Store(&nobody)
	w.s.lines.outputs()
	was := w.s
	next, err := newServer(was.store.dir, was.address, was.gh.api, "FAKE", "")
	if err != nil {
		w.t.Fatal(err)
	}
	if !next.watch.everything(context.Background()) {
		w.t.Fatal("the fake could not be read")
	}
	time.Sleep(300 * time.Millisecond)
	if w.serviceAt != nil {
		next.sources.open = w.serviceAt
	}
	w.s = next
	w.serves()
}

// folder is one for a dashboard's data. What the dashboard still writes as the test ends is waited for.
func folder(t *testing.T) string {
	dir := must(os.MkdirTemp("", "dashboard"))
	t.Cleanup(func() {
		for range 50 {
			if os.RemoveAll(dir) == nil {
				return
			}
			time.Sleep(20 * time.Millisecond)
		}
		t.Errorf("%s is still written to", dir)
	})
	return dir
}

// start is a dashboard that has read the fake once, with nobody signed in.
func start(t *testing.T) *world {
	t.Helper()
	fake := fakegithub.New(time.Now())
	api := httptest.NewServer(fake)
	t.Cleanup(api.Close)
	s, err := newServer(folder(t), "https://ci.example.com", api.URL, "FAKE", "")
	if err != nil {
		t.Fatal(err)
	}
	if err := s.first(); err != nil {
		t.Fatal(err)
	}
	if !s.watch.everything(context.Background()) {
		t.Fatal("the fake could not be read")
	}
	answers := &atomic.Pointer[http.Handler]{}
	web := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { (*answers.Load()).ServeHTTP(w, r) }))
	t.Cleanup(web.Close)
	jar, _ := cookiejar.New(nil)
	w := &world{t: t, fake: fake, s: s, web: web, c: &http.Client{Jar: jar}, answers: answers}
	w.serves()
	w.shelf(nil)
	return w
}

// repo is one repository as the API has it.
func (w *world) repo(name string) Repo {
	w.t.Helper()
	var all []Repo
	w.ask("GET", "repos", nil, &all)
	return all[slices.IndexFunc(all, func(r Repo) bool { return r.Name == name })]
}

func signedIn(t *testing.T) *world {
	w := start(t)
	v, _ := w.s.store.Settings()
	if status, body := w.ask("PUT", "passcode", map[string]string{"key": v.SetupKey, "passcode": "482615"}, nil); status != 200 {
		t.Fatalf("setting the passcode: %d %s", status, body)
	}
	return w
}

// address is a path under /api/v1, unless it says where it is.
func address(path string) string {
	if strings.HasPrefix(path, "/") {
		return path
	}
	return "/api/v1/" + path
}

func (w *world) ask(method, path string, body, into any) (int, string) {
	w.t.Helper()
	var in io.Reader
	if body != nil {
		data, _ := json.Marshal(body)
		in = bytes.NewReader(data)
	}
	req, _ := http.NewRequest(method, w.web.URL+address(path), in)
	req.Header.Set("Origin", w.web.URL) // as a browser does
	res, err := w.c.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	if into != nil {
		if err := json.Unmarshal(data, into); err != nil {
			w.t.Fatalf("%s %s: %d %s", method, path, res.StatusCode, data)
		}
	}
	return res.StatusCode, string(data)
}

func (w *world) must(status int, method, path string, body any, says string) {
	w.t.Helper()
	if got, text := w.ask(method, path, body, nil); got != status || !strings.Contains(text, says) {
		w.t.Errorf("%s %s answered %d %s, not %d with %q", method, path, got, text, status, says)
	}
}

func TestNothingIsShownToAStranger(t *testing.T) {
	w := start(t)
	for _, path := range []string{"home", "pulls", "runs", "tests", "metrics", "repos", "standards", "settings", "audit", "live", "words", "notices", "github", "devices", "tokens", "passkeys", "pulls/alex/atlas/212", "runs/alex/atlas/1"} {
		w.must(401, "GET", path, nil, "Sign in first")
	}
	w.must(401, "POST", "pulls/alex/harbor/41/merge", nil, "Sign in first")
	if len(w.fake.Calls) > 0 {
		t.Errorf("a stranger changed something: %v", w.fake.Calls)
	}
	for path, want := range map[string]string{"/health": "ok\n", "/health/live": "ok\n"} {
		res, err := http.Get(w.web.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		body, _ := io.ReadAll(res.Body)
		_ = res.Body.Close()
		if res.StatusCode != 200 || string(body) != want {
			t.Errorf("%s answered %d %q", path, res.StatusCode, body)
		}
	}
}

func mustURL(s string) *url.URL { u, _ := url.Parse(s); return u }

func TestAnotherSiteCannotPressAButton(t *testing.T) {
	w := signedIn(t)
	for _, header := range []map[string]string{{"Origin": "https://evil.example.com"}, {"Sec-Fetch-Site": "cross-site"}, {}} {
		req, _ := http.NewRequest("POST", w.web.URL+"/api/v1/pulls/alex/harbor/41/merge", nil)
		for k, v := range header {
			req.Header.Set(k, v)
		}
		res, err := w.c.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		_ = res.Body.Close()
		if res.StatusCode != 403 || w.fake.Did("PUT repos/alex/harbor/pulls/41/merge") {
			t.Errorf("%v was answered %d", header, res.StatusCode)
		}
	}
}

func TestHomeSaysWhatNeedsTheOwner(t *testing.T) {
	w := signedIn(t)
	var home struct {
		Needs []Need `json:"needs"`
		Going []Run  `json:"going"`
		Repos []Repo `json:"repos"`
	}
	w.ask("GET", "home", nil, &home)
	has := func(kind, link string) bool {
		return slices.ContainsFunc(home.Needs, func(n Need) bool { return n.Kind == kind && strings.HasPrefix(n.Link, link) })
	}
	for kind, link := range map[string]string{"merge": "/pulls/alex/harbor/41", "standards": "/pulls/alex/atlas/211", "red": "/runs/alex/lantern/"} {
		if !has(kind, link) {
			t.Errorf("%s %s is not among what needs the owner: %+v", kind, link, home.Needs)
		}
	}
	for _, n := range home.Needs {
		if n.Pull != nil && (n.Pull.Number == 212 || n.Pull.Number == 213) {
			t.Errorf("#%d is the agent's, not the owner's", n.Pull.Number)
		}
	}
	if len(home.Going) != 1 || home.Going[0].Pull != 213 {
		t.Errorf("running: %+v", home.Going)
	}
	for _, r := range home.Repos {
		if want := map[string]string{"alex/recipes": "none"}[r.Name]; want != "" && r.Pipeline != want || want == "" && r.Pipeline != "standards" {
			t.Errorf("%s is on %q", r.Name, r.Pipeline)
		}
	}
	if w.s.watch.standard != "alex/standards" {
		t.Errorf("the standards repository was taken to be %q", w.s.watch.standard)
	}
}

func TestTheFirstReadingSaysHowFarItIs(t *testing.T) {
	w := signedIn(t)
	type home struct {
		First *struct{ Repos []ReadRepo } `json:"first"`
	}
	was := func() *struct{ Repos []ReadRepo } {
		var h home
		if status, body := w.ask("GET", "home", nil, &h); status != 200 {
			t.Fatalf("home: %d %s", status, body)
		}
		return h.First
	}
	if first := was(); first != nil {
		t.Errorf("all is read, and home still says %+v", first)
	}
	w.s.watch.begin([]string{"alex/atlas"}) // a later round is not told of
	if first := was(); first != nil {
		t.Errorf("a later round is shown as the first: %+v", first)
	}
	w.s.watch.state.Synced = time.Time{}
	w.s.watch.begin([]string{"alex/atlas", "alex/lantern"})
	w.s.watch.passed(0)
	if first := was(); first == nil || len(first.Repos) != 2 || !first.Repos[0].Read || first.Repos[1].Read {
		t.Errorf("one of two is read, and home says %+v", first)
	}
	w.s.watch.everything(context.Background())
	if first := was(); first != nil {
		t.Errorf("after the first round home says %+v", first)
	}
}

func TestARunIsShownAsStandardsRecordedIt(t *testing.T) {
	w := signedIn(t)
	var list struct {
		Total int   `json:"total"`
		Runs  []Run `json:"runs"`
	}
	w.ask("GET", "runs?most=3", nil, &list)
	if len(list.Runs) != 3 || list.Total < 20 {
		t.Errorf("three runs were asked for, and how many there are: %d of %d", len(list.Runs), list.Total)
	}
	w.ask("GET", "runs", nil, &list)
	runs := list.Runs
	of := func(pull int) Run {
		return runs[slices.IndexFunc(runs, func(r Run) bool { return r.Pull == pull })]
	}
	failed := of(212)
	if failed.State != "failed" || failed.Failed != 1 || failed.Flaky != 1 || !failed.Recorded || failed.FirstFail <= 0 {
		t.Errorf("the failed run: %+v", failed)
	}
	var d Detail
	w.ask("GET", "runs/alex/atlas/"+itoa(failed.ID), nil, &d)
	if len(d.Failures) != 1 || d.Failures[0].Name != "import::keeps_the_order" || d.Failures[0].Command == "" || !strings.Contains(d.Failures[0].Output, "worker 2") {
		t.Errorf("failures: %+v", d.Failures)
	}
	if len(d.Flakes) != 1 || len(d.Broken) != 0 {
		t.Errorf("flakes %+v, broken %+v", d.Flakes, d.Broken)
	}
	suites := map[string]string{}
	for _, j := range d.Jobs {
		for _, s := range j.Suites {
			suites[s.Suite] = j.State
		}
	}
	if len(suites) != 4 || suites["unit"] != "failed" || suites["e2e"] != "passed" {
		t.Errorf("suites on their jobs: %v", suites)
	}
	w.must(200, "GET", "runs/alex/atlas/"+itoa(failed.ID)+"/jobs/"+itoa(d.Jobs[1].ID)+"/log", nil, "the order was not kept")

	if held := of(211); held.State != "standards" || !slices.Contains(held.Incidents, "download base images") {
		t.Errorf("a run that standards held up is not told from a failed one: %+v", held)
	}

	going := of(213) // its jobs that have ended are shown before the run has
	d = Detail{}
	w.ask("GET", "runs/alex/atlas/"+itoa(going.ID), nil, &d)
	if going.State != "running" || !slices.ContainsFunc(d.Jobs, func(j Job) bool { return len(j.Suites) == 1 && j.State == "passed" }) || !slices.ContainsFunc(d.Jobs, func(j Job) bool { return j.State == "running" }) {
		t.Errorf("the run that goes on: %+v", d.Jobs)
	}
	w.must(404, "GET", "runs/alex/atlas/1", nil, "error")
	w.must(404, "GET", "runs/someone/else/1", nil, "error")
}

func TestAPullRequestWithItsConversationAndChanges(t *testing.T) {
	w := signedIn(t)
	var p struct {
		Pull Pull    `json:"pull"`
		Body string  `json:"body"`
		Talk []Said  `json:"talk"`
		Run  *Detail `json:"run"`
	}
	w.ask("GET", "pulls/alex/atlas/212", nil, &p)
	if p.Pull.Merge != "failing" || p.Pull.Review != "none" || p.Run == nil || len(p.Run.Failures) != 1 || !strings.Contains(p.Body, `<a class="issue-link`) {
		t.Errorf("%+v", p)
	}
	var files []map[string]any
	w.ask("GET", "pulls/alex/atlas/212/files", nil, &files)
	if len(files) != 2 || files[0]["patch"] == "" {
		t.Errorf("the changes: %+v", files)
	}
	kinds := []string{}
	for _, s := range p.Talk {
		kinds = append(kinds, s.Kind)
	}
	if want := []string{"standards", "comment", "line"}; !slices.Equal(kinds, want) {
		t.Errorf("the conversation is %v, not %v in the order it was said", kinds, want)
	}
}

func TestWhatCanBeDoneToAPullRequest(t *testing.T) {
	w := signedIn(t)
	w.must(409, "POST", "pulls/alex/atlas/212/merge", nil, "Its CI failed")
	w.must(409, "POST", "pulls/alex/atlas/212/merge-anyway", nil, "")
	w.must(409, "POST", "pulls/alex/atlas/211/merge", nil, "standards could not finish")
	w.must(404, "POST", "pulls/alex/atlas/212/explode", nil, "")
	if w.fake.Did("PUT repos/alex/atlas/pulls/212/merge") || w.fake.Did("PUT repos/alex/atlas/pulls/211/merge") {
		t.Fatal("a pull request that may not merge was merged")
	}
	w.must(200, "POST", "pulls/alex/harbor/41/merge", nil, `"merged"`)
	w.must(200, "POST", "pulls/alex/atlas/211/merge-anyway", nil, `"merged"`)
	w.must(200, "POST", "pulls/alex/harbor/41/revert", nil, "")
	w.must(200, "POST", "pulls/alex/harbor/41/delete-branch", nil, "")
	w.must(200, "POST", "pulls/alex/atlas/212/rerun", nil, "")
	w.must(200, "POST", "pulls/alex/atlas/212/close", nil, `"closed"`)
	w.must(200, "POST", "pulls/alex/atlas/212/reopen", nil, `"open"`)
	for _, call := range []string{"PUT repos/alex/harbor/pulls/41/merge", "PUT repos/alex/atlas/pulls/211/merge", "POST graphql", "DELETE repos/alex/harbor/git/refs/heads/backoff", "PATCH repos/alex/atlas/pulls/212"} {
		if !w.fake.Did(call) {
			t.Errorf("GitHub was not asked for %s", call)
		}
	}
	var log []Entry
	w.ask("GET", "audit", nil, &log)
	for _, want := range []struct {
		action, target string
		failed         bool
	}{{"merge-anyway", "alex/atlas#211", false}, {"merge", "alex/harbor#41", false}, {"merge", "alex/atlas#212", true}} {
		if !slices.ContainsFunc(log, func(e Entry) bool {
			return e.Action == want.action && e.Target == want.target && (e.Error != "") == want.failed
		}) {
			t.Errorf("the log has no %+v", want)
		}
	}
}

func TestAPullRequestThatMovedOnIsNotMerged(t *testing.T) {
	w := signedIn(t)
	w.fake.Set(func() { w.fake.Pull("alex/harbor", 41)["mergeable_state"] = "dirty" }) // the page still shows it as ready
	w.must(409, "POST", "pulls/alex/harbor/41/merge", nil, "conflicts")
}

func TestQuarantineIsWrittenWhereEveryRunReadsIt(t *testing.T) {
	w := signedIn(t)
	const test, name = "unit::import::keeps_the_order", "STANDARDS_QUARANTINE"
	w.must(400, "POST", "tests/alex/atlas", map[string]any{"held": true}, "Which test")
	w.must(200, "POST", "tests/alex/atlas", map[string]any{"test": test, "held": true}, "ok")
	if v := w.fake.Variable("alex/atlas", name); v != `{"add":["`+test+`"],"release":[]}` {
		t.Errorf("held: %s", v)
	}
	w.must(200, "POST", "tests/alex/atlas", map[string]any{"test": test, "held": false}, "ok")
	if v := w.fake.Variable("alex/atlas", name); !strings.HasPrefix(v, `{"add":[],"release":["`+test+`"],"at":{"`+test+`":"20`) {
		t.Errorf("released: %s", v)
	}
	w.must(200, "POST", "tests/alex/atlas", map[string]any{"test": test, "held": true}, "ok")
	w.must(200, "POST", "tests", M{"repo": "alex/atlas"}, "ok")
	w.must(200, "GET", "tests?repo=alex/atlas", nil, `"held":0`)
	var h Hold
	if err := json.Unmarshal([]byte(w.fake.Variable("alex/atlas", name)), &h); err != nil || len(h.Add) != 0 || len(h.Release) != 2 || len(h.At) != 2 {
		t.Errorf("all let out: %+v, %v", h, err)
	}
}

func TestTestsAndTheirTrail(t *testing.T) {
	w := signedIn(t)
	var list struct {
		Total int        `json:"total"`
		Tests []TestLine `json:"tests"`
	}
	w.ask("GET", "tests?repo=alex/atlas", nil, &list)
	lines := list.Tests
	if lines[0].Held == nil {
		t.Errorf("what makes the most trouble comes first: %+v", lines[0])
	}
	i := slices.IndexFunc(lines, func(l TestLine) bool { return l.ID == "map > zooms where the pointer is" })
	if i < 0 || lines[i].Held == nil || lines[i].Held.Clean != 11 {
		t.Fatalf("the quarantined test: %+v", lines)
	}
	var one TestLine
	w.ask("GET", "tests/alex/atlas?test="+url.QueryEscape("unit::import::keeps_the_order"), nil, &one)
	if len(one.Trail) < 5 || one.Trail[len(one.Trail)-1].Verdict != "failed" || one.Failures < 1 {
		t.Errorf("the trail ends with the newest run: %+v", one)
	}
	w.must(404, "GET", "tests/alex/atlas?test=nothing", nil, "")

	// Every test of every repository is searched, by all the words and in any order.
	w.ask("GET", "tests?find=dark+HARBOR", nil, &list)
	if list.Total != 0 || list.Tests == nil {
		t.Errorf("a word that is nowhere: %+v", list)
	}
	w.ask("GET", "tests?find=retry+harbor", nil, &list)
	if list.Total != 1 || list.Tests[0].Name != "TestRetryBacksOff" {
		t.Errorf("a test that makes no trouble, found by its words: %+v", list)
	}
	w.ask("GET", "tests?find=e&order=slow&most=2", nil, &list)
	if len(list.Tests) != 2 || list.Total < 10 || list.Tests[0].Seconds < list.Tests[1].Seconds {
		t.Errorf("the two slowest of those that match: %+v", list)
	}
}

func TestReleases(t *testing.T) {
	w := signedIn(t)
	w.must(409, "POST", "repos/alex/atlas/release", map[string]string{"kind": "enormous"}, "a patch, a minor")
	w.must(409, "POST", "repos/alex/harbor/release", map[string]string{"kind": "minor"}, "does not say how it is released")
	w.must(200, "POST", "repos/alex/atlas/release", map[string]string{"kind": "minor"}, "ok")
	// A second press, before GitHub shows the run and after: one release at a time.
	released := func() (n int) {
		for _, c := range w.fake.Calls {
			if c == "POST repos/alex/atlas/actions/workflows/ci.yml/dispatches" {
				n++
			}
		}
		return n
	}
	w.must(409, "POST", "repos/alex/atlas/release", map[string]string{"kind": "minor"}, "is being made already")
	if err := w.s.watch.runs(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	w.must(409, "POST", "repos/alex/atlas/release", map[string]string{"kind": "patch"}, "is being made already")
	if r := w.repo("alex/atlas"); !r.Releasing || r.MakingRun == 0 || released() != 1 {
		t.Errorf("while a release is made: %+v, asked for %d times", r, released())
	}
	w.fake.Set(func() {
		run := w.fake.Run("alex/atlas", w.repo("alex/atlas").MakingRun)
		run["status"], run["conclusion"], run["updated_at"] = "completed", "failure", time.Now().UTC()
	})
	w.must(200, "POST", "repos/alex/atlas/release", map[string]string{"kind": "minor"}, "ok")
	if released() != 2 {
		t.Errorf("after one that failed another can be made: %d", released())
	}
	w.must(409, "POST", "repos/alex/atlas/withdraw", map[string]string{"tag": "v1.3.0"}, "not the latest")
	w.must(200, "POST", "repos/alex/atlas/withdraw", map[string]string{"tag": "v1.4.0"}, "ok")
	if !w.fake.Did("POST repos/alex/atlas/actions/workflows/ci.yml/dispatches") || !w.fake.Did("PATCH repos/alex/atlas/releases/77") {
		t.Errorf("%v", w.fake.Calls)
	}
}

func TestAReleaseThatGitHubDidNotTakeCanBeAskedForAgain(t *testing.T) {
	w := signedIn(t)
	if err := w.s.watch.claim(context.Background(), "alex/atlas"); err != nil {
		t.Fatal(err)
	}
	if w.s.watch.claim(context.Background(), "alex/atlas") == nil {
		t.Error("claimed twice")
	}
	w.s.watch.unclaim("alex/atlas")
	if err := w.s.watch.claim(context.Background(), "alex/atlas"); err != nil {
		t.Error(err)
	}
}

func TestAMergeThatIsReleasedIsARelease(t *testing.T) {
	w := signedIn(t)
	for _, onMerge := range []bool{false, true} {
		w.s.watch.state.mu.Lock()
		w.s.watch.state.Repos["alex/atlas"].OnMerge = onMerge
		w.s.watch.state.Runs["alex/atlas"] = []Run{{Repo: "alex/atlas", ID: 5, Mode: "main", State: "running", Created: time.Now()}}
		w.s.watch.headline("alex/atlas")
		w.s.watch.state.mu.Unlock()
		if r := w.repo("alex/atlas"); r.Releasing != onMerge {
			t.Errorf("released on merge %v: releasing %v", onMerge, r.Releasing)
		}
	}
}

// A dashboard whose data is gone has no key of its App any more, and GitHub does not show one twice.
func TestAnAppThatExistsIsUsedAgain(t *testing.T) {
	w := signedIn(t)
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	text := string(pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(key)}))
	w.must(409, "POST", "github", M{"id": 42, "key": "no key"}, "ends in .pem")
	w.fake.Permissions = M{"contents": "read", "actions": "write"}
	w.must(409, "POST", "github", M{"id": 42, "key": text}, "not a dashboard's")
	if w.fake.Hook != nil {
		t.Errorf("the webhook of another App was changed: %v", w.fake.Hook)
	}
	w.fake.Permissions = M{"contents": "write", "issues": "write", "pull_requests": "write"}
	w.must(200, "POST", "github", M{"id": 42, "key": text}, "ok")
	v, _ := w.s.store.Settings()
	if v.App == nil || v.App.ID != 42 || v.App.Slug != "dash" || w.fake.Hook["url"] != "https://ci.example.com/hooks/github" || w.fake.Hook["secret"] != v.App.WebhookSecret || len(v.App.WebhookSecret) < 32 {
		t.Errorf("%+v, its webhook %v", v.App, w.fake.Hook)
	}

	// The same from the server's settings, as one line; an App that is there already is left alone.
	_ = w.s.store.Change(func(v *Settings) error { v.App = nil; return nil })
	w.s.connectGiven(context.Background(), "42", strings.ReplaceAll(text, "\n", `\n`))
	if v, _ := w.s.store.Settings(); v.App == nil || v.App.ID != 42 {
		t.Errorf("not connected by itself: %+v", v.App)
	}
	w.s.connectGiven(context.Background(), "43", text)
	if v, _ := w.s.store.Settings(); v.App.ID != 42 {
		t.Errorf("another App took its place: %+v", v.App)
	}
}

func TestMovingTheTagEveryRepositoryRuns(t *testing.T) {
	w := signedIn(t)
	var page struct {
		Channel *Channel `json:"channel"`
	}
	w.ask("GET", "standards", nil, &page)
	if page.Channel.Behind != 1 || !page.Channel.Past[1].Current {
		t.Fatalf("%+v", page.Channel)
	}
	w.must(409, "POST", "standards/channel", map[string]string{"commit": strings.Repeat("a", 40)}, "not one of the last commits")
	back := page.Channel.Past[2].SHA
	w.must(200, "POST", "standards/channel", map[string]string{"commit": back}, back)
	if w.fake.Channel != back {
		t.Error("the tag did not move")
	}
}

// The metrics and the page Standards count the same runs.
func TestARunIsHeldUpByStandardsInEveryPlaceOrInNone(t *testing.T) {
	w := signedIn(t)
	now := time.Now().UTC()
	made := func(id int64, mode, state string, incidents ...string) Run {
		return Run{ID: id, Repo: "alex/atlas", Mode: mode, State: state, Created: now.Add(-time.Duration(id-900) * time.Hour), Ended: now.Add(-time.Duration(id-900)*time.Hour + time.Minute), Incidents: incidents}
	}
	w.s.watch.state.mu.Lock()
	w.s.watch.state.Runs = map[string][]Run{"alex/atlas": {
		made(901, "one", "standards", "hire a Mac"),   // one suite, asked for by somebody
		made(902, "one", "failed", "download images"), // red: something of it failed too
		made(903, "pr", "standards", "download images"),
		made(904, "main", "passed", "download images"), // it came through all the same
	}}
	w.s.watch.state.mu.Unlock()
	var page Standing
	w.ask("GET", "standards", nil, &page)
	var n Numbers
	w.ask("GET", "metrics?days=7", nil, &n)
	ids := []int64{}
	for _, r := range page.Incidents {
		ids = append(ids, r.ID)
	}
	if !slices.Equal(ids, []int64{901, 903}) || n.Now.Standards != 2 || n.Now.Runs != 2 {
		t.Errorf("the page has %v, the metrics %v of %d runs", ids, n.Now.Standards, n.Now.Runs)
	}
	drawn := 0
	for _, p := range n.Runs {
		if p.State == "standards" {
			drawn++
		}
	}
	if drawn != 2 {
		t.Errorf("%d are drawn", drawn)
	}
}

func TestMetricsLeaveAWeekWithoutRunsEmpty(t *testing.T) {
	now := time.Date(2026, 12, 23, 12, 0, 0, 0, time.UTC)
	runs := []Run{
		{Mode: "main", State: "passed", Created: now.Add(-time.Hour), Ended: now.Add(-50 * time.Minute), Minutes: 12},
		{Mode: "main", State: "failed", Created: now.Add(-2 * time.Hour), Ended: now.Add(-110 * time.Minute), Minutes: 8},
		{Mode: "pr", State: "failed", Pull: 1, Repo: "a", Created: now.Add(-3 * time.Hour), Ended: now.Add(-170 * time.Minute), FirstFail: 2},
		{Mode: "pr", State: "passed", Pull: 1, Repo: "a", Created: now.Add(-100 * time.Minute), Ended: now.Add(-80 * time.Minute)},
	}
	weeks := weekly(runs, 3, now)
	last := weeks[2]
	if len(weeks) != 3 || last.Main == nil || *last.Main != 0.5 || last.Answer == nil || *last.Answer != 2 || last.Minutes != 20 || last.Rounds == nil || *last.Rounds != 2 {
		t.Errorf("%+v", last)
	}
	if weeks[0].Main != nil || weeks[0].Whole != nil {
		t.Error("a week without runs has a number")
	}
}

func TestTheMetricsShowTheTimeTheRunsAreFrom(t *testing.T) {
	east := time.FixedZone("", 9*3600)
	now := time.Date(2026, 12, 23, 6, 0, 0, 0, east)
	ago := func(n int, days float64) (out []Run) {
		for range n {
			at := now.Add(-time.Duration(days * 24 * float64(time.Hour)))
			out = append(out, Run{Repo: "a", Mode: "main", State: "passed", Created: at, Ended: at.Add(time.Minute), Minutes: 3})
		}
		return out
	}
	for _, c := range []struct {
		why  string
		runs []Run
		days int
	}{{"most of this week", append(ago(60, 1), ago(80, 20)...), 7}, {"most of this month", append(ago(10, 1), ago(80, 20)...), 30},
		{"spread out", append(ago(20, 1), ago(200, 70)...), 84}, {"hardly any", ago(3, 1), 84}, {"none", nil, 84}} {
		if got := numbers(c.runs, 0, now).Days; got != c.days {
			t.Errorf("%s: %d days", c.why, got)
		}
	}
	n := numbers(append(ago(2, 0.5), ago(5, 9)...), 30, now)
	if n.Step != 1 || len(n.Weeks) != 10 || n.Weeks[0].Runs != 5 {
		t.Errorf("the empty start is shown: %d days from %+v", len(n.Weeks), n.Weeks[0])
	}
	// Twelve hours ago was yesterday there, and is today in UTC.
	if n.Weeks[9].Runs != 0 || n.Weeks[8].Runs != 2 || n.Weeks[9].Start.Hour() != 0 {
		t.Errorf("a day is not the reader's: %+v", n.Weeks[8:])
	}
	if n.Now.Runs != 2 || n.Before.Runs != 5 {
		t.Errorf("the last seven days have %d runs, those before %d", n.Now.Runs, n.Before.Runs)
	}
	if n := numbers(ago(5, 9), 84, now); n.Step != 7 || len(n.Weeks) != 7 {
		t.Errorf("twelve weeks: %d points of %d days", len(n.Weeks), n.Step)
	}
}

func TestTheMetricsSayWhereTheTimeWent(t *testing.T) {
	w := signedIn(t)
	var n Numbers
	w.ask("GET", "metrics?days=84", nil, &n)
	// (not of this week: on a Monday morning it has a run or two, and nothing to say of main yet)
	last := n.Weeks[len(n.Weeks)-2]
	if len(n.Runs) < 30 || len(n.Repos) != 3 || n.Runs[0].At > n.Runs[1].At || last.Queue == nil || last.Cached == nil || last.Checks == nil || last.Slow == nil {
		t.Errorf("%d runs of %v, last week %+v", len(n.Runs), n.Repos, last)
	}
	if len(n.Tiers) < 2 || n.Tiers[0].Target != 5 || n.Tiers[0].Middle <= 0 || n.Tiers[0].Slow < n.Tiers[0].Middle {
		t.Errorf("tiers: %+v", n.Tiers)
	}
	if len(n.Suites) == 0 || n.Suites[0].Value < n.Suites[1].Value || !slices.ContainsFunc(n.Again, func(x Named) bool { return x.Name == "download base images" }) {
		t.Errorf("suites %+v, again %+v", n.Suites, n.Again)
	}
	w.ask("GET", "metrics?days=84&repo=alex/harbor", nil, &n)
	if len(n.Repos) != 1 || n.Repos[0] != "alex/harbor" {
		t.Errorf("one repository's: %v", n.Repos)
	}
}

func TestAPullRequestIsToldOfAsReadyOnce(t *testing.T) {
	w := signedIn(t)
	w.s.notify.main(Run{Repo: "alex/atlas", ID: 1, State: "failed"}, "passed") // (nobody rings yet: it is not kept for later)
	p := &phonesOf{t: t}
	w.s.notify.client.Transport = p
	rules(t, w.s.store, func(n *Notify) { n.Rules = map[string]string{"needs": "instant", "ci": "off", "system": "off"} })
	w.must(200, "PUT", "push", p.phone("iphone", must(w.s.notify.pushPublic())), `"on":true`)
	w.fake.Set(func() { w.fake.Pull("alex/harbor", 41)["draft"] = true })
	w.s.watch.one(context.Background(), "alex/harbor#41")
	w.fake.Set(func() { w.fake.Pull("alex/harbor", 41)["draft"] = false })
	for range 3 {
		w.s.watch.one(context.Background(), "alex/harbor#41")
	}
	w.eventually("it rang", func() bool { return len(p.got("iphone")) > 0 }) // (it is told beside the reading)
	w.s.notify.sends.Wait()
	got := p.got("iphone")
	if len(got) != 1 || got[0].Title != "✅ harbor #41 is ready" || got[0].Text != "Retries wait longer each time" || got[0].Link != "/pulls/alex/harbor/41" || got[0].Badge != len(w.s.needs()) || got[0].Badge == 0 {
		t.Errorf("it rang with %+v", got)
	}
}

func TestTwoCopiesOnOneDirectorySayAThingOnceAndARestartLosesNone(t *testing.T) {
	store := must(openStore(t.TempDir()))
	before, phone := ringer(t, store)
	rules(t, store, func(n *Notify) { n.Rules = map[string]string{"needs": "instant", "ci": "batched"} })
	another := func() *Notifier {
		n := newNotifier(store, "")
		n.client.Transport = phone
		return n
	}
	count := func(want int, why string, all ...*Notifier) {
		t.Helper()
		for _, n := range all {
			n.sends.Wait()
		}
		if got := phone.titles("iphone"); len(got) != want {
			t.Errorf("%s: it rang %d times, not %d: %q", why, len(got), want, got)
		}
	}
	p := &Pull{Repo: "alex/harbor", Number: 41, Commit: "abc", Title: "Retries wait longer each time"}
	after, third := another(), another() // the old container and the new
	before.ready(p)
	after.ready(p)
	third.ready(p)
	count(1, "ready, seen by three", before, after, third)
	before.run(Run{Repo: "alex/atlas", ID: 7, Mode: "pr", State: "failed", Branch: "legend"})
	later := time.Now().Add(20 * time.Minute)
	one, two := another(), another()
	one.flush(later)
	two.flush(later)
	count(2, "what was held back before the restart", one, two)
	third = another()
	third.flush(later)
	count(2, "and once more", third)
}

func TestAWebhookIsTakenOnlyWithGitHubsSignature(t *testing.T) {
	w := start(t)
	if err := w.s.store.Change(func(v *Settings) error { v.App = &App{ID: 1, Slug: "dash", WebhookSecret: "FAKE-secret"}; return nil }); err != nil {
		t.Fatal(err)
	}
	body := []byte(`{"repository":{"full_name":"alex/atlas"},"pull_request":{"number":212}}`)
	send := func(secret string) int {
		m := hmac.New(sha256.New, []byte(secret))
		m.Write(body)
		req, _ := http.NewRequest("POST", w.web.URL+"/hooks/github", bytes.NewReader(body))
		req.Header.Set("X-GitHub-Event", "pull_request")
		req.Header.Set("X-Hub-Signature-256", "sha256="+hex.EncodeToString(m.Sum(nil)))
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		_ = res.Body.Close()
		return res.StatusCode
	}
	if got := send("guess"); got != 401 || w.s.watch.queue.waits("alex/atlas#212") {
		t.Errorf("a forged webhook was answered %d", got)
	}
	if got := send("FAKE-secret"); got != 202 {
		t.Errorf("GitHub's webhook was answered %d", got)
	}
	if !w.s.watch.queue.waits("alex/atlas#212") {
		t.Error("the pull request is not read again")
	}
}

func TestGitHubBeingDownForgetsNothing(t *testing.T) {
	w := signedIn(t)
	before := len(w.s.pullList())
	w.fake.Set(func() { w.fake.Broken = true })
	if w.s.watch.everything(context.Background()) {
		t.Error("a round that read nothing counts as read")
	}
	if len(w.s.pullList()) != before || len(w.s.repoList()) != 5 {
		t.Error("what was known is gone")
	}
	w.must(200, "GET", "home", nil, "Retries wait longer")
}

func TestARestartKeepsEverything(t *testing.T) {
	w := signedIn(t)
	again, err := newServer(w.s.store.dir, w.s.address, "http://127.0.0.1:1", "FAKE", "")
	if err != nil {
		t.Fatal(err)
	}
	if len(again.watch.state.Past) != 6 || !again.watch.state.Whole["alex/atlas"] {
		t.Error("the new process reads all that ended again")
	}
	if len(again.pullList()) != 4 || len(again.allRuns()) != len(w.s.allRuns()) {
		t.Error("the new process does not know what the old one read")
	}
	web := httptest.NewServer(again.routes())
	defer web.Close()
	w.web = web
	jar, _ := cookiejar.New(nil)
	w.c = &http.Client{Jar: jar}
	w.must(200, "POST", "session", PasscodeIn{"482615"}, `"signed_in":true`)
}

// letterOf posts to one of the open hooks and answers with the status and the body.
func letterOf(t *testing.T, w *world, path, token string, body any) (int, string) {
	t.Helper()
	raw, _ := json.Marshal(body)
	req, _ := http.NewRequest("POST", w.web.URL+path, bytes.NewReader(raw))
	req.Header.Set("Authorization", "Bearer "+token)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	said, _ := io.ReadAll(res.Body)
	return res.StatusCode, string(said)
}

func TestARunSendsItsTestsAsTheyEnd(t *testing.T) {
	w := signedIn(t)
	repo := fakegithub.Owner + "/atlas"
	claims := func(change fakegithub.M) string {
		c := fakegithub.M{"iss": w.s.gh.api + "/_services/token", "aud": "standards-dashboard", "exp": time.Now().Add(time.Hour).Unix(), "repository": repo,
			"run_id": "7", "job_workflow_ref": fakegithub.Owner + "/standards/.github/workflows/standards.yml@refs/tags/v2"}
		for k, v := range change {
			c[k] = v
		}
		return fakegithub.Sign(c)
	}
	good := claims(nil)
	for why, word := range map[string]string{
		"nothing": "", "a word that was changed": good[:len(good)-8] + "AAAAAAAA", "another audience": claims(fakegithub.M{"aud": "sigstore"}),
		"an old word": claims(fakegithub.M{"exp": time.Now().Add(-time.Minute).Unix()}), "another issuer": claims(fakegithub.M{"iss": "https://example.com"}),
	} {
		if code, _ := letterOf(t, w, "/hooks/run", word, nil); code != 401 {
			t.Errorf("%s was answered %d", why, code)
		}
	}
	for why, word := range map[string]string{"a repository nobody watches": claims(fakegithub.M{"repository": "mallory/x"}),
		"a workflow that is not standards'": claims(fakegithub.M{"job_workflow_ref": repo + "/.github/workflows/mine.yml@refs/heads/main"})} {
		if code, _ := letterOf(t, w, "/hooks/run", word, nil); code != 403 {
			t.Errorf("%s was answered %d", why, code)
		}
	}
	code, said := letterOf(t, w, "/hooks/run", good, nil)
	var got struct{ Token string }
	if code != 200 || json.Unmarshal([]byte(said), &got) != nil || got.Token == "" {
		t.Fatalf("a run of standards was answered %d %s", code, said)
	}
	letter := func(run int, ended bool, tests ...[]any) map[string]any {
		return map[string]any{"repository": repo, "run_id": run, "job": "unit", "suite": "unit", "tests": tests, "ended": ended}
	}
	if code, _ := letterOf(t, w, "/hooks/progress", got.Token, letter(8, false)); code != 401 {
		t.Errorf("a token of another run was answered %d", code)
	}
	letterOf(t, w, "/hooks/progress", got.Token, letter(7, false, []any{"a", "passed", 0.1}, []any{"b", "failed", 2}))
	letterOf(t, w, "/hooks/progress", got.Token, letter(7, false, []any{"c", "skipped", 0}, []any{"not a test"}))
	var live []Tests
	w.ask("GET", "runs/"+repo+"/7/live", nil, &live)
	if len(live) != 1 || live[0].Passed != 1 || live[0].Failed != 1 || live[0].Skipped != 1 || live[0].Last[0].Name != "c" || live[0].Broken[0].Name != "b" {
		t.Errorf("the run's tests are %+v", live)
	}
	letterOf(t, w, "/hooks/progress", got.Token, letter(7, true))
	letterOf(t, w, "/hooks/progress", got.Token, letter(7, false, []any{"a", "passed", 0.1}))
	if w.ask("GET", "runs/"+repo+"/7/live", nil, &live); live[0].Passed != 1 || live[0].Failed != 0 || live[0].Ended {
		t.Errorf("a job that is tried again starts from nothing: %+v", live)
	}
}

func TestOneSuiteOnABranch(t *testing.T) {
	w := signedIn(t)
	at := "repos/" + fakegithub.Owner + "/atlas/suite"
	for why, body := range map[string]map[string]string{"a suite there is not": {"suite": "none"}, "a system it does not run on": {"suite": "restore", "system": "debian"},
		"a branch without a pull request": {"suite": "unit", "ref": "somewhere"}} {
		if code, _ := w.ask("POST", at, body, nil); code < 400 {
			t.Errorf("%s was answered %d", why, code)
		}
	}
	for _, body := range []map[string]string{{"suite": "restore", "system": "fedora"}, {"suite": "unit", "ref": "faster-import"}} {
		if code, _ := w.ask("POST", at, body, nil); code != 200 {
			t.Errorf("%v was answered %d", body, code)
		}
	}
	if !w.fake.Did("POST repos/" + fakegithub.Owner + "/atlas/actions/workflows/ci.yml/dispatches") {
		t.Error("no run was started")
	}
}

func TestARepositorysChecklistAndSystems(t *testing.T) {
	w := signedIn(t)
	var repos []Repo
	w.ask("GET", "repos", nil, &repos)
	r := repos[slices.IndexFunc(repos, func(r Repo) bool { return short(r.Name) == "atlas" })]
	if len(r.Standard) != 9 || r.Standard[3].OK || !r.Standard[0].OK {
		t.Errorf("the checklist is %+v", r.Standard)
	}
	at := slices.IndexFunc(r.Suites, func(s Suite) bool { return s.Name == "restore" })
	if at < 0 || !slices.Equal(r.Suites[at].Systems, []string{"ubuntu", "fedora", "arch"}) {
		t.Errorf("the suites are %+v", r.Suites)
	}
}

// Three failed releases of a repository stood on Home for a week, and the fourth had long come out.
func TestOnlyTheNewestReleaseCanNeedSomebody(t *testing.T) {
	w := signedIn(t)
	n := int64(70000)
	is := func(want string, states ...string) {
		t.Helper()
		now, runs := time.Now(), []Run{}
		for i, state := range states { // (the oldest first)
			n++
			runs = append(runs, Run{Repo: "alex/atlas", ID: n, Title: "Release (minor)", Branch: "main", Event: "workflow_dispatch", Mode: "release", State: state, Created: now.Add(time.Duration(i-len(states)) * time.Hour)})
		}
		w.s.watch.state.mu.Lock()
		w.s.watch.state.Runs["alex/atlas"] = runs
		w.s.watch.state.mu.Unlock()
		got := []string{}
		for _, x := range w.s.needs() {
			if x.Kind == "release" {
				got = append(got, x.Title+strings.TrimPrefix(x.Link, "/runs/alex/atlas"))
			}
		}
		if s := strings.Join(got, ", "); s != strings.ReplaceAll(want, "NEWEST", itoa(n)) {
			t.Errorf("%v: %q", states, s)
		}
	}
	is("The release failed/NEWEST", "failed", "failed", "failed")
	is("", "failed", "failed", "passed")
	is("", "failed", "running")
	is("", "failed", "standards")
	is("The release failed/"+itoa(n+1), "failed", "cancelled")
	is("The release failed/NEWEST", "passed", "failed")
}

func TestWhatKindOfRunItIs(t *testing.T) {
	for _, c := range []struct {
		g    ghRun
		mode string
	}{
		{ghRun{Event: "workflow_dispatch", Branch: "main", Title: "One suite, restore@fedora"}, "one"},
		{ghRun{Event: "workflow_dispatch", Branch: "standards/run-1a2b", Title: "CI"}, "one"},
		{ghRun{Event: "workflow_dispatch", Branch: "main", Title: "CI"}, "main"},
		{ghRun{Event: "push", Branch: "v1.2.0"}, "release"},
		{ghRun{Event: "workflow_dispatch", Branch: "main", Title: "Release (minor)"}, "release"},
		{ghRun{Event: "workflow_dispatch", Branch: "main", Title: "Nightly"}, "nightly"},
	} {
		if got := runOf("o/r", "main", c.g).Mode; got != c.mode {
			t.Errorf("%+v is %q, want %q", c.g, got, c.mode)
		}
	}
	night := runOf("o/r", "main", ghRun{Event: "schedule", Branch: "main", Title: "CI", Status: "pending"})
	if night.Title != "Nightly" || night.State != "queued" || !night.Held {
		t.Errorf("a night that waits for another run is %+v", night)
	}
	if push := runOf("o/r", "main", ghRun{Event: "push", Branch: "main", Title: "CI", Status: "queued"}); push.Title != "CI" || push.Held {
		t.Errorf("a commit called CI is %+v", push)
	}
}

// A page takes nothing for an answer that has not come, and would wait for it for ever.
func TestAnEmptyListIsAnAnswer(t *testing.T) {
	w := signedIn(t)
	for _, path := range []string{"audit", "pulls", "pulls/past?repo=alex/none", "runs?repo=alex/none", "tests?find=nothinglikethis", "repos", "standards", "pulls/alex/atlas/212", "runs/alex/atlas/" + itoa(w.s.watch.runsOf("alex/atlas")[0].ID)} {
		_, text := w.ask("GET", path, nil, nil)
		if strings.TrimSpace(text) == "null" {
			t.Errorf("%s answers nothing at all", path)
		}
		for _, list := range []string{"runs", "pulls", "repos", "tests", "talk", "jobs", "failures", "flakes", "broken", "incidents", "suites", "issues"} {
			if strings.Contains(text, `"`+list+`":null`) {
				t.Errorf("%s has no list of %s, not an empty one", path, list)
			}
		}
	}
}

// The owner leaves one out: what ran there, runs or waits has nothing to do on the dashboard any more.
func TestARepositoryThatIsLeftOutTakesItsRunsAlong(t *testing.T) {
	w := signedIn(t)
	from := func() (n int) {
		var list struct {
			Runs []Run `json:"runs"`
		}
		w.ask("GET", "runs?most=400", nil, &list)
		for _, r := range list.Runs {
			if r.Repo == "alex/harbor" {
				n++
			}
		}
		return n
	}
	had := from()
	if had == 0 {
		t.Fatal("there is nothing to take along")
	}
	const file = ".github/workflows/ci.yml"
	text := ""
	w.fake.Set(func() { text = w.fake.Text("alex/harbor", file); w.fake.File("alex/harbor", file, "name: CI\n") })
	w.s.watch.one(t.Context(), "alex/harbor"+keyAbout)
	w.s.watch.one(t.Context(), "alex/harbor"+keyRuns)
	w.s.watch.putRun(Run{Repo: "alex/harbor", ID: 990001, State: "queued", Created: time.Now()})
	if n := from(); n != 0 {
		t.Errorf("%d of its runs are still there", n)
	}
	var repos []Repo
	w.ask("GET", "repos", nil, &repos)
	for _, r := range repos {
		if r.Name == "alex/harbor" && (r.Main != "" || r.Nightly != "" || len(r.Suites) != 0) {
			t.Errorf("it still says %q, %q and %d suites", r.Main, r.Nightly, len(r.Suites))
		}
	}
	w.fake.Set(func() { w.fake.File("alex/harbor", file, text) })
	w.s.watch.one(t.Context(), "alex/harbor"+keyAbout)
	w.s.watch.one(t.Context(), "alex/harbor"+keyRuns)
	if n := from(); n != had {
		t.Errorf("taken in again it has %d runs, not %d", n, had)
	}
}
