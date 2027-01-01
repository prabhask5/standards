package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/cookiejar"
	"os"
	"slices"
	"strings"
	"testing"
	"time"
)

// Who may come in, and what each may do.

const iphoneAgent = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1"

// another is a browser of its own at the same dashboard.
func (w *world) another() *world {
	jar, _ := cookiejar.New(nil)
	return &world{t: w.t, fake: w.fake, s: w.s, web: w.web, c: &http.Client{Jar: jar}, answers: w.answers}
}

func (w *world) session() (now Session) { w.t.Helper(); w.ask("GET", "session", nil, &now); return now }

func (w *world) access() Access {
	w.t.Helper()
	a, err := w.s.store.Access()
	if err != nil {
		w.t.Fatal(err)
	}
	return a
}

func TestThePasscodeIsSetOnceByWhoeverReadsTheLog(t *testing.T) {
	w := start(t)
	v, _ := w.s.store.Settings()
	if now := w.session(); now.Passcode || now.SignedIn || now.Digits != 0 {
		t.Errorf("before all: %+v", now)
	}
	w.must(409, "POST", "session", PasscodeIn{"anything"}, "No passcode is set")
	w.must(401, "POST", "session/key", KeyIn{"guess"}, `"code":"wrong"`)
	w.must(200, "POST", "session/key", KeyIn{v.SetupKey}, "true")
	w.must(401, "PUT", "passcode", Choice{Key: "guess", Passcode: "482615"}, "not the key")
	w.must(400, "PUT", "passcode", Choice{Key: v.SetupKey, Passcode: "12ab56"}, "6 to 12 digits")
	w.must(400, "PUT", "passcode", Choice{Key: v.SetupKey, Passcode: "1234567890123"}, "6 to 12 digits")
	w.must(200, "PUT", "passcode", Choice{Key: v.SetupKey, Passcode: "4826153"}, `"digits":7`)
	w.another().must(409, "PUT", "passcode", Choice{Key: v.SetupKey, Passcode: "111111"}, "set already")
	w.must(200, "GET", "home", nil, "needs")
	w.must(200, "DELETE", "session", nil, "true")
	w.must(401, "GET", "home", nil, "Sign in first")
	w.must(200, "POST", "session", PasscodeIn{"4826153"}, `"signed_in":true`)
	w.must(200, "GET", "home", nil, "needs")

	after, _ := w.s.store.Settings()
	if strings.Contains(after.Passcode, "4826153") || after.SetupKey != "" {
		t.Error("the passcode is kept as it was typed, or the setup key still works")
	}
	saved, _ := os.ReadFile(w.s.store.dir + "/access.json")
	for _, c := range w.c.Jar.Cookies(mustURL(w.web.URL)) {
		if strings.Contains(string(saved), c.Value) {
			t.Error("a browser's cookie is kept as it is")
		}
	}
}

func TestAWrongPasscodeWaitsLongerEachTimeAndARestartForgetsNothing(t *testing.T) {
	w := signedIn(t)
	now := time.Now()
	w.s.guard.now = func() time.Time { return now }
	stranger := w.another()
	for range freeTries - 1 {
		stranger.must(401, "POST", "session", PasscodeIn{"000000"}, `{"error":{"code":"wrong","message":"Not that one."}}`)
	}
	a := &app{world: stranger}
	for _, want := range []int{30, 60, 120, 240, 480, 960, 1920, 3600, 3600} {
		status, head, text := a.send("POST", "session", PasscodeIn{"000000"}, "", nil)
		if status != 429 || head.Get("Retry-After") != fmt.Sprint(want) || !strings.Contains(text, "Try again in") {
			t.Fatalf("%d %s %q, not a wait of %d s", status, text, head.Get("Retry-After"), want)
		}
		if got := w.session().Wait; got != want {
			t.Errorf("the page counts from %d, not %d", got, want)
		}
		// The right one is not looked at either, by anybody, and trying does not make it longer.
		w.another().must(429, "POST", "session", PasscodeIn{"482615"}, "Too many")
		w.must(429, "PUT", "passcode", Choice{Now: "482615", Passcode: "111111"}, "Too many")
		now = now.Add(time.Duration(want) * time.Second)
	}
	// It is on the disk: another program on the same directory knows of it.
	again := &Guard{store: must(openStore(w.s.store.dir)), now: func() time.Time { return now.Add(-time.Second) }}
	if got := again.wait(); got != time.Second {
		t.Errorf("after a restart %s are left", got)
	}
	w.must(200, "GET", "home", nil, "needs") // whoever is in stays in
	stranger.must(200, "POST", "session", PasscodeIn{"482615"}, `"signed_in":true`)
	if x := w.access(); x.Wrong != 0 || !x.Until.IsZero() {
		t.Error("the right one does not end the count")
	}
}

func TestChangingThePasscodeAsksForTheOneThereIs(t *testing.T) {
	w := signedIn(t)
	other := w.another()
	other.must(200, "POST", "session", PasscodeIn{"482615"}, "true")
	w.must(401, "PUT", "passcode", Choice{Now: "111111", Passcode: "13579135"}, "Not that one.")
	w.must(200, "PUT", "passcode", Choice{Now: "482615", Passcode: "13579135"}, `"digits":8`)
	other.must(200, "GET", "home", nil, "needs") // the others stay signed in
	w.another().must(401, "POST", "session", PasscodeIn{"482615"}, "Not that one.")
	w.another().must(200, "POST", "session", PasscodeIn{"13579135"}, "true")
	w.must(401, "POST", "passcode/check", PasscodeIn{"482615"}, "Not that one.") // (for a browser's lock)
	w.must(200, "POST", "passcode/check", PasscodeIn{"13579135"}, "true")
	w.another().must(401, "POST", "passcode/check", PasscodeIn{"13579135"}, "signed_out")
	w.letIn().gets(403, "PUT", "passcode", Choice{Now: "13579135", Passcode: "482615"}, "needs_proof")
}

func TestAForgottenPasscodeIsTakenAwayOnceAndNothingElse(t *testing.T) {
	w := signedIn(t)
	a := w.letIn()
	t.Setenv("RESET_PASSCODE", "1")
	for range 2 { // started twice with the setting left there
		if err := w.s.first(); err != nil {
			t.Fatal(err)
		}
	}
	v, _ := w.s.store.Settings()
	if v.Passcode != "" || v.SetupKey == "" {
		t.Fatal("there is no new setup key")
	}
	a.gets(200, "GET", "home", nil, "needs")
	if now := w.session(); !now.SignedIn || !now.Choose {
		t.Errorf("a browser that is in is not asked for one: %+v", now)
	}
	w.another().must(200, "PUT", "passcode", Choice{Key: v.SetupKey, Passcode: "111222"}, `"signed_in":true`)
	if err := w.s.first(); err != nil {
		t.Fatal(err)
	}
	if v, _ := w.s.store.Settings(); v.Passcode == "" {
		t.Error("the setting that was left there took the new passcode too")
	}
	t.Setenv("RESET_PASSCODE", "")
	_ = w.s.first()
	t.Setenv("RESET_PASSCODE", "1")
	_ = w.s.first()
	if v, _ := w.s.store.Settings(); v.Passcode != "" {
		t.Error("it does not work a second time")
	}
	w.must(200, "PUT", "passcode", Choice{Passcode: "333444"}, `"choose":false`) // signed in: without a key
}

// What a dashboard from before this one left behind goes on working.
func TestWhatTheOwnerHadGoesOnWorking(t *testing.T) {
	w := start(t)
	hash := must(hashPasscode("correct horse"))
	word := "a-cookie-of-before"
	if err := w.s.store.write("settings.json", []byte(`{"passcode":"`+hash+`","sessions":{"`+fingerprint(word)+`":"`+time.Now().Add(24*time.Hour).UTC().Format(time.RFC3339)+`","dead":"2020-01-01T00:00:00Z"},"devices":[{"id":"x"}],"notify":{}}`)); err != nil {
		t.Fatal(err)
	}
	w.c.Jar.SetCookies(mustURL(w.web.URL), []*http.Cookie{{Name: cookieName, Value: word}})
	for range 2 {
		w.must(200, "GET", "home", nil, "needs")
	}
	if a := w.access(); len(a.Browsers) != 1 {
		t.Errorf("it is not in the list once: %+v", a.Browsers)
	}
	// Words and not digits: let in once more, and then another is due.
	b := w.another()
	b.must(200, "POST", "session", PasscodeIn{"correct horse"}, `"choose":true`)
	if now := b.session(); !now.Choose || now.Digits != 0 {
		t.Errorf("%+v", now)
	}
	b.must(200, "PUT", "passcode", Choice{Passcode: "482615"}, `"choose":false`)
	b.must(401, "PUT", "passcode", Choice{Passcode: "111111"}, "Not that one.") // (from now on it asks)

	// One of digits is simply the passcode; how long it is is known once it was used.
	w = start(t)
	_ = w.s.store.Change(func(v *Settings) error { v.Passcode = must(hashPasscode("90817263")); return nil })
	if now := w.session(); now.Digits != 0 || !now.Passcode {
		t.Errorf("%+v", now)
	}
	w.must(200, "POST", "session", PasscodeIn{"90817263"}, `"digits":8,"signed_in":true,"choose":false`)
}

func TestDevicesAreSignedOutOneByOneOrAll(t *testing.T) {
	w := signedIn(t)
	phone := w.another()
	phone.c.Transport = agent(iphoneAgent)
	phone.must(200, "POST", "session", PasscodeIn{"482615"}, "true")
	list := func(w *world) (all []DeviceLine) { t.Helper(); w.ask("GET", "devices", nil, &all); return all }
	all := list(phone)
	if len(all) != 2 || !all[0].This || all[0].Name != "Safari on iPhone" || all[1].This {
		t.Fatalf("%+v", all)
	}
	w.must(200, "DELETE", "devices/"+all[0].ID, nil, `"this":true`)
	w.must(404, "DELETE", "devices/"+all[0].ID, nil, "not_there")
	phone.must(401, "GET", "home", nil, "signed_out")
	a := w.letIn()
	w.must(200, "DELETE", "devices", nil, "true")
	w.must(401, "GET", "home", nil, "signed_out")
	a.gets(200, "GET", "home", nil, "needs") // tokens go on working
}

type agent string

func (a agent) RoundTrip(r *http.Request) (*http.Response, error) {
	r = r.Clone(r.Context())
	r.Header.Set("User-Agent", string(a))
	return http.DefaultTransport.RoundTrip(r)
}

func TestABrowserIsCalledWhatItIs(t *testing.T) {
	for agent, want := range map[string]string{
		iphoneAgent: "Safari on iPhone",
		"Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148":                 "Home Screen on iPhone",
		"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36":         "Chrome on Mac",
		"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0": "Edge on Windows",
		"Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0":                                                        "Firefox on Linux",
		"Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36":                  "Chrome on Android",
		"curl/8": "A browser",
	} {
		if got := browserOf(agent); got != want {
			t.Errorf("%s is called %s, not %s", agent, got, want)
		}
	}
}

func TestATokenIsShownOnceAndKeptAsAHash(t *testing.T) {
	w := signedIn(t)
	w.must(400, "POST", "tokens", TokenIn{"  "}, "Say what it is for.")
	var made TokenMade
	w.ask("POST", "tokens", TokenIn{"iPhone app"}, &made)
	if !strings.HasPrefix(made.Token, "st_") || len(made.Token) < 40 || made.Address != "https://ci.example.com" || !strings.HasPrefix(made.Token, made.Begin) || len(made.Begin) > 8 || made.Seen != nil {
		t.Errorf("%+v", made)
	}
	saved, _ := os.ReadFile(w.s.store.dir + "/access.json")
	_, list := w.ask("GET", "tokens", nil, nil)
	if bytes.Contains(saved, []byte(made.Token)) || strings.Contains(list, made.Token) || !strings.Contains(list, `"seen":null`) {
		t.Errorf("it is kept or said again as it is: %s", list)
	}
	a := &app{w, made.Token, made.ID}
	a.gets(200, "GET", "home", nil, "needs")
	if _, list := w.ask("GET", "tokens", nil, nil); strings.Contains(list, `"seen":null`) {
		t.Error("it was used, and the list does not say so")
	}
	w.must(200, "DELETE", "tokens/"+made.ID, nil, "[]")
	w.must(404, "DELETE", "tokens/"+made.ID, nil, "not_there")
	a.gets(401, "GET", "home", nil, "signed_out")
}

// free is what anybody may ask: what this server is, and the way in.
var free = []string{"GET /api/v1/instance", "GET /api/v1/session", "POST /api/v1/session", "POST /api/v1/session/key", "PUT /api/v1/passcode", "POST /api/v1/passkeys/ask", "POST /api/v1/session/passkey"}

// /api may be open to the internet, with a sign-in in front of everything else.
func TestTheAPICanBeOpenToTheInternet(t *testing.T) {
	w := signedIn(t)
	stranger := &app{world: w}
	fill := strings.NewReplacer("{owner}", "alex", "{name}", "atlas", "{number}", "212", "{id}", "1", "{run}", "1", "{job}", "1", "{action}", "merge", "{commit}", strings.Repeat("a", 40), "{path...}", "x.png")
	for _, r := range w.s.api {
		if !strings.HasPrefix(r.path, "/api/v1/") {
			t.Errorf("%s is no part of /api, and the page or a client needs it", r.path)
		}
		if at := r.method + " " + r.path; (r.door == open) != slices.Contains(free, at) {
			t.Errorf("%s is open to anyone, or should be and is not", at)
		} else if r.door != open {
			stranger.gets(401, r.method, fill.Replace(r.path), nil, "signed_out")
		}
	}
	for _, path := range []string{"live", "iphone/x/icon", "pictures/alex/atlas/" + strings.Repeat("a", 40) + "/x.png"} {
		stranger.gets(401, "GET", path, nil, "signed_out")
	}
	stranger.gets(200, "GET", "instance", nil, `{"name":"standards","version":"`+version()+`","api_version":1,"configured":true,"push_key":"`+must(w.s.notify.pushPublic())+`","proof":["passcode"]}`)
	stranger.gets(200, "GET", "openapi.json", nil, "3.1.0")
	if len(w.fake.Calls) > 0 {
		t.Errorf("a stranger changed something: %v", w.fake.Calls)
	}
}

func TestATokenCannotLetOthersInOrChangeWhoIs(t *testing.T) {
	a := signedIn(t).letIn()
	n := 0
	for _, r := range a.s.api {
		if r.door == pages || r.door == open && r.method != "GET" { // (what is open to change is the way in)
			n++
			word := "browser_only"
			if r.proof { // (with the passcode it may: proof_test.go)
				word = "needs_proof"
			}
			a.gets(403, r.method, strings.ReplaceAll(r.path, "{id}", "x"), nil, word)
		}
	}
	if n < 9 {
		t.Errorf("only %d routes are the owner's browser's alone", n)
	}
}

func TestWhatATokenDoesIsWrittenDownWithItsName(t *testing.T) {
	a := signedIn(t).letIn()
	a.gets(200, "POST", "pulls/alex/harbor/41/merge", nil, `"state":"merged"`)
	var log []Entry
	a.send("GET", "audit", nil, "", &log)
	if log[0].Action != "merge" || log[0].By != "Pocket on iPhone" || log[1].Action != "make a token" || log[1].By != "" {
		t.Errorf("the log says %+v", log[:2])
	}
}

// Every refusal has the same shape, a word and a sentence.
func TestARefusalHasAWordAndASentence(t *testing.T) {
	w := signedIn(t)
	for _, at := range [][2]string{{"GET", "nothing"}, {"GET", "pulls/alex/atlas/99999"}, {"POST", "session"}, {"DELETE", "tokens/x"}, {"GET", "notices?after=x"}} {
		_, text := w.ask(at[0], at[1], nil, nil)
		var got map[string]map[string]string
		if err := json.Unmarshal([]byte(text), &got); err != nil || len(got) != 1 || len(got["error"]) != 2 || got["error"]["code"] == "" {
			t.Errorf("%v: %s", at, text)
			continue
		}
		said := got["error"]["message"]
		if said == "" || strings.ToUpper(said[:1]) != said[:1] || !strings.HasSuffix(said, ".") {
			t.Errorf("%v: %q is no sentence", at, said)
		}
	}
}
