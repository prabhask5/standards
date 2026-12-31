package main

import (
	"compress/gzip"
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
	Pushes  []Pushed                   `json:"pushes"`  // what a phone is sent, one of each kind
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

// everyPush is one notification of each kind there is, as a phone gets them.
func everyPush(t *testing.T) []Pushed {
	store := must(openStore(t.TempDir()))
	n, phone := ringer(t, store)
	rules(t, store, func(n *Notify) {
		n.Rules = map[string]string{"needs": "instant", "ci": "instant", "system": "instant", "iphone": "instant", "merged": "instant"}
	})
	n.waits = func() int { return 3 }
	next := func(say func()) {
		t.Helper()
		had := len(phone.got("iphone"))
		say()
		n.sends.Wait()
		if len(phone.got("iphone")) != had+1 {
			t.Fatalf("nothing came after %d", had)
		}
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
		h := shelf{}
		if err := json.Unmarshal(must(json.Marshal(fakegithub.Shelf(time.Now()))), &h); err != nil {
			t.Fatal(err)
		}
		b := h.board()
		if change != nil {
			change(b)
		}
		return b
	}
	apps := func(had, now func(*phoneBoard)) {
		next(func() { n.phones(board(had), board(now), nil, time.Now()) })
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
	mended := atlas(8, "fix", "passed", "Nightly fix: restore@fedora")
	mended.Settled, mended.Ended = &Settled{Of: 5}, time.Now()
	next(func() { n.settled(mended, &After{State: "fixed", Run: 8}) })
	next(func() {
		n.ours("alex/atlas", atlas(9, "nightly", "failed", "Nightly"), After{Ours: []string{"restore@fedora"}})
	})
	broken := reconcilerNotice("alex/standards", "https://github.com/alex/standards/actions/runs/10", false)
	broken.Text = "At alex/atlas: its rule for main could not be set. GitHub answered 403."
	next(func() { n.send(broken) })
	next(func() { n.send(reconcilerNotice("alex/standards", broken.URL, true)) })
	next(func() { n.send(githubNotice(false)) })
	next(func() { n.send(githubNotice(true)) })
	next(func() {
		n.send(*macNotice(MacSays{Trouble: "the lock does not hold: code of an app could read a file of yours"}))
	})
	next(func() { n.send(*macNotice(MacSays{Wants: []string{"iphone turn"}})) })
	next(func() {
		n.unreviewed(&Pull{Repo: "alex/harbor", Number: 43, Commit: "aaa", Merge: "review", Title: "Orders keep their time zone", URL: "https://github.com/alex/harbor/pull/43"})
	})
	next(func() {
		n.unreviewed(&Pull{Repo: "alex/harbor", Number: 44, Commit: "bbb", Merge: "finding", Findings: 1, Title: "Exports can be scheduled", URL: "https://github.com/alex/harbor/pull/44"})
	})
	next(func() { n.signedIn(Browser{ID: "two", Name: "Firefox on Windows"}) })
	next(func() {
		n.merged(&Pull{Repo: "alex/harbor", Number: 39, Commit: "def", Title: "Bump rustls from 0.23.31 to 0.23.32", URL: "https://github.com/alex/harbor/pull/39"})
	})
	sharing := func(phone string) Notice {
		h := shelf{People: []*shelfPerson{{ID: "kim", Name: "Kim", Phone: phone}}, Phones: []*shelfPhone{{ID: "one", Name: "iPhone Air"}, {ID: "two", Name: "iPhone 18 Pro"}}}
		return h.claims(shelfInvite{Person: "kim"}, h.Phones[1], time.Now())
	}
	next(func() { n.say("one", sharing("")) })
	next(func() { n.say("two", sharing("one")) })
	next(func() { n.say("three", leftNotice("Kim", "kim")) })
	all := store.notices()
	next(func() { n.send(inOne([]Notice{all[7], all[4], all[3]})) })
	return phone.got("iphone")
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
	want := []struct {
		sign, title, says string
		silent            bool
	}{
		{"✅", "harbor #41 is ready", "Retries wait longer each time", true},
		{"❌", "atlas: main is red", "Tiles are read once\n✗ unit: import::keeps_the_order\n✗ unit: import::skips_what_is_empty", false},
		{"✅", "atlas: main is green again", "Rows keep their order", true},
		{"❌", "atlas #212 failed", "Import rows on every core\n✗ unit: import::keeps_the_order", false},
		{"⚠️", "atlas #211 is held up", "Nothing of it failed. standards could not finish: download base images", false},
		{"❌", "atlas: the night failed", "✗ unit: restore on ubuntu\nand 2 more", false},
		{"❌", "atlas: a release failed", "Release (minor)", false},
		{"✅", "atlas v1.5.0 is out", "it is published", true},
		{"❌", "atlas: make fuzz", "It failed after 3.4 h, with exit code 2.", false},
		{"✅", "Lantern 1.6.0 is ready", "Tap a day in the calendar to write into it, and 2 more.", true},
		{"✅", "Your iPhone is added", "Both apps are signed for it.", true},
		{"⚠️", "Harbor opens until " + time.Now().UTC().AddDate(0, 0, 24).Format("2 January"), "A new signature is ready", false},
		{"❌", "Lantern 1.6.0 couldn’t be signed", "Apple wants new terms accepted. Accept them, and it goes on by itself. 1.5.0 goes on working.", false},
		{"⚠️", "Apple’s membership ends on " + time.Now().UTC().AddDate(0, 0, 30).Format("2 January"), "the apps stop opening", false},
		{"✅", "atlas: the nightly is fixed", "passed since", true},
		{"⚠️", "atlas: its nightly fails because of standards", "restore@fedora passes with the version of the last green night", false},
		{"❌", "The reconciler failed", "At alex/atlas: its rule for main could not be set.", false},
		{"✅", "The reconciler works again", "held to the standard again", true},
		{"⚠️", "GitHub cannot be read", "Not for 15 minutes.", false},
		{"✅", "GitHub is read again", "Everything is current.", true},
		{"❌", "Your Mac does nothing", "The lock does not hold", false},
		{"⚠️", "A new version may do more on your Mac", "It waits for your yes.", false},
		{"⚠️", "harbor #43 waits for a review", "Orders keep their time zone: CI passed an hour ago, and nobody has come to review it.", false},
		{"⚠️", "harbor #44: 1 finding is open", "Exports can be scheduled: it is yours to decide.", false},
		{"⚠️", "New sign-in", "Firefox on Windows signed in to standards. If that was not you, sign it out in Settings.", false},
		{"✅", "harbor #39 merged by itself", "Bump rustls from 0.23.31 to 0.23.32", true},
		{"✅", "Kim opened your link", "Their iPhone 18 Pro is on the list now.", true},
		{"⚠️", "Kim has a new iPhone", "Their iPhone 18 Pro waits until you allow it.", false},
		{"✅", "Kim took their iPhone off", "Nothing is shared with them any more.", true},
		{"❌", "3 things from CI", "❌ atlas #212 failed\n⚠️ atlas #211 is held up\n✅ atlas v1.5.0 is out", false},
	}
	got := everyPush(t)
	if len(got) != len(want) {
		t.Fatalf("%d pushes, not %d", len(got), len(want))
	}
	for i, x := range want {
		m := got[i]
		if m.Title != x.sign+" "+x.title || !strings.Contains(m.Text, x.says) || m.Silent != x.silent || m.Badge != 3 || m.Tag == "" || !strings.HasPrefix(m.Link, "/") {
			t.Errorf("notification %d is %+v", i, m)
		}
		if elsewhere := i == 12 || i == 13 || x.title == "The reconciler failed"; elsewhere != (m.Go != nil) || elsewhere && strings.HasPrefix(m.Go.URL, "https://ci.example.com/") {
			t.Errorf("notification %d leads to %+v", i, m.Go)
		}
		if i < 9 && !strings.HasPrefix(m.URL, "https://github.com/alex/") {
			t.Errorf("notification %d does not lead to GitHub: %q", i, m.URL)
		}
	}
}

// At home nothing stands in front of the dashboard that would make its files smaller.
func TestTheFilesArePacked(t *testing.T) {
	long := strings.Repeat("the same line again\n", 500)
	h := page(http.FS(fstest.MapFS{"index.html": {Data: []byte("<html><head></head>" + long)}, "assets/a.js": {Data: []byte(long)}, "assets/f.woff2": {Data: []byte(long)}, "sw.js": {Data: []byte("__VERSION__" + long)}}))
	for path, packs := range map[string]bool{"/": true, "/runs": true, "/assets/a.js": true, "/demo/assets/a.js": true, "/sw.js": true, "/assets/f.woff2": false} {
		for _, takes := range []string{"gzip, br", ""} {
			for range 2 { // (the second time from what was kept)
				w, r := httptest.NewRecorder(), httptest.NewRequest("GET", path, nil)
				r.Header.Set("Accept-Encoding", takes)
				h.ServeHTTP(w, r)
				var body io.Reader = w.Body
				size := w.Body.Len()
				if got := w.Header().Get("Content-Encoding") == "gzip"; got != (packs && takes != "") {
					t.Fatalf("%s for %q is packed: %v", path, takes, got)
				} else if got {
					body = must(gzip.NewReader(body))
					if size > len(long)/10 {
						t.Errorf("%s is still %d bytes", path, size)
					}
				}
				if text := string(must(io.ReadAll(body))); w.Code != 200 || !strings.Contains(text, long) || packs && w.Header().Get("Content-Type") == "" {
					t.Errorf("%s for %q: %d, %d bytes", path, takes, w.Code, len(text))
				}
			}
		}
	}
}

func TestTheDemoHasAnAddressOfItsOwn(t *testing.T) {
	h := page(http.FS(fstest.MapFS{
		"index.html":           {Data: []byte(`<html><head><link rel="manifest" href="./manifest.webmanifest"><script src="./assets/a.js"></script></head></html>`)},
		"assets/a.js":          {Data: []byte("a()")},
		"manifest.webmanifest": {Data: []byte("{}")},
		"demo.webmanifest":     {Data: []byte(`{"demo":1}`)},
		"sw.js":                {Data: []byte("const V = \"__VERSION__\"")},
	}))
	get := func(path string) (int, http.Header, string) {
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		return w.Code, w.Header(), w.Body.String()
	}
	for path, src := range map[string]string{"/": "/assets/a.js", "/pulls/alex/atlas/212": "/assets/a.js", "/demo": "/demo/assets/a.js", "/demo/pulls/alex/atlas/212": "/demo/assets/a.js", "/demonstration": "/assets/a.js"} {
		if code, _, text := get(path); code != 200 || !strings.Contains(text, `src="`+src+`"`) || !strings.Contains(text, `name="version"`) {
			t.Errorf("%s: %d %s", path, code, text)
		}
	}
	if _, _, text := get("/demo/runs"); !strings.Contains(text, `href="/demo/demo.webmanifest"`) {
		t.Errorf("the demo is installed as %s", text)
	}
	for path, says := range map[string]string{"/assets/a.js": "a()", "/demo/assets/a.js": "a()", "/demo/demo.webmanifest": `{"demo":1}`} {
		code, head, text := get(path)
		if code != 200 || text != says {
			t.Errorf("%s: %d %s", path, code, text)
		}
		if named := strings.Contains(path, "/assets/"); named != strings.Contains(head.Get("Cache-Control"), "immutable") || !named && head.Get("Cache-Control") != "private, no-cache" {
			t.Errorf("%s may be kept: %q", path, head.Get("Cache-Control"))
		}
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
	// Each has a service worker of its own, which is of this version.
	for path, scope := range map[string]string{"/sw.js": "/", "/demo/sw.js": "/demo"} {
		if code, head, text := get(path); code != 200 || text != `const V = "`+version()+`"` || head.Get("Service-Worker-Allowed") != scope || head.Get("Cache-Control") != "private, no-cache" {
			t.Errorf("%s: %d %s %v", path, code, text, head)
		}
	}
}
