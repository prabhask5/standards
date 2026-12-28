package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"regexp"
	"strings"
	"sync"
	"testing"
	"testing/fstest"
	"time"

	"standards/dashboard/fakegithub"
)

// The demo (/demo) runs in the browser alone, on what this program answers over the invented GitHub: recorded
// here, so that it has every field the real answers have. Its times are moved to the present when it is opened.
const recording = "web/src/demo/story.json"

// Story is that recording.
type Story struct {
	At      time.Time                  `json:"at"`
	Answers map[string]json.RawMessage `json:"answers"` // by path, as the page asks
	Pushes  []json.RawMessage          `json:"pushes"`  // what ntfy is sent, one of each kind
}

func record(t *testing.T) Story {
	w := signedIn(t)
	story := Story{At: time.Now().UTC(), Answers: map[string]json.RawMessage{}, Pushes: everyPush(t)}
	get := func(path string, into any) {
		var raw json.RawMessage
		if code, text := w.ask("GET", path, nil, &raw); code != 200 {
			t.Fatalf("%s: %d %s", path, code, text)
		}
		story.Answers[path] = raw
		if into != nil {
			if err := json.Unmarshal(raw, into); err != nil {
				t.Fatal(err)
			}
		}
	}
	var repos []Repo
	var pulls []Pull
	var runs struct{ Runs []Run }
	var tests struct{ Tests []TestLine }
	for path, into := range map[string]any{"home": nil, "repos": &repos, "pulls": &pulls, "pulls/past?most=100": nil, "runs?most=400": &runs,
		"tests?most=5000": &tests, "standards": nil, "iphone": nil, "settings": nil, "settings/hooks": nil, "audit": nil} {
		get(path, into)
	}
	for _, p := range pulls {
		at := fmt.Sprintf("pulls/%s/%d", p.Repo, p.Number)
		get(at, nil)
		get(at+"/files", nil)
		get(at+"/iphone", nil)
	}
	// Two of every kind of run of every repository; the page of another shows the suites of the like one.
	kinds := map[string]int{}
	for _, r := range runs.Runs {
		kind := strings.Join([]string{r.Repo, r.Mode, r.State}, " ")
		if kinds[kind]++; kinds[kind] <= 2 {
			get(fmt.Sprintf("runs/%s/%d", r.Repo, r.ID), nil)
		}
	}
	for _, x := range tests.Tests {
		get("tests/"+x.Repo+"?test="+url.QueryEscape(x.Suite+"::"+x.ID), nil)
	}
	of := []string{""}
	for _, r := range repos {
		if r.Pipeline != "none" {
			of = append(of, r.Name)
		}
	}
	for _, repo := range of {
		for _, days := range []int{7, 30, 84} {
			get(fmt.Sprintf("metrics?repo=%s&days=%d", repo, days), nil)
		}
	}
	return story
}

// everyPush is one push of each kind there is, as ntfy gets them.
func everyPush(t *testing.T) []json.RawMessage {
	var mu sync.Mutex
	got := []json.RawMessage{}
	topic := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		mu.Lock()
		defer mu.Unlock()
		got = append(got, body)
	}))
	defer topic.Close()
	store, err := openStore(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	if err := store.Change(func(v *Settings) error {
		v.Notify.URL, v.Notify.Rules = topic.URL+"/topic", map[string]string{"needs": "instant", "ci": "instant", "system": "instant", "iphone": "instant"}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	n := newNotifier(store, "https://ci.example.com")
	next := func(say func()) {
		t.Helper()
		mu.Lock()
		had := len(got)
		mu.Unlock()
		say()
		for range 300 {
			mu.Lock()
			now := len(got)
			mu.Unlock()
			if now > had {
				return
			}
			time.Sleep(10 * time.Millisecond)
		}
		t.Fatalf("nothing came after %d pushes", had)
	}
	atlas := func(id int64, mode, state, title string) Run {
		return Run{Repo: "alex/atlas", ID: id, Attempt: 1, Mode: mode, State: state, Title: title, Branch: "main", URL: "https://github.com/alex/atlas/actions/runs/" + itoa(id)}
	}
	broke := func(id int64, tests ...string) {
		j := JobRec{ID: "unit", Suite: "unit"}
		for _, x := range tests {
			j.Tests = append(j.Tests, Test{Name: x, Verdict: "failed"})
		}
		data, _ := json.Marshal(Record{Repository: "alex/atlas", RunID: itoa(id), Jobs: []JobRec{j}})
		if err := store.keepRecord("alex/atlas", id, data); err != nil {
			t.Fatal(err)
		}
	}
	broke(2, "import::keeps_the_order", "import::skips_what_is_empty")
	broke(3, "import::keeps_the_order")
	broke(5, "restore on fedora", "restore on arch", "restore on ubuntu", "restore on debian", "fuzz: tiles")
	pr := atlas(3, "pr", "failed", "Import rows on every core")
	pr.Pull = 212
	held := atlas(4, "pr", "standards", "Bump serde from 1.0.219 to 1.0.221")
	held.Pull, held.Incidents = 211, []string{"download base images"}
	next(func() {
		n.ready(&Pull{Repo: "alex/harbor", Number: 41, Commit: "abc", Title: "Retries wait longer each time", URL: "https://github.com/alex/harbor/pull/41"})
	})
	next(func() { n.main(atlas(2, "main", "failed", "Tiles are read once"), "passed") })
	next(func() { n.main(atlas(6, "main", "passed", "Rows keep their order"), "failed") })
	next(func() { n.run(pr) })
	next(func() { n.run(held) })
	next(func() { n.run(atlas(5, "nightly", "failed", "Nightly")) })
	next(func() { n.run(atlas(7, "release", "failed", "Release (minor)")) })
	next(func() {
		n.released("alex/atlas", Release{Tag: "v1.5.0", URL: "https://github.com/alex/atlas/releases/tag/v1.5.0"})
	})
	next(func() {
		l := &line{id: "0123456789abcdef", repo: "alex/atlas", run: "8", stands: Stands{State: "ready"}}
		n.say("command", (&work{Work: Work{N: 1, Do: "run", Run: "make fuzz"}, taken: true, came: &Came{Code: 2, Seconds: 12_300}}).notice(l))
	})
	board := func(change func(*phoneBoard)) *phoneBoard {
		b, raw := &phoneBoard{}, must(json.Marshal(fakegithub.Board(time.Now())))
		if err := json.Unmarshal(raw, b); err != nil {
			t.Fatal(err)
		}
		if change != nil {
			change(b)
		}
		return b
	}
	apps := func(had, now func(*phoneBoard)) {
		next(func() { n.phones(board(had), board(now), fakegithub.AppsPage+"/apps", nil, time.Now()) })
	}
	apps(nil, func(b *phoneBoard) { v := b.Apps[1].Newest; v.Version, v.At = "1.6.0", time.Now().UnixMilli() })
	apps(func(b *phoneBoard) { b.Phones[0].State = "signing" }, nil)
	apps(nil, func(b *phoneBoard) {
		b.Apps[0].Here[0].Ends, b.Apps[0].Newest.Build = time.Now().UTC().AddDate(0, 0, 24).Format(time.DateOnly), 10
	})
	apps(nil, func(b *phoneBoard) {
		terms := &phoneTrouble{}
		_ = json.Unmarshal([]byte(`{"title": "Apple wants new terms accepted", "text": "Accept them, and it goes on by itself.", "link": {"url": "https://developer.apple.com/account"}}`), terms)
		b.Apps[1].Making = &boardMaking{Version: "1.6.0", Trouble: terms}
	})
	apps(nil, func(b *phoneBoard) { b.Apple.Membership = time.Now().UTC().AddDate(0, 0, 30).Format(time.DateOnly) })
	all := store.notices()
	next(func() { n.send(must(store.Settings()).Notify, inOne([]Notice{all[7], all[4], all[3]})) })
	return got
}

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}

// What was recorded is read into what the program answers today and written again: a field that is gone, or one
// that is new, makes a difference.
func TestTheDemoIsWhatTheProgramAnswers(t *testing.T) {
	if os.Getenv("UPDATE_GOLDEN") != "" {
		data, err := json.MarshalIndent(record(t), "", "  ") // (so that a change of it can be read)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(recording, append(data, '\n'), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	data, err := os.ReadFile(recording)
	if err != nil {
		t.Fatal(err)
	}
	var story Story
	if err := json.Unmarshal(data, &story); err != nil {
		t.Fatal(err)
	}
	const again = "make it again: UPDATE_GOLDEN=1 go test -run TheDemo ."
	s := signedIn(t).s
	given := func(path string) reflect.Type {
		at := strings.Split("/api/v1/"+strings.SplitN(path, "?", 2)[0], "/")
		for _, r := range s.api {
			want := strings.Split(r.path, "/")
			same := r.method == "GET" && len(want) == len(at)
			for i := 0; same && i < len(at); i++ {
				same = want[i] == at[i] || strings.HasPrefix(want[i], "{")
			}
			if same {
				return r.gives
			}
		}
		return nil
	}
	for path, raw := range story.Answers {
		kind := given(path)
		if kind == nil {
			t.Fatalf("nothing answers %s any more: %s", path, again)
		}
		now := reflect.New(kind)
		d := json.NewDecoder(strings.NewReader(string(raw)))
		d.DisallowUnknownFields()
		if err := d.Decode(now.Interface()); err != nil {
			t.Fatalf("%s: %v: %s", path, err, again)
		}
		out, _ := json.Marshal(now.Interface())
		var a, b any
		_ = json.Unmarshal(raw, &a)
		_ = json.Unmarshal(out, &b)
		if !reflect.DeepEqual(a, b) {
			t.Fatalf("%s has other fields today: %s", path, again)
		}
	}
	for _, path := range []string{"home", "repos", "pulls", "runs?most=400", "tests?most=5000", "standards", "settings", "settings/hooks", "audit"} {
		if story.Answers[path] == nil {
			t.Errorf("%s was not recorded: %s", path, again)
		}
	}
}

func TestEveryPushShowsWhatKindOfNewsItIs(t *testing.T) {
	type button struct{ Action, Label, URL string }
	type message struct {
		Title, Message, Click string
		Priority              int
		Actions               []button
	}
	want := []struct {
		sign, title, says string
		loud              int
	}{
		{"✅", "harbor #41 is ready", "Retries wait longer each time", 3},
		{"❌", "atlas: main is red", "Tiles are read once\n✗ unit: import::keeps_the_order\n✗ unit: import::skips_what_is_empty", 4},
		{"✅", "atlas: main is green again", "Rows keep their order", 2},
		{"❌", "atlas #212 failed", "Import rows on every core\n✗ unit: import::keeps_the_order", 3},
		{"⚠️", "atlas #211 is held up", "Nothing of it failed. standards could not finish: download base images", 3},
		{"❌", "atlas: the night failed", "✗ unit: restore on ubuntu\nand 2 more", 3},
		{"❌", "atlas: a release failed", "Release (minor)", 4},
		{"✅", "atlas v1.5.0 is out", "it is published", 3},
		{"❌", "atlas: make fuzz", "It failed after 3.4 h, with exit code 2.", 4},
		{"✅", "Lantern 1.6.0 is ready", "Tap a day in the calendar to write into it, and 2 more.", 3},
		{"✅", "Your iPhone is added", "Both apps are signed for it.", 3},
		{"⚠️", "Harbor opens until " + time.Now().UTC().AddDate(0, 0, 24).Format("2 January"), "A new signature is ready", 3},
		{"❌", "Lantern 1.6.0 couldn’t be signed", "Apple wants new terms accepted. Accept them, and it goes on by itself. 1.5.0 goes on working.", 4},
		{"⚠️", "Apple’s membership ends on " + time.Now().UTC().AddDate(0, 0, 30).Format("2 January"), "the apps stop opening", 3},
		{"❌", "3 things from CI", "❌ atlas #212 failed\n⚠️ atlas #211 is held up\n✅ atlas v1.5.0 is out", 3},
	}
	got := everyPush(t)
	if len(got) != len(want) {
		t.Fatalf("%d pushes, not %d", len(got), len(want))
	}
	for i, x := range want {
		var m message
		if err := json.Unmarshal(got[i], &m); err != nil {
			t.Fatal(err)
		}
		if m.Title != x.sign+" "+x.title || !strings.Contains(m.Message, x.says) || m.Priority != x.loud {
			t.Errorf("push %d is %s", i, got[i])
		}
		if i >= 9 && i < 14 { // it is done elsewhere: there first, and here second
			if len(m.Actions) != 2 || m.Actions[0].URL != m.Click || strings.HasPrefix(m.Click, "https://ci.example.com/") || !strings.HasPrefix(m.Actions[1].URL, "https://ci.example.com/") {
				t.Errorf("push %d leads to %+v", i, m.Actions)
			}
			continue
		}
		if len(m.Actions) == 0 || m.Actions[0].URL != m.Click || !strings.HasPrefix(m.Click, "https://ci.example.com/") {
			t.Errorf("push %d leads to %+v", i, m.Actions)
		}
		if i < 9 && (len(m.Actions) != 2 || !strings.HasPrefix(m.Actions[1].URL, "https://github.com/alex/")) {
			t.Errorf("push %d does not lead to GitHub: %+v", i, m.Actions)
		}
	}
}

func TestTheDemoHasAnAddressOfItsOwnAndIsAModeForTheOthers(t *testing.T) {
	h := page(http.FS(fstest.MapFS{
		"index.html":           {Data: []byte(`<html><head><link rel="manifest" href="./manifest.webmanifest"><script src="./assets/a.js"></script></head></html>`)},
		"assets/a.js":          {Data: []byte("a()")},
		"manifest.webmanifest": {Data: []byte("{}")},
		"demo.webmanifest":     {Data: []byte(`{"demo":1}`)},
	}))
	get := func(path string, on bool) (int, http.Header, string) {
		r := httptest.NewRequest("GET", path, nil)
		if on {
			r.AddCookie(&http.Cookie{Name: demoCookie, Value: "1"})
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w.Code, w.Header(), w.Body.String()
	}
	for path, src := range map[string]string{"/": "/assets/a.js", "/pulls/alex/atlas/212": "/assets/a.js", "/demo": "/demo/assets/a.js", "/demo/pulls/alex/atlas/212": "/demo/assets/a.js", "/demonstration": "/assets/a.js"} {
		if code, _, text := get(path, false); code != 200 || !strings.Contains(text, `src="`+src+`"`) || !strings.Contains(text, `name="version"`) {
			t.Errorf("%s: %d %s", path, code, text)
		}
	}
	if _, _, text := get("/demo/runs", false); !strings.Contains(text, `href="/demo/demo.webmanifest"`) {
		t.Errorf("the demo is installed as %s", text)
	}
	for path, says := range map[string]string{"/assets/a.js": "a()", "/demo/assets/a.js": "a()", "/demo/demo.webmanifest": `{"demo":1}`} {
		for _, on := range []bool{false, true} { // (what a page is made of is served whatever the mode)
			if code, _, text := get(path, on); code != 200 || text != says {
				t.Errorf("%s: %d %s", path, code, text)
			}
		}
	}
	for path, to := range map[string]string{"/": "/demo/", "/runs?state=failed": "/demo/runs?state=failed", "/pair?name=DevRex&back=x%3A%2F%2Fy": "/demo/pair?name=DevRex&back=x%3A%2F%2Fy", "//evil.example.com/x": "/demo/evil.example.com/x"} {
		if code, head, _ := get(path, true); code != 302 || head.Get("Location") != to {
			t.Errorf("%s with the demo on: %d to %q, not %q", path, code, head.Get("Location"), to)
		}
	}
	if code, _, _ := get("/demo/runs", true); code != 200 {
		t.Errorf("the demo sends itself away: %d", code)
	}
	// Nothing of the owner's is behind it, whoever asks: there is no API there.
	res, err := http.Get(signedIn(t).web.URL + "/demo/api/v1/home")
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	if body, _ := io.ReadAll(res.Body); regexp.MustCompile(`"needs"|lantern`).Match(body) {
		t.Errorf("/demo/api/v1/home answers %s", body)
	}
}
