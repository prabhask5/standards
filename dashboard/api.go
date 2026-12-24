package main

import (
	"bytes"
	"cmp"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"maps"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Server answers the browser, GitHub's webhooks and the uptime monitor.
type Server struct {
	store    *Store
	gh       *GitHub
	watch    *Watcher
	hub      *Hub
	notify   *Notifier
	progress *Progress
	guard    *Guard
	address  string // where people reach it, without a slash at the end
	web      http.Handler
	started  time.Time

	tested  sync.Mutex // indexes, parts
	indexes map[string]*index
	parts   map[int64]*JobRec // by artifact: what the ended jobs of a run that goes on left
}

type handler func(w http.ResponseWriter, r *http.Request) (any, error)

// say is an error with the status it is answered with.
type say struct {
	status int
	text   string
}

func (e say) Error() string { return e.text }

func (s *Server) routes() http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("GET /health", s.health)
	m.HandleFunc("GET /health/live", func(w http.ResponseWriter, _ *http.Request) { plain(w, 200, "ok") })
	m.HandleFunc("POST /hooks/github", s.hook)
	m.HandleFunc("POST /hooks/run", s.hookRun)
	m.HandleFunc("POST /hooks/progress", s.hookProgress)

	open := func(pattern string, h handler) { m.Handle(pattern, s.json(h, false)) }
	mine := func(pattern string, h handler) { m.Handle(pattern, s.json(h, true)) }
	open("GET /api/v1/session", s.session)
	open("POST /api/v1/session", s.signIn)
	open("POST /api/v1/setup/key", s.checkKey)
	open("POST /api/v1/setup", s.setPasscode)
	mine("DELETE /api/v1/session", s.signOut)
	mine("GET /api/v1/setup/github", s.connect)
	m.HandleFunc("GET /setup/github", s.connected)
	m.HandleFunc("GET /api/v1/events", func(w http.ResponseWriter, r *http.Request) {
		if !s.signedIn(r) {
			fail(w, say{401, "sign in first"})
			return
		}
		s.hub.serve(w, r)
	})

	mine("GET /api/v1/home", s.home)
	mine("GET /api/v1/pulls", func(_ http.ResponseWriter, _ *http.Request) (any, error) { return s.pullList(), nil })
	mine("GET /api/v1/pulls/past", s.pastList)
	mine("GET /api/v1/pulls/{owner}/{name}/{number}", s.pull)
	mine("GET /api/v1/pulls/{owner}/{name}/{number}/files", s.pullFiles)
	mine("POST /api/v1/pulls/{owner}/{name}/{number}/{action}", s.pullDo)
	mine("GET /api/v1/runs", s.runList)
	mine("GET /api/v1/runs/{owner}/{name}/{id}", s.run)
	mine("GET /api/v1/runs/{owner}/{name}/{id}/live", s.runLive)
	mine("GET /api/v1/runs/{owner}/{name}/{id}/jobs/{job}/log", s.log)
	mine("POST /api/v1/runs/{owner}/{name}/{id}/{action}", s.runDo)
	mine("GET /api/v1/tests", s.testList)
	mine("GET /api/v1/tests/{owner}/{name}", s.test)
	mine("POST /api/v1/tests/{owner}/{name}", s.testDo)
	mine("GET /api/v1/metrics", s.metrics)
	mine("GET /api/v1/repos", func(_ http.ResponseWriter, _ *http.Request) (any, error) { return s.repoList(), nil })
	mine("POST /api/v1/repos/{owner}/{name}/{action}", s.repoDo)
	mine("GET /api/v1/standards", s.standards)
	mine("POST /api/v1/standards/channel", s.channelDo)
	mine("GET /api/v1/settings", s.settings)
	mine("PUT /api/v1/settings", s.changeSettings)
	mine("GET /api/v1/settings/hooks", func(_ http.ResponseWriter, r *http.Request) (any, error) { return s.watch.hooks(r.Context()), nil })
	mine("POST /api/v1/settings/test-push", s.testPush)
	mine("GET /api/v1/audit", func(_ http.ResponseWriter, _ *http.Request) (any, error) { return s.store.Audit(200), nil })
	m.HandleFunc("/api/", func(w http.ResponseWriter, _ *http.Request) { fail(w, say{404, "there is nothing at this address"}) })
	m.Handle("/", s.web)
	return protect(m)
}

func protect(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https://*.githubusercontent.com https://github.com; media-src 'self' https://*.githubusercontent.com https://github.com; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self' https://github.com; base-uri 'none'")
		next.ServeHTTP(w, r)
	})
}

func plain(w http.ResponseWriter, status int, text string) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	fmt.Fprintln(w, text)
}

func fail(w http.ResponseWriter, err error) {
	status := 502
	var e say
	var r *Refusal
	switch {
	case errors.As(err, &e):
		status = e.status
	case errors.Is(err, errNotThere):
		status = 404
	case errors.Is(err, errNoApp):
		status = 409
	case errors.As(err, &r) && r.Status < 500:
		status = 422
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]string{"error": err.Error()})
}

func (s *Server) json(h handler, private bool) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !sameSite(r) {
			fail(w, say{403, "this request came from another site"})
			return
		}
		if private && !s.signedIn(r) {
			fail(w, say{401, "sign in first"})
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
		out, err := h(w, r)
		if err != nil {
			fail(w, err)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_ = json.NewEncoder(w).Encode(out)
	})
}

func read(r *http.Request, into any) error {
	d := json.NewDecoder(r.Body)
	d.DisallowUnknownFields()
	if err := d.Decode(into); err != nil {
		return say{400, "the request's body cannot be read: " + err.Error()}
	}
	return nil
}

// health is for an uptime monitor: these lines are an interface, and none of them names a repository.
func (s *Server) health(w http.ResponseWriter, _ *http.Request) {
	if !s.store.works() {
		plain(w, 503, "the data directory cannot be written")
		return
	}
	s.watch.state.mu.RLock()
	synced := s.watch.state.Synced
	s.watch.state.mu.RUnlock()
	v, err := s.store.Settings()
	if err != nil {
		plain(w, 503, "the settings cannot be read")
		return
	}
	connected := v.App != nil || s.gh.token != ""
	if connected && time.Since(synced) > 15*time.Minute && time.Since(s.started) > 15*time.Minute {
		plain(w, 503, "GitHub has not been read for 15 minutes")
		return
	}
	plain(w, 200, "ok")
}

// ---- signing in -----------------------------------------------------------------------------------

func (s *Server) session(_ http.ResponseWriter, r *http.Request) (any, error) {
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	return map[string]any{"passcode": v.Passcode != "", "signed_in": s.signedIn(r), "github": v.App != nil || s.gh.token != ""}, nil
}

func (s *Server) signIn(w http.ResponseWriter, r *http.Request) (any, error) {
	var in struct {
		Passcode string `json:"passcode"`
		App      bool   `json:"app"` // an app keeps the token itself; a browser gets a cookie
	}
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if left := s.guard.wait(); left > 0 {
		return nil, say{429, fmt.Sprintf("too many wrong passcodes: try again in %s", spoken(left))}
	}
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	if v.Passcode == "" {
		return nil, say{409, "no passcode is set yet"}
	}
	if !checkPasscode(v.Passcode, in.Passcode) {
		s.guard.failed()
		return nil, say{401, "that is not the passcode"}
	}
	s.guard.passed()
	if in.App {
		t, end := random(32), time.Now().Add(sessionLife)
		err := s.store.Change(func(v *Settings) error {
			v.Sessions[fingerprint(t)] = end.UTC().Format(time.RFC3339)
			return nil
		})
		return map[string]any{"token": t, "until": end}, err
	}
	return map[string]bool{"signed_in": true}, s.begin(w, r)
}

func spoken(d time.Duration) string {
	if d >= 90*time.Second {
		return fmt.Sprintf("%d minutes", int(d.Round(time.Minute).Minutes()))
	}
	return fmt.Sprintf("%d seconds", int(d.Seconds())+1)
}

var passcode = regexp.MustCompile(`^\d{6,12}$`)

// checkKey says whether the setup key is the one in the log, before a passcode is chosen.
func (s *Server) checkKey(_ http.ResponseWriter, r *http.Request) (any, error) {
	var in struct {
		Key string `json:"key"`
	}
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if left := s.guard.wait(); left > 0 {
		return nil, say{429, "too many tries: wait " + spoken(left)}
	}
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	if v.Passcode != "" {
		return nil, say{409, "a passcode is set already"}
	}
	if in.Key != v.SetupKey {
		s.guard.failed()
		return nil, say{401, "that is not the key in the server's log"}
	}
	return map[string]bool{"ok": true}, nil
}

// setPasscode is the first thing anyone does here. The key in the server's log shows that it is
// whoever runs the server, and not the first stranger to find the page.
func (s *Server) setPasscode(w http.ResponseWriter, r *http.Request) (any, error) {
	var in struct {
		Key      string `json:"key"`
		Passcode string `json:"passcode"`
	}
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if left := s.guard.wait(); left > 0 {
		return nil, say{429, "too many tries: wait " + spoken(left)}
	}
	if !passcode.MatchString(in.Passcode) {
		return nil, say{400, "a passcode has 6 to 12 digits"}
	}
	hash, err := hashPasscode(in.Passcode)
	if err != nil {
		return nil, err
	}
	err = s.store.Change(func(v *Settings) error {
		if v.Passcode != "" {
			return say{409, "a passcode is set already"}
		}
		if in.Key != v.SetupKey {
			s.guard.failed()
			return say{401, "that is not the key in the server's log"}
		}
		v.Passcode, v.SetupKey = hash, ""
		return nil
	})
	if err != nil {
		return nil, err
	}
	return map[string]bool{"signed_in": true}, s.begin(w, r)
}

func (s *Server) signOut(w http.ResponseWriter, r *http.Request) (any, error) {
	t, _ := token(r)
	http.SetCookie(w, &http.Cookie{Name: cookieName, Path: "/", MaxAge: -1, HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: secure(r)})
	return map[string]bool{"signed_in": false}, s.store.Change(func(v *Settings) error {
		delete(v.Sessions, fingerprint(t))
		return nil
	})
}

// connect gives the page the form that has GitHub make the App.
func (s *Server) connect(_ http.ResponseWriter, _ *http.Request) (any, error) {
	return map[string]any{"action": "https://github.com/settings/apps/new", "manifest": manifest(s.address, "Standards dashboard "+random(3))}, nil
}

// connected is where GitHub sends the browser back to, with a code that is good once.
func (s *Server) connected(w http.ResponseWriter, r *http.Request) {
	if !s.signedIn(r) {
		http.Redirect(w, r, "/", http.StatusSeeOther)
		return
	}
	code := r.URL.Query().Get("code")
	if code == "" { // back from installing it
		s.gh.reconnect()
		s.watch.poke("*")
		http.Redirect(w, r, "/", http.StatusSeeOther)
		return
	}
	app, err := s.gh.adopt(r.Context(), code)
	if err == nil {
		err = s.store.Change(func(v *Settings) error { v.App = app; return nil })
	}
	s.done(r, "connect GitHub", "the dashboard", err)
	if err != nil {
		http.Redirect(w, r, "/settings?error="+url.QueryEscape(err.Error()), http.StatusSeeOther)
		return
	}
	s.gh.reconnect()
	http.Redirect(w, r, "https://github.com/apps/"+url.PathEscape(app.Slug)+"/installations/new", http.StatusSeeOther)
}

// ---- GitHub's webhooks ----------------------------------------------------------------------------

func (s *Server) hook(w http.ResponseWriter, r *http.Request) {
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 25<<20))
	v, err2 := s.store.Settings()
	if err != nil || err2 != nil || v.App == nil || !signed(v.App.WebhookSecret, body, r.Header.Get("X-Hub-Signature-256")) {
		plain(w, 401, "not signed by GitHub")
		return
	}
	if s.watch.take(r.Header.Get("X-GitHub-Event"), body) != nil {
		plain(w, 400, "not JSON")
		return
	}
	plain(w, 202, "ok")
}

// ---- pages ----------------------------------------------------------------------------------------

func (s *Server) repoList() []Repo {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	out := []Repo{}
	for _, r := range s.watch.state.Repos {
		out = append(out, *r)
	}
	slices.SortFunc(out, func(a, b Repo) int { return b.Pushed.Compare(a.Pushed) })
	return out
}

func (s *Server) pullList() []Pull {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	out := []Pull{}
	for _, p := range s.watch.state.Pulls {
		out = append(out, *p)
	}
	slices.SortFunc(out, func(a, b Pull) int { return b.Updated.Compare(a.Updated) })
	return out
}

// pastList is the merged and closed pull requests, the one that ended last first.
func (s *Server) pastList(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, most := r.URL.Query().Get("repo"), 100
	if n, err := strconv.Atoi(r.URL.Query().Get("most")); err == nil {
		most = min(max(n, 1), 5000)
	}
	out, repos := []Pull{}, map[string]bool{}
	s.watch.state.mu.RLock()
	for _, p := range s.watch.state.Past {
		repos[p.Repo] = true
		if repo == "" || p.Repo == repo {
			out = append(out, *p)
		}
	}
	s.watch.state.mu.RUnlock()
	slices.SortFunc(out, func(a, b Pull) int {
		return cmp.Or(b.Ended.Compare(a.Ended), cmp.Compare(a.Repo, b.Repo), b.Number-a.Number)
	})
	return map[string]any{"total": len(out), "pulls": out[:min(most, len(out))], "repos": slices.Sorted(maps.Keys(repos))}, nil
}

func (s *Server) allRuns() []Run {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	out := []Run{}
	for _, runs := range s.watch.state.Runs {
		out = append(out, runs...)
	}
	slices.SortFunc(out, func(a, b Run) int { return b.Created.Compare(a.Created) })
	return out
}

// Need is one thing that waits for the owner.
type Need struct {
	Kind  string    `json:"kind"` // merge, red, release, nightly, standards, review
	Repo  string    `json:"repo"`
	Title string    `json:"title"`
	Text  string    `json:"text"`
	Link  string    `json:"link"`
	Pull  *Pull     `json:"pull,omitempty"`
	At    time.Time `json:"at"`
}

func (s *Server) home(_ http.ResponseWriter, _ *http.Request) (any, error) {
	needs := []Need{}
	repos, runs, pulls := s.repoList(), s.allRuns(), s.pullList()
	when := map[int64]time.Time{}
	for _, r := range runs {
		when[r.ID] = r.Created
	}
	for _, r := range repos {
		if r.Main == "failed" {
			needs = append(needs, Need{"red", r.Name, "Main is red", "The last run on the default branch failed.", fmt.Sprintf("/runs/%s/%d", r.Name, r.MainRun), nil, when[r.MainRun]})
		}
		if r.Nightly == "failed" {
			needs = append(needs, Need{"nightly", r.Name, "The nightly run failed", "Everything, on every system, once a night.", fmt.Sprintf("/runs/%s/%d", r.Name, r.NightRun), nil, when[r.NightRun]})
		}
	}
	for _, r := range runs {
		if r.Mode == "release" && r.State == "failed" && time.Since(r.Created) < 7*24*time.Hour {
			needs = append(needs, Need{"release", r.Repo, "The release " + r.Branch + " failed", r.Title, fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), nil, r.Created})
		}
	}
	for _, p := range pulls {
		if p.Merge == "ready" || p.Merge == "checking" {
			needs = append(needs, Need{"merge", p.Repo, p.Title, "Everything passed.", fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), &p, p.Updated})
		}
		if p.Merge == "standards" {
			needs = append(needs, Need{"standards", p.Repo, p.Title, "Nothing of the change failed; standards could not finish.", fmt.Sprintf("/pulls/%s/%d", p.Repo, p.Number), &p, p.Updated})
		}
	}
	going := []Run{}
	for _, r := range runs {
		if r.Ended.IsZero() && r.State != "cancelled" {
			going = append(going, r)
		}
	}
	s.watch.state.mu.RLock()
	synced, first, deaf := s.watch.state.Synced, slices.Clone(s.watch.first), s.watch.deaf
	s.watch.state.mu.RUnlock()
	out := map[string]any{"needs": needs, "going": going, "repos": repos, "week": weekly(runs, 2, time.Now().UTC()), "synced": synced, "deaf": deaf}
	if first != nil {
		out["first"] = map[string]any{"repos": first}
	}
	return out, nil
}

func repoOf(r *http.Request) string { return r.PathValue("owner") + "/" + r.PathValue("name") }

func (s *Server) known(repo string) (Repo, error) {
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	if r := s.watch.state.Repos[repo]; r != nil {
		return *r, nil
	}
	return Repo{}, errNotThere
}

// Said is one entry of a pull request's conversation.
type Said struct {
	Author string    `json:"author"`
	Avatar string    `json:"avatar"`
	Kind   string    `json:"kind"` // comment, review, line, standards, agent-review
	State  string    `json:"state,omitempty"`
	Body   string    `json:"body"`
	File   string    `json:"file,omitempty"`
	Line   int       `json:"line,omitempty"`
	At     time.Time `json:"at"`
	URL    string    `json:"url"`
}

type person struct {
	Login  string `json:"login"`
	Avatar string `json:"avatar_url"`
}

func (s *Server) pull(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	number, err := strconv.Atoi(r.PathValue("number"))
	if err != nil {
		return nil, errNotThere
	}
	ctx := r.Context()
	p, err := s.watch.pull(ctx, repo.Name, number)
	if err != nil {
		return nil, err
	}
	var body struct {
		HTML string `json:"body_html"`
	}
	talk := []Said{}
	var run *Detail
	if err := together(
		func() error { return s.gh.Get(asHTML(ctx), pullPath(p), &body) },
		func() (err error) { talk, err = s.conversation(ctx, p); return err },
		func() (err error) {
			for _, r := range s.watch.runsOf(repo.Name) {
				if r.Commit == p.Commit && r.State != "cancelled" {
					run, err = s.detail(ctx, r)
					break
				}
			}
			return err
		}); err != nil {
		return nil, err
	}
	out := map[string]any{"pull": p, "body": body.HTML, "talk": talk}
	if run != nil {
		out["run"] = run
	}
	return out, nil
}

// pullFiles is the change itself, asked for when somebody looks at it: it is most of a pull request's
// weight.
func (s *Server) pullFiles(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	number, err := strconv.Atoi(r.PathValue("number"))
	if err != nil {
		return nil, errNotThere
	}
	files, err := Pages[struct {
		Name    string `json:"filename"`
		Before  string `json:"previous_filename,omitempty"`
		State   string `json:"status"`
		Added   int    `json:"additions"`
		Removed int    `json:"deletions"`
		Patch   string `json:"patch"`
	}](r.Context(), s.gh, "repos/"+repo.Name+"/pulls/"+itoa(int64(number))+"/files", "", 3000) // (GitHub's own limit)
	if err != nil {
		return nil, err
	}
	return files, nil
}

func (s *Server) conversation(ctx context.Context, p *Pull) ([]Said, error) {
	type note struct {
		User  person    `json:"user"`
		Body  string    `json:"body"`
		HTML  string    `json:"body_html"`
		State string    `json:"state"`
		Path  string    `json:"path"`
		Line  int       `json:"line"`
		At    time.Time `json:"created_at"`
		Sent  time.Time `json:"submitted_at"`
		URL   string    `json:"html_url"`
	}
	out := []Said{}
	kinds := []string{"comment", "review", "line"}
	paths := []string{"repos/" + p.Repo + "/issues/" + itoa(int64(p.Number)) + "/comments", pullPath(p) + "/reviews", pullPath(p) + "/comments"}
	notes, asks := make([][]note, len(kinds)), []func() error{}
	for i := range kinds {
		asks = append(asks, func() (err error) { notes[i], err = Pages[note](asHTML(ctx), s.gh, paths[i], "", 300); return err })
	}
	if err := together(asks...); err != nil {
		return nil, err
	}
	for i, kind := range kinds {
		for _, n := range notes[i] {
			k, text := kind, n.Body
			if rest, ok := strings.CutPrefix(text, "<!-- standards:report -->"); ok {
				k, text = "standards", rest
			} else if rest, ok := strings.CutPrefix(text, "<!-- standards:review -->"); ok {
				k, text = "agent-review", rest
			}
			if k == "review" && text == "" && n.State == "COMMENTED" {
				continue // only the frame of its line comments
			}
			at := n.At
			if at.IsZero() {
				at = n.Sent
			}
			out = append(out, Said{n.User.Login, n.User.Avatar, k, strings.ToLower(n.State), n.HTML, n.Path, n.Line, at, n.URL})
		}
	}
	slices.SortFunc(out, func(a, b Said) int { return a.At.Compare(b.At) })
	return out, nil
}

// Detail is a run with its jobs, what each suite of theirs did, and what failed.
type Detail struct {
	Run
	Jobs     []Job     `json:"jobs"`
	Failures []Failure `json:"failures"`
	Flakes   []Failure `json:"flakes"`
	Broken   []Step    `json:"broken"`
}

func (s *Server) detail(ctx context.Context, run Run) (*Detail, error) {
	jobs := []Job{}
	parts := map[string]*JobRec{}
	if err := together(
		func() (err error) { jobs, err = s.watch.jobs(ctx, run.Repo, run.ID); return err },
		func() (err error) {
			if rec := s.store.Record(run.Repo, run.ID); rec != nil && !run.Ended.IsZero() {
				for i := range rec.Jobs {
					parts[rec.Jobs[i].ID] = &rec.Jobs[i]
				}
				return nil
			}
			parts, err = s.live(ctx, run)
			return err
		}); err != nil {
		return nil, err
	}
	d := &Detail{Run: run, Jobs: jobs, Failures: []Failure{}, Flakes: []Failure{}, Broken: []Step{}}
	ids := []string{}
	for id := range parts {
		ids = append(ids, id)
	}
	slices.SortFunc(ids, func(a, b string) int { return cmp.Or(cmp.Compare(parts[a].Tier, parts[b].Tier), cmp.Compare(a, b)) })
	for _, id := range ids {
		p := parts[id]
		for _, t := range p.Tests {
			switch t.Verdict {
			case "failed", "timed-out":
				d.Failures = append(d.Failures, Failure{p.Suite, t})
			case "flaky":
				d.Flakes = append(d.Flakes, Failure{p.Suite, t})
			}
		}
		for _, st := range p.Steps {
			if !st.OK {
				d.Broken = append(d.Broken, st)
			}
		}
		// A runner has the job's own name, or is the shared one of the quick suites.
		at := slices.IndexFunc(d.Jobs, func(j Job) bool { return last(j.Name) == id })
		if at < 0 {
			at = slices.IndexFunc(d.Jobs, func(j Job) bool { return strings.HasPrefix(last(j.Name), "quick") })
		}
		if at >= 0 {
			slim := *p
			slim.Tests = slices.Clone(p.Tests)
			for i := range slim.Tests {
				slim.Tests[i].Output = "" // it is in the failures, once
			}
			d.Jobs[at].Suites = append(d.Jobs[at].Suites, slim)
		}
	}
	return d, nil
}

// last is a job's name without the workflow it was called through: "ci / unit" is "unit".
func last(name string) string { return name[strings.LastIndex(name, " / ")+1:][offset(name):] }

func offset(name string) int {
	if strings.Contains(name, " / ") {
		return 2
	}
	return 0
}

// live is what the jobs that have ended left, while their run goes on.
func (s *Server) live(ctx context.Context, run Run) (map[string]*JobRec, error) {
	out := map[string]*JobRec{}
	if run.Ended.IsZero() || !run.Recorded {
		arts, err := Pages[struct {
			ID   int64  `json:"id"`
			Name string `json:"name"`
		}](ctx, s.gh, "repos/"+run.Repo+"/actions/runs/"+itoa(run.ID)+"/artifacts", "artifacts", 300)
		if err != nil {
			return nil, err
		}
		for _, a := range arts {
			if !strings.HasPrefix(a.Name, "standards-job-") {
				continue
			}
			s.tested.Lock()
			j, have := s.parts[a.ID]
			s.tested.Unlock()
			if !have {
				files, err := s.gh.Artifact(ctx, run.Repo, a.ID)
				if err != nil {
					slog.Warn("a job's record could not be read", "run", run.URL, "error", err)
					continue
				}
				for _, data := range files {
					var one JobRec
					if json.Unmarshal(data, &one) == nil && one.ID != "" {
						j = &one
					}
				}
				s.tested.Lock()
				if len(s.parts) > 500 || s.parts == nil {
					s.parts = map[int64]*JobRec{}
				}
				s.parts[a.ID] = j // an artifact never changes, and the page asks after each job that ends
				s.tested.Unlock()
			}
			if j != nil {
				out[j.ID] = j
			}
		}
	}
	return out, nil
}

func (s *Server) runList(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, state, out, most, total := r.URL.Query().Get("repo"), r.URL.Query().Get("state"), []Run{}, 200, 0
	if n, err := strconv.Atoi(r.URL.Query().Get("most")); err == nil {
		most = min(max(n, 1), 5000)
	}
	for _, x := range s.allRuns() {
		if (repo == "" || x.Repo == repo) && (state == "" || x.State == state) {
			if total++; len(out) < most {
				out = append(out, x)
			}
		}
	}
	return map[string]any{"total": total, "runs": out}, nil
}

func (s *Server) runOf(r *http.Request) (Run, error) {
	id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
	for _, x := range s.watch.runsOf(repoOf(r)) {
		if x.ID == id {
			return x, nil
		}
	}
	return Run{}, errNotThere
}

func (s *Server) run(_ http.ResponseWriter, r *http.Request) (any, error) {
	run, err := s.runOf(r)
	if err != nil {
		return nil, err
	}
	return s.detail(r.Context(), run)
}

const logTail = 400_000 // bytes of a job's log that are shown: its end, where it failed

func (s *Server) log(_ http.ResponseWriter, r *http.Request) (any, error) {
	if _, err := s.runOf(r); err != nil {
		return nil, err
	}
	job, err := strconv.ParseInt(r.PathValue("job"), 10, 64)
	if err != nil {
		return nil, errNotThere
	}
	text, err := s.gh.Text(r.Context(), "repos/"+repoOf(r)+"/actions/jobs/"+itoa(job)+"/logs", 64<<20)
	if err != nil {
		return nil, err
	}
	cut := max(0, len(text)-logTail)
	return map[string]any{"text": text[cut:], "cut": cut > 0}, nil
}

const listed = 100 // tests in one answer; more are asked for

// testList is the tests that match, the ones worth looking at first. Every test of every repository is
// searched; without a word to look for and a repository to look in it is the ones that make trouble
// and the slowest.
func (s *Server) testList(_ http.ResponseWriter, r *http.Request) (any, error) {
	q := r.URL.Query()
	words, most := strings.Fields(strings.ToLower(q.Get("find"))), listed
	if n, err := strconv.Atoi(q.Get("most")); err == nil {
		most = min(max(n, 1), 2000)
	}
	found := []TestLine{}
	for _, repo := range s.repoList() {
		if want := q.Get("repo"); want != "" && repo.Name != want {
			continue
		}
		all := s.index(repo.Name)
		slow := len(all.lines)
		if len(words) == 0 && q.Get("repo") == "" {
			slow = 8
		}
		for i, l := range all.lines {
			if all.slowness[i] >= slow && l.Flakes+l.Failures == 0 && l.Held == nil {
				continue
			}
			if !slices.ContainsFunc(words, func(w string) bool { return !strings.Contains(all.names[i], w) }) {
				found = append(found, l)
			}
		}
	}
	trouble := func(l TestLine) int {
		n := l.Flakes*3 + l.Failures
		if l.Held != nil {
			n += 1000
		}
		return n
	}
	slices.SortFunc(found, func(a, b TestLine) int {
		slower := cmp.Compare(b.Seconds, a.Seconds)
		if q.Get("order") == "slow" {
			return cmp.Or(slower, cmp.Compare(a.Name, b.Name))
		}
		return cmp.Or(cmp.Compare(trouble(b), trouble(a)), slower, cmp.Compare(a.Name, b.Name))
	})
	return map[string]any{"total": len(found), "tests": found[:min(most, len(found))]}, nil
}

func (s *Server) test(_ http.ResponseWriter, r *http.Request) (any, error) {
	lines := s.tests(repoOf(r), r.URL.Query().Get("test"))
	if r.URL.Query().Get("test") == "" || len(lines) == 0 {
		return nil, errNotThere
	}
	return lines[0], nil
}

func (s *Server) metrics(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, runs := r.URL.Query().Get("repo"), []Run{}
	for _, x := range s.allRuns() {
		if repo == "" || x.Repo == repo {
			runs = append(runs, x)
		}
	}
	// Days are the reader's: `zone` is how many minutes they are ahead of UTC.
	ahead, _ := strconv.Atoi(r.URL.Query().Get("zone"))
	days, _ := strconv.Atoi(r.URL.Query().Get("days"))
	return numbers(runs, days, time.Now().In(time.FixedZone("", max(-14*60, min(ahead, 14*60))*60))), nil
}

func (s *Server) standards(_ http.ResponseWriter, r *http.Request) (any, error) {
	c, err := s.channel(r.Context())
	if err != nil && !missing(err) {
		return nil, err
	}
	broke := []Run{}
	for _, x := range s.allRuns() {
		if len(x.Incidents) > 0 && len(broke) < 50 {
			broke = append(broke, x)
		}
	}
	on := map[string]int{}
	for _, repo := range s.repoList() {
		on[repo.Pipeline]++
	}
	return map[string]any{"channel": c, "incidents": broke, "repos": on, "repository": s.watch.whose()}, nil
}

// ---- what the owner does --------------------------------------------------------------------------

func (s *Server) done(r *http.Request, action, target string, err error) {
	from, _, _ := net.SplitHostPort(r.RemoteAddr)
	if f := r.Header.Get("X-Forwarded-For"); f != "" {
		from, _, _ = strings.Cut(f, ",")
	}
	e := Entry{At: time.Now().UTC(), Action: action, Target: target, From: strings.TrimSpace(from)}
	if err != nil {
		e.Error = err.Error()
	}
	if err := s.store.audit(e); err != nil {
		slog.Error("the audit log could not be written", "error", err)
	}
}

func (s *Server) pullDo(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	act, number := pullActions[r.PathValue("action")], 0
	if number, err = strconv.Atoi(r.PathValue("number")); err != nil || act == nil {
		return nil, errNotThere
	}
	p, err := s.pullNow(r.Context(), repo.Name, number, strings.HasPrefix(r.PathValue("action"), "merge"))
	if err != nil {
		return nil, err
	}
	err = act(r.Context(), s, p)
	s.done(r, r.PathValue("action"), pullKey(repo.Name, number), err)
	if err != nil {
		s.watch.poke(pullKey(repo.Name, number)) // the page showed something that is not so
		return nil, refused(err)
	}
	return s.watch.after(r.PathValue("action"), p), nil
}

// pullNow is a pull request as it is known, or as GitHub has it at this moment: for a merge, and for one that
// is not open and so not kept.
func (s *Server) pullNow(ctx context.Context, repo string, number int, ask bool) (*Pull, error) {
	s.watch.state.mu.RLock()
	p := s.watch.state.Pulls[pullKey(repo, number)]
	s.watch.state.mu.RUnlock()
	if p == nil || ask {
		return s.watch.pull(ctx, repo, number)
	}
	return p, nil
}

// refused makes a plain error the owner's to read, and leaves GitHub's own as it is.
func refused(err error) error {
	var g *Refusal
	var e say
	if errors.As(err, &g) || errors.As(err, &e) || errors.Is(err, errNotThere) {
		return err
	}
	return say{409, err.Error()}
}

func (s *Server) runDo(_ http.ResponseWriter, r *http.Request) (any, error) {
	run, err := s.runOf(r)
	if err != nil {
		return nil, err
	}
	err = s.runAction(r.Context(), run, r.PathValue("action"))
	s.done(r, r.PathValue("action"), fmt.Sprintf("%s run %d", run.Repo, run.ID), err)
	if err != nil {
		s.watch.poke(run.Repo + keyRuns)
		return nil, refused(err)
	}
	return s.runOf(r) // as it is shown from now on
}

func (s *Server) testDo(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	var in struct {
		Test string `json:"test"`
		Held bool   `json:"held"`
	}
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if in.Test == "" {
		return nil, say{400, "which test?"}
	}
	err = s.quarantine(r.Context(), repo.Name, in.Test, in.Held)
	action := "release from quarantine"
	if in.Held {
		action = "quarantine"
	}
	s.done(r, action, repo.Name+" "+in.Test, err)
	return map[string]bool{"ok": true}, err
}

func (s *Server) repoDo(_ http.ResponseWriter, r *http.Request) (any, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return nil, err
	}
	args := map[string]string{}
	if r.ContentLength != 0 {
		if err := read(r, &args); err != nil {
			return nil, err
		}
	}
	err = s.repoAction(r.Context(), repo, r.PathValue("action"), args)
	s.done(r, r.PathValue("action"), strings.TrimSpace(repo.Name+" "+args["kind"]+args["tag"]+args["suite"]), err)
	if err != nil {
		return nil, refused(err)
	}
	// GitHub makes the run in its own time, and does not say which it is.
	s.watch.soon(repo.Name+keyRuns, time.Second, 2*time.Second, 4*time.Second, 8*time.Second, 15*time.Second)
	return map[string]bool{"ok": true}, nil
}

func (s *Server) channelDo(_ http.ResponseWriter, r *http.Request) (any, error) {
	var in struct {
		Commit string `json:"commit"`
	}
	if err := read(r, &in); err != nil {
		return nil, err
	}
	c, err := s.moveChannel(r.Context(), in.Commit)
	s.done(r, "move v2", in.Commit, err)
	if err != nil {
		return nil, refused(err)
	}
	return c, nil
}

// Prefs is what the settings page shows and changes. The push token is only ever said to be there.
type Prefs struct {
	Notify    Notify `json:"notify"`
	HasToken  bool   `json:"has_token"`
	AutoPatch bool   `json:"auto_patch"`
	App       string `json:"app"`
	AppID     int64  `json:"app_id"`
	Address   string `json:"address"`
}

func (s *Server) settings(_ http.ResponseWriter, _ *http.Request) (any, error) {
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	p := Prefs{Notify: v.Notify, HasToken: v.Notify.Token != "", AutoPatch: v.AutoPatch, Address: s.address}
	p.Notify.Token = ""
	if v.App != nil {
		p.App, p.AppID = v.App.Slug, v.App.ID
	}
	return p, nil
}

func (s *Server) changeSettings(w http.ResponseWriter, r *http.Request) (any, error) {
	var in Prefs
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if err := in.Notify.check(); err != nil {
		return nil, say{400, err.Error()}
	}
	err := s.store.Change(func(v *Settings) error {
		if in.Notify.Token == "" && in.HasToken {
			in.Notify.Token = v.Notify.Token
		}
		v.Notify, v.AutoPatch = in.Notify, in.AutoPatch
		return nil
	})
	s.done(r, "change settings", "the dashboard", err)
	if err != nil {
		return nil, err
	}
	return s.settings(w, r)
}

func (s *Server) testPush(_ http.ResponseWriter, _ *http.Request) (any, error) {
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	if v.Notify.URL == "" {
		return nil, say{409, "there is no ntfy topic yet"}
	}
	if err := s.notify.publish(v.Notify, push{"needs", "A test from the standards dashboard", "Pushes reach this phone.", "/settings"}); err != nil {
		return nil, say{502, "the push was not sent: " + err.Error()}
	}
	return map[string]bool{"ok": true}, nil
}

// build names this very program: another deployment has another. The page is told which one it came from,
// and the event stream which one answers now.
var build = sync.OnceValue(func() string {
	sum := sha256.New()
	if path, err := os.Executable(); err == nil {
		if f, err := os.Open(path); err == nil {
			defer f.Close()
			_, _ = io.Copy(sum, f)
		}
	}
	return hex.EncodeToString(sum.Sum(nil))[:12]
})

// page serves the built interface; every address the page itself routes gets index.html.
func page(files http.FileSystem) http.Handler {
	static := http.FileServer(files)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if f, err := files.Open(r.URL.Path); err == nil && r.URL.Path != "/" {
			_ = f.Close()
			if strings.HasPrefix(r.URL.Path, "/assets/") {
				w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
			}
			static.ServeHTTP(w, r)
			return
		}
		f, err := files.Open("/index.html")
		if err != nil {
			plain(w, 500, "the interface was not built into this program")
			return
		}
		defer f.Close()
		data, err := io.ReadAll(f)
		if err != nil {
			plain(w, 500, "the interface cannot be read")
			return
		}
		data = bytes.Replace(data, []byte("<head>"), []byte(`<head><meta name="build" content="`+build()+`">`), 1)
		w.Header().Set("Cache-Control", "no-cache")
		http.ServeContent(w, r, "index.html", time.Time{}, bytes.NewReader(data))
	})
}
