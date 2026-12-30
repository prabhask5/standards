package main

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

const firefoxAgent = "Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"

// from is a browser of its own at the same dashboard, as it names itself.
func (w *world) from(agentIs string) *world {
	b := w.another()
	b.c.Transport = agent(agentIs)
	return b
}

func (w *world) signsIn() {
	w.t.Helper()
	w.must(200, "POST", "session", PasscodeIn{"482615"}, `"signed_in":true`)
	w.s.notify.sends.Wait()
}

// signIns are the notices about them.
func (w *world) signIns() (out []Notice) {
	for _, x := range w.s.store.notices() {
		if x.What == "signin" {
			out = append(out, x)
		}
	}
	return out
}

// rung is a dashboard with the owner's first browser, which rings, and what comes to it.
func rung(t *testing.T) (*world, *phonesOf, func() []Pushed) {
	t.Helper()
	w, p := signedIn(t), &phonesOf{t: t}
	w.s.notify.client.Transport, w.s.notify.pause = p, time.Millisecond
	w.must(200, "PUT", "push", p.phone("mine", must(w.s.notify.pushPublic())), `"on":true`)
	return w, p, func() []Pushed { return p.got("mine") }
}

func TestADeviceThatSignsInIsTold(t *testing.T) {
	w, p, came := rung(t)
	if len(w.signIns()) != 0 {
		t.Fatalf("the first setup tells of itself: %+v", w.signIns())
	}
	before := w.s.notify.waits()

	phone := w.from(iphoneAgent)
	phone.must(401, "POST", "session", PasscodeIn{"000000"}, "Not that one")
	if len(w.signIns()) != 0 {
		t.Error("a wrong passcode is told as a sign-in")
	}
	phone.signsIn()
	a := w.access().Browsers
	x := w.signIns()
	if len(x) != 1 || x[0].Kind != "needs" || x[0].Mood != "caution" || x[0].Title != "New sign-in" || x[0].Link != "/settings/devices" ||
		x[0].Text != "Safari on iPhone signed in to standards. If that was not you, sign it out in Settings." || x[0].Thing != "signin "+a[1].ID {
		t.Fatalf("it says %+v", x)
	}
	got := came()
	if len(got) != 1 || got[0].Title != "⚠️ New sign-in" || got[0].Link != "/settings/devices" || got[0].Silent || got[0].Badge != before || w.s.notify.waits() != before {
		t.Fatalf("what rang is %+v", got)
	}
	if urgency := p.devices[enc64+"mine"].head.Get("Urgency"); urgency != "high" {
		t.Errorf("a phone that saves its battery gets it %q", urgency)
	}
	// Nothing that is told or kept opens anything.
	kept := string(must(w.s.store.read("notices.jsonl")))
	for _, b := range a {
		if strings.Contains(kept, b.Print) {
			t.Error("the fingerprint of a cookie is in a notice")
		}
	}

	// The same browser again, while its cookie is good.
	phone.signsIn()
	if n := len(w.signIns()); n != 1 {
		t.Errorf("one that is in already is told again: %d", n)
	}
	// It was signed out.
	phone.must(200, "DELETE", "session", nil, "true")
	phone.signsIn()
	if n := len(w.signIns()); n != 2 {
		t.Errorf("after it was signed out there are %d", n)
	}
	// Its cookie ran out.
	if err := w.s.store.ChangeAccess(func(a *Access) error {
		for i := range a.Browsers {
			if a.Browsers[i].Name == "Safari on iPhone" {
				a.Browsers[i].Until = time.Now().Add(-time.Minute)
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	phone.signsIn()
	// And another one.
	w.from(firefoxAgent).signsIn()
	x, got = w.signIns(), came()
	if len(x) != 4 || len(got) != 4 || !strings.HasPrefix(x[3].Text, "Firefox on Linux signed in") {
		t.Fatalf("%d are kept and %d came: %+v", len(x), len(got), x)
	}
	tags := []string{}
	for _, m := range got {
		tags = append(tags, m.Tag)
	}
	if slices.Sort(tags); len(slices.Compact(tags)) != 4 {
		t.Errorf("one takes the place of another: %q", tags)
	}
}

func TestASignInWithAPasskeyIsTold(t *testing.T) {
	w, _, came := rung(t)
	d := newHolder(ES256, "ci.example.com", place)
	if status, text := w.adds(d); status != 200 {
		t.Fatalf("%d %s", status, text)
	}
	phone := w.from(iphoneAgent)
	for range 2 { // (the second time it is in already)
		if status, text := phone.signs(d); status != 200 {
			t.Fatalf("%d %s", status, text)
		}
	}
	w.s.notify.sends.Wait()
	if x := w.signIns(); len(x) != 1 || !strings.HasPrefix(x[0].Text, "Safari on iPhone") || len(came()) != 1 {
		t.Errorf("it says %+v", x)
	}
}

func TestAfterAResetTheOnesThatAreInAreTold(t *testing.T) {
	w, _, came := rung(t)
	if err := w.s.store.Change(func(v *Settings) error { v.Passcode, v.SetupKey = "", "FAKE-key"; return nil }); err != nil {
		t.Fatal(err)
	}
	w.from(firefoxAgent).must(200, "PUT", "passcode", Choice{Passcode: "135790", Key: "FAKE-key"}, `"signed_in":true`)
	w.s.notify.sends.Wait()
	if len(w.signIns()) != 1 || len(came()) != 1 {
		t.Errorf("%+v", w.signIns())
	}
}

func TestABrowserThatWasNotKeptIsNotTold(t *testing.T) {
	w := signedIn(t)
	path := filepath.Join(w.s.store.dir, "access.json")
	had := must(os.ReadFile(path))
	if err := errors.Join(os.Remove(path), os.Mkdir(path, 0o700)); err != nil {
		t.Fatal(err)
	}
	r := httptest.NewRequest("POST", "/api/v1/session", nil)
	r.Header.Set("User-Agent", iphoneAgent)
	if _, err := w.s.enter(httptest.NewRecorder(), r); err == nil {
		t.Fatal("it was kept")
	}
	if err := errors.Join(os.Remove(path), os.WriteFile(path, had, 0o600)); err != nil {
		t.Fatal(err)
	}
	if x := w.signIns(); len(x) != 0 {
		t.Errorf("it is told: %+v", x)
	}
}

func TestSignInsFollowTheOwnersRules(t *testing.T) {
	now := time.Now().UTC()
	for name, x := range map[string]struct {
		rule   string
		quiet  bool
		atOnce int
		later  int
	}{
		"at once":           {"instant", false, 1, 1},
		"batched":           {"batched", false, 0, 1},
		"off":               {"off", false, 0, 0},
		"in quiet hours":    {"instant", true, 0, 1},
		"batched, at night": {"batched", true, 0, 1},
	} {
		w, _, came := rung(t)
		rules(t, w.s.store, func(v *Notify) {
			v.Rules = map[string]string{"needs": x.rule, "ci": "off", "system": "off", "iphone": "off"}
			v.Quiet, v.Zone, v.From, v.To = x.quiet, "UTC", now.Add(-time.Hour).Format("15:04"), now.Add(time.Hour).Format("15:04")
		})
		w.from(iphoneAgent).signsIn()
		if n := len(came()); n != x.atOnce {
			t.Errorf("%s: %d came at once", name, n)
		}
		w.s.notify.flush(now.Add(3 * time.Hour))
		w.s.notify.sends.Wait()
		if n := len(came()); n != x.later || len(w.signIns()) != 1 {
			t.Errorf("%s: %d came in the end, %d are kept for apps", name, n, len(w.signIns()))
		}
	}
}

func TestSeveralInOneWakeAPhoneWhereOneOfThemWould(t *testing.T) {
	signin := Notice{Kind: "needs", What: "signin", Mood: "caution", Title: "New sign-in"}
	night := Notice{Kind: "ci", What: "nightly", Mood: "bad", Title: "atlas: the night failed"}
	good := Notice{Kind: "needs", What: "ready", Mood: "good", Title: "harbor #41 is ready"}
	for _, x := range []struct {
		held []Notice
		loud bool
	}{{[]Notice{signin, good}, true}, {[]Notice{night, signin}, true}, {[]Notice{night, good}, false}} {
		if one := inOne(x.held); one.loud() != x.loud {
			t.Errorf("%q is loud: %v", one.Text, one.loud())
		}
	}
}

func TestWhereNothingRingsASignInIsKeptForApps(t *testing.T) {
	w := signedIn(t)
	w.s.notify.client.Transport = &phonesOf{t: t}
	w.from(iphoneAgent).signsIn()
	if len(w.signIns()) != 1 {
		t.Errorf("%+v", w.signIns())
	}
	// And one that cannot be kept lets the owner in all the same.
	path := filepath.Join(w.s.store.dir, "notices.jsonl")
	if err := errors.Join(os.Remove(path), os.Mkdir(path, 0o700)); err != nil {
		t.Fatal(err)
	}
	w.from(firefoxAgent).signsIn() // (it says that it is in)
}

// never is a push service that takes what it is sent and says nothing.
type never struct{ until chan struct{} }

func (n never) RoundTrip(r *http.Request) (*http.Response, error) {
	select {
	case <-n.until:
	case <-r.Context().Done():
	}
	return nil, http.ErrHandlerTimeout
}

func TestASignInWaitsForNoPushService(t *testing.T) {
	w, _, _ := rung(t)
	silent := never{make(chan struct{})}
	w.s.notify.client.Transport = silent
	began := time.Now()
	for _, who := range []string{iphoneAgent, firefoxAgent} {
		w.from(who).must(200, "POST", "session", PasscodeIn{"482615"}, `"signed_in":true`)
	}
	if took := time.Since(began); took > 5*time.Second {
		t.Errorf("it took %s", took)
	}
	close(silent.until)
	w.s.notify.sends.Wait()
}
