package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

const (
	thePasscode = "482615"
	notIt       = "739164"
)

// proving is a body with a passcode beside what the route takes.
func proving(passcode string, more M) M {
	out := M{"proof": M{"passcode": passcode}}
	for k, v := range more {
		out[k] = v
	}
	return out
}

func (w *world) app(name string) *app {
	w.t.Helper()
	var made TokenMade
	if status, text := w.ask("POST", "tokens", TokenIn{name}, &made); status != 200 {
		w.t.Fatalf("%d %s", status, text)
	}
	return &app{w.another(), made.Token, made.ID}
}

func (w *world) tries() int {
	w.t.Helper()
	a, err := w.s.store.Access()
	if err != nil {
		w.t.Fatal(err)
	}
	return a.Wrong
}

// Every route that is the owner's browser's is in one of the first two, and one that asks only some of its requests for the
// passcode in the third: a new one is put here by whoever adds it.
func TestWhatATokenMayWithThePasscodeIsThisList(t *testing.T) {
	never := strings.Fields(`POST:session POST:session/key POST:session/passkey POST:passkeys/ask POST:passkeys PUT:push POST:push/test
		POST:agents/asks POST:agents/asks/{id} GET:passkeys GET:devices GET:tokens GET:push GET:agents GET:github/given/{code} POST:github/given/{code}`)
	proven := strings.Fields(`DELETE:session PUT:passcode POST:passcode/check POST:passkeys/read DELETE:passkeys/{id} POST:devices/read DELETE:devices/{id} DELETE:devices
		POST:tokens/read POST:tokens DELETE:tokens/{id} POST:push/read DELETE:push/{id} POST:agents/read PUT:agents/{id} DELETE:agents/{id}
		POST:iphones PUT:iphones/{id} DELETE:iphones/{id} POST:mac/connect PUT:mac/settings POST:mac/allow POST:pulls/{owner}/{name}/{number}/merge-unreviewed`)
	sometimes := strings.Fields(`PUT:settings/review`)
	w := signedIn(t)
	a := w.app("Pocket")
	var isNever, isProven, isSometimes []string
	for _, r := range w.s.api {
		if r.proofs {
			isSometimes = append(isSometimes, r.method+":"+strings.TrimPrefix(r.path, "/api/v1/"))
		}
		if r.door != pages && (r.door != open || r.method == http.MethodGet) {
			if r.proof {
				t.Errorf("%s %s asks for a passcode that no door looks at", r.method, r.path)
			}
			continue
		}
		name := r.method + ":" + strings.TrimPrefix(r.path, "/api/v1/")
		path := strings.NewReplacer("{id}", "x", "{code}", "x").Replace(r.path)
		if r.proof {
			isProven = append(isProven, name)
			a.gets(403, r.method, path, nil, `"needs_proof"`)
			a.gets(403, r.method, path+"?passcode="+thePasscode, M{"passcode": thePasscode}, `"needs_proof"`)
			a.gets(403, r.method, path, M{"proof": thePasscode}, `"needs_proof"`)
			a.gets(403, r.method, path, M{"proof": M{"passcode": 482615}}, `"needs_proof"`)
			a.gets(400, r.method, path, []string{thePasscode}, `"bad_request"`)
			continue
		}
		isNever = append(isNever, name)
		a.gets(403, r.method, path, proving(thePasscode, nil), `"browser_only"`)
		a.gets(403, r.method, path, proving(notIt, nil), `"browser_only"`)
	}
	a.gets(403, "DELETE", "push/this", proving(notIt, nil), `"browser_only"`)
	for _, x := range [][2][]string{{never, isNever}, {proven, isProven}, {sometimes, isSometimes}} {
		slices.Sort(x[0])
		slices.Sort(x[1])
		if !slices.Equal(x[0], x[1]) {
			t.Errorf("the list is\n%v, and the routes are\n%v", x[0], x[1])
		}
	}
	if n := w.tries(); n != 0 {
		t.Errorf("%d tries are counted, and none was one", n)
	}
	req, _ := http.NewRequest(http.MethodPost, w.web.URL+address("tokens/read"), nil)
	req.Header.Set("Authorization", "Bearer "+a.token)
	req.Header.Set("Proof", thePasscode)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	_ = res.Body.Close()
	if res.StatusCode != 403 {
		t.Errorf("a passcode in a header answered %d", res.StatusCode)
	}
}

func TestAWrongPasscodeOfATokenIsCountedWithEverybodys(t *testing.T) {
	w := signedIn(t)
	a := w.app("Pocket")
	for range 4 {
		a.gets(403, "POST", "tokens", proving(notIt, M{"name": "a thief"}), `"wrong_passcode"`)
	}
	if n := w.tries(); n != 4 {
		t.Fatalf("%d are counted", n)
	}
	status, head, text := a.send("POST", "tokens", proving(notIt, M{"name": "a thief"}), "", nil)
	if status != 429 || head.Get("Retry-After") == "" || !strings.Contains(text, `"wait"`) || !strings.Contains(text, `"wrong":true`) {
		t.Errorf("the fifth answered %d %s", status, text)
	}
	a.gets(429, "POST", "tokens", proving(thePasscode, M{"name": "mine"}), `"wrong":false`)
	w.another().must(429, "POST", "session", PasscodeIn{thePasscode}, "Too many")
	if n := w.tries(); n != 5 {
		t.Errorf("%d are counted: one that waited was looked at", n)
	}
	a.gets(200, "GET", "home", nil, "") // (what a token may alone goes on, and so does a browser)
	w.must(200, "GET", "tokens", nil, "Pocket")
	if got := len(must(w.s.store.Access()).Tokens); got != 1 {
		t.Errorf("there are %d tokens", got)
	}
}

func TestARightPasscodeBeginsTheCountAgain(t *testing.T) {
	w := signedIn(t)
	a := w.app("Pocket")
	a.gets(403, "POST", "tokens/read", proving(notIt, nil), `"wrong_passcode"`)
	a.gets(200, "POST", "tokens/read", proving(thePasscode, nil), "Pocket")
	if n := w.tries(); n != 0 {
		t.Errorf("%d are still counted", n)
	}
	a.gets(403, "POST", "tokens/read", nil, `"needs_proof"`) // (it opened nothing for the next one)
}

func TestManyWrongPasscodesAtOnceAreFive(t *testing.T) {
	w := signedIn(t)
	apps := []*app{w.app("one"), w.app("two"), w.app("three")}
	var all sync.WaitGroup
	var mu sync.Mutex
	looked, waited := 0, 0
	for i := range 24 {
		all.Go(func() {
			_, _, text := apps[i%3].send("DELETE", "devices", proving(notIt, nil), "", nil)
			mu.Lock()
			defer mu.Unlock()
			switch {
			case strings.Contains(text, `"wrong_passcode"`), strings.Contains(text, `"wrong":true`):
				looked++
			case strings.Contains(text, `"wrong":false`):
				waited++
			default:
				t.Errorf("one answered %s", text)
			}
		})
	}
	all.Wait()
	if looked != 5 || waited != 19 || w.tries() != 5 {
		t.Errorf("%d were looked at and %d waited, %d are counted", looked, waited, w.tries())
	}
	w.must(200, "GET", "devices", nil, "")
}

func TestAStoppedTokenIsNotAskedForThePasscode(t *testing.T) {
	w := signedIn(t)
	a := w.app("Pocket")
	w.must(200, "DELETE", "tokens/"+a.id, nil, "")
	for _, r := range w.s.api {
		if r.proof {
			path := strings.ReplaceAll(r.path, "{id}", "x")
			a.gets(401, r.method, path, proving(notIt, nil), `"signed_out"`)
			a.gets(401, r.method, path, proving(thePasscode, nil), `"signed_out"`)
		}
	}
	if n := w.tries(); n != 0 {
		t.Errorf("%d tries of a stopped token are counted", n)
	}
}

// A token that is stopped while its request is on the way is a stopped one: nothing is done, and nothing is counted.
func TestATokenThatIsStoppedOnTheWayDoesNothing(t *testing.T) {
	w := signedIn(t)
	for name, c := range map[string]struct{ method, path, passcode string }{
		"right": {"POST", "tokens", thePasscode}, "wrong": {"POST", "passcode/check", notIt}, "another passcode": {"PUT", "passcode", thePasscode}, "without one": {"POST", "pulls/alex/harbor/41/merge", ""},
	} {
		t.Run(name, func(t *testing.T) {
			a := w.app("Pocket")
			body := string(must(json.Marshal(proving(c.passcode, M{"name": "a thief", "passcode": "15937284"}))))
			if c.passcode == "" {
				body = "{}"
			}
			// The head of the request and a first byte; then the token is stopped; then the rest.
			conn := must(net.Dial("tcp", strings.TrimPrefix(w.web.URL, "http://")))
			defer conn.Close()
			fmt.Fprintf(conn, "%s %s HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s", c.method, address(c.path), a.token, len(body), body[:1])
			time.Sleep(100 * time.Millisecond) // (for the server to have read that much: with less, it would be stopped before)
			w.must(200, "DELETE", "tokens/"+a.id, nil, "")
			fmt.Fprint(conn, body[1:])
			res := must(http.ReadResponse(bufio.NewReader(conn), nil))
			said := string(must(io.ReadAll(res.Body)))
			_ = res.Body.Close()
			if res.StatusCode != 401 || !strings.Contains(said, `"signed_out"`) {
				t.Errorf("it was answered %d %s", res.StatusCode, said)
			}
			if got := must(w.s.store.Access()); len(got.Tokens) != 0 || got.Wrong != 0 {
				t.Errorf("then there are %d tokens and %d tries", len(got.Tokens), got.Wrong)
			}
		})
	}
	w.must(200, "POST", "passcode/check", PasscodeIn{thePasscode}, "true")
	if w.fake.Did("PUT repos/alex/harbor/pulls/41/merge") {
		t.Error("it was merged")
	}

	// It waits behind another try, and is stopped there.
	for _, code := range []string{thePasscode, notIt} {
		a := w.app("Pocket")
		w.s.guard.one.Lock()
		answer := make(chan string)
		go func() {
			_, _, text := a.send("POST", "tokens", proving(code, M{"name": "a thief"}), "", nil)
			answer <- text
		}()
		time.Sleep(200 * time.Millisecond)
		if _, err := w.s.stop(a.id); err != nil {
			t.Error(err)
		}
		w.s.guard.one.Unlock()
		if text := <-answer; !strings.Contains(text, `"signed_out"`) || len(must(w.s.store.Access()).Tokens) != 0 || w.tries() != 0 {
			t.Errorf("one that waited was answered %s", text)
		}
		// Or while it is looked at.
		turns := 0
		_, looked, err := w.s.look(code, func() error {
			if turns++; turns > 1 {
				return errSignedOut
			}
			return nil
		})
		if !looked || !errors.Is(err, errSignedOut) || w.tries() != 0 {
			t.Errorf("one that was looked at: %v, and %d tries", err, w.tries())
		}
	}
}

// The passcode there is is read when a try has its turn: one that waited while it was changed is wrong.
func TestATryThatWaitedIsHeldToTheNewPasscode(t *testing.T) {
	w := signedIn(t)
	a := w.app("Pocket")
	w.s.guard.one.Lock()
	answer := make(chan string)
	go func() {
		_, _, text := a.send("POST", "tokens/read", proving(thePasscode, nil), "", nil)
		answer <- text
	}()
	time.Sleep(200 * time.Millisecond)
	hash := must(hashPasscode("15937284"))
	if err := w.s.store.Change(func(v *Settings) error { v.Passcode = hash; return nil }); err != nil {
		t.Error(err)
	}
	w.s.guard.one.Unlock()
	if text := <-answer; !strings.Contains(text, `"wrong_passcode"`) {
		t.Errorf("it was answered %s", text)
	}
	if n := w.tries(); n != 0 {
		t.Errorf("%d tries are counted: it was the right one when it was sent", n)
	}
	// And where there is none, nothing is counted.
	if err := w.s.store.Change(func(v *Settings) error { v.Passcode = ""; return nil }); err != nil {
		t.Error(err)
	}
	was := w.tries()
	for range 7 {
		a.gets(409, "POST", "tokens/read", proving(thePasscode, nil), `"no_passcode"`)
	}
	if w.tries() != was {
		t.Error("a try at a passcode that is not there is counted")
	}
}

// Two changes at once are one after the other, and what proved the second is the wrong one by then. Who is shut out within
// the slow part changes nothing.
func TestThePasscodeIsChangedByOneAtATime(t *testing.T) {
	w := signedIn(t)
	a, page := w.app("Pocket"), w.app("another")
	now := thePasscode
	for range 3 {
		news := [2]string{"15937284", "26048395"}
		if slices.Contains(news[:], now) {
			news = [2]string{"37159406", "48260517"}
		}
		var codes [2]int
		var said [2]string
		var all sync.WaitGroup
		for i, code := range news {
			all.Go(func() {
				codes[i], _, said[i] = a.send("PUT", "passcode", proving(now, M{"passcode": code}), "", nil)
			})
		}
		all.Wait()
		won := slices.Index(codes[:], 200)
		if won < 0 || codes[1-won] != 403 || !strings.Contains(said[1-won], `"wrong_passcode"`) {
			t.Fatalf("%v %v", codes, said)
		}
		if w.tries() != 0 {
			t.Error("the second is counted, and was the right one when it was sent")
		}
		now = news[won]
		page.gets(200, "POST", "passcode/check", proving(now, nil), "true")
	}
	began := time.Now()
	page.gets(200, "PUT", "passcode", proving(now, M{"passcode": now}), "")
	takes, late := time.Since(began), 0
	for i := range 10 {
		x := w.app("Pocket")
		var code int
		var ended time.Time
		over := make(chan struct{})
		go func() {
			defer close(over)
			code, _, _ = x.send("PUT", "passcode", proving(now, M{"passcode": now}), "", nil)
			ended = time.Now()
		}()
		time.Sleep(takes * time.Duration(i) / 10)
		if _, err := w.s.stop(x.id); err != nil {
			t.Error(err)
		}
		stopped := time.Now()
		<-over
		if ended.Sub(stopped) < takes/10 { // (it may have been done before)
			continue
		}
		if late++; code != 401 {
			t.Errorf("stopped after %d/10 of it, it was answered %d", i, code)
		}
	}
	if late < 3 {
		t.Errorf("only %d were stopped in time", late)
	}
}

// What cannot be read says nothing of who is in: an app forgets a token that is refused.
func TestWhatCannotBeLookedUpIsNoRefusal(t *testing.T) {
	w := signedIn(t)
	a := w.app("Pocket")
	kept := must(w.s.store.read("access.json"))
	if err := w.s.store.write("access.json", []byte("{")); err != nil {
		t.Fatal(err)
	}
	for _, c := range [][2]string{{"GET", "mac"}, {"POST", "tokens/read"}, {"PUT", "passcode"}} {
		if code, head, said := a.send(c[0], c[1], proving(thePasscode, M{"passcode": "15937284"}), "", nil); code != 503 || head.Get("Retry-After") == "" {
			t.Errorf("%v was answered %d %s", c, code, said)
		}
	}
	// What answers without the API's own door, and a connected program.
	for _, path := range []string{"machines/alex/harbor/1/files/0", "machines/alex/harbor/1/pictures/0"} {
		if code, _, said := a.send("GET", path, nil, "", nil); code != 503 {
			t.Errorf("%s was answered %d %s", path, code, said)
		}
	}
	word := M{"Authorization": "Bearer " + a.token}
	if res, said := w.plain("POST", "/mcp", word, "{}"); res.StatusCode != 503 || res.Header.Get("Retry-After") == "" {
		t.Errorf("a program with the API token was answered %d %s", res.StatusCode, said)
	}
	if err := w.s.store.write("access.json", kept); err != nil {
		t.Fatal(err)
	}
	if err := w.s.store.write(agentsFile, []byte("{")); err != nil {
		t.Fatal(err)
	}
	if res, said := w.plain("POST", "/mcp", M{"Authorization": "Bearer " + agentWord + "FAKE"}, "{}"); res.StatusCode != 503 {
		t.Errorf("a connected program was answered %d %s", res.StatusCode, said)
	}
	a.gets(200, "POST", "tokens/read", proving(thePasscode, nil), "Pocket")
}

func TestATokenWithThePasscodeDoesWhatABrowserDoes(t *testing.T) {
	w := signedIn(t)
	a, b := w.app("Pocket"), w.app("Watch")
	w.another().must(200, "POST", "session", PasscodeIn{thePasscode}, "true")
	yes := func(more M) M { return proving(thePasscode, more) }

	var made TokenMade
	a.send("POST", "tokens", yes(M{"name": "a script"}), "", &made)
	if made.Token == "" || made.Name != "a script" {
		t.Fatalf("made %+v", made)
	}
	var list []TokenLine
	a.send("POST", "tokens/read", yes(nil), "", &list)
	for _, x := range list {
		if x.This != (x.ID == a.id) {
			t.Errorf("%s is this: %v", x.Name, x.This)
		}
	}
	a.gets(200, "DELETE", "tokens/"+made.ID, yes(nil), "Watch")

	var devices []DeviceLine
	a.send("POST", "devices/read", yes(nil), "", &devices)
	if len(devices) != 2 {
		t.Fatalf("%+v", devices)
	}
	a.gets(200, "DELETE", "devices/"+devices[0].ID, yes(nil), "")
	if n := len(must(w.s.store.Access()).Browsers); n != 1 {
		t.Errorf("%d browsers are left", n)
	}
	a.gets(200, "POST", "passkeys/read", yes(nil), "")
	a.gets(200, "POST", "push/read", yes(nil), "")
	a.gets(200, "POST", "agents/read", yes(nil), "")
	a.gets(200, "POST", "passcode/check", yes(nil), "true")

	// Another passcode: nobody is signed out, and the one before is wrong from then on.
	a.gets(400, "PUT", "passcode", yes(M{"passcode": "12"}), "bad_request")
	a.gets(200, "PUT", "passcode", yes(M{"passcode": "15937284"}), `"signed_in":true`)
	a.gets(403, "POST", "tokens/read", yes(nil), `"wrong_passcode"`)
	a.gets(200, "POST", "tokens/read", proving("15937284", nil), "Pocket")
	b.gets(200, "GET", "home", nil, "")

	// Everywhere is every browser; here is the token that asks, and no other.
	status, head, _ := a.send("DELETE", "devices", proving("15937284", nil), "", nil)
	if status != 200 || head.Get("Set-Cookie") != "" || len(must(w.s.store.Access()).Browsers) != 0 {
		t.Errorf("everywhere: %d, cookie %q", status, head.Get("Set-Cookie"))
	}
	a.gets(200, "GET", "home", nil, "")
	status, head, _ = a.send("DELETE", "session", proving("15937284", nil), "", nil)
	if status != 200 || head.Get("Set-Cookie") != "" {
		t.Errorf("here: %d, cookie %q", status, head.Get("Set-Cookie"))
	}
	a.gets(401, "GET", "home", nil, "signed_out")
	b.gets(200, "GET", "home", nil, "")
	b.gets(200, "DELETE", "tokens/"+b.id, proving("15937284", nil), "")
	for _, e := range w.s.store.Audit(2) { // (each of the two stopped itself, and the log says who it was)
		if e.Action != "stop a token" || e.By != e.Target || e.By == "" {
			t.Errorf("the log says %+v", e)
		}
	}
}

// The iPhone that a token's app adds is the one it is on, as with a browser.
func TestAnAppIsOnTheIPhoneItAdds(t *testing.T) {
	w := signedIn(t)
	w.shelf(nil)
	a := w.app("Pocket")
	a.gets(200, "POST", "iphones", proving(thePasscode, nil), "")
	w.s.shelf.mu.Lock()
	defer w.s.shelf.mu.Unlock()
	for _, i := range w.s.shelf.is.Invites {
		if i.Browser == a.id && time.Now().Before(i.Until) {
			return
		}
	}
	t.Errorf("no invitation is the token's: %+v", w.s.shelf.is.Invites)
}

func TestThePasscodeOfATokenIsWrittenNowhere(t *testing.T) {
	var log bytes.Buffer
	before := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(&log, &slog.HandlerOptions{Level: slog.LevelDebug})))
	defer slog.SetDefault(before)
	w := signedIn(t)
	a := w.app("Pocket")
	const wrong, right = "73916428", "15937284"
	a.gets(200, "PUT", "passcode", proving(thePasscode, M{"passcode": right}), "")
	said := ""
	for _, body := range []M{proving(wrong, M{"name": "x"}), proving(right, M{"name": "x"}), proving(right, M{"name": 7})} {
		_, _, text := a.send("POST", "tokens", body, "", nil)
		said += text
	}
	said += log.String()
	err := filepath.WalkDir(w.s.store.dir, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		data, err := os.ReadFile(path)
		said += string(data)
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(said) < 500 || strings.Contains(said, wrong) || strings.Contains(said, right) {
		t.Error("a passcode is in an answer, the log or a file")
	}
}
