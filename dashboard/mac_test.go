package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"testing"
	"time"
)

// theBridge is a Mac that only says what it is told to say. What the real one does is tried on a Mac (TestTheMac).
type theBridge struct {
	w    *world
	key  string
	says MacSays
}

func (b *theBridge) ask(way string, body, out any) int {
	b.w.t.Helper()
	code, _ := b.w.line("POST", "/hooks/mac/"+way, b.key, body, out)
	return code
}

// next is one question for work, which does not wait.
func (b *theBridge) next() macGiven {
	b.w.t.Helper()
	var out struct{ Given macGiven }
	if code := b.ask("next?wait=0", b.says, &out); code != 200 {
		b.w.t.Fatalf("the Mac was answered %d", code)
	}
	return out.Given
}

func (b *theBridge) came(p macPiece, code int) {
	b.w.t.Helper()
	b.w.line("POST", fmt.Sprintf("/hooks/machines/%s/came/%d", p.Line, p.Work.N), b.key, Came{Code: code, Seconds: 1}, nil)
}

func (w *world) aMac() *theBridge {
	w.t.Helper()
	var line MacLine
	if code, text := w.ask("POST", "mac/connect", nil, &line); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	code := regexp.MustCompile(`/hooks/mac/([A-Z0-9-]+) \| sh$`).FindStringSubmatch(line.Line)
	if code == nil {
		w.t.Fatalf("the line is %q", line.Line)
	}
	b := &theBridge{w, "FAKE-the-key-of-a-Mac", MacSays{Version: "1", Memory: 32, Battery: 80, Plugged: true, List: []string{"iphone on", "iphone open", "iphone tap", "iphone record", "iphone app", "pnpm", "npm", "node", "up", "show", "reach github.com"}, Checks: []MacCheck{}, Phones: []MacPhone{}}}
	if got, text := w.line("POST", "/hooks/mac/hello", "", map[string]string{"code": code[1], "key": fingerprint(b.key), "name": "Alex's Mac"}, nil); got != 200 {
		w.t.Fatalf("%d %s", got, text)
	}
	if got, _ := w.line("POST", "/hooks/mac/hello", "", map[string]string{"code": code[1], "key": fingerprint("another"), "name": "Mallory's"}, nil); got != 403 {
		w.t.Fatalf("the line was good twice: %d", got)
	}
	b.next()
	return b
}

// onMac gives a checkout a place on the Mac, as lineMac does once the right to it was shown.
func (w *world) onMac(repo string) (id, secret string) {
	w.s.lines.mu.Lock()
	defer w.s.lines.mu.Unlock()
	id, secret = fingerprint(repo + time.Now().String())[:24], "FAKE-secret-"+repo+fmt.Sprint(len(w.s.lines.all))
	l := w.s.lines.new(id, fingerprint(secret), repo, "macos", "main")
	l.mine, l.key, l.stands, l.ready, l.attempt = true, w.s.mac.is.Key, Stands{State: "ready"}, time.Now(), 1
	return id, secret
}

func (w *world) wants(id, secret string, args ...string) (n int, why string) {
	w.t.Helper()
	code, text := w.line("POST", "/hooks/machines/"+id+"/work", secret, Work{Do: "mac", Args: args}, nil)
	if code != 200 {
		return 0, text
	}
	_, _ = fmt.Sscanf(text, `{"n":%d}`, &n)
	return n, ""
}

func (w *world) mac() MacPage {
	w.t.Helper()
	var p MacPage
	if code, text := w.ask("GET", "mac", nil, &p); code != 200 {
		w.t.Fatalf("%d %s", code, text)
	}
	return p
}

func done(all []macPiece) string {
	out := []string{}
	for _, p := range all {
		out = append(out, strings.Join(p.Work.Args, " "))
	}
	return strings.Join(out, ", ")
}

func TestAMacIsConnected(t *testing.T) {
	w := signedIn(t)
	if p := w.mac(); p.Connected || p.State != "none" {
		t.Fatalf("%+v", p)
	}
	if code, text := w.line("GET", "/hooks/mac/AAAA-BBBB", "", nil, nil); code != 200 || !strings.Contains(text, "used already") || strings.Contains(text, "curl") {
		t.Errorf("a code nobody gave: %d %s", code, text)
	}
	b := w.aMac()
	if p := w.mac(); !p.Connected || p.State != "idle" || p.Name != "Alex's Mac" || p.Set.Phones != 3 || p.Suggested != 5 {
		t.Errorf("%+v", p)
	}
	for _, way := range []string{"next?wait=0", "says", "bye"} {
		if code, _ := w.line("POST", "/hooks/mac/"+way, "not its key", b.says, nil); code != 410 {
			t.Errorf("%s let somebody in: %d", way, code)
		}
	}
	// An API token reads and stops, and gives nobody a way in: that is the owner's, in a browser.
	app := w.letIn()
	for way, want := range map[string]int{"GET mac": 200, "POST mac/pause": 200, "POST mac/resume": 200, "POST mac/connect": 403, "PUT mac/settings": 403, "POST mac/allow": 403} {
		method, at, _ := strings.Cut(way, " ")
		if code, _, _ := app.send(method, at, MacSettings{Phones: 2, Off: []string{}}, "", nil); code != want {
			t.Errorf("a token: %s answered %d, not %d", way, code, want)
		}
	}
	id, secret := w.onMac("alex/atlas")
	if n, why := w.wants(id, secret, "iphone", "on"); n != 1 {
		t.Fatal(why)
	}
	if code, _ := w.ask("DELETE", "mac", nil, nil); code != 200 {
		t.Fatal("it could not be disconnected")
	}
	if code := b.ask("next?wait=0", b.says, nil); code != 410 {
		t.Errorf("its key is still good: %d", code)
	}
	w.eventually("the session has ended", func() bool {
		code, _ := w.line("GET", "/hooks/machines/"+id, secret, nil, nil)
		_, why := w.wants(id, secret, "iphone", "on")
		return code == 200 && strings.Contains(why, "gone")
	})
}

func TestOnlyTheListIsDone(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	id, secret := w.onMac("alex/atlas")
	for _, args := range [][]string{{"bash", "-c", "ls"}, {"rm", "-rf", "/"}, {"iphone"}, {"iphone", "erase"}, {"reach github.com"}, {"/bin/sh"}, {}, {"python3"}} {
		if n, why := w.wants(id, secret, args...); n != 0 || !strings.Contains(why, "not on the list") && !strings.Contains(why, "no command") {
			t.Errorf("%q was taken: %s", args, why)
		}
	}
	for _, do := range []Work{{Do: "run", Run: "ls"}, {Do: "give", Paths: []string{"."}, Run: "ls"}, {Do: "hold", Hold: 60}} {
		if code, _ := w.line("POST", "/hooks/machines/"+id+"/work", secret, do, nil); code == 200 && do.Do != "give" {
			t.Errorf("%+v was taken", do)
		}
	}
	if _, why := w.wants(id, secret, "iphone", "app", "build"); !strings.Contains(why, "iphone-apps on") {
		t.Errorf("iPhone apps are off, and it was said: %s", why)
	}
	// Its key does not open the way of a hired machine, on which nobody asks whether it may begin.
	if code, _ := w.line("POST", "/hooks/machines/"+id+"/next?wait=0", b.key, struct{}{}, nil); code != 400 {
		t.Errorf("the Mac was given work by another way: %d", code)
	}
	// What a new version adds waits for the owner.
	b.says.Wants = []string{"iphone shake"}
	b.next()
	if _, why := w.wants(id, secret, "iphone", "shake"); !strings.Contains(why, "has not said yes") {
		t.Error(why)
	}
	if code, _ := w.ask("POST", "mac/allow", nil, nil); code != 200 {
		t.Fatal("it could not be allowed")
	}
	if g := b.next(); len(g.Allow) != 1 || g.Allow[0] != "iphone shake" {
		t.Errorf("%+v", g.Allow)
	}
}

// A command that is stopped while it waits never begins, whoever stops it: `--no-wait` that found no room, its asker, or
// the owner on its page.
func TestWhatIsStoppedWhileItWaitsNeverBegins(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	id, secret := w.onMac("alex/atlas")
	b.says.Plugged = false
	b.next()
	var stands struct{ Hinders string }
	if w.line("GET", "/hooks/machines/"+id, secret, nil, &stands); !strings.Contains(stands.Hinders, "on battery") {
		t.Errorf("whoever asks whether it is there hears %q", stands.Hinders)
	}
	b.says.Apps = true // its owner turned them on after the session began
	b.next()
	var now struct {
		Apps bool
		List []string
	}
	if w.line("GET", "/hooks/machines/"+id, secret, nil, &now); !now.Apps || len(now.List) != len(b.says.List) {
		t.Errorf("whoever asks how it stands now hears %+v", now)
	}
	n, _ := w.wants(id, secret, "iphone", "on")
	other, _ := w.wants(id, secret, "iphone", "open", "http://localhost:3000")
	w.wants(id, secret, "npm", "test")
	if code, text := w.line("POST", "/hooks/machines/"+id+"/work", secret, Work{Do: "stop", Of: n}, nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	if code, text := w.ask("POST", fmt.Sprintf("machines/alex/atlas/%d/commands/%d/stop", w.mac().Line[0].Run, other), nil, nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	var said struct{ Came *Came }
	w.line("GET", fmt.Sprintf("/hooks/machines/%s/work/%d?from=0", id, n), secret, nil, &said)
	if said.Came == nil || said.Came.Says != "it was stopped before it began" {
		t.Errorf("whoever asked hears %+v", said.Came)
	}
	if p := w.mac(); len(p.Line) != 1 {
		t.Errorf("in line: %+v", p.Line)
	}
	b.says.Plugged = true
	if g := b.next().Work; done(g) != "npm test" {
		t.Fatalf("the Mac was given: %s", done(g))
	}
}

// The log has all that happened there, a page at a time, and one that is read stands still.
func TestTheLogOfTheMac(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	id, secret := w.onMac("alex/atlas")
	for i := range 23 {
		w.wants(id, secret, "npm", fmt.Sprint("test ", i))
		for _, x := range b.next().Work {
			b.came(x, 0)
		}
	}
	page := func(ask string) (out MacLog) {
		t.Helper()
		if code, text := w.ask("GET", "mac/log"+ask, nil, &out); code != 200 {
			t.Fatalf("%d %s", code, text)
		}
		return
	}
	says := func(e MacLogged) string {
		switch {
		case e.Event != nil:
			return strings.TrimSpace(e.Event.Repo + " " + e.Event.Text)
		case e.Waits != nil:
			return "waits " + e.Waits.What
		}
		return e.Command.Command.Run
	}
	w.wants(id, secret, "npm", "slow")
	slow := b.next().Work
	one := page("")
	if one.Page != 1 || one.Pages != 3 || one.Next != 9 || len(one.Entries) != 10 || says(one.Entries[0]) != "npm slow" || says(one.Entries[1]) != "npm test 22" {
		t.Fatalf("%+v", one)
	}
	until := "until=" + url.QueryEscape(one.Until.Format(time.RFC3339Nano))
	two := page("?from=9&" + until)
	for _, x := range slow {
		b.came(x, 0) // (it ran while the first page was read, and is in no page after it)
	}
	if last := page("?from=19&" + until); last.Page != 3 || last.Pages != 3 || last.Next != 0 || len(last.Entries) != 4 {
		t.Errorf("%+v", last)
	}
	w.wants(id, secret, "npm", "more")
	b.next()
	b.says.Phones = []MacPhone{{Line: id, Name: "iPhone 18 Pro", Since: time.Now()}}
	b.next()
	b.says.Phones, b.says.Version = nil, "2"
	b.next()
	w.ask("POST", "mac/pause", MacDo{}, nil)
	w.wants(id, secret, "npm", "last")
	got := []string{}
	for _, e := range page("?most=6").Entries {
		got = append(got, says(e))
	}
	if want := []string{"npm more", "waits npm last", "Paused", "alex/atlas Its iPhone was turned off", "Updated itself to version 2", "alex/atlas Its iPhone is on"}; !slices.Equal(got, want) {
		t.Errorf("%q", got)
	}
	if again := page("?from=9&" + until); again.Page != 2 || again.Pages != 3 || says(again.Entries[0]) != says(two.Entries[0]) || says(again.Entries[9]) != says(two.Entries[9]) {
		t.Errorf("the page moved: %+v", again)
	}
	if past := page("?from=500"); len(past.Entries) != 0 || past.Next != 0 {
		t.Errorf("past its end: %+v", past)
	}
	if none := page("?repo=alex/harbor"); len(none.Entries) != 0 || none.Pages != 1 || !slices.Equal(none.Repos, []string{"alex/atlas"}) {
		t.Errorf("%+v", none)
	}
}

func TestTheMacsOwnLine(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	if code, text := w.ask("PUT", "mac/settings", MacSettings{Phones: 1, Off: []string{}}, nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	one, his := w.onMac("alex/atlas")
	two, hers := w.onMac("alex/harbor")
	w.wants(one, his, "iphone", "open", "http://localhost:3000")
	w.wants(one, his, "iphone", "tap", "Add")
	w.wants(two, hers, "iphone", "on")
	w.wants(two, hers, "pnpm", "test")
	got := b.next().Work
	if done(got) != "iphone open http://localhost:3000, pnpm test" {
		t.Fatalf("it was given: %s", done(got))
	}
	p := w.mac()
	if p.State != "works" || len(p.Works) != 2 || len(p.Line) != 2 || p.Line[0].For[0] != "The command before it is still at work on this iPhone" || p.Line[1].For[0] != "Your Mac: 1 of 1 iPhones are in use" {
		t.Fatalf("%+v", p)
	}
	// Whoever asks hears the same.
	var said struct{ Place *Place }
	w.line("GET", "/hooks/machines/"+two+"/work/1?from=0&wait=20", hers, nil, &said)
	if said.Place == nil || said.Place.Number != 2 {
		t.Fatalf("%+v", said)
	}
	b.says.Phones = []MacPhone{{Line: one, Name: "iPhone 18 Pro", Shows: "localhost:3000", Since: time.Now()}}
	b.came(got[0], 0)
	if g := b.next().Work; done(g) != "iphone tap Add" {
		t.Fatalf("then: %s", done(g))
	} else {
		b.came(g[0], 0)
	}
	if g := b.next().Work; len(g) != 0 { // (the iPhone that is on is still the first one's)
		t.Fatalf("a second iPhone: %s", done(g))
	}
	if code, _ := w.ask("POST", "mac/phones/alex/atlas/"+fmt.Sprint(w.mac().Phones[0].Run)+"/off", nil, nil); code != 200 {
		t.Fatal("it cannot be turned off")
	}
	if g := b.next(); len(g.PhoneOff) != 1 || g.PhoneOff[0] != one {
		t.Fatalf("%+v", g)
	}
	b.says.Phones = nil
	if g := b.next().Work; done(g) != "iphone on" {
		t.Fatalf("its turn: %s", done(g))
	}
	// Paused, asleep, on battery: everything waits, and says for what.
	w.ask("POST", "mac/pause", MacDo{}, nil)
	w.wants(one, his, "npm", "test")
	if g := b.next().Work; len(g) != 0 || w.mac().Line[0].For[0] != "Your Mac was paused by its owner" || w.mac().State != "paused" {
		t.Fatalf("%s %+v", done(g), w.mac().Line)
	}
	w.ask("POST", "mac/resume", nil, nil)
	b.says.Plugged = false
	if g := b.next().Work; len(g) != 0 || !strings.Contains(w.mac().Line[0].For[0], "on battery") {
		t.Fatalf("%s %+v", done(g), w.mac().Line)
	}
	w.s.mac.mu.Lock()
	w.s.mac.is.Heard = time.Now().Add(-10 * time.Minute)
	w.s.mac.mu.Unlock()
	if p := w.mac(); p.State != "asleep" || p.Line[0].For[0] != "Your Mac sleeps" || len(p.Phones) != 0 {
		t.Fatalf("%+v", p)
	}
	b.says.Plugged = true
	w.wants(two, hers, "npm", "later")
	if code, _ := w.ask("POST", "machines/line/"+w.mac().Line[1].ID+"/front", nil, nil); code != 200 {
		t.Fatal("it cannot go to the front")
	}
	if g := b.next().Work; done(g) != "npm later, npm test" {
		t.Fatalf("in turn: %s", done(g))
	}
	// All of it stops, and a repository that is taken out loses its place.
	w.ask("POST", "mac/stop", nil, nil)
	stops := 0
	for _, x := range b.next().Work {
		if x.Work.Do == "stop" {
			stops++
		}
	}
	if stops != 4 { // (nobody has said yet that `pnpm test` and `iphone on` ended)
		t.Errorf("%d were stopped", stops)
	}
	w.ask("PUT", "mac/settings", MacSettings{Phones: 2, Off: []string{"alex/atlas"}}, nil)
	if _, why := w.wants(one, his, "iphone", "on"); !strings.Contains(why, "took alex/atlas out") {
		t.Error(why)
	}
	if g := b.next(); len(g.Sessions) != 1 || g.Sessions[0] != two {
		t.Errorf("%+v", g.Sessions)
	}
}

// No more of its disk than the owner allows: the Mac says whose copy has to go, and that nothing new fits.
func TestTheRoomOnTheMac(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	set := func(body string) (out MacPage, code int) {
		code, _ = w.ask("PUT", "mac/settings", json.RawMessage(body), &out)
		return
	}
	if g := b.next(); g.Set.Disk != macDisk {
		t.Errorf("it begins with %d GB", g.Set.Disk)
	}
	if m, code := set(`{"phones":2,"off":[],"disk":40}`); code != 200 || m.Set.Disk != 40 {
		t.Errorf("%d %+v", code, m.Set)
	}
	if m, _ := set(`{"phones":3,"off":[]}`); m.Set.Disk != 40 || m.Set.Phones != 3 {
		t.Errorf("an app that knows of no limit changed it: %+v", m.Set)
	}
	for _, bad := range []string{"1", "-5", "5000"} {
		if _, code := set(`{"phones":2,"off":[],"disk":` + bad + `}`); code != 400 {
			t.Errorf("%s GB: %d", bad, code)
		}
	}
	one, his := w.onMac("alex/atlas")
	two, hers := w.onMac("alex/harbor")
	w.wants(one, his, "npm", "test")
	w.wants(two, hers, "npm", "test")
	work := b.next().Work
	for _, x := range work {
		if x.Line == one {
			b.came(x, 0)
		}
	}
	b.says.Goes = []string{one, two}
	b.next()
	if g := b.next(); !slices.Equal(g.Sessions, []string{two}) {
		t.Errorf("who is at work stays, and the other goes: %v", g.Sessions)
	}
	b.says.Goes, b.says.Full = nil, true
	b.next()
	n, _ := w.wants(two, hers, "npm", "build")
	if g := b.next(); n == 0 || len(g.Work) != 0 {
		t.Errorf("it began with no room: %+v", g.Work)
	}
	var log MacLog
	w.ask("GET", "mac/log", nil, &log)
	said := ""
	for _, e := range log.Entries {
		if e.Event != nil {
			said += e.Event.Repo + " " + e.Event.Text + "\n"
		}
		if e.Waits != nil {
			said += strings.Join(e.Waits.For, " ") + "\n"
		}
	}
	for _, want := range []string{"alex/atlas Its copy went, to make room", "Its 40 GB are full", "the 40 GB that standards may take there are full"} {
		if !strings.Contains(said, want) {
			t.Errorf("%q is not in\n%s", want, said)
		}
	}
	b.says.Full = false
	b.next()
	if g := b.next(); len(g.Work)+len(b.next().Work) > 1 {
		t.Errorf("%+v", g.Work)
	}
}

// What a command made there is the asker's and stays on its page, and an iPhone is shown while somebody looks.
func TestPicturesOfTheMac(t *testing.T) {
	w := signedIn(t)
	b := w.aMac()
	id, secret := w.onMac("alex/atlas")
	n, _ := w.wants(id, secret, "iphone", "open", "http://localhost:3000")
	b.says.Phones = []MacPhone{{Line: id, Name: "iPhone 18 Pro", Shows: "localhost:3000", Since: time.Now()}}
	p := b.next().Work[0]
	shot := []byte("\x89PNG FAKE")
	tgz := packed(map[string]string{"home.png": string(shot)})
	if code, text := w.line("PUT", fmt.Sprintf("/hooks/machines/%s/files?n=%d", id, n), b.key, tgz, nil); code != 200 {
		t.Fatalf("%d %s", code, text)
	}
	b.came(p, 0)
	if code, text := w.line("GET", fmt.Sprintf("/hooks/machines/%s/files?n=%d", id, n), secret, nil, nil); code != 200 || text != string(tgz) {
		t.Errorf("%d, %d bytes", code, len(text))
	}
	run := fmt.Sprint(w.mac().Phones[0].Run)
	at := "/api/v1/mac/phones/alex/atlas/" + run + "/picture"
	if r := must(w.c.Get(w.web.URL + at)); r.StatusCode != 404 {
		t.Errorf("a picture that is not there: %d", r.StatusCode)
	}
	if g := b.next(); len(g.Watch) != 1 {
		t.Fatalf("nobody told the Mac that somebody looks: %+v", g)
	}
	if code, text := w.line("PUT", "/hooks/mac/picture/"+id, b.key, shot, nil); code != 200 || !strings.Contains(text, "true") {
		t.Errorf("%d %s", code, text)
	}
	r := must(w.c.Get(w.web.URL + at))
	if body := must(io.ReadAll(r.Body)); r.StatusCode != 200 || !bytes.Equal(body, shot) {
		t.Errorf("%d", r.StatusCode)
	}
	if r := must(http.Get(w.web.URL + at)); r.StatusCode != 401 {
		t.Errorf("whoever is not signed in: %d", r.StatusCode)
	}
}

const aWarmOne = `
import json, os, sys
sys.path.insert(0, sys.argv[1])
import bridge as b
if not b.read("base.json"):
    kind, ios = b.newest()
    os.makedirs(b.AT, exist_ok=True)
    b.sim("shutdown", sys.argv[2], check=False)
    b.write("base.json", {"udid": b.sim("clone", sys.argv[2], "standards").strip(), "is": [kind["identifier"], ios["identifier"]]})
`

// typed is somebody at a keyboard, who reads before they answer.
func typed(answers ...string) io.Reader {
	r, w := io.Pipe()
	go func() {
		for _, a := range answers {
			time.Sleep(6 * time.Second)
			_, _ = io.WriteString(w, a)
		}
		time.Sleep(time.Minute)
		_ = w.Close()
	}()
	return r
}

// Every way of it on a Mac, with the real bridge, the real lock and the real command. It wants a Mac with Xcode that
// nobody minds: `go test -run TestTheMac$ -timeout 60m`, with STANDARDS_MAC=1.
func TestTheMac(t *testing.T) {
	if runtime.GOOS != "darwin" || os.Getenv("STANDARDS_MAC") == "" {
		t.Skip("this wants a Mac of its own")
	}
	w := signedIn(t)
	w.s.address = w.web.URL
	f := services(t, w)
	here := f.aRepository(w)
	w.shows(filepath.Join(f.dir, "hub", "alex", "atlas"))
	home, mac := must(os.UserHomeDir()), must(filepath.Abs("../mac"))
	began := time.Now()
	say := func(format string, a ...any) {
		t.Logf("%6.1f s  "+format, append([]any{time.Since(began).Seconds()}, a...)...)
	}

	// A new iPhone takes a small Mac of GitHub's ten minutes, and it has one that has been on: that is the warm one here.
	if warm := os.Getenv("SIMULATOR_UDID"); warm != "" {
		if out, err := exec.Command("python3", "-c", aWarmOne, mac, warm).CombinedOutput(); err != nil {
			t.Fatalf("%s", out)
		}
	}
	var line MacLine
	w.ask("POST", "mac/connect", nil, &line)
	c := exec.Command("script", "-q", "/dev/null", "/bin/sh", "-c", line.Line)
	c.Env, c.Stdin = append(os.Environ(), "STANDARDS_MAC_FROM=file://"+mac), typed("y\n", "y\n")
	c.WaitDelay = time.Second
	out, err := c.CombinedOutput()
	say("connected: %s", out)
	if !w.mac().Connected {
		t.Fatal(err)
	}
	defer func() {
		log, _ := os.ReadFile(filepath.Join(home, ".standards-mac/log.txt"))
		t.Logf("the bridge said:\n%s", log)
		if os.Getenv("STANDARDS_MAC_KEEP") != "" { // (another run soon needs no new iPhone)
			_ = exec.Command("launchctl", "bootout", fmt.Sprintf("gui/%d/standards.mac", os.Getuid())).Run()
			return
		}
		c := exec.Command("script", "-q", "/dev/null", "/bin/sh", filepath.Join(home, ".standards-mac/mac"), "remove")
		c.Stdin = typed("y\n")
		c.WaitDelay = time.Second
		out, _ := c.CombinedOutput()
		say("%s", out)
		if _, err := os.Stat(filepath.Join(home, ".standards-mac")); err == nil {
			wrong(t, "something is left of it")
		}
		fmt.Printf("%s\n", strings.Join(wrongs, "\n"))
	}()
	for end := time.Now().Add(15 * time.Minute); ; time.Sleep(time.Second) {
		p := w.mac()
		if p.Says.Version != "" && !p.Says.Checking || time.Now().After(end) {
			for _, c := range p.Says.Checks {
				say("%v  %s: %s", c.OK, c.Name, c.Says)
			}
			say("%s %s, macOS %s, Xcode %s, iOS %s; %d ways tried, worked: %q; %s", p.Name, p.Says.Chip, p.Says.MacOS, p.Says.Xcode, p.Says.IOS, p.Says.Tried.Ways, p.Says.Tried.Worked, p.State)
			if p.State != "idle" || len(p.Says.Tried.Worked) != 0 {
				t.Fatalf("its self-test: %+v", p.Says)
			}
			break
		}
	}
	runs := func(want int, words ...string) string {
		t.Helper()
		from := time.Now()
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Minute)
		defer cancel()
		c := exec.CommandContext(ctx, "python3", append([]string{must(filepath.Abs("../ci/standards.py"))}, words...)...)
		c.Dir = here
		c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + f.dir, "GITHUB_API_URL=" + w.s.gh.api, "GH_TOKEN=FAKE", "STANDARDS_DASHBOARD=" + w.web.URL, "GITHUB_REPOSITORY=alex/atlas"}
		out, _ := c.CombinedOutput()
		say("%.1f s, code %d: %s\n%s", time.Since(from).Seconds(), c.ProcessState.ExitCode(), strings.Join(words, " "), out)
		if want >= 0 && c.ProcessState.ExitCode() != want {
			wrong(t, "%s ended with %d: %s", strings.Join(words, " "), c.ProcessState.ExitCode(), lastLine(string(out)))
		}
		return string(out)
	}
	mine := func(want int, words ...string) string {
		t.Helper()
		return runs(want, append([]string{"machine", "run", "mymac", "--"}, words...)...)
	}
	theMacTries(t, w, here, runs, mine)
}

// Ports go both ways between a session and the Mac, by the program each side really runs: a page, a large file, and
// what is said over a connection that stays.
func TestPortsOfTheMac(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("Python is not here")
	}
	w := signedIn(t)
	b := w.aMac()
	id, secret := w.onMac("alex/atlas")
	if code, _ := w.line("POST", "/hooks/machines/"+id+"/pipe?wait=0", "FAKE-another", []byte{}, nil); code != 404 {
		t.Fatalf("somebody else reads along: %d", code)
	}
	// A tunnel has a pipe of its own, as long as its work goes on, and nothing else has one.
	var got struct{ N int }
	w.line("POST", "/hooks/machines/"+id+"/work", secret, Work{Do: "mac", Args: []string{"show", "5001"}, Pipe: true}, &got)
	other, _ := w.wants(id, secret, "show", "5002")
	var give struct{ N int }
	w.line("POST", "/hooks/machines/"+id+"/work", secret, Work{Do: "give", Paths: []string{"a"}, Pipe: true}, &give)
	for _, of := range []string{fmt.Sprint(other), fmt.Sprint(give.N), "1000", "0", "-1", "x", ""} {
		if code, _ := w.line("POST", "/hooks/machines/"+id+"/pipe?put=1&of="+of, secret, []byte("x"), nil); code != 404 {
			t.Errorf("of=%q has a pipe: %d", of, code)
		}
	}
	// An answer can be lost on its way. What is sent again comes once, and what was fetched stays until it is said that it came.
	var lost struct{ N int }
	w.line("POST", "/hooks/machines/"+id+"/work", secret, Work{Do: "mac", Args: []string{"show", "5003"}, Pipe: true}, &lost)
	at := "/hooks/machines/" + id + "/pipe?of=" + fmt.Sprint(lost.N)
	for _, x := range []string{"1", "1", "2", "2"} {
		w.line("POST", at+"&put=1&letter="+x, secret, []byte("<"+x+">"), nil)
	}
	reads := func(more string) (string, string) {
		req, _ := http.NewRequest("POST", w.web.URL+at+"&wait=0"+more, nil)
		req.Header.Set("Authorization", "Bearer "+b.key)
		res := must(http.DefaultClient.Do(req))
		defer res.Body.Close()
		return string(must(io.ReadAll(res.Body))), res.Header.Get("X-Pipe")
	}
	for range 2 {
		if said, name := reads("&got=0&at="); said != "<1><2>" || !strings.HasSuffix(name, " 2") {
			t.Errorf("fetched: %q, %q", said, name)
		}
	}
	_, name := reads("&got=0&at=")
	if said, _ := reads("&got=2&at=another"); said != "<1><2>" {
		t.Errorf("what came of another pipe is not what came of this: %q", said)
	}
	if said, _ := reads("&got=2&at=" + strings.Fields(name)[0]); said != "" {
		t.Errorf("it came, and comes again: %q", said)
	}
	c := exec.Command("python3", "-c", bothSides, must(filepath.Abs("..")), w.web.URL, id, secret, b.key, fmt.Sprint(got.N))
	out, err := c.CombinedOutput()
	if err != nil || strings.Count(string(out), "fine") != 7 {
		t.Fatalf("%v\n%s", err, out)
	}
}

const bothSides = `
import sys, threading, socket, time, types, hashlib
root, address, line, secret, key, of = sys.argv[1:]
sys.path.insert(0, root + "/ci")
from standards_ci import mymac
b = mymac.bridge()
def server(echo):
    s = socket.create_server(("127.0.0.1", 0))
    def one(c):
        with c:
            while data := c.recv(65536):
                if data == b"large": c.sendall(b"x" * 3_000_000); return
                c.sendall(echo + data)
    def door():
        while True: threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()
    threading.Thread(target=door, daemon=True).start()
    return s.getsockname()[1]
here, there = server(b"session: "), server(b"mac: ")
bridge = types.SimpleNamespace(home=b.Dashboard(address, key), phones={}, sessions={}, hand=threading.RLock(), tells=lambda: None)
mac = b.Session(bridge, line, "alex/atlas")
free = socket.create_server(("127.0.0.1", 0)); shown = free.getsockname()[1]; free.close()
mac.pipe = b.Pipe(mac); mac.listen(shown); mac.ports = {shown: "show", there: "open"}
one = types.SimpleNamespace(is_={"dashboard": address, "secret": secret, "id": line})
side = mymac.Side(one, shown, here)
def says(p, *what):
    with socket.create_connection(("127.0.0.1", p), 5) as c:
        c.settimeout(20); out = []
        for x in what: c.sendall(x); out.append(c.recv(65536))
        return out
got = says(shown, b"one", b"two")
print("fine" if got == [b"session: one", b"session: two"] else "bad %s" % got, "a port of the session is there, and stays open")
with socket.create_connection(("127.0.0.1", shown), 5) as c:
    c.sendall(b"large"); n = 0; began = time.time()
    while data := c.recv(65536): n += len(data)
    print("fine" if n == 3_000_000 else "bad", n, "bytes in", round(time.time() - began, 2), "s, and its end")
free = socket.create_server(("127.0.0.1", 0)); other = free.getsockname()[1]; free.close()
mac.ports[other] = "show"; mac.tunnels["show", other] = b.Tunnel(mac, other, int(of)); mac.listen(other)
second = mymac.Side(one, other, server(b"second: "), int(of))
got = [says(p, b"x")[0] for p in (shown, other) * 5]
print("fine" if got == [b"session: x", b"second: x"] * 5 else "bad %s" % got, "two tunnels, and each has its own")
asks = socket.create_server(("127.0.0.1", 0)); at = asks.getsockname()[1]
def door():
    while True: threading.Thread(target=side.pipe.dials, args=(asks.accept()[0], there), daemon=True).start()
threading.Thread(target=door, daemon=True).start()
print("fine" if says(at, b"one", b"two") == [b"mac: one", b"mac: two"] else "bad", "a server of the session's there is here")
mac.ports.pop(there)
with socket.create_connection(("127.0.0.1", at), 5) as c:
    c.settimeout(10); c.sendall(b"one")
    try: got = c.recv(10)
    except ConnectionResetError: got = b""
    print("fine" if got == b"" else "bad", "a port the session did not start is closed to it")
mac.deaf(shown)
try: says(shown, b"x"); print("bad")
except OSError: print("fine and nothing listens any more")
all_ = [threading.Thread(target=lambda: None)]
mac.listen(shown); got = []
all_ = [threading.Thread(target=lambda i=i: got.append(says(shown, b"%d" % i) == [b"session: %d" % i])) for i in range(30)]
[x.start() for x in all_]; [x.join() for x in all_]
print("fine" if got == [True] * 30 else "bad", "thirty at once")
`
