package main

import (
	"encoding/json"
	"slices"
	"strings"
	"testing"
	"time"

	"standards/dashboard/fakegithub"
)

// shelf has the story's apps, changed, take the place of what there was.
func (w *world) shelf(change func(h *shelf)) {
	w.t.Helper()
	for i, id := range []string{"harbor", "lantern"} {
		if err := w.s.store.write(iconName(id), fakegithub.Icon(i)); err != nil {
			w.t.Fatal(err)
		}
	}
	if err := w.s.shelves(func(h *shelf) error {
		on := h.On
		*h = shelf{}
		if err := json.Unmarshal(must(json.Marshal(fakegithub.Shelf(w.fake.Now))), h); err != nil {
			return err
		}
		h.whole()
		if on != nil {
			h.On = on
		}
		if change != nil {
			change(h)
		}
		return nil
	}); err != nil {
		w.t.Fatal(err)
	}
}

func (w *world) phones() Phones {
	w.t.Helper()
	var p Phones
	w.ask("GET", "iphone", nil, &p)
	return p
}

func TestTheApps(t *testing.T) {
	w := signedIn(t)
	p := w.phones()
	h := p.of("alex/harbor")
	if p.Page != "https://ci.example.com/apps" || h == nil || h.Newest.Version != "1.3.0" || h.Page != "https://ci.example.com/apps/harbor" || len(h.Earlier) != 2 || h.Installed[0].Name != "iPhone 18 Pro" || h.Installed[0].Newer || !h.Pushes ||
		len(h.Previews) != 1 || h.Previews[0].Pull != 41 || h.Previews[0].Ready || h.Here != nil || h.Open != "com.example.harbor://" {
		t.Errorf("%+v", h)
	}
	w.must(200, "GET", h.Icon, nil, "PNG")
	w.must(404, "GET", "iphone/other/icon", nil, "")
	if code, _ := w.another().ask("GET", "iphone/harbor/icon", nil, nil); code == 200 {
		t.Error("a stranger got an icon")
	}
	w.replaced()
	if h = w.phones().of("alex/harbor"); h == nil || h.Newest.Version != "1.3.0" {
		t.Error("after a restart they are gone")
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
	has := func(h *shelf, version string, build int, ends int) {
		a := h.Apps[1]
		a.Here[0].Version, a.Here[0].Build, a.Ends[build] = version, build, time.Now().UTC().AddDate(0, 0, ends).Format(time.DateOnly)
	}
	w.shelf(func(h *shelf) { has(h, "1.4.0", 12, 300) })
	is("app: Lantern 1.5.0 is ready / You have 1.4.0.")
	w.shelf(func(h *shelf) { has(h, "1.5.0", 13, 24) })
	is("renew: Lantern opens until " + time.Now().UTC().AddDate(0, 0, 24).Format("2 January") + " / Signed again. Install it once.")
	w.shelf(func(h *shelf) { has(h, "1.5.0", 13, 40) })
	is()
	terms := M{"title": "Apple wants new terms accepted", "text": "Nothing can be signed until then.", "link": M{"name": "x", "url": "https://developer.apple.com/account"}, "again": false}
	w.shelf(nil)
	for _, app := range []string{"harbor", "lantern"} {
		w.told(M{"making": M{"app": app, "version": "1.6.0", "step": 0, "of": 26, "word": "signing", "trouble": terms}})
	}
	is("apple: Apple wants new terms accepted / Nothing can be signed until then.")
	w.shelf(nil)
	w.told(M{"making": M{"app": "lantern", "version": "1.6.0", "step": 7, "of": 26, "word": "signing"}})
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
			w.eventually(x+" is asked of GitHub", func() bool { return w.fake.Did(x) })
		}
	}
	const sign = "POST repos/alex/standards/actions/workflows/iphone.yml/dispatches"
	w.must(200, "POST", "iphone/harbor/try", M{"pull": 41}, "harbor")
	sent(sign)
	wanted := func(want string) {
		t.Helper()
		if got := string(must(json.Marshal(w.s.appsWork()["wanted"]))); got != want {
			t.Errorf("wanted: %s", got)
		}
	}
	wanted(`[{"app":"harbor","pull":41}]`)
	w.must(404, "POST", "iphone/harbor/try", M{"pull": 7}, "")
	var p PullPhone
	w.ask("GET", "pulls/alex/harbor/41/iphone", nil, &p)
	if p.State != "waiting" || p.Page != "https://ci.example.com/apps/harbor/41" {
		t.Errorf("after it was asked for: %+v", p)
	}
	w.must(200, "POST", "iphone/lantern/back", M{"version": "1.3.0"}, `"state":"waiting"`)
	w.must(409, "POST", "iphone/lantern/back", M{"version": "0.1.0"}, "not kept any more")
	w.must(200, "POST", "iphone/lantern/withdraw", M{"version": "1.5.0"}, "")
	w.must(409, "POST", "iphone/lantern/withdraw", M{"version": "1.3.0"}, "not the newest")
	wanted(`[{"app":"harbor","pull":41},{"app":"lantern","back":"1.3.0"}]`)
	if a := w.phones().of("alex/lantern"); a.Newest.Version != "1.4.0" {
		t.Errorf("after 1.5.0 was withdrawn: %+v", a.Newest)
	}
	w.shelf(nil)
	w.must(409, "POST", "iphone/lantern/release", M{"kind": "minor"}, "Everything that was merged is in 1.5.0")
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
	w.shelf(func(h *shelf) {
		v := h.Apps[0].Previews[0]
		v.Signed, v.File = v.Commit, shelfFile{"FAKE", 18_000_000, ""}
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
	newer := func(h *shelf) {
		n := h.Apps[1].Versions[3]
		n.Version, n.Build, n.At = "1.6.0", 15, now.UnixMilli()
	}
	w.shelf(newer)
	w.shelf(newer) // (it is said once)
	x := last(2)
	if len(x) != 1 || x[0].Title != "Lantern 1.6.0 is ready" || x[0].Text != "Tap a day in the calendar to write into it, and 2 more." || x[0].Go != nil || x[0].Link != "/apps" {
		t.Errorf("a new version: %+v", x)
	}
	w.shelf(func(h *shelf) { h.Phones[0].State = "signing" })
	w.shelf(nil)
	if x = last(1); x[0].Title != "Your iPhone is added" || x[0].Text != "Both apps are signed for it." {
		t.Errorf("an iPhone: %+v", x)
	}
	again := M{"title": "Signing did not finish", "text": "It is tried again by itself.", "again": true}
	had := len(w.s.store.notices())
	for tries := 1; tries <= 4; tries++ {
		w.told(M{"making": M{"app": "lantern", "version": "1.6.1", "word": "signing", "trouble": again}})
		if got := len(w.s.store.notices()) - had; got != map[bool]int{true: 1, false: 0}[tries >= 3] {
			t.Errorf("after %d tries %d pushes", tries, got)
		}
	}
	if x = last(1); x[0].Title != "Lantern 1.6.1 couldn’t be signed" || x[0].Mood != "bad" || x[0].Go != nil || !x[0].loud() {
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
		w.s.notify.phones(b, b, nil, now.AddDate(0, 0, d))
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
	w.shelf(func(h *shelf) { newer(h); h.Apps[1].Versions[3].Version = "1.7.0" })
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
