package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/cookiejar"
	"net/url"
	"slices"
	"strings"
	"testing"
	"time"
)

// Somebody an app is shared with: a browser of their own, which signs in nowhere.
type guest struct {
	w    *world
	http *http.Client
	link string
	from string // an address of its own
}

func (w *world) guest(link string) *guest {
	jar, _ := cookiejar.New(nil)
	return &guest{w, &http.Client{Jar: jar, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}, strings.Replace(link, w.s.address, w.web.URL, 1), ""}
}

func (g *guest) does(what string, with M) (int, M) {
	g.w.t.Helper()
	method, body := "POST", io.Reader(strings.NewReader(string(must(json.Marshal(with)))))
	if what == "state" {
		method, body = "GET", nil
	}
	req, _ := http.NewRequest(method, g.link+"/"+what, body)
	req.Header.Set("Content-Type", "application/json")
	if g.from != "" {
		req.Header.Set("X-Forwarded-For", g.from)
	}
	res, err := g.http.Do(req)
	if err != nil {
		g.w.t.Fatal(err)
	}
	defer res.Body.Close()
	out := M{}
	_ = json.NewDecoder(res.Body).Decode(&out)
	return res.StatusCode, out
}

func (g *guest) sees() (out Got) {
	g.w.t.Helper()
	_, m := g.does("state", nil)
	_ = json.Unmarshal(must(json.Marshal(m)), &out)
	return out
}

func (g *guest) app(id string) GotApp {
	g.w.t.Helper()
	all := g.sees().Apps
	i := slices.IndexFunc(all, func(a GotApp) bool { return a.ID == id })
	if i < 0 {
		g.w.t.Fatalf("they see no %s: %+v", id, all)
	}
	return all[i]
}

// adds answers the profile as an iPhone does.
func (g *guest) adds(udid, model string) {
	g.w.t.Helper()
	code, out := g.does("add", nil)
	if code != 200 {
		g.w.t.Fatalf("%d %v", code, out)
	}
	res, said := g.w.plain("POST", out["profile"].(string), nil, "<key>PRODUCT</key><string>"+model+"</string><key>UDID</key><string>"+udid+"</string><key>VERSION</key><string>24C101</string>")
	if res.StatusCode != 301 {
		g.w.t.Fatalf("%d %s", res.StatusCode, said)
	}
}

// signsFor has a version of an app signed for iPhones.
func (w *world) signsFor(app, version string, build int, phones ...string) {
	w.t.Helper()
	w.brings("signed", w.signer(), M{"app": app, "version": version, "build": build, "commit": "c" + version, "ends": time.Now().AddDate(1, 0, 0).UTC().Format(time.DateOnly), "bundle": "com.example." + app, "key": "FAKE-key-of-" + app + version + "-long", "notes": []M{{"text": "Shows who took each delivery"}}, "phones": phones}, []byte("an app of "+version), 200)
}

func (w *world) opens(app, version string, build int, device, model string) M {
	w.t.Helper()
	res, said := w.plain("POST", "/hooks/apps/u/"+app, M{"Authorization": "Bearer FAKE-key-of-" + app + version + "-long"}, string(must(json.Marshal(M{"build": build, "version": version, "phone": device, "model": model}))))
	if res.StatusCode != 200 {
		w.t.Fatalf("%d %s", res.StatusCode, said)
	}
	out := M{}
	_ = json.Unmarshal([]byte(said), &out)
	return out
}

func (w *world) shared(name string, apps ...string) (p Person) {
	w.t.Helper()
	if code, text := w.ask("POST", "people", M{"name": name, "apps": apps}, &p); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return p
}

func (w *world) person(id string) Person {
	w.t.Helper()
	all := w.phones().People
	i := slices.IndexFunc(all, func(p Person) bool { return p.ID == id })
	if i < 0 {
		w.t.Fatalf("%s is not there: %+v", id, all)
	}
	return all[i]
}

func (w *world) work(app string) (phones, mine []string, all []string) {
	x := M{}
	_ = json.Unmarshal(must(json.Marshal(w.s.appsWork())), &x)
	for _, a := range x["apps"].([]any) {
		if a := a.(M); a["id"] == app {
			for _, p := range a["phones"].([]any) {
				phones = append(phones, p.(string))
			}
			for _, p := range a["mine"].([]any) {
				mine = append(mine, p.(string))
			}
		}
	}
	for _, p := range x["phones"].([]any) {
		all = append(all, p.(M)["id"].(string))
	}
	return phones, mine, all
}

const samsPhone, samsNext = "00008140-00FA0E0000000011", "00008150-00FA0E0000000012"

func TestAnAppIsSharedWithSomebody(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	w.must(400, "POST", "people", M{"name": " ", "apps": []string{"harbor"}}, "who it is for")
	w.must(400, "POST", "people", M{"name": "Sam"}, "Choose an app")
	w.must(409, "POST", "people", M{"name": "Sam", "apps": []string{"nothing"}}, "no app called")
	p := w.shared("Sam", "harbor")
	if !strings.HasPrefix(p.Link, "https://ci.example.com/get/") || p.State != "waiting" || p.Until.Before(time.Now().Add(6*24*time.Hour)) {
		t.Fatalf("%+v", p)
	}
	w.must(409, "POST", "people", M{"name": "sam", "apps": []string{"harbor"}}, "already")
	sam := w.guest(p.Link)
	if got := sam.sees(); got.Is != "new" || got.Owner != "Alex" || got.Name != "Sam" || len(got.Apps) != 1 || got.Apps[0].Name != "Harbor" || got.Home != "" {
		t.Fatalf("before anything: %+v", got)
	}
	if code, _ := sam.does("install", M{"app": "harbor"}); code != 403 {
		t.Errorf("installed without an iPhone: %d", code)
	}
	sam.adds(samsPhone, "iPhone18,3")
	if got := sam.sees(); got.Is != "checking" || got.Phone != "iPhone 17" || got.Apps[0].State != "sign" {
		t.Fatalf("Apple looks at it: %+v", got)
	}
	theirs := w.s.shelf.is.People[0].Phone
	if phones, mine, _ := w.work("harbor"); !slices.Equal(phones, []string{"phone-1", theirs}) || !slices.Equal(mine, []string{"phone-1"}) {
		t.Errorf("Harbor is signed for %v, and what is tried for %v", phones, mine)
	}
	if phones, _, _ := w.work("lantern"); !slices.Equal(phones, []string{"phone-1"}) {
		t.Errorf("Lantern, which is not shared, is signed for %v", phones)
	}
	if all := w.phones(); len(all.Phones) != 1 || all.Used != 2 || all.Most != 100 {
		t.Errorf("the owner's own iPhones: %+v, %d", all.Phones, all.Used)
	}
	w.told(M{"phones": []M{{"id": theirs, "state": "signing"}}})
	w.signsFor("harbor", "1.4.0", 10, "phone-1", theirs)
	w.told(M{"phones": []M{{"id": theirs, "state": "ready"}}})
	if a := sam.app("harbor"); a.State != "get" || a.Version != "1.4.0" || a.New != "Shows who took each delivery" || a.Size == 0 {
		t.Fatalf("it can be had: %+v", a)
	}

	// Taking it: iOS fetches all of it, and that is all one hears before it is opened.
	code, out := sam.does("install", M{"app": "harbor"})
	link, _ := url.QueryUnescape(out["link"].(string)[strings.Index(out["link"].(string), "url=")+4:])
	if code != 200 || !strings.HasPrefix(out["link"].(string), "itms-services://") {
		t.Fatalf("%d %v", code, out)
	}
	if a := sam.app("harbor"); a.Going != "asked" {
		t.Errorf("iOS asks now: %+v", a)
	}
	if res, said := w.plain("GET", strings.Replace(link, "app.plist", "app.ipa", 1), nil, ""); res.StatusCode != 200 || said != "an app of 1.4.0" {
		t.Fatalf("%d %s", res.StatusCode, said)
	}
	w.eventually("it is taken to be there", func() bool { return sam.app("harbor").State == "in" })
	if x := w.person(p.ID); x.State != "ready" || x.Phone != "iPhone 17" || x.Apps[0].State != "taken" || x.Apps[0].Version != "1.4.0" {
		t.Errorf("the owner sees %+v", x)
	}
	if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != nil || said["page"] != p.Link {
		t.Errorf("their app is told %v", said)
	}
	if x := w.person(p.ID).Apps[0]; x.State != "has" || x.Seen.IsZero() || x.Ends == "" {
		t.Errorf("after it was opened: %+v", x)
	}
	for _, i := range w.phones().of("alex/harbor").Installed {
		if i.Phone == theirs {
			t.Error("somebody else's iPhone is among the owner's")
		}
	}

	// A newer one, and one more app. The first is updated, the second is only there if they want it.
	w.signsFor("harbor", "1.5.0", 11, "phone-1", theirs)
	if a := sam.app("harbor"); a.State != "update" || a.Newer != "1.5.0" || a.Version != "1.4.0" {
		t.Errorf("an update: %+v", a)
	}
	w.fake.Set(func() { w.fake.Calls = nil })
	w.must(200, "PUT", "people/"+p.ID, M{"apps": []string{"harbor", "lantern"}}, "Lantern")
	w.eventually("the new one is signed for them", func() bool { return w.fake.Did("POST repos/alex/standards/actions/workflows/iphone.yml/dispatches") })
	if a := sam.app("lantern"); a.State != "sign" {
		t.Errorf("it is not signed for them yet: %+v", a)
	}
	// Nobody else gets anything by the link.
	other := w.guest(p.Link)
	if got := other.sees(); got.Is != "whose" || got.Phone != "iPhone 17" || len(got.Apps) != 0 {
		t.Errorf("another browser sees %+v", got)
	}
	if code, _ := other.does("install", M{"app": "harbor"}); code != 403 {
		t.Errorf("another browser installs: %d", code)
	}
	if code, _ := other.does("off", nil); code != 403 {
		t.Errorf("another browser ends it: %d", code)
	}

	// One is taken back, then all.
	w.must(200, "PUT", "people/"+p.ID, M{"apps": []string{"lantern"}}, "")
	if a := sam.app("harbor"); a.State != "left" {
		t.Errorf("not shared any more: %+v", a)
	}
	if code, _ := sam.does("install", M{"app": "harbor"}); code != 409 {
		t.Errorf("one that is not shared is installed: %d", code)
	}
	if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != true || said["by"] != "Alex" || said["install"] != nil {
		t.Errorf("the app is told %v", said)
	}
	w.must(200, "DELETE", "people/"+p.ID, nil, `"people":[]`)
	if got := sam.sees(); got.Is != "over" || got.Name != "" || len(got.Apps) != 0 {
		t.Errorf("after the end: %+v", got)
	}
	if _, _, all := w.work("harbor"); slices.Contains(all, theirs) {
		t.Error("their iPhone is still signed for")
	}
	if strings.Contains(string(must(w.s.store.read(appsFile))), samsPhone) {
		t.Error("Apple's number of their iPhone is still kept")
	}
	if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != true {
		t.Errorf("an app of somebody who is gone is told %v", said)
	}
	// Their iPhone comes back by another link: it is known, and nothing of before holds it up.
	again := w.shared("Sam", "harbor")
	sam = w.guest(again.Link)
	sam.adds(samsPhone, "iPhone18,3")
	w.signsFor("harbor", "1.5.0", 12, "phone-1", theirs)
	if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != nil {
		t.Errorf("shared again, it is told %v", said)
	}
}

func TestALinkNobodyOpensEnds(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Mia", "harbor")
	w.s.shelf.mu.Lock()
	w.s.shelf.is.People[0].Made -= (8 * 24 * time.Hour).Milliseconds()
	w.s.shelf.mu.Unlock()
	mia := w.guest(p.Link)
	if got := mia.sees(); got.Is != "ended" || len(got.Apps) != 0 {
		t.Errorf("%+v", got)
	}
	if code, _ := mia.does("add", nil); code != 409 {
		t.Errorf("an iPhone is added by it: %d", code)
	}
	if x := w.person(p.ID); x.State != "ended" {
		t.Errorf("%+v", x)
	}
	var now Person
	w.ask("PUT", "people/"+p.ID, M{"link": true}, &now)
	if now.State != "waiting" || now.Link == p.Link || mia.sees().Is != "none" || w.guest(now.Link).sees().Is != "new" {
		t.Errorf("a new link: %+v", now)
	}
	var same Person
	if w.ask("PUT", "people/"+p.ID, M{"link": true, "note": "Tell me what you think"}, &same); same.Link != now.Link || same.Note != "Tell me what you think" {
		t.Errorf("a link that is good is another: %+v", same)
	}
}

func TestANewIPhoneIsAllowedByTheOwner(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	old := w.guest(p.Link)
	old.adds(samsPhone, "iPhone18,3")
	// The same iPhone in another browser is the same iPhone: nobody is asked.
	home := w.guest(p.Link)
	home.adds(samsPhone, "iPhone18,3")
	if got := home.sees(); got.Is != "checking" {
		t.Fatalf("their own iPhone in another browser: %+v", got)
	}
	next := w.guest(p.Link)
	next.adds(samsNext, "iPhone18,1")
	if got := next.sees(); got.Is != "asks" || got.Phone != "iPhone 17 Pro" || len(got.Apps) != 0 {
		t.Fatalf("it waits for the owner: %+v", got)
	}
	if x := w.person(p.ID); x.State != "asks" || x.New != "iPhone 17 Pro" {
		t.Errorf("%+v", x)
	}
	if _, _, all := w.work("harbor"); len(all) != 2 {
		t.Errorf("Apple hears of one that is not allowed: %v", all)
	}
	var h Home
	if w.ask("GET", "home", nil, &h); !slices.ContainsFunc(h.Needs, func(n Need) bool { return n.Kind == "person" && n.Link == "/apps/people/"+p.ID }) {
		t.Errorf("the owner is not asked: %+v", h.Needs)
	}
	w.must(200, "POST", "people/"+p.ID+"/allow", M{"yes": false}, `"state":"checking"`)
	if next.sees().Is != "whose" || old.sees().Is != "checking" {
		t.Error("a no changes nothing for the one before")
	}
	next.adds(samsNext, "iPhone18,1")
	// Somebody else who has the link asks too, with the same model: one at a time, and the yes is for the one that was seen.
	seen := w.person(p.ID)
	stranger := w.guest(p.Link)
	stranger.adds("00008150-00FA0E0000000099", "iPhone18,1")
	if stranger.sees().Is != "whose" || next.sees().Is != "asks" || w.person(p.ID).NewID != seen.NewID {
		t.Errorf("another takes its place: %+v", w.person(p.ID))
	}
	w.must(409, "POST", "people/"+p.ID+"/allow", M{"yes": true, "phone": "another"}, "Another iPhone asks by now")
	w.must(409, "POST", "people/"+p.ID+"/allow", M{"yes": true}, "Another iPhone asks by now")
	w.must(200, "POST", "people/"+p.ID+"/allow", M{"yes": true, "phone": w.person(p.ID).NewID}, "iPhone 17 Pro")
	if next.sees().Is != "checking" || old.sees().Is != "whose" {
		t.Errorf("after a yes: %+v, and the old one %+v", next.sees(), old.sees())
	}
	w.must(409, "POST", "people/"+p.ID+"/allow", M{"yes": true}, "waits any more")
	if _, _, all := w.work("harbor"); len(all) != 2 {
		t.Errorf("signed for %v", all)
	}
}

func TestTheyTakeTheirIPhoneOff(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	if code, _ := sam.does("off", nil); code != 200 {
		t.Fatal(code)
	}
	if sam.sees().Is != "over" || w.person(p.ID).State != "left" {
		t.Errorf("%+v %+v", sam.sees(), w.person(p.ID))
	}
	w.must(200, "DELETE", "people/"+p.ID, nil, `"people":[]`)
}

func TestTheOwnersIPhoneCanTryALink(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Me", "harbor")
	me := w.guest(p.Link)
	me.adds("00008150-00fa0e0000000001", "iPhone19,2")
	if got := me.sees(); got.Is != "yours" || got.Phone != "iPhone 18 Pro" || me.app("harbor").State != "in" {
		t.Fatalf("%+v", got)
	}
	w.must(200, "DELETE", "people/"+p.ID, nil, "")
	if phones, _, _ := w.work("lantern"); !slices.Equal(phones, []string{"phone-1"}) || len(w.phones().Phones) != 1 {
		t.Errorf("the owner's own iPhone is gone with it: %v", phones)
	}
}

func TestTheirPageIsOpenAndSaysNothingElse(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	g := w.guest(p.Link)
	res, err := g.http.Get(g.link)
	if err != nil || res.StatusCode != 200 || !strings.Contains(res.Header.Get("Content-Security-Policy"), "default-src 'none'") || res.Header.Get("X-Robots-Tag") == "" {
		t.Errorf("%v %v", res, err)
	}
	for path, want := range map[string]int{"/icon/harbor": 200, "/icon/lantern": 404, "/icon/..%2f..%2fapps": 404} {
		if res, _ := g.http.Get(g.link + path); res.StatusCode != want {
			t.Errorf("%s: %d", path, res.StatusCode)
		}
	}
	req, _ := http.NewRequest("POST", g.link+"/add", strings.NewReader("{}"))
	req.Header.Set("Origin", "https://elsewhere.example")
	if res, _ := g.http.Do(req); res.StatusCode != 403 {
		t.Errorf("another site adds an iPhone: %d", res.StatusCode)
	}
	none := w.guest(w.s.address + "/get/aaaa-aaaa")
	none.from = "203.0.113.7"
	for i, what := range slices.Repeat([]string{"state", "add", "install"}, missesMost) {
		if code, _ := none.does(what, M{}); (code == 429) != (i >= missesMost) || code != 429 && code != 404 && what != "state" {
			t.Fatalf("guess %d, %s: %d", i, what, code)
		}
	}
	none.link = g.link // (a right one is not told apart any more)
	if code, _ := none.does("state", nil); code != 429 {
		t.Errorf("whoever guesses finds it: %d", code)
	}
	if g.sees().Is != "new" {
		t.Error("whoever has a link is slowed by them")
	}
}

func TestTheyAreToldOnceAndNeverAtNight(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	theirs := w.s.shelf.is.People[0].Phone
	w.told(M{"phones": []M{{"id": theirs, "state": "ready"}}})
	if code, _ := sam.does("push", M{"endpoint": "https://elsewhere.example/x", "keys": M{}}); code != 400 {
		t.Errorf("any address is called: %d", code)
	}
	noon := time.Date(2027, 1, 4, 12, 0, 0, 0, time.UTC)
	news := func() []string {
		w.s.shelf.mu.Lock()
		defer w.s.shelf.mu.Unlock()
		out := []string{}
		for k, x := range w.s.shelf.is.news(w.s.shelf.is.People[0], time.Now()) {
			if w.s.shelf.is.People[0].Told[k] == "" {
				out = append(out, x.Title)
			}
		}
		return out
	}
	w.signsFor("harbor", "1.4.0", 10, "phone-1", theirs)
	if got := news(); !slices.Equal(got, []string{"Alex added Harbor"}) {
		t.Errorf("%q", got)
	}
	_ = w.s.shelves(func(h *shelf) error {
		h.People[0].Keys[0].Push = &Subscription{Endpoint: "https://web.push.apple.com/FAKE"}
		h.toldNow(h.People[0], time.Now())
		h.People[0].Took["harbor"] = 10
		return nil
	})
	w.signsFor("harbor", "1.5.0", 11, "phone-1", theirs)
	if got := news(); !slices.Equal(got, []string{"Harbor 1.5.0 is here"}) {
		t.Errorf("%q", got)
	}
	w.s.tellGuests(t.Context(), noon.Add(11*time.Hour))
	if len(news()) != 1 {
		t.Error("they are told at 23:00")
	}
	w.s.tellGuests(t.Context(), noon)
	if len(news()) != 0 {
		t.Error("it is said again and again")
	}
	if !awake(noon.Add(11*time.Hour), -10*60) || awake(noon, 10*60) {
		t.Error("the hour is not theirs")
	}
}

// takes makes an iPhone somebody's, with a version of an app fetched whole.
func (g *guest) takes(app string) {
	g.w.t.Helper()
	code, out := g.does("install", M{"app": app})
	if code != 200 {
		g.w.t.Fatalf("%d %v", code, out)
	}
	link, _ := url.QueryUnescape(out["link"].(string)[strings.Index(out["link"].(string), "url=")+4:])
	if res, _ := g.w.plain("GET", strings.Replace(link, "app.plist", "app.ipa", 1), nil, ""); res.StatusCode != 200 {
		g.w.t.Fatal(res.StatusCode)
	}
	g.w.eventually("it is taken", func() bool { return g.app(app).State == "in" })
}

func (w *world) phoneOf(name string) string {
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	for _, p := range w.s.shelf.is.People {
		if p.Name == name && p.Over == 0 {
			return p.Phone
		}
	}
	return ""
}

func (w *world) asksFor(app, version string, build int, device, model string) M {
	w.t.Helper()
	res, said := w.plain("POST", "/hooks/apps/u/"+app, M{"Authorization": "Bearer FAKE-key-of-" + app + version + "-long"}, string(must(json.Marshal(M{"build": build, "version": version, "phone": device, "model": model, "install": true}))))
	if res.StatusCode != 200 {
		w.t.Fatalf("%d %s", res.StatusCode, said)
	}
	out := M{}
	_ = json.Unmarshal([]byte(said), &out)
	return out
}

// The key is the same in every copy: it opens nothing for whoever cannot be told, or has nothing any more.
func TestNothingNewForWhoeverHasTheKeyAlone(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	theirs := w.phoneOf("Sam")
	w.signsFor("harbor", "1.4.0", 10, "phone-1", theirs)
	w.told(M{"phones": []M{{"id": theirs, "state": "ready"}}})
	sam.takes("harbor")
	if said := w.asksFor("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["install"] != nil || said["page"] != p.Link || said["shared"] != true {
		t.Fatalf("Sam's own app leads to the page: %v", said)
	}
	_, out := sam.does("install", M{"app": "harbor"})
	pressed := out["link"].(string)
	link, _ := url.QueryUnescape(pressed[strings.Index(pressed, "url=")+4:])
	w.must(200, "DELETE", "people/"+p.ID, nil, "")
	if res, _ := w.plain("GET", strings.Replace(link, "app.plist", "app.ipa", 1), nil, ""); res.StatusCode != 404 {
		t.Errorf("a link that was pressed before the end still fetches: %d", res.StatusCode)
	}
	w.signsFor("harbor", "1.5.0", 11, "phone-1")
	for _, x := range [][2]string{{"sams-device", "iPhone18,3"}, {"sams-device", "iPhone19,2"}, {"anything", "iPhone1,1"}, {"anything", "iPhone18,3"}, {"anything", "iPhone19,2"}, {"", ""}} {
		said := w.asksFor("harbor", "1.4.0", 10, x[0], x[1])
		if owners := x[0] == "anything" && x[1] == "iPhone19,2"; said["install"] != nil || !owners && (said["version"] != "1.4.0" || len(said["notes"].([]any)) != 0) {
			t.Errorf("%v is given %v", x, said)
		}
		if x[0] == "sams-device" && said["closed"] != true {
			t.Errorf("%v does not close: %v", x, said)
		}
	}
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	if n := len(w.s.shelf.is.Devices); n > 2 {
		t.Errorf("%d names are kept", n)
	}
}

// Two of the same model: neither is taken for the other, and a browser on it says which it is.
func TestTwoIPhonesOfOneModel(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	a, b := w.shared("Sam", "harbor"), w.shared("Mia", "harbor")
	sam, mia := w.guest(a.Link), w.guest(b.Link)
	sam.adds(samsPhone, "iPhone18,3")
	mia.adds(samsNext, "iPhone18,3")
	one, two := w.phoneOf("Sam"), w.phoneOf("Mia")
	w.signsFor("harbor", "1.4.0", 10, "phone-1", one, two)
	w.told(M{"phones": []M{{"id": one, "state": "ready"}, {"id": two, "state": "ready"}}})
	sam.takes("harbor")
	mia.takes("harbor")
	w.signsFor("harbor", "1.5.0", 11, "phone-1", one, two)
	if a, b := sam.sees().Is, mia.sees().Is; a != "yours" || b != "yours" { // (both at home, in one network)
		t.Fatal(a, b)
	}
	said := w.asksFor("harbor", "1.4.0", 10, "sams-device", "iPhone18,3")
	if said["install"] != nil || said["version"] != "1.5.0" || said["closed"] != nil {
		t.Fatalf("both may have it, and it is not known which this is: %v", said)
	}
	res, err := sam.http.Get(strings.Replace(said["page"].(string), w.s.address, w.web.URL, 1))
	if err != nil || res.StatusCode != 303 || res.Header.Get("Location") != a.Link {
		t.Fatalf("Safari on it leads to %v %v", res, err)
	}
	if said := w.asksFor("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["install"] != nil || said["page"] != a.Link {
		t.Errorf("now it is known: %v", said)
	}
	if said := w.opens("harbor", "1.4.0", 10, "mias-device", "iPhone18,3"); said["page"] != b.Link {
		t.Errorf("and so is the other: %v", said)
	}
	w.must(200, "DELETE", "people/"+b.ID, nil, "")
	if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != nil {
		t.Errorf("the end of one closes the other's: %v", said)
	}
	if said := w.opens("harbor", "1.4.0", 10, "mias-device", "iPhone18,3"); said["closed"] != true {
		t.Errorf("and not its own: %v", said)
	}
	stranger := w.guest(a.Link)
	if res, _ := stranger.http.Get(w.web.URL + "/get/mine?d=x"); res.StatusCode != 200 {
		t.Errorf("a browser that is nobody's: %d", res.StatusCode)
	}
}

func TestAnIPhoneThatIsTakenAwayHoldsNothingUp(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	mine := w.guest(p.Link)
	mine.adds("00008150-00fa0e0000000001", "iPhone19,2") // the owner's own
	if mine.sees().Is != "asks" {
		t.Fatalf("%+v", mine.sees())
	}
	w.must(200, "DELETE", "iphones/phone-1", nil, "")
	if got := mine.sees(); got.Is != "whose" {
		t.Errorf("%+v", got)
	}
	if got := sam.sees(); got.Is != "checking" || w.person(p.ID).State != "checking" {
		t.Errorf("%+v", got)
	}
}

// Two people on one iPhone: one of them goes, or has a new one, and the other's stays as it was.
func TestAnIPhoneThatTwoShare(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	a, b := w.shared("Sam", "harbor"), w.shared("Mia", "lantern")
	sam, mia, next := w.guest(a.Link), w.guest(b.Link), w.guest(a.Link)
	sam.adds(samsPhone, "iPhone18,3")
	mia.adds(samsPhone, "iPhone18,3")
	next.adds(samsNext, "iPhone18,1")
	w.must(200, "POST", "people/"+a.ID+"/allow", M{"yes": true, "phone": w.person(a.ID).NewID}, "")
	if phones, _, _ := w.work("lantern"); !slices.Contains(phones, w.phoneOf("Mia")) || w.phoneOf("Mia") == w.phoneOf("Sam") {
		t.Errorf("Mia's is signed for no more: %v", phones)
	}
	// Mia asks for the same new one, and Sam goes: it stays, for her to be allowed.
	mia.adds(samsNext, "iPhone18,1")
	w.must(200, "DELETE", "people/"+a.ID, nil, "")
	if x := w.person(b.ID); x.State != "asks" || x.New != "iPhone 17 Pro" {
		t.Errorf("%+v", x)
	}
	w.must(200, "POST", "people/"+b.ID+"/allow", M{"yes": true, "phone": w.person(b.ID).NewID}, "")
	if strings.Contains(string(must(w.s.store.read(appsFile))), samsPhone) {
		t.Error("the number of one that nobody has any more is kept")
	}
}

func TestALinkCannotBeUsedToFlood(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	big, _ := http.NewRequest("POST", w.web.URL+"/get/aaaa-aaaa/install", strings.NewReader(`{"app":"`+strings.Repeat("a", 1<<20)+`"}`))
	if res, err := http.DefaultClient.Do(big); err != nil || res.StatusCode != 400 {
		t.Errorf("a long one to nobody: %v %v", res, err)
	}
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	if code, _ := sam.does("install", M{"app": strings.Repeat("a", 1<<20)}); code != 400 {
		t.Errorf("a long one: %d", code)
	}
	rings := func() (n int) {
		var all struct{ Notices []Notice }
		w.ask("GET", "notices", nil, &all)
		for _, x := range all.Notices {
			if strings.Contains(x.Title, "new iPhone") {
				n++
			}
		}
		return n
	}
	w.eventually("Sam's iPhone is looked at", func() bool { return w.fake.Did("POST repos/alex/standards/actions/workflows/iphone.yml/dispatches") })
	w.fake.Set(func() { w.fake.Calls = nil })
	for i := range 25 {
		g := w.guest(p.Link)
		for range 3 {
			g.does("add", nil)
		}
		g.adds("00008150-00FA0E00000001"+itoa(int64(10+i)), "iPhone18,1")
	}
	if n := rings(); n > 1 {
		t.Errorf("the owner is told %d times", n)
	}
	if w.fake.Did("POST repos/alex/standards/actions/workflows/iphone.yml/dispatches") {
		t.Error("each that asks starts a run")
	}
	w.s.shelf.mu.Lock()
	invites, phones := len(w.s.shelf.is.Invites), len(w.s.shelf.is.Phones)
	w.s.shelf.mu.Unlock()
	if invites > 10 || phones > 3 || sam.sees().Is != "checking" {
		t.Errorf("%d invites, %d iPhones, and Sam sees %+v", invites, phones, sam.sees())
	}
	// What was begun before the end adds nothing after it.
	_, out := w.guest(p.Link).does("add", nil)
	w.must(200, "DELETE", "people/"+p.ID, nil, "")
	if res, _ := w.plain("POST", out["profile"].(string), nil, "<key>PRODUCT</key><string>iPhone18,1</string><key>UDID</key><string>"+samsNext+"</string>"); res.StatusCode != 404 {
		t.Errorf("%d", res.StatusCode)
	}
}

func TestWhoeverWasStoppedTakesNoPlace(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	for i := range peopleMost + 1 {
		p := w.shared("Somebody "+itoa(int64(i)), "harbor")
		w.must(200, "DELETE", "people/"+p.ID, nil, "")
	}
	now := time.Now()
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	h := &w.s.shelf.is
	h.Phones = append(h.Phones, &shelfPhone{ID: "gone", Was: "x", Gone: now.UnixMilli(), Guest: true})
	h.Devices["a"] = "gone"
	h.peopleTidy(now.Add(tombsStay - time.Hour))
	if len(h.People) != peopleMost+1 || h.phone("gone") == nil {
		t.Errorf("somebody is forgotten while their app may still open: %d", len(h.People))
	}
	if h.peopleTidy(now.Add(tombsStay + time.Hour)); len(h.People) != 0 || h.phone("gone") != nil || h.Devices["a"] != "" {
		t.Errorf("%d people are kept for ever", len(h.People))
	}
}

func TestAWithdrawnVersionStaysSo(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	w.signsFor("harbor", "1.4.0", 10, "phone-1")
	w.signsFor("harbor", "1.5.0", 11, "phone-1")
	_ = w.s.shelves(func(h *shelf) error { h.app("harbor").offered()[0].Gone = true; return nil })
	w.signsFor("harbor", "1.5.0", 12, "phone-1", "another")
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	if v := w.s.shelf.is.app("harbor").offered()[0].Version; v != "1.4.0" {
		t.Errorf("%s is out again", v)
	}
}

func TestTheHomeScreenKnowsWhoseItIs(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	home := w.guest(p.Link)
	if res, err := home.http.Get(home.link + "?k=" + sam.sees().Home); err != nil || res.StatusCode != 200 || home.sees().Is != "checking" {
		t.Errorf("%v %+v", err, home.sees())
	}
	other := w.guest(p.Link)
	if _, err := other.http.Get(other.link + "?k=made-up"); err != nil || other.sees().Is != "whose" {
		t.Errorf("%v %+v", err, other.sees())
	}
}

// Two of the same model in two places: the network that each one's page was open in tells them apart.
func TestTheNetworkTellsTwoIPhonesApart(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	a, b := w.shared("Sam", "harbor"), w.shared("Mia", "harbor")
	sam, mia := w.guest(a.Link), w.guest(b.Link)
	sam.from, mia.from = "2001:db8:1:1::5", "198.51.100.4"
	sam.adds(samsPhone, "iPhone18,3")
	mia.adds(samsNext, "iPhone18,3")
	one, two := w.phoneOf("Sam"), w.phoneOf("Mia")
	w.signsFor("harbor", "1.4.0", 10, "phone-1", one, two)
	w.told(M{"phones": []M{{"id": one, "state": "ready"}, {"id": two, "state": "ready"}}})
	sam.takes("harbor")
	mia.takes("harbor")
	opens := func(device, from string) M {
		_, said := w.plain("POST", "/hooks/apps/u/harbor", M{"Authorization": "Bearer FAKE-key-of-harbor1.4.0-long", "X-Forwarded-For": from}, string(must(json.Marshal(M{"build": 10, "version": "1.4.0", "phone": device, "model": "iPhone18,3"}))))
		out := M{}
		_ = json.Unmarshal([]byte(said), &out)
		return out
	}
	if said := opens("sams-device", "203.0.113.80"); said["page"] == a.Link || said["page"] == b.Link {
		t.Errorf("somewhere else it is not known: %v", said)
	}
	w.s.shelf.mu.Lock()
	w.s.shelf.is.near[one]["2001:db8:1:1::/64"] = time.Now().Add(-time.Hour)
	w.s.shelf.mu.Unlock()
	if said := opens("sams-device", "2001:db8:1:1:aaaa::9"); said["page"] == a.Link {
		t.Errorf("a page that was open there long ago says nothing: %v", said)
	}
	sam.sees()
	if said := opens("sams-device", "2001:db8:1:1:aaaa::9"); said["page"] != a.Link {
		t.Errorf("%v", said)
	}
	w.must(200, "DELETE", "people/"+b.ID, nil, "")
	if said := opens("mias-device", "198.51.100.4"); said["closed"] != true {
		t.Errorf("%v", said)
	}
	if said := opens("sams-device", "198.51.100.4"); said["closed"] != nil {
		t.Errorf("%v", said)
	}
}

// The owner's own app goes on as before, once something is shared: the ones that were there at once, and one that is
// new after a word in the browser.
func TestTheOwnersOwnApp(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	w.signsFor("harbor", "1.4.0", 10, "phone-1")
	w.opens("harbor", "1.4.0", 10, "mine", "iPhone19,2")
	w.shared("Sam", "harbor")
	w.signsFor("harbor", "1.5.0", 11, "phone-1")
	if said := w.asksFor("harbor", "1.4.0", 10, "mine", "iPhone19,2"); said["install"] == nil || said["version"] != "1.5.0" || said["shared"] == true {
		t.Errorf("%v", said)
	}
	said := w.asksFor("harbor", "1.4.0", 10, "set-up-anew", "iPhone19,2")
	if said["install"] != nil || said["version"] != "1.5.0" || said["closed"] != nil {
		t.Fatalf("%v", said)
	}
	page := strings.TrimPrefix(said["page"].(string), w.s.address)
	w.must(200, "PUT", "iphones/phone-1", M{"this": true}, "")
	visit := func(method, origin string) (int, string, string) {
		req, _ := http.NewRequest(method, w.web.URL+page, nil)
		if origin != "" { // (what a browser sends for a form on a page that says no referrer)
			req.Header.Set("Origin", "null")
			req.Header.Set("Sec-Fetch-Site", map[bool]string{true: "same-origin", false: "cross-site"}[origin == w.s.address])
		}
		c := *w.c
		c.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
		res, err := c.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		return res.StatusCode, res.Header.Get("Location"), string(must(io.ReadAll(res.Body)))
	}
	if code, _, text := visit("GET", ""); code != 200 || !strings.Contains(text, "Did you press Install") {
		t.Errorf("a link alone is enough: %d %s", code, text)
	}
	if code, _, _ := visit("POST", "https://elsewhere.example"); code != 200 && code != 403 {
		t.Errorf("another site says yes: %d", code)
	}
	if w.asksFor("harbor", "1.4.0", 10, "set-up-anew", "iPhone19,2")["install"] != nil {
		t.Error("it can fetch before the owner said so")
	}
	page = strings.TrimPrefix(w.asksFor("harbor", "1.4.0", 10, "set-up-anew", "iPhone19,2")["page"].(string), w.s.address)
	if code, to, text := visit("POST", w.s.address); code != 303 || to != w.s.address+"/apps/harbor" {
		t.Errorf("%d %s %s", code, to, text)
	}
	if w.asksFor("harbor", "1.4.0", 10, "set-up-anew", "iPhone19,2")["install"] == nil {
		t.Error("and not after")
	}
}

// What did not arrive is said again, five times at most; what arrived once is not.
func TestTheyAreToldAgainWhereItDidNotArrive(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	theirs := w.phoneOf("Sam")
	w.told(M{"phones": []M{{"id": theirs, "state": "ready"}}})
	service := &phonesOf{t: t}
	w.s.notify.client, w.s.notify.pause = &http.Client{Transport: service}, 0
	a := service.phone("safari", must(w.s.notify.pushPublic()))
	if code, out := sam.does("push", M{"endpoint": a.Endpoint, "keys": M{"p256dh": a.Keys.P256dh, "auth": a.Keys.Auth}, "zone": 0}); code != 200 {
		t.Fatalf("%d %v", code, out)
	}
	noon := time.Date(2027, 1, 4, 12, 0, 0, 0, time.UTC)
	tells := func(answers ...int) {
		service.mu.Lock()
		service.answers = answers
		service.mu.Unlock()
		w.s.tellGuests(t.Context(), noon)
	}
	w.signsFor("harbor", "1.4.0", 10, "phone-1", theirs)
	tells(slices.Repeat([]int{503}, pushTries)...)
	if got := service.titles("safari"); len(got) != 0 {
		t.Fatalf("%q", got)
	}
	tells()
	tells()
	if got := service.titles("safari"); !slices.Equal(got, []string{"Alex added Harbor"}) {
		t.Errorf("%q", got)
	}
	_ = w.s.shelves(func(h *shelf) error { h.People[0].Took["harbor"] = 10; return nil })
	w.signsFor("harbor", "1.5.0", 11, "phone-1", theirs)
	for range toldTries {
		tells(slices.Repeat([]int{503}, pushTries)...)
	}
	tells()
	if got := service.titles("safari"); len(got) != 1 {
		t.Errorf("it is said for ever: %q", got)
	}
	w.signsFor("harbor", "1.6.0", 12, "phone-1", theirs)
	tells(410)
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	if w.s.shelf.is.People[0].Keys[0].Push != nil {
		t.Error("an address that is gone is kept")
	}
}

// Whoever was stopped asks by another's link: a no, or nobody who listens, opens nothing that was closed.
func TestAClosedAppStaysClosed(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	a, b := w.shared("Sam", "harbor"), w.shared("Mia", "harbor")
	sam, mia := w.guest(a.Link), w.guest(b.Link)
	sam.adds(samsPhone, "iPhone18,3")
	mia.adds(samsNext, "iPhone18,1")
	theirs := w.phoneOf("Sam")
	w.signsFor("harbor", "1.4.0", 10, "phone-1", theirs)
	w.told(M{"phones": []M{{"id": theirs, "state": "ready"}}})
	sam.takes("harbor")
	w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3")
	w.must(200, "DELETE", "people/"+a.ID, nil, "")
	closed := func(when string) {
		t.Helper()
		if said := w.opens("harbor", "1.4.0", 10, "sams-device", "iPhone18,3"); said["closed"] != true {
			t.Errorf("%s: %v", when, said)
		}
	}
	closed("stopped")
	w.guest(b.Link).adds(samsPhone, "iPhone18,3")
	closed("while it asks")
	w.must(200, "POST", "people/"+b.ID+"/allow", M{"yes": false}, "")
	closed("after a no")
	w.guest(b.Link).adds("00008150-00FA0E0000000077", "iPhone18,2")
	w.guest(b.Link).adds(samsPhone, "iPhone18,3")
	closed("where another asks already")
	if strings.Contains(string(must(w.s.store.read(appsFile))), samsPhone) {
		t.Error("its number is kept")
	}
}
