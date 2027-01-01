package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/cookiejar"
	"os"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"
)

// What another program can do here, and what it cannot.

// app is a client with nothing of the browser's, and with a token once it was let in.
type app struct {
	*world
	token, id string
}

// letIn is an app with a token the owner made for it.
func (w *world) letIn() *app {
	w.t.Helper()
	var got TokenMade
	if status, text := w.ask("POST", "tokens", TokenIn{"Pocket  on\niPhone"}, &got); status != 200 {
		w.t.Fatalf("%d %s", status, text)
	}
	return &app{w, got.Token, got.ID}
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

func TestNoticesAreKeptForAppsWhateverTheRulesAre(t *testing.T) {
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

// Whoever looks at a body twice sees the same, on every route.
func TestABodyIsOneThing(t *testing.T) {
	a := signedIn(t).letIn()
	send := func(body string) (int, string) {
		res, said := a.plain("PUT", address("settings/merge-anyway"), M{"Authorization": "Bearer " + a.token, "Content-Type": "application/json"}, body)
		return res.StatusCode, said
	}
	for _, body := range []string{`{"on":false}{}`, `{"on":false} {"on":true}`, `{"on":false} x`} {
		if code, said := send(body); code != 400 || !strings.Contains(said, "something follows it") {
			t.Errorf("%s was answered %d %s", body, code, said)
		}
	}
	if code, said := send("{\"on\":false}\n"); code == 400 {
		t.Errorf("one that ends its line was answered %d %s", code, said)
	}
}
