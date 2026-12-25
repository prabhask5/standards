package main

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/cookiejar"
	"net/url"
	"os"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"
)

// What another program can do here, and what it cannot.

const secret = "a-secret-only-the-app-has-0123456789-0123456789"

func hashed(s string) string {
	sum := sha256.Sum256([]byte(s))
	return base64.RawURLEncoding.EncodeToString(sum[:])
}

// answered is the owner's answer on /pair, and where the browser goes with it.
func (w *world) answered(yes bool, back string) *url.URL {
	w.t.Helper()
	var got PairGo
	if code, text := w.ask("POST", "/auth/pair", PairAsk{"DevRex  on\niPhone", hashed(secret), back, "s1", yes}, &got); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return mustURL(got.Go)
}

// app is a client with nothing of the browser's, and with a token once it was let in.
type app struct {
	*world
	token string
}

func (w *world) letIn() *app {
	w.t.Helper()
	a := &app{world: w}
	var got Paired
	code := w.answered(true, "devrex://paired").Query().Get("code")
	if status, _, text := a.send("POST", "pair", PairIn{Code: code, Verifier: secret}, "", &got); status != 200 {
		w.t.Fatalf("%d %s", status, text)
	}
	a.token = got.Token
	return a
}

func (a *app) send(method, path string, body any, etag string, into any) (int, http.Header, string) {
	a.t.Helper()
	var in io.Reader
	if body != nil {
		data, _ := json.Marshal(body)
		in = strings.NewReader(string(data))
	}
	req, _ := http.NewRequest(method, a.web.URL+address(path), in)
	if a.token != "" {
		req.Header.Set("Authorization", "Bearer "+a.token)
	}
	if etag != "" {
		req.Header.Set("If-None-Match", etag)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		a.t.Fatal(err)
	}
	defer res.Body.Close()
	data, _ := io.ReadAll(res.Body)
	if into != nil {
		if err := json.Unmarshal(data, into); err != nil {
			a.t.Fatalf("%s %s: %d %s", method, path, res.StatusCode, data)
		}
	}
	return res.StatusCode, res.Header, string(data)
}

func (a *app) gets(status int, method, path string, body any, says string) {
	a.t.Helper()
	if got, _, text := a.send(method, path, body, "", nil); got != status || !strings.Contains(text, says) {
		a.t.Errorf("%s %s answered an app %d %s, not %d with %q", method, path, got, text, status, says)
	}
}

func TestAnAppIsLetInFromThePageAndNoCodeWorksTwice(t *testing.T) {
	w := signedIn(t)
	to := w.answered(true, "devrex://paired?from=here")
	if q := to.Query(); to.Scheme != "devrex" || q.Get("state") != "s1" || q.Get("from") != "here" || len(q.Get("code")) < 32 {
		t.Errorf("the browser goes to %s", to)
	}
	if q := w.answered(false, "devrex://paired").Query(); q.Get("error") != "refused" || q.Has("code") {
		t.Errorf("after a no: %v", q)
	}
	a := &app{world: w}
	var in Paired
	first := PairIn{Code: to.Query().Get("code"), Verifier: secret}
	if status, _, text := a.send("POST", "pair", first, "", &in); status != 200 || in.Name != "DevRex on iPhone" {
		t.Fatalf("%d %s", status, text)
	}
	a.gets(401, "POST", "pair", first, "old_code")
	a.gets(401, "GET", "home", nil, "signed_out")
	a.token = in.Token
	a.gets(200, "GET", "home", nil, "needs")

	// Whoever has the code but not the secret has nothing, and the code is gone.
	code := w.answered(true, "devrex://paired").Query().Get("code")
	a.gets(401, "POST", "pair", PairIn{Code: code, Verifier: "a guess"}, "old_code")
	a.gets(401, "POST", "pair", PairIn{Code: code, Verifier: secret}, "old_code")

	// One that is typed has no secret.
	var typed PairCode
	w.ask("POST", "/auth/pair/code", nil, &typed)
	a.gets(200, "POST", "pair", PairIn{Code: typed.Code, Name: "DevRex's gateway"}, "DevRex's gateway")
	a.gets(401, "POST", "pair", PairIn{Code: typed.Code}, "old_code")

	late := w.s.pairs.give(pairing{until: time.Now().Add(-time.Second)})
	a.gets(401, "POST", "pair", PairIn{Code: late}, "old_code")

	saved, _ := os.ReadFile(w.s.store.dir + "/settings.json")
	if strings.Contains(string(saved), in.Token) || !strings.Contains(string(saved), "DevRex on iPhone") {
		t.Error("the token is kept as it is, or the app is not kept")
	}
}

func TestACodeIsNeverHandedToASite(t *testing.T) {
	w := signedIn(t)
	for _, back := range []string{"https://evil.example.com/", "//evil.example.com", "javascript:alert(1)", "javascript://x%0aalert(1)", "data:text/html,x", "/pulls", "intent"} {
		w.must(400, "POST", "/auth/pair", PairAsk{"DevRex", hashed(secret), back, "", true}, "start again in the app")
	}
	w.must(400, "POST", "/auth/pair", PairAsk{"DevRex", "short", "devrex://paired", "", true}, "start again in the app")
}

// /api/v1 may be open to the internet. So nothing there takes the passcode, and without a token there is
// nothing to be had but what this server is.
func TestTheAPICanBeOpenToTheInternet(t *testing.T) {
	w := signedIn(t)
	stranger := &app{world: w}
	fill := strings.NewReplacer("{owner}", "alex", "{name}", "atlas", "{number}", "212", "{id}", "1", "{job}", "1", "{action}", "merge")
	free := []string{"GET /api/v1/instance", "POST /api/v1/pair"}
	for _, r := range w.s.api {
		if !strings.HasPrefix(r.path, "/api/v1/") {
			if r.door != open {
				stranger.gets(401, r.method, fill.Replace(r.path), nil, "signed_out")
			}
			continue
		}
		if at := r.method + " " + r.path; (r.door == open) != slices.Contains(free, at) {
			t.Errorf("%s is open to anyone, or should be and is not", at)
		} else if r.door != open {
			stranger.gets(401, r.method, fill.Replace(r.path), nil, "signed_out")
		}
	}
	stranger.gets(404, "POST", "session", map[string]string{"passcode": "482615"}, "not")
	stranger.gets(200, "GET", "instance", nil, `"name":"standards-dashboard","api":1`)
	stranger.gets(200, "GET", "openapi.json", nil, "3.1.0")
	if len(w.fake.Calls) > 0 {
		t.Errorf("a stranger changed something: %v", w.fake.Calls)
	}
	// Guesses under /api/v1 do not lock the owner out of the page.
	for range 20 {
		stranger.send("POST", "pair", PairIn{Code: "guess"}, "", nil)
	}
	w.must(200, "POST", "/auth/session", map[string]string{"passcode": "482615"}, "true")
}

func TestAnAppCannotLetOthersInOrChangeWhoIs(t *testing.T) {
	a := signedIn(t).letIn()
	for _, r := range a.s.api {
		if r.door == pages {
			a.gets(401, r.method, strings.ReplaceAll(r.path, "{id}", "x"), nil, "signed_out")
		}
	}
}

func TestWhatAnAppDoesIsWrittenDownWithItsName(t *testing.T) {
	a := signedIn(t).letIn()
	a.gets(200, "POST", "pulls/alex/harbor/41/merge", nil, `"state":"merged"`)
	var log []Entry
	a.send("GET", "audit", nil, "", &log)
	if log[0].Action != "merge" || log[0].By != "DevRex on iPhone" || log[1].Action != "let an app in" || log[1].By != "" {
		t.Errorf("the log says %+v", log[:2])
	}
}

func TestAnAppThatIsRemovedHearsNothingMore(t *testing.T) {
	w := signedIn(t)
	w.s.hub.beat = 50 * time.Millisecond
	a := w.letIn()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, "GET", w.web.URL+"/api/v1/events", nil)
	req.Header.Set("Authorization", "Bearer "+a.token)
	res, err := http.DefaultClient.Do(req)
	if err != nil || res.StatusCode != 200 {
		t.Fatal(res, err)
	}
	defer res.Body.Close()
	lines := bufio.NewReader(res.Body)
	if first, err := lines.ReadString('\n'); err != nil || !strings.HasPrefix(first, "retry") {
		t.Fatal(first, err)
	}
	var list []DeviceLine
	w.ask("GET", "/auth/devices", nil, &list)
	if len(list) != 1 || list[0].Name != "DevRex on iPhone" {
		t.Fatalf("Settings lists %+v", list)
	}
	w.must(200, "DELETE", "/auth/devices/"+list[0].ID, nil, "[]")
	w.must(404, "DELETE", "/auth/devices/"+list[0].ID, nil, "not_there")
	if _, err := io.Copy(io.Discard, lines); err != nil {
		t.Errorf("the stream goes on: %v", err)
	}
	a.gets(401, "GET", "home", nil, "signed_out")

	b := w.letIn()
	b.gets(200, "DELETE", "device", nil, "true")
	b.gets(401, "GET", "home", nil, "signed_out")
	w.must(409, "DELETE", "device", nil, "for an app")
}

func TestAnAppStaysForAsLongAsItIsUsed(t *testing.T) {
	a := signedIn(t).letIn()
	seen := func(ago time.Duration) {
		if err := a.s.store.Change(func(v *Settings) error { v.Devices[0].Seen = time.Now().Add(-ago); return nil }); err != nil {
			t.Fatal(err)
		}
	}
	seen(deviceLife - time.Hour)
	a.gets(200, "GET", "home", nil, "needs")
	if v, _ := a.s.store.Settings(); time.Since(v.Devices[0].Seen) > time.Minute {
		t.Error("using it does not count")
	}
	seen(deviceLife + time.Hour)
	a.gets(401, "GET", "home", nil, "signed_out")
}

func TestAMergeIsOfWhatWasShown(t *testing.T) {
	a := signedIn(t).letIn()
	a.gets(409, "POST", "pulls/alex/harbor/41/merge", PullDo{Commit: strings.Repeat("0", 40)}, "moved_on")
	if a.fake.Did("PUT repos/alex/harbor/pulls/41/merge") {
		t.Fatal("it was merged")
	}
	a.gets(200, "POST", "pulls/alex/harbor/41/merge", PullDo{Commit: a.known("alex/harbor#41").Commit}, `"state":"merged"`)
}

func TestWhatDidNotChangeIsNotSentAgain(t *testing.T) {
	a := signedIn(t).letIn()
	run := itoa(a.s.watch.runsOf("alex/atlas")[0].ID)
	for _, path := range []string{"home", "pulls", "pulls/past", "pulls/alex/atlas/212", "pulls/alex/atlas/212/files", "runs", "runs/alex/atlas/" + run, "tests?find=map", "metrics", "repos", "standards", "settings", "notices", "words"} {
		status, body := 0, ""
		for range 2 { // (what is said to the minute may move on between the two)
			_, head, _ := a.send("GET", path, nil, "", nil)
			if status, _, body = a.send("GET", path, nil, head.Get("ETag"), nil); status == 304 {
				break
			}
		}
		if status != 304 || body != "" {
			t.Errorf("%s is sent again: %d, %d bytes", path, status, len(body))
		}
	}
	_, head, _ := a.send("GET", "pulls", nil, "", nil)
	a.gets(200, "POST", "pulls/alex/atlas/213/close", nil, "closed")
	if status, _, _ := a.send("GET", "pulls", nil, head.Get("ETag"), nil); status != 200 {
		t.Errorf("a list that changed is answered %d", status)
	}
}

// An app that no browser can come back to asks until the owner has said yes, and has nothing but its secret.
func TestAnAppThatNothingComesBackToAsksUntilItIsLetIn(t *testing.T) {
	w := signedIn(t)
	a := &app{world: w}
	alone := PairIn{Verifier: secret}
	a.gets(409, "POST", "pair", alone, "not_yet")
	answer := func(yes bool) {
		t.Helper()
		var got PairGo
		if code, text := w.ask("POST", "/auth/pair", PairAsk{Name: "A script", Challenge: hashed(secret), Yes: yes}, &got); code != 200 || got.Go != "" {
			t.Fatalf("%d %s", code, text)
		}
	}
	answer(true)
	a.gets(409, "POST", "pair", PairIn{Verifier: "another-secret-0123456789-0123456789-0123456789"}, "not_yet")
	var in Paired
	if status, _, text := a.send("POST", "pair", alone, "", &in); status != 200 || in.Name != "A script" {
		t.Fatalf("%d %s", status, text)
	}
	a.gets(409, "POST", "pair", alone, "not_yet") // (it works once)
	a.token = in.Token
	a.gets(200, "GET", "home", nil, "needs")
	a.token = ""
	answer(false)
	a.gets(401, "POST", "pair", alone, "old_code")
	// Whoever asks without a secret of the right shape is not asked about at all.
	if code, text := w.ask("POST", "/auth/pair", PairAsk{Name: "x", Challenge: "short", Yes: true}, nil); code != 400 {
		t.Errorf("%d %s", code, text)
	}
}

func TestNoticesAreKeptForAppsWhateverNtfyIsToldTo(t *testing.T) {
	a := signedIn(t).letIn()
	list := func(after string) (n Notices) { a.send("GET", "notices"+after, nil, "", &n); return n }
	before := list("")
	for _, n := range before.Notices {
		if time.Since(a.theRun(n.Run).Ended) > news {
			t.Errorf("an old failure is told as news: %+v", n)
		}
	}
	red := func(id int64) Run { return Run{Repo: "alex/lantern", ID: id, Mode: "main", State: "failed"} }
	p := a.known("alex/harbor#41")
	a.s.notify.ready(&p)
	a.s.notify.ready(&p)
	a.s.notify.main(red(7), "passed")
	got := list("?after=" + itoa(before.Last))
	if len(got.Notices) != 2 || got.Notices[0].What != "ready" || got.Notices[0].Commit != p.Commit || got.Notices[0].Pull != 41 || got.Notices[1].Run != 7 || got.Last != got.Notices[1].ID {
		t.Errorf("after two things: %+v", got)
	}
	if again := list("?after=" + itoa(got.Last)); len(again.Notices) != 0 || again.Last != got.Last {
		t.Errorf("and once they were read: %+v", again)
	}
	many := ""
	for i := range 2 * noticesKept {
		many += `{"id":` + itoa(got.Last+int64(i)+1) + `,"kind":"ci","what":"failed"}` + "\n"
	}
	if err := a.s.store.write("notices.jsonl", []byte(many)); err != nil {
		t.Fatal(err)
	}
	a.s.notify.main(red(8), "passed")
	a.s.notify.main(red(9), "passed")
	all := list("")
	if n := len(a.s.store.notices()); n > 2*noticesKept || len(all.Notices) != noticesKept {
		t.Errorf("%d are kept and %d given", n, len(all.Notices))
	}
	if !slices.IsSortedFunc(all.Notices, func(a, b Notice) int { return int(a.ID - b.ID) }) {
		t.Error("they are not in their order")
	}
	a.gets(400, "GET", "notices?after=yesterday", nil, "bad_request")
}

// openapi.json is what apps are made from. A change to it is a change for them: it may grow.
func TestTheDescriptionIsTheOneInTheRepository(t *testing.T) {
	w := start(t)
	now, err := json.MarshalIndent(openAPI(w.s.api), "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	now = append(now, '\n')
	if os.Getenv("UPDATE_GOLDEN") != "" {
		if err := os.WriteFile("openapi.json", now, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if had, _ := os.ReadFile("openapi.json"); string(had) != string(now) {
		t.Error("openapi.json is not what is served: UPDATE_GOLDEN=1 go test -run TheDescription . writes it anew; look at what changes for apps")
	}
	seen := map[string]bool{}
	for _, r := range w.s.api {
		if !strings.HasPrefix(r.path, "/api/v1/") {
			continue
		}
		if r.id == "" || r.says == "" || seen[r.id] {
			t.Errorf("%s %s has no name of its own, or says nothing", r.method, r.path)
		}
		seen[r.id] = true
	}
}

func TestEveryStateHasAWord(t *testing.T) {
	for typ, fields := range map[reflect.Type][]string{reflect.TypeFor[Pull](): {"State", "Merge", "Review"}, reflect.TypeFor[Run](): {"State"}, reflect.TypeFor[Test](): {"Verdict"}} {
		for _, name := range fields {
			f, _ := typ.FieldByName(name)
			for one := range strings.SplitSeq(f.Tag.Get("one"), ",") {
				if words.State[one] == "" {
					t.Errorf("%s of %s has no word for %s", name, typ.Name(), one)
				}
				if name == "Merge" && one != "ready" && words.NotYet[one] == "" {
					t.Errorf("nothing says why one that is %s cannot be merged", one)
				}
			}
		}
	}
	mode, _ := reflect.TypeFor[Run]().FieldByName("Mode")
	for one := range strings.SplitSeq(mode.Tag.Get("one"), ",") {
		if words.Mode[one] == "" {
			t.Errorf("no word for a run that is %s", one)
		}
	}
}

func TestABrowserWithAnAppsTokenIsTheApp(t *testing.T) {
	a := signedIn(t).letIn()
	jar, _ := cookiejar.New(nil)
	a.world.c = &http.Client{Jar: jar}
	jar.SetCookies(mustURL(a.web.URL), []*http.Cookie{{Name: cookieName, Value: a.token}})
	a.must(401, "GET", "home", nil, "signed_out") // an app's token is no browser's
}
