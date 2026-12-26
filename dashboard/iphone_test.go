package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// word is one the page signs.
func (w *world) pageWord(change M) string {
	says := M{"iss": fakegithub.AppsPage, "aud": "standards-dashboard", "exp": time.Now().Add(time.Minute).Unix()}
	for k, v := range change {
		says[k] = v
	}
	return fakegithub.Sign(says)
}

func (w *world) page(path, word string, body []byte) (int, string) {
	w.t.Helper()
	req, _ := http.NewRequest("POST", w.web.URL+path, bytes.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+word)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer res.Body.Close()
	var b bytes.Buffer
	_, _ = b.ReadFrom(res.Body)
	return res.StatusCode, b.String()
}

// board has the page say what it has: the story's, changed.
func (w *world) board(change func(M)) string {
	w.t.Helper()
	raw, _ := json.Marshal(fakegithub.Board(w.fake.Now))
	b := M{}
	_ = json.Unmarshal(raw, &b)
	if change != nil {
		change(b)
	}
	raw, _ = json.Marshal(b)
	code, text := w.page("/hooks/iphone", w.pageWord(nil), raw)
	if code != 200 {
		w.t.Fatalf("the page was answered %d %s", code, text)
	}
	return text
}

func appOf(b M, n int) M { return b["apps"].([]any)[n].(map[string]any) }

func (w *world) icon(id string) {
	w.t.Helper()
	if code, text := w.page("/hooks/iphone?icon="+id, w.pageWord(nil), []byte("\x89PNG\r\n\x1a\n and more")); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
}

func (w *world) phones() Phones {
	w.t.Helper()
	var p Phones
	w.ask("GET", "iphone", nil, &p)
	return p
}

func TestOnlyThePageSaysWhatItHas(t *testing.T) {
	w := signedIn(t)
	for name, word := range map[string]string{
		"nobody": "", "another issuer": w.pageWord(M{"iss": "https://evil.example.com"}), "for somebody else": w.pageWord(M{"aud": "x"}),
		"one that has ended": w.pageWord(M{"exp": time.Now().Add(-time.Minute).Unix()}), "not a word": "a.b.c",
	} {
		if code, _ := w.page("/hooks/iphone", word, []byte("{}")); code != 401 {
			t.Errorf("%s was answered %d", name, code)
		}
	}
	for body, status := range map[string]int{"nothing": 400, `{"apps":[{"id":"../../settings"}]}`: 400} {
		if code, _ := w.page("/hooks/iphone", w.pageWord(nil), []byte(body)); code != status {
			t.Errorf("%s was answered %d", body, code)
		}
	}
	for path, body := range map[string]string{"?icon=../settings": "\x89PNG\r\n\x1a\n", "?icon=harbor": "<svg>"} {
		if code, _ := w.page("/hooks/iphone"+path, w.pageWord(nil), []byte(body)); code != 400 {
			t.Errorf("%s was answered %d", path, code)
		}
	}
	if n := len(w.phones().Apps); n != 2 {
		t.Errorf("%d apps are there", n)
	}
}

func TestTheAppsAsTheirPageHasThem(t *testing.T) {
	w := signedIn(t)
	if said := w.board(nil); !strings.Contains(said, `["harbor","lantern"]`) {
		t.Errorf("the icons that are missing: %s", said)
	}
	w.icon("harbor")
	if said := w.board(nil); !strings.Contains(said, `["lantern"]`) {
		t.Errorf("the icon that is missing: %s", said)
	}
	p := w.phones()
	h := p.of("alex/harbor")
	if h == nil || h.Newest.Version != "1.3.0" || h.Page != "https://get.example.com/apps/harbor" || len(h.Earlier) != 2 || h.Installed[0].Name != "iPhone 18 Pro" || h.Installed[0].Newer || !h.Pushes {
		t.Errorf("%+v", h)
	}
	w.must(200, "GET", h.Icon, nil, "PNG")
	w.must(404, "GET", "iphone/other/icon", nil, "")
	if code, _ := w.page(h.Icon, "", nil); code == 200 {
		t.Error("a stranger got an icon")
	}
	// A restart knows them still.
	w.s.watch.keep()
	again := newState()
	if err := w.s.store.load("cache.json", again); err != nil || again.Board.app("harbor") == nil || again.Icons["harbor"] != 1 {
		t.Errorf("after a restart: %v", err)
	}
}

func TestWhatWaitsOnAnIPhone(t *testing.T) {
	w := signedIn(t)
	kinds := func() (out []string) {
		var h Home
		w.ask("GET", "home", nil, &h)
		for _, n := range h.Needs {
			if n.URL != "" {
				out = append(out, n.Kind+": "+n.Title+" / "+n.Text)
			}
		}
		return out
	}
	is := func(want ...string) {
		t.Helper()
		if got := kinds(); !slices.Equal(got, want) {
			t.Errorf("it says %q, not %q", got, want)
		}
	}
	is()
	has := func(a M, version string, build int, ends int) {
		h := a["here"].([]any)[0].(map[string]any)
		h["version"], h["build"], h["ends"] = version, build, time.Now().UTC().AddDate(0, 0, ends).Format(time.DateOnly)
	}
	w.board(func(b M) { has(appOf(b, 1), "1.4.0", 12, 300) })
	is("app: Lantern 1.5.0 is ready / You have 1.4.0.")
	w.board(func(b M) { has(appOf(b, 1), "1.5.0", 13, 24) })
	is("renew: Lantern opens until " + time.Now().UTC().AddDate(0, 0, 24).Format("2 January") + " / Signed again. Install it once.")
	w.board(func(b M) { has(appOf(b, 1), "1.5.0", 13, 40) })
	is()
	terms := M{"title": "Apple wants new terms accepted", "text": "Nothing can be signed until then.", "link": M{"name": "x", "url": "https://developer.apple.com/account"}, "again": false, "tries": 1, "since": time.Now().UnixMilli()}
	w.board(func(b M) {
		for i := range 2 {
			appOf(b, i)["making"] = M{"version": "1.6.0", "step": 0, "of": 26, "word": "signing", "at": 1, "trouble": terms}
		}
	})
	is("apple: Apple wants new terms accepted / Nothing can be signed until then.")
	w.board(func(b M) {
		appOf(b, 1)["making"] = M{"version": "1.6.0", "step": 7, "of": 26, "word": "signing", "at": 1}
	})
	var h Home
	w.ask("GET", "home", nil, &h)
	if len(h.Signs) != 1 || h.Signs[0].Name != "Lantern 1.6.0" || h.Signs[0].It.Step != 7 {
		t.Errorf("what is being signed: %+v", h.Signs)
	}
}

func TestWhatCanBePressedOnAnApp(t *testing.T) {
	w := signedIn(t)
	sent := func(want ...string) {
		t.Helper()
		for _, x := range want {
			if !w.fake.Did(x) {
				t.Errorf("%s was not asked of GitHub", x)
			}
		}
	}
	const sign = "POST repos/alex/standards/actions/workflows/iphone.yml/dispatches"
	w.must(200, "POST", "iphone/harbor/try", M{"pull": 41}, "harbor")
	sent(sign)
	if got := w.fake.Wanted; !slices.Equal(got, []string{"try 1 41"}) {
		t.Errorf("wanted: %q", got)
	}
	var p PullPhone
	w.ask("GET", "pulls/alex/harbor/41/iphone", nil, &p)
	if p.State != "waiting" || p.Page != "https://get.example.com/apps/harbor/41" {
		t.Errorf("after it was asked for: %+v", p)
	}
	w.must(200, "POST", "iphone/lantern/back", M{"version": "1.3.0"}, `"state":"waiting"`)
	w.must(409, "POST", "iphone/lantern/back", M{"version": "0.1.0"}, "not kept any more")
	w.must(200, "POST", "iphone/lantern/withdraw", M{"version": "1.5.0"}, "")
	w.must(409, "POST", "iphone/lantern/withdraw", M{"version": "1.4.0"}, "not the newest")
	if got := w.fake.Wanted; !slices.Equal(got, []string{"try 1 41", "back 2 1.3.0", "gone 2 1.5.0"}) {
		t.Errorf("wanted: %q", got)
	}
	w.must(409, "POST", "iphone/lantern/release", M{"kind": "minor"}, "everything that was merged is in 1.5.0")
	w.fake.Set(func() { w.fake.App["alex/lantern"] = []M{{"sha": "one"}, {"sha": "two"}} })
	w.s.watch.one(t.Context(), "alex/lantern"+keyAbout)
	if n := w.phones().of("alex/lantern").Changes; n != 2 {
		t.Errorf("%d changes since", n)
	}
	w.must(409, "POST", "iphone/lantern/release", M{"kind": "major"}, "a minor or a patch")
	w.must(200, "POST", "iphone/lantern/release", M{"kind": "patch"}, "lantern")
	sent("POST repos/alex/lantern/actions/workflows/ci.yml/dispatches")
	w.must(200, "POST", "iphone/lantern/pushes", M{"on": false}, `"pushes":false`)
	w.must(200, "POST", "iphone/lantern/pushes", M{"on": true}, `"pushes":true`)
	w.must(404, "POST", "iphone/lantern/delete", M{}, "")
	w.must(404, "POST", "iphone/none/try", M{"pull": 1}, "")
	w.must(200, "GET", "audit", nil, `"action":"pushes off","target":"Lantern"`)
}

func TestWhatAPullRequestMakesOfTheApp(t *testing.T) {
	w := signedIn(t)
	ask := func(at string) (p PullPhone) {
		w.ask("GET", "pulls/"+at+"/iphone", nil, &p)
		return p
	}
	p := ask("alex/harbor/41")
	if p.State != "try" || p.App.Name != "Harbor" || p.Pictures.Taken != 8 || p.Pictures.Changed != 5 || len(p.Pictures.Steps) != 3 || !slices.Equal(p.Pictures.Gone, []string{"old-list"}) {
		t.Errorf("%+v %+v", p, p.Pictures)
	}
	first := p.Pictures.Steps[0].Day
	if at := "/api/v1/pictures/alex/harbor/" + strings.Repeat("4", 40) + "/"; first.Now != at+"waiting-day.png" || first.Before != at+"before/waiting-day.png" || p.Pictures.Steps[1].Day.Before != "" || p.Pictures.Steps[2].Day != nil {
		t.Errorf("%+v", p.Pictures.Steps)
	}
	w.board(func(b M) {
		v := appOf(b, 0)["previews"].([]any)[0].(map[string]any)
		v["ready"], v["size"] = true, 18_000_000
	})
	if p = ask("alex/harbor/41"); p.State != "ready" || p.Size != 18_000_000 {
		t.Errorf("%+v", p)
	}
	if p = ask("alex/atlas/212"); p.State != "none" || p.App != nil || p.Pictures != nil {
		t.Errorf("a repository without an app: %+v", p)
	}
}

func TestPushesAboutApps(t *testing.T) {
	w := signedIn(t)
	now := time.Now()
	last := func(n int) []Notice {
		all := w.s.store.notices()
		return all[max(0, len(all)-n):]
	}
	begin := len(w.s.store.notices())
	if begin != 0 {
		t.Fatalf("a page that is heard for the first time pushes: %+v", last(9))
	}
	newer := func(b M) {
		n := appOf(b, 1)["newest"].(map[string]any)
		n["version"], n["build"], n["at"] = "1.6.0", 15, now.UnixMilli()
	}
	w.board(newer)
	w.board(newer) // (the page says everything again every hour)
	x := last(2)
	if len(x) != 1 || x[0].Title != "Lantern 1.6.0 is ready" || x[0].Text != "Tap a day in the calendar to write into it, and 2 more." || x[0].Go.URL != "https://get.example.com/apps/lantern" || x[0].Link != "/repos/alex/lantern" {
		t.Errorf("a new version: %+v", x)
	}
	w.board(func(b M) { b["phones"].([]any)[0].(map[string]any)["state"] = "signing" })
	w.board(nil)
	if x = last(1); x[0].Title != "Your iPhone is added" || x[0].Text != "Both apps are signed for it." {
		t.Errorf("an iPhone: %+v", x)
	}
	again := M{"title": "Signing did not finish", "text": "It is tried again by itself.", "again": true, "since": 1}
	had := len(w.s.store.notices())
	for tries := 1; tries <= 4; tries++ {
		again["tries"] = tries
		w.board(func(b M) { appOf(b, 1)["making"] = M{"version": "1.6.1", "word": "signing", "trouble": again} })
		if got := len(w.s.store.notices()) - had; got != map[bool]int{true: 1, false: 0}[tries >= 3] {
			t.Errorf("after %d tries %d pushes", tries, got)
		}
	}
	if x = last(1); x[0].Title != "Lantern 1.6.1 couldn’t be signed" || x[0].Mood != "bad" || x[0].Go != nil || x[0].loud() != 4 {
		t.Errorf("trouble: %+v", x)
	}
	// What is left, day by day: once at each of the five.
	b := w.s.watch.state.Board
	b.Apple.Membership = now.UTC().AddDate(0, 0, 45).Format(time.DateOnly)
	b.Apps[0].Here[0].Ends = now.UTC().AddDate(0, 0, 40).Format(time.DateOnly)
	b.Apps[1].Making, b.Apps[1].Here = nil, nil
	had = len(w.s.store.notices())
	on := []int{}
	for d := range 60 {
		was := len(w.s.store.notices())
		w.s.notify.phones(b, b, "https://get.example.com/apps", nil, now.AddDate(0, 0, d))
		for range len(w.s.store.notices()) - was {
			on = append(on, d)
		}
	}
	if want := []int{10, 15, 26, 33, 37, 38, 39}; !slices.Equal(on, want) {
		t.Errorf("pushes came on the days %v, not %v", on, want)
	}
	if n := w.s.store.notices()[had]; !strings.HasPrefix(n.Title, "Harbor opens until ") || n.Mood != "caution" {
		t.Errorf("%+v", n)
	}
	// An app the owner made quiet.
	had = len(w.s.store.notices())
	w.must(200, "POST", "iphone/lantern/pushes", M{"on": false}, "")
	w.board(func(b M) { newer(b); appOf(b, 1)["newest"].(map[string]any)["version"] = "1.7.0" })
	if len(w.s.store.notices()) != had {
		t.Errorf("a quiet app: %+v", last(1))
	}
}

func TestARuleThatIsNotThereYet(t *testing.T) {
	old := Notify{Rules: map[string]string{"needs": "batched", "ci": "off"}}
	if old.rule("iphone") != "instant" || old.rule("ci") != "off" || old.rule("system") != "" {
		t.Error("settings from before there were apps")
	}
}
