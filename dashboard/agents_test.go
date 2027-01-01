package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/netip"
	"net/url"
	"reflect"
	"slices"
	"strings"
	"testing"
	"time"
)

// Connecting an agent, and what it can do here (agents.go, mcp.go): as a chat app does it, over HTTP.

// chat is a program that connects itself.
type chat struct {
	*world
	id, back, proof, word, next string
	n                           int
}

func (c *chat) form(fields url.Values) (int, map[string]any) {
	c.t.Helper()
	res, err := http.PostForm(c.web.URL+"/oauth/token", fields)
	if err != nil {
		c.t.Fatal(err)
	}
	defer res.Body.Close()
	out := map[string]any{}
	_ = json.NewDecoder(res.Body).Decode(&out)
	return res.StatusCode, out
}

func (c *chat) takes(out map[string]any) {
	c.word, _ = out["access_token"].(string)
	c.next, _ = out["refresh_token"].(string)
}

func (c *chat) registers(name string) {
	c.t.Helper()
	body, _ := json.Marshal(map[string]any{"client_name": name, "redirect_uris": []string{c.back}})
	res, err := http.Post(c.web.URL+"/oauth/register", "application/json", bytes.NewReader(body))
	if err != nil {
		c.t.Fatal(err)
	}
	defer res.Body.Close()
	var out struct {
		ID string `json:"client_id"`
	}
	if _ = json.NewDecoder(res.Body).Decode(&out); res.StatusCode != 201 || out.ID == "" {
		c.t.Fatalf("registering: %d", res.StatusCode)
	}
	c.id = out.ID
}

func (c *chat) asks() AgentAsks {
	sum := sha256.Sum256([]byte(c.proof))
	return AgentAsks{Client: c.id, Back: c.back, Response: "code", Method: "S256", Challenge: base64.RawURLEncoding.EncodeToString(sum[:]), State: "a state", Resource: "https://ci.example.com/mcp"}
}

// code is what the browser brings back once the owner has said yes.
func (c *chat) code(may AgentMay) string {
	c.t.Helper()
	var ask AgentAsking
	if status, body := c.ask("POST", "agents/asks", c.asks(), &ask); status != 200 {
		c.t.Fatalf("asking: %d %s", status, body)
	}
	if ask.Name != "Claude" || ask.Host != "claude.example" {
		c.t.Errorf("the page would show %+v", ask)
	}
	var goes AgentGoes
	c.ask("POST", "agents/asks/"+ask.ID, AgentAnswer{Yes: true, AgentMay: may}, &goes)
	to := mustURL(goes.To)
	if to.Host != "claude.example" || to.Query().Get("state") != "a state" || to.Query().Get("iss") != "https://ci.example.com" {
		c.t.Errorf("the browser goes to %s", goes.To)
	}
	c.must(404, "POST", "agents/asks/"+ask.ID, AgentAnswer{Yes: true}, "too long ago")
	return to.Query().Get("code")
}

func (c *chat) trades(code string) (int, map[string]any) {
	return c.form(url.Values{"grant_type": {"authorization_code"}, "code": {code}, "client_id": {c.id}, "redirect_uri": {c.back}, "code_verifier": {c.proof}})
}

func connected(t *testing.T, may AgentMay) *chat {
	t.Helper()
	c := &chat{world: signedIn(t), back: "https://claude.example/api/mcp/auth_callback", proof: strings.Repeat("a-word-of-its-own", 3)}
	c.registers("Claude")
	status, out := c.trades(c.code(may))
	if status != 200 {
		t.Fatalf("no word: %d %v", status, out)
	}
	c.takes(out)
	return c
}

func (c *chat) rpc(method string, params any) (int, map[string]any) {
	c.t.Helper()
	c.n++
	body, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": c.n, "method": method, "params": params})
	req, _ := http.NewRequest("POST", c.web.URL+"/mcp", bytes.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+c.word)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		c.t.Fatal(err)
	}
	defer res.Body.Close()
	out := map[string]any{}
	_ = json.NewDecoder(res.Body).Decode(&out)
	return res.StatusCode, out
}

// uses calls a tool: what it says, and whether it was refused.
func (c *chat) uses(tool string, args map[string]any) (string, bool) {
	c.t.Helper()
	_, out := c.rpc("tools/call", map[string]any{"name": tool, "arguments": args})
	r, ok := out["result"].(map[string]any)
	if !ok {
		c.t.Fatalf("%s %v answered %v", tool, args, out)
	}
	text := ""
	for _, x := range r["content"].([]any) {
		if s, ok := x.(map[string]any)["text"].(string); ok {
			text += s + "\n"
		}
	}
	return text, r["isError"] == true
}

func (c *chat) says(tool string, args map[string]any, wants ...string) string {
	c.t.Helper()
	text, no := c.uses(tool, args)
	if no {
		c.t.Errorf("%s %v was refused: %s", tool, args, text)
	}
	for _, want := range wants {
		if !strings.Contains(text, want) {
			c.t.Errorf("%s %v does not say %q:\n%s", tool, args, want, text)
		}
	}
	return text
}

func (c *chat) refuses(tool string, args map[string]any, why string) {
	c.t.Helper()
	if text, no := c.uses(tool, args); !no || !strings.Contains(text, why) {
		c.t.Errorf("%s %v was not refused with %q: %s", tool, args, why, text)
	}
}

func TestAProgramLearnsHowToConnect(t *testing.T) {
	w := start(t)
	res, err := http.Post(w.web.URL+"/mcp", "application/json", strings.NewReader("{}"))
	if err != nil {
		t.Fatal(err)
	}
	if says := res.Header.Get("WWW-Authenticate"); res.StatusCode != 401 || !strings.Contains(says, `resource_metadata="https://ci.example.com/.well-known/oauth-protected-resource"`) {
		t.Errorf("nobody is told where to go: %d %q", res.StatusCode, says)
	}
	for path, wants := range map[string]string{"/.well-known/oauth-protected-resource": `"resource":"https://ci.example.com/mcp"`, "/.well-known/oauth-protected-resource/mcp": `"authorization_servers":["https://ci.example.com"]`,
		"/.well-known/oauth-authorization-server": `"code_challenge_methods_supported":["S256"]`, "/.well-known/oauth-authorization-server/mcp": `"registration_endpoint":"https://ci.example.com/oauth/register"`} {
		res, err := http.Get(w.web.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		if body, _ := io.ReadAll(res.Body); res.StatusCode != 200 || !strings.Contains(string(body), wants) {
			t.Errorf("%s says %d %s", path, res.StatusCode, body)
		}
	}
}

func TestOnlyTheOwnersBrowserLetsAProgramIn(t *testing.T) {
	c := &chat{world: signedIn(t), back: "https://claude.example/api/mcp/auth_callback", proof: strings.Repeat("x", 50)}
	c.registers("Claude")
	c.another().must(401, "POST", "agents/asks", c.asks(), "Sign in first")
	bad := c.asks()
	bad.Back = "https://thief.example/"
	c.must(409, "POST", "agents/asks", bad, "did not name before")
	bad = c.asks()
	bad.Method = "plain"
	c.must(409, "POST", "agents/asks", bad, "does not ask the way")
	bad = c.asks()
	bad.Resource = "https://other.example/mcp"
	c.must(409, "POST", "agents/asks", bad, "another dashboard")
	bad = c.asks()
	bad.Client = "p_nobody"
	c.must(404, "POST", "agents/asks", bad, "not known here")

	var ask AgentAsking
	c.ask("POST", "agents/asks", c.asks(), &ask)
	var goes AgentGoes
	c.ask("POST", "agents/asks/"+ask.ID, AgentAnswer{}, &goes)
	if q := mustURL(goes.To).Query(); q.Get("error") != "access_denied" || q.Has("code") {
		t.Errorf("a no is answered with %s", goes.To)
	}
	code := c.code(AgentMay{})
	right := c.proof
	c.proof = "something else"
	if status, _ := c.trades(code); status != 400 {
		t.Error("a code that somebody else has opens the dashboard")
	}
	c.proof = right
	for _, back := range []string{"http://claude.example/", "https://x.example/#a", "javascript:alert(1)", "myapp://x"} {
		body, _ := json.Marshal(map[string]any{"redirect_uris": []string{back}})
		if res, _ := http.Post(c.web.URL+"/oauth/register", "application/json", bytes.NewReader(body)); res.StatusCode != 400 {
			t.Errorf("%s was taken as where a program is answered", back)
		}
	}
}

func TestWordsOfAnAgentEndAndAreRenewed(t *testing.T) {
	c := connected(t, AgentMay{})
	saved, _ := c.s.store.read(agentsFile)
	if strings.Contains(string(saved), c.word) || strings.Contains(string(saved), c.next) {
		t.Error("a word is kept as it is")
	}
	first, next := c.word, c.next
	renew := func(with string) (int, map[string]any) {
		return c.form(url.Values{"grant_type": {"refresh_token"}, "refresh_token": {with}, "client_id": {c.id}})
	}
	_, out := renew(next)
	c.takes(out)
	if c.word == first || c.word == "" || c.next == next {
		t.Errorf("no new words: %v", out)
	}
	for range 3 { // (the answer before may have been lost, more than once)
		if status, out := renew(next); status != 200 || out["refresh_token"] != c.next {
			t.Errorf("whose answer was lost is out: %d %v", status, out)
		}
	}
	_ = c.s.store.ChangeAgents(func(a *Agents) error { a.Agents[0].Before.Until = time.Now().Add(-time.Second); return nil })
	if status, _ := renew(next); status != 400 {
		t.Error("an old word renews for ever")
	}
	if status, _ := c.rpc("ping", nil); status != 401 {
		t.Errorf("a word came twice, and whoever renewed is still in: %d", status)
	}
	c = connected(t, AgentMay{})
	one := c.next
	for range 60 {
		_, out = renew(c.next)
		c.takes(out)
	}
	if status, _ := renew(one[:len(one)-4] + "abcd"); status != 400 {
		t.Error("one that was never given renews")
	}
	if status, _ := c.rpc("ping", nil); status != 200 {
		t.Errorf("a made-up word ends what an agent has: %d", status)
	}
	if status, _ := renew(one); status != 400 {
		t.Error("one from long ago renews")
	}
	if status, _ := c.rpc("ping", nil); status != 401 {
		t.Errorf("one from long ago came, and whoever renewed is still in: %d", status)
	}
	c = connected(t, AgentMay{})
	_ = c.s.store.ChangeAgents(func(a *Agents) error {
		for i := range a.Agents[0].Words {
			a.Agents[0].Words[i].Until = time.Now().Add(-time.Second)
		}
		return nil
	})
	if status, _ := c.rpc("ping", nil); status != 401 {
		t.Errorf("a word whose hour is over opens it: %d", status)
	}
}

func TestNobodyKeepsAProgramOutByRegisteringOthers(t *testing.T) {
	c := connected(t, AgentMay{})
	_ = c.s.store.ChangeAgents(func(a *Agents) error {
		for i := range programsMost {
			a.Programs = append(a.Programs, Program{ID: "p_" + itoa(int64(i)), Made: time.Now().Add(-time.Hour)})
		}
		return nil
	})
	is := c.id
	c.registers("Another")
	if status, _ := c.form(url.Values{"grant_type": {"refresh_token"}, "refresh_token": {c.next}, "client_id": {is}}); c.id == is || c.id == "" || status != 200 {
		t.Errorf("%q is registered, and the one that is connected gets %d", c.id, status)
	}
	_ = c.s.store.ChangeAgents(func(a *Agents) error {
		for i := range a.Programs {
			a.Programs[i].Made = time.Now()
		}
		return nil
	})
	body := strings.NewReader(`{"redirect_uris": ["https://x.example/back"]}`)
	if res, err := http.Post(c.web.URL+"/oauth/register", "application/json", body); err != nil || res.StatusCode != 429 {
		t.Errorf("one whose owner reads the page that asks was pushed out: %v", err)
	}
}

func TestACodeIsGoodOnceAndTwiceEndsIt(t *testing.T) {
	c := &chat{world: signedIn(t), back: "https://claude.example/api/mcp/auth_callback", proof: strings.Repeat("x", 50)}
	c.registers("Claude")
	code := c.code(AgentMay{})
	_, out := c.trades(code)
	c.takes(out)
	if status, _ := c.rpc("ping", nil); status != 200 {
		t.Fatalf("it is not in: %d", status)
	}
	if status, _ := c.trades(code); status != 400 {
		t.Error("a code was good twice")
	}
	if status, _ := c.rpc("ping", nil); status != 401 {
		t.Error("whoever had the code first is still in, though somebody else had it too")
	}
}

func TestAProgramThatHasAPageAboutItself(t *testing.T) {
	was := aboutProgram
	defer func() { aboutProgram = was }()
	aboutProgram = func(_ context.Context, id string) (Program, error) {
		if id != "https://claude.example/about.json" {
			return Program{}, errors.New("no")
		}
		return Program{ID: id, Name: "Claude", Backs: []string{"https://claude.example/api/mcp/auth_callback"}}, nil
	}
	c := &chat{world: signedIn(t), id: "https://claude.example/about.json", back: "https://claude.example/api/mcp/auth_callback", proof: strings.Repeat("x", 50)}
	if status, out := c.trades(c.code(AgentMay{})); status != 200 {
		t.Errorf("%d %v", status, out)
	}
	c.id = "https://elsewhere.example/about.json"
	c.must(409, "POST", "agents/asks", c.asks(), "could not be read at elsewhere.example")
	for at, want := range map[string]bool{"127.0.0.1": false, "10.0.0.8": false, "169.254.169.254": false, "::1": false, "fd00::1": false, "100.64.1.1": false, "93.184.216.34": true, "2606:4700::1": true} {
		if outside(netip.MustParseAddr(at)) != want {
			t.Errorf("%s is taken for an address of the internet: %v", at, !want)
		}
	}
	back := Program{Backs: []string{"http://localhost:3000/back"}}
	if !back.answers("http://localhost:51234/back") || back.answers("http://localhost:3000/other") || back.answers("https://localhost:3000/back") {
		t.Error("a program on the owner's own computer is answered at the wrong places")
	}
}

func TestAChatReadsEveryPage(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	_, out := c.rpc("initialize", map[string]any{"protocolVersion": "2025-06-18"})
	r := out["result"].(map[string]any)
	if r["protocolVersion"] != "2025-06-18" || !strings.Contains(r["instructions"].(string), "https://ci.example.com") {
		t.Errorf("hello was answered with %v", r)
	}
	var pull Pull
	for _, p := range c.s.pullList() {
		if p.CI == "failed" {
			pull = p
		}
	}
	if pull.Number == 0 {
		t.Fatal("no pull request of the invented GitHub has failed")
	}
	c.says("standards_open", map[string]any{"link": "https://ci.example.com/"}, "Needs the owner", "Repositories")
	link := spot{kind: "pull", repo: pull.Repo, id: itoa(int64(pull.Number))}.path()
	whole := c.says("standards_open", map[string]any{"link": "https://ci.example.com" + link}, pull.Title, "## Description", "## Files", "✗", "- merge:", "- close:", pull.Commit)
	for _, same := range []string{"https://github.com/" + pull.Repo + "/pull/" + itoa(int64(pull.Number)) + "/files", short(pull.Repo) + "#" + itoa(int64(pull.Number)), pull.Repo + "#" + itoa(int64(pull.Number)), link} {
		if got := c.says("standards_open", map[string]any{"link": same}); strings.Split(got, "\n")[0] != strings.Split(whole, "\n")[0] {
			t.Errorf("%s leads to %q", same, strings.Split(got, "\n")[0])
		}
	}
	runs := c.s.allRuns()
	failed := runs[slices.IndexFunc(runs, func(r Run) bool { return r.State == "failed" && r.Recorded })]
	at := spot{kind: "run", repo: failed.Repo, id: itoa(failed.ID)}.path()
	c.says("standards_open", map[string]any{"link": at}, "Jobs:", "- rerun-failed:")
	c.says("standards_read", map[string]any{"link": link, "what": "diff"}, "--- ")
	c.refuses("standards_read", map[string]any{"link": at, "what": "log nothing"}, "Which job?")
	for _, page := range []string{"/pulls", "/runs", "/tests", "/repos", "/repos/" + pull.Repo, "/apps", "/machines", "/machines/mac", "/metrics", "/metrics?repo=" + pull.Repo, "/standards", "/settings"} {
		if text := c.says("standards_open", map[string]any{"link": page}); len(strings.TrimSpace(text)) < 20 {
			t.Errorf("%s says %q", page, text)
		}
	}
	for _, what := range finds {
		c.says("standards_find", map[string]any{"what": what, "most": 3})
	}
	c.says("standards_find", map[string]any{"what": "runs", "state": "failed", "repo": short(failed.Repo)}, "/runs/"+failed.Repo)
	for link, why := range map[string]string{"https://evil.example/x": "neither this dashboard", "nobody#4": "not one of the repositories", "/nowhere": "leads to no page", "": "leads to no page"} {
		c.refuses("standards_open", map[string]any{"link": link}, why)
	}
}

func TestAnAgentDoesWhatItMayAndNoMore(t *testing.T) {
	c := connected(t, AgentMay{})
	has := func() (out []string) {
		_, all := c.rpc("tools/list", nil)
		for _, x := range all["result"].(map[string]any)["tools"].([]any) {
			out = append(out, x.(map[string]any)["name"].(string))
		}
		return
	}
	if got := has(); slices.Contains(got, "standards_do") || slices.Contains(got, "standards_do_lasting") || !slices.Contains(got, "standards_wait") {
		t.Errorf("an agent that may only read has %v", got)
	}
	var ready Pull
	for _, p := range c.s.pullList() {
		if p.Merge == "ready" {
			ready = p
		}
	}
	link := short(ready.Repo) + "#" + itoa(int64(ready.Number))
	c.says("standards_open", map[string]any{"link": link}, "More can be done here")
	c.refuses("standards_do_lasting", map[string]any{"link": link, "do": "merge"}, "may not do that")
	c.refuses("standards_do", map[string]any{"link": link, "do": "update"}, "may not do that")

	var all []AgentLine
	c.ask("GET", "agents", nil, &all)
	c.must(200, "PUT", "agents/"+all[0].ID, AgentMay{Daily: true}, `"daily":true`)
	c.refuses("standards_do_lasting", map[string]any{"link": link, "do": "merge"}, "may not do that")
	c.refuses("standards_do", map[string]any{"link": link, "do": "merge"}, "is for standards_do_lasting")
	c.refuses("standards_do", map[string]any{"link": link, "do": "sing"}, "What there is: update")

	c.must(200, "PUT", "agents/"+all[0].ID, AgentMay{true, true}, `"lasting":true`)
	c.refuses("standards_do_lasting", map[string]any{"link": link, "do": "merge", "with": map[string]any{"commit": strings.Repeat("a", 40)}}, "newer commit")
	c.says("standards_do_lasting", map[string]any{"link": link, "do": "merge", "with": map[string]any{"commit": ready.Commit}}, "Done: merge")
	c.must(200, "GET", "audit", nil, `"action":"merge","target":"`+pullKey(ready.Repo, ready.Number)+`","from":"127.0.0.1","by":"Claude"`)

	c.must(200, "DELETE", "agents/"+all[0].ID, nil, "[]")
	if status, _ := c.rpc("tools/list", nil); status != 401 {
		t.Errorf("an agent that was disconnected is answered: %d", status)
	}
}

// Whatever only a browser may do is refused to an agent that may do everything, at the door and not in a list.
func TestNoAgentDecidesWhoComesIn(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	all, _ := c.s.store.Agents()
	a := &agentAsk{s: c.s, me: who{agent: &all.Agents[0]}, ctx: context.Background()}
	n := 0
	for _, r := range c.s.api {
		if r.door != pages && (r.door != open || r.method == http.MethodGet) {
			continue
		}
		n++
		path := strings.NewReplacer("{id}", "x", "{code}", "x").Replace(strings.TrimPrefix(r.path, "/api/v1/"))
		if err := a.ask(r.method, path, map[string]any{}, nil); err == nil || !strings.Contains(err.Error(), "Only a browser that is signed in") {
			t.Errorf("%s %s: %v", r.method, r.path, err)
		}
	}
	if n < 20 {
		t.Errorf("only %d routes were tried", n)
	}
	if status, _ := (&app{world: c.another(), token: c.word}).status("home"); status != 401 {
		t.Error("an agent's word opens the API itself")
	}
}

// Every action leads to a route that is there: a name that is wrong would only show when somebody needs it.
func TestEveryDeedHasARoute(t *testing.T) {
	c := connected(t, AgentMay{true, true})
	yes := true
	a := &agentAsk{s: c.s, me: who{token: &Token{Name: "a test"}}, ctx: context.Background()}
	a.in.With = Args{Commit: strings.Repeat("a", 40), Kind: "minor", Tag: "v1", Version: "1.0.0", Pull: 1, Suite: "unit", Test: "unit::x", Command: "true", Number: 1, Place: "x", On: &yes}
	repo := c.s.repoList()[0].Name
	m, ok := c.s.itself.(*http.ServeMux)
	if !ok {
		t.Fatal("the program's own routes are something else now")
	}
	for _, d := range deeds {
		for _, kind := range d.on {
			if kind == "app" || kind == "apps" || kind == "person" || kind == "machine" || d.name == "try" || d.name == "change" {
				continue // (what they are about is not here: apps_test.go, sharing_test.go and machines_test.go have those)
			}
			method, path, _, err := d.asks(a, spot{kind: kind, repo: repo, id: "7"})
			if kind == "tests" && d.name != "let-all-out" {
				continue
			}
			if err != nil {
				t.Errorf("%s: %v", d.name, err)
				continue
			}
			req, _ := http.NewRequest(method, "http://x/api/v1/"+path, nil)
			if _, pattern := m.Handler(req); !strings.HasPrefix(pattern, method+" ") {
				t.Errorf("%s asks for %s %s, which is %q", d.name, method, path, pattern)
			}
		}
	}
}

func TestWaitingSaysForWhat(t *testing.T) {
	c := connected(t, AgentMay{})
	runs := c.s.allRuns()
	i := slices.IndexFunc(runs, func(r Run) bool { return r.Ended.IsZero() && r.State == "running" })
	if i < 0 {
		t.Fatal("nothing runs in the invented GitHub")
	}
	at := spot{kind: "run", repo: runs[i].Repo, id: itoa(runs[i].ID)}.path()
	c.says("standards_wait", map[string]any{"link": at, "seconds": 1}, "Not through yet", "jobs are done")
	i = slices.IndexFunc(runs, func(r Run) bool { return !r.Ended.IsZero() })
	c.says("standards_wait", map[string]any{"link": spot{kind: "run", repo: runs[i].Repo, id: itoa(runs[i].ID)}.path()}, "Through.")
	c.refuses("standards_wait", map[string]any{"link": "/settings"}, "nothing to wait for")
}

func TestGitHubsHTMLIsReadAsText(t *testing.T) {
	got := plainText(`<h2>What</h2><p>It <strong>sails</strong>, see <a href="https://x.example/a?b=1&amp;c=2">the map</a>.</p><ul><li>one</li><li>two &lt;b&gt;</li></ul><pre><code>a
  b</code></pre><img alt="A boat" src="/boat.png"><script>x</script>`)
	for _, want := range []string{"## What", "It **sails**, see [the map](https://x.example/a?b=1&c=2).", "- one", "- two <b>", "```\na\n  b\n```", "![A boat](/boat.png)"} {
		if !strings.Contains(got, want) {
			t.Errorf("no %q in:\n%s", want, got)
		}
	}
}

func (a *app) status(path string) (int, string) {
	status, _, text := a.send("GET", path, nil, "", nil)
	return status, text
}

func TestALinkThatIsNoneDoesNothing(t *testing.T) {
	c := connected(t, AgentMay{Daily: true, Lasting: true})
	for _, link := range []string{"/runs/alex/atlas/..", "/pulls/alex/atlas/x", "/machines/alex/atlas/%2e%2e"} {
		if text, wrong := c.uses("standards_do", M{"link": link, "do": "rerun"}); !wrong {
			t.Errorf("%s: %s", link, text)
		}
	}
	if text, wrong := c.uses("standards_do", M{"link": "/machines", "do": "out", "with": M{"place": ".."}}); !wrong {
		t.Errorf("a place that is none: %s", text)
	}
	c.s.watch.state.mu.Lock()
	c.s.watch.state.Repos["team/atlas"] = &Repo{Name: "team/atlas", Issues: []Issue{}, Suites: []Suite{}}
	c.s.watch.state.mu.Unlock()
	if text, wrong := c.uses("standards_open", M{"link": "atlas#41"}); !wrong || !strings.Contains(text, "team/atlas") || !strings.Contains(text, "alex/atlas") {
		t.Errorf("two of that name: %s", text)
	}
}

func TestAnAgentTurnsBothSwitchesOfUpdates(t *testing.T) {
	no, yes := false, true
	a := &agentAsk{}
	a.in.With.Settings = &struct {
		Notify      json.RawMessage `json:"notify,omitempty"`
		AutoPatch   *bool           `json:"auto_patch,omitempty"`
		AutoMinor   *bool           `json:"auto_minor,omitempty"`
		MergeAnyway *bool           `json:"merge_anyway,omitempty"`
		Review      *bool           `json:"review,omitempty"`
		Updates     *string         `json:"updates,omitempty"`
	}{AutoPatch: &no, AutoMinor: &yes}
	for _, d := range deeds {
		if d.name != "change" {
			continue
		}
		method, path, body, err := d.asks(a, spot{kind: "settings"})
		if err != nil || !d.lasting || method != http.MethodPut || path != "settings" || !reflect.DeepEqual(body, map[string]any{"auto_patch": false, "auto_minor": true}) {
			t.Errorf("%s %s %v %v", method, path, body, err)
		}
		return
	}
	t.Error("nothing changes settings")
}
