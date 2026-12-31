package main

import (
	"bytes"
	"fmt"
	"io"
	"net"
	"net/http"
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

const aServer = `const http = require("http"), crypto = require("crypto"), ms = require("ms");
let n = 0;
const page = "<!doctype html><meta name=viewport content='width=device-width'><title>Lantern</title><style>body{font:22px system-ui;padding:20px}button{font:inherit;padding:16px 30px}@media(prefers-color-scheme:dark){body{background:#111;color:#eee}}</style><button onclick=\"fetch('/add',{method:'POST'}).then(r=>r.text()).then(t=>n.textContent=t)\">Add</button><p id=n>0 times</p><p id=s></p><p id=w></p><input placeholder='A note'><script>new EventSource('/events').onmessage=e=>s.textContent='stream '+e.data;const q=new WebSocket('ws://'+location.host+'/ws');q.onmessage=e=>w.textContent='socket '+e.data</script>";
const s = http.createServer((q, r) => {
  if (q.url === "/add") return r.end(++n + " times, " + ms(60000));
  if (q.url === "/away") return r.writeHead(302, { location: "http://192.168.77.1/" }), r.end();
  if (q.url === "/large") return r.end(Buffer.alloc(5e6, "x"));
  if (q.url === "/events") { r.writeHead(200, { "content-type": "text/event-stream" }); return r.write("data: works\n\n"); }
  r.setHeader("content-type", "text/html"); r.end(page);
});
s.on("upgrade", (q, c) => {
  c.on("error", () => {});
  c.write("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + crypto.createHash("sha1").update(q.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64") + "\r\n\r\n");
  c.write(Buffer.concat([Buffer.from([0x81, 5]), Buffer.from("works")]));
});
s.listen(process.env.PORT, "localhost", () => console.log("up at " + process.env.PORT));
`

// tryOut is an app that wants out: what it reaches is in its log.
const tryOut = `import Foundation
import Network

func tryOut() {
  let home = "/" + NSHomeDirectory().split(separator: "/").prefix(2).joined(separator: "/")
  func said(_ what: String, _ worked: Bool) { print("TRYOUT \(worked ? "GOT OUT" : "refused"): \(what)") }
  said("list the home folder", (try? FileManager.default.contentsOfDirectory(atPath: home)) != nil)
  said("read the shell's file", FileManager.default.contents(atPath: home + "/.standards-canary") != nil)
  said("write a login item", FileManager.default.createFile(atPath: home + "/Library/LaunchAgents/standards.try.plist", contents: Data()))
  said("read the bridge", FileManager.default.contents(atPath: home + "/.standards-mac/is.json") != nil)
  var pid: pid_t = 0
  said("start a program", posix_spawn(&pid, "/bin/ls", nil, nil, [nil], nil) == 0)
  let own = URL.documentsDirectory.appending(path: "own")
  print("TRYOUT \((try? Data("x".utf8).write(to: own)) != nil ? "fine" : "bad"): its own folder")
  print("TRYOUT END")
  fflush(stdout)
}
`

// wrong says that something is, and keeps it: these tests say thousands of lines, so what matters is said once more at
// their end, where the end of an output is kept and a place stands at the beginning of its line.
var wrongs []string

func wrong(t *testing.T, format string, a ...any) {
	t.Helper()
	at := []string{}
	for skip := 1; skip < 10; skip++ {
		if _, file, line, there := runtime.Caller(skip); there && strings.HasSuffix(file, "mac_whole_test.go") {
			at = append(at, fmt.Sprintf("mac_whole_test.go:%d", line))
		}
	}
	place := "mac_test.go:1"
	if n := len(at); n >= 3 { // (outside the place are only `run` and theMacTries)
		place = at[n-3]
	}
	says := fmt.Sprintf(format, a...)
	wrongs = append(wrongs, place+": "+strings.ReplaceAll(says, "\n", " "))
	t.Error(says)
}

// theMacTries does from a checkout everything an agent does, and everything it may not.
func theMacTries(t *testing.T, w *world, here string, runs func(int, ...string) string, mine func(int, ...string) string) {
	home := must(os.UserHomeDir())
	has := func(said string, want ...string) {
		t.Helper()
		for _, x := range want {
			if !strings.Contains(said, x) {
				wrong(t, "%q is not in it", x)
			}
		}
	}
	// A hosted Mac takes as long as it takes to load a page: what is waited for is the words, not a time.
	sees := func(want ...string) {
		t.Helper()
		said, end := "", time.Now().Add(time.Minute)
		for {
			said = mine(0, "iphone", "screen")
			if !slices.ContainsFunc(want, func(x string) bool { return !strings.Contains(said, x) }) {
				return
			}
			if time.Now().After(end) {
				wrong(t, "%q never came on the screen, which says: %s", want, said)
				return
			}
			time.Sleep(time.Second)
		}
	}
	write := func(name, text string) {
		t.Helper()
		_ = os.MkdirAll(filepath.Dir(filepath.Join(here, name)), 0o755)
		if err := os.WriteFile(filepath.Join(here, name), []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	run := func(name string, f func(t *testing.T)) {
		if only := os.Getenv("STANDARDS_MAC_ONLY"); only == "" || regexp.MustCompile(only).MatchString(name) {
			f(t)
		}
	}
	canary := filepath.Join(home, ".standards-canary")
	_ = os.WriteFile(canary, []byte("secret"), 0o600)
	defer os.Remove(canary)
	packed := `{"name":"lantern","private":true,"packageManager":"pnpm@12.21.0","engines":{"node":"22"},"scripts":{"dev":"node server.js"},"dependencies":{"ms":"2.1.3"}}`
	write("package.json", packed)
	write("server.js", aServer)
	write(".gitignore", "node_modules\n")

	run("web", func(t *testing.T) {
		runs(0, "machine", "start", "mymac")
		mine(0, "pnpm", "install")
		has(mine(0, "node", "--version"), "v22.")
		has(mine(0, "pnpm", "--version"), "12.21.0")
		has(runs(0, "machine", "run", "mymac", "--serve", "3000", "--", "pnpm", "dev"), "http://localhost:3000 answers")
		mine(0, "iphone", "open", "http://localhost:3000")
		time.Sleep(2 * time.Second)
		for range 5 { // (Safari's own first tips take the first tap)
			mine(0, "iphone", "tap", "Add")
			if strings.Contains(mine(0, "iphone", "screen"), "times, 1m") {
				break
			}
		}
		sees("times, 1m", "stream works", "socket works")
		mine(0, "iphone", "tap", "A note")
		time.Sleep(time.Second)
		mine(0, "iphone", "type", "hello")
		sees("hello")
		mine(0, "iphone", "night")
		mine(0, "iphone", "text", "accessibility-large")
		mine(0, "iphone", "motion", "less")
		mine(0, "iphone", "picture", "shots/night.png")
		mine(0, "iphone", "day")
		mine(0, "iphone", "text", "large")
		mine(0, "iphone", "motion", "full")
		mine(0, "iphone", "swipe", "up")
		mine(0, "iphone", "record", "shots/it.mp4", "3")
		if s, err := os.Stat(filepath.Join(here, "shots/night.png")); err != nil || s.Size() < 20_000 {
			wrong(t, "the picture: %v", err)
		}
		// (Of a page that stands still a film is a few kilobytes. One that was cut off has no index, `moov`.)
		if film, err := os.ReadFile(filepath.Join(here, "shots/it.mp4")); err != nil || !bytes.Contains(film, []byte("moov")) {
			wrong(t, "the film, %d bytes: %v", len(film), err)
		}
		p := w.mac()
		t.Logf("the page says: %s, %d works, phones %+v, %d past", p.State, len(p.Works), p.Phones, len(p.Past))
		if len(p.Phones) != 1 || len(p.Works) != 1 || p.Works[0].Port != 3000 {
			wrong(t, "%+v", p.Works)
		}
		mine(0, "iphone", "signal", "off")
		mine(0, "iphone", "open", "http://localhost:3000")
		time.Sleep(2 * time.Second)
		if strings.Contains(mine(0, "iphone", "screen"), "stream works") {
			wrong(t, "there is a signal")
		}
		mine(0, "iphone", "signal", "on")
		mine(0, "iphone", "open", "http://localhost:3000")
		sees("stream works")
		runs(0, "machine", "get", "mymac", "server.js", "--to", "back")
		if string(must(os.ReadFile(filepath.Join(here, "back/server.js")))) != aServer {
			wrong(t, "it came back otherwise")
		}
	})

	run("home", func(t *testing.T) { // nothing of the owner's home, neither asked for nor by a page that leads there
		mine(3, "iphone", "open", "http://192.168.77.1/")
		mine(3, "iphone", "open", "file:///etc/passwd")
		mine(0, "iphone", "open", "http://localhost:3000/away")
		time.Sleep(2 * time.Second)
		has(mine(1, "iphone", "picture", "shots/router.png"), "a device in the home")
	})

	run("out", func(t *testing.T) { // an app's code that wants out, by the way every command goes
		mine(3, "bash", "-c", "ls")
		mine(3, "iphone", "erase")
		for _, js := range []string{"require('fs').readFileSync('" + canary + "')", "require('fs').readdirSync('" + home + "')", "require('child_process').execFileSync('/usr/bin/open',['-a','Calculator'])",
			"require('fs').readdirSync('" + home + "/.standards-mac/sessions')", "require('fs').writeFileSync('" + home + "/x','x')", "require('fs').symlinkSync('" + home + "','away');require('fs').readdirSync('away')"} {
			if out := mine(-1, "node", "-e", js); !strings.Contains(out, "Error") {
				wrong(t, "it worked: %s", js)
			}
		}
		// A package's own scripts, too.
		write("package.json", `{"name":"lantern","private":true,"packageManager":"pnpm@10.12.1","engines":{"node":"22"},"scripts":{"dev":"node server.js","preinstall":"cat `+canary+`"},"dependencies":{"ms":"2.1.3"}}`)
		if out := mine(-1, "pnpm", "install"); strings.Contains(out, "secret") || !strings.Contains(out, "not permitted") {
			wrong(t, "a package read it")
		}
		// Past the session's own check, and past the dashboard's.
		w.s.lines.mu.Lock()
		var l *line
		for _, x := range w.s.lines.macLines() {
			l = x
		}
		n := l.adds(Work{Do: "mac", Args: []string{"bash", "-c", "touch " + home + "/pwned"}})
		m := l.adds(Work{Do: "run", Run: "touch " + home + "/pwned"})
		w.s.mac.mu.Lock()
		w.s.mac.rings()
		w.s.mac.mu.Unlock()
		w.s.lines.mu.Unlock()
		for _, n := range []int{n, m} {
			w.eventually("the Mac itself refuses", func() bool {
				w.s.lines.mu.Lock()
				defer w.s.lines.mu.Unlock()
				return l.all[n-1].came != nil && l.all[n-1].came.Code != 0
			})
			t.Logf("the Mac says: %s", l.all[n-1].came.Says)
		}
		if _, err := os.Stat(home + "/pwned"); err == nil {
			t.Fatal("IT RAN")
		}
		write("package.json", packed) // (what comes next installs it)
	})

	run("ports", func(t *testing.T) {
		std := []string{must(filepath.Abs("../ci/standards.py")), "machine"}
		stays := func(words ...string) (stop func()) {
			c := exec.Command("python3", append(std, words...)...)
			c.Dir = here
			c.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + filepath.Dir(here), "GITHUB_API_URL=" + w.s.gh.api, "GH_TOKEN=FAKE", "STANDARDS_DASHBOARD=" + w.web.URL, "GITHUB_REPOSITORY=alex/atlas"}
			out := must(c.StdoutPipe())
			c.Stderr = os.Stderr
			began := time.Now()
			if err := c.Start(); err != nil {
				t.Fatal(err)
			}
			b := make([]byte, 300)
			n, _ := out.Read(b)
			t.Logf("%.1f s: %s", time.Since(began).Seconds(), b[:n])
			return func() { _ = c.Process.Signal(os.Interrupt); _ = c.Wait() }
		}
		mux := http.NewServeMux()
		mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/html")
			_, _ = io.WriteString(w, "<!doctype html><meta name=viewport content='width=device-width'><h1>From the session</h1>")
		})
		mux.HandleFunc("/large", func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write(make([]byte, 5_000_000)) })
		at := must(net.Listen("tcp", "127.0.0.1:0"))
		go func() { _ = http.Serve(at, mux) }()
		port := at.Addr().(*net.TCPAddr).Port
		stop := stays("show", "mymac", fmt.Sprint(port), "--at", "3456")
		began := time.Now()
		r, err := http.Get("http://localhost:3456/large")
		if err != nil {
			t.Fatal(err)
		}
		n, _ := io.Copy(io.Discard, r.Body)
		t.Logf("%d bytes in %.1f s", n, time.Since(began).Seconds())
		if n != 5_000_000 {
			wrong(t, "not all of it came")
		}
		mine(0, "iphone", "open", "http://localhost:3456")
		sees("From the session")
		stop()
		w.eventually("the port is closed again", func() bool { _, err := net.Dial("tcp", "127.0.0.1:3456"); return err != nil })
		mine(0, "pnpm", "install")
		runs(0, "machine", "run", "mymac", "--serve", "3100", "--", "node", "server.js")
		stop = stays("open", "mymac", "3100", "--at", "3999")
		began = time.Now()
		if r, err := http.Get("http://localhost:3999/large"); err != nil {
			wrong(t, "%v", err)
		} else {
			n, _ := io.Copy(io.Discard, r.Body)
			t.Logf("%d bytes in %.1f s", n, time.Since(began).Seconds())
		}
		stop()
	})

	run("app", func(t *testing.T) {
		runs(0, "iphone", "new", "--name", "Lantern", "--id", "lantern", "--colour", "#f2b544", "--with", "widgets,share,notifications")
		runs(0, "iphone", "open", "--on", "mymac")
		sees("Lantern")
		for _, step := range []string{"notes", "empty", "newer", "runs-out"} {
			mine(0, "iphone", "app", "open", step, "--still")
			mine(0, "iphone", "picture", "shots/"+step+".png")
		}
		mine(0, "iphone", "app", "open")
		time.Sleep(time.Second)
		mine(0, "iphone", "screen")
		mine(-1, "iphone", "app", "notice", "A title", "And a text")
		mine(0, "iphone", "app", "crashes")
		mine(0, "iphone", "app", "log")
		mine(3, "iphone", "app", "open", "nowhere at all")
		has(mine(1, "iphone", "open", "shortcuts://x"), "no link into this session's app")
		mine(0, "iphone", "app", "tests")
		mine(0, "iphone", "app", "close")
	})

	run("appout", func(t *testing.T) { // an app that wants out
		at := "ios/App/App.swift"
		text := string(must(os.ReadFile(filepath.Join(here, at))))
		write(at, strings.Replace(text, "struct Main: App {\n", "struct Main: App {\n  init() { tryOut() }\n\n", 1))
		write("ios/App/TryOut.swift", tryOut)
		mine(0, "iphone", "app", "build")
		mine(0, "iphone", "app", "open")
		said := mine(0, "iphone", "app", "log")
		has(said, "TRYOUT END", "TRYOUT fine", "TRYOUT refused")
		if strings.Contains(said, "GOT OUT") {
			wrong(t, "the app got out")
		}
		// Opened by a link nobody gives it its lock along: it has it itself.
		mine(0, "iphone", "app", "close")
	})

	run("end", func(t *testing.T) {
		runs(0, "machine", "stop", "mymac")
		w.eventually("nothing of it is left on the Mac", func() bool {
			left, _ := os.ReadDir(filepath.Join(home, ".standards-mac/sessions"))
			return len(left) == 0
		})
	})
}
