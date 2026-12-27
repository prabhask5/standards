package main

import (
	"bytes"
	"cmp"
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// A line between an agent and a machine of GitHub's (docs/machines.md). Neither can be called, so both call here:
// the machine asks for work and says what came of it, the agent leaves work and reads that. Whatever passes
// is theirs; it is kept in memory, or in a file until the other has it, and is gone with the machine.
//
// Nobody is let in by this program's own sign-in. The agent makes a secret and starts the machine with that secret's
// fingerprint, which GitHub lets only somebody do who may write to the repository; GitHub signs for the machine which
// run it is; and then whoever has the secret has the machine.

const (
	linesAtOnce  = 40
	keptAfter    = time.Hour        // a machine that ended can still be asked what became of it
	outputKept   = 4 << 20          // of each piece of work, the newest
	largestFile  = 90 << 20         // Cloudflare takes no more than 100 MB
	outputsKept  = 60               // pieces of work that have ended and can still be read again
	largestWork  = 2 << 20          // what a command is given to read is in it
	waitsAtMost  = 25 * time.Second // for something to say: under what a proxy allows
	idleWhenFull = time.Minute      // a machine without work goes when CI waits for a runner (patience)
	patienceMost = 10 * time.Minute
	lineAlive    = 390 * time.Minute // GitHub ends a job after six hours; what is said to go on for longer ended unheard
)

// Work is something an agent wants of its machine. `do` is run, take (the files that lie here), give (paths of its own) or stop.
type Work struct {
	N      int      `json:"n"`
	ID     string   `json:"id,omitempty"` // the asker's own word for it, so that a letter that is sent again counts once
	Do     string   `json:"do"`
	Run    string   `json:"run,omitempty"`
	Folder string   `json:"folder,omitempty"`
	Commit string   `json:"commit,omitempty"`
	Paths  []string `json:"paths,omitempty"`
	Of     int      `json:"of,omitempty"`    // which work to stop
	Input  []byte   `json:"input,omitempty"` // what a command reads

	// For the owner's page (machines.go): on which branch it is done, and what it is called where its command says little.
	Branch string `json:"branch,omitempty"`
	Name   string `json:"name,omitempty"`
}

// Came is how a piece of work ended.
type Came struct {
	Code    int     `json:"code"`
	Seconds float64 `json:"seconds"`
	Says    string  `json:"says,omitempty"`
}

type work struct {
	Work
	taken  bool
	left   time.Time // when it was left here
	output []byte
	from   int // where output begins: what came before was let go
	came   *Came
}

// Stands is how a machine stands, as it said itself.
type Stands struct {
	State  string            `json:"state"` // preparing, ready, ended
	Doing  string            `json:"doing,omitempty"`
	Folder string            `json:"folder,omitempty"`
	Tools  map[string]string `json:"tools,omitempty"`
	Lacks  []string          `json:"lacks,omitempty"`
	Has    []string          `json:"has,omitempty"` // commits that are there, so that only what is new is sent
	Why    string            `json:"why,omitempty"`
	Says   string            `json:"says,omitempty"`
}

type line struct {
	secret, key  string // fingerprints
	repo, system string
	run          string
	attempt      int
	stands       Stands
	all          []*work
	branch       string
	ready        time.Time
	shown        string            // what the owner's page was last told of
	files        map[string]string // where what one side sent the other lies: "in" to the machine, "out" of it
	last         time.Time         // something was asked of it
	began, ended time.Time
	changed      chan struct{} // closed, and made anew, whenever something here changes
}

// Lines are all of them.
type Lines struct {
	mu  sync.Mutex
	dir string
	all map[string]*line
}

func same(a, b string) bool { return subtle.ConstantTimeCompare([]byte(a), []byte(b)) == 1 }

func (l *line) tell() {
	close(l.changed)
	l.changed = make(chan struct{})
}

func (l *line) over(why, says string) {
	if l.stands.State != "ended" {
		l.stands = Stands{State: "ended", Why: why, Says: says}
	}
	if l.ended.IsZero() {
		l.ended = time.Now()
	}
	for _, x := range l.all {
		if x.came == nil {
			x.came = &Came{Code: -1, Says: "the machine is gone: " + cmp.Or(l.stands.Says, l.stands.Why)}
		}
	}
	l.drop()
	l.tell()
}

func (l *line) drop() {
	for _, f := range l.files {
		_ = os.Remove(f)
	}
	clear(l.files)
}

// patience is how long it may be without work when CI waits for a runner: longer the more was put into it. A test
// server that took ten minutes to build is not taken from somebody who thinks for two.
func (l *line) patience() time.Duration {
	most := idleWhenFull
	if !l.ready.IsZero() {
		most = max(most, l.ready.Sub(l.began))
	}
	for _, x := range l.all {
		if x.came != nil {
			most = max(most, time.Duration(x.came.Seconds*float64(time.Second)))
		}
	}
	return min(most, patienceMost)
}

// does is what it does now, for the owner's page: its state, what of, and since when.
func (l *line) does() (state, what string, since time.Time) {
	if l.stands.State != "ready" {
		return "preparing", l.stands.Doing, l.began
	}
	for _, x := range slices.Backward(l.all) {
		if x.Do != "run" {
			continue
		}
		what = cmp.Or(x.Name, firstLine(x.Run))
		if x.came == nil {
			return "works", what, x.left
		}
		break
	}
	return "idle", what, l.last
}

func firstLine(command string) string {
	first, rest, _ := strings.Cut(strings.TrimSpace(command), "\n")
	if r := []rune(first); len(r) > 120 {
		first, rest = string(r[:120]), "…"
	}
	if rest != "" {
		first += " …"
	}
	return first
}

func (l *line) works() bool {
	for _, x := range l.all {
		if x.came == nil {
			return true
		}
	}
	return false
}

// oldest says whether nobody has had a machine for longer. It holds the lock.
func (ls *Lines) oldest(l *line) bool {
	for _, x := range ls.all {
		if x != l && x.ended.IsZero() && x.began.Before(l.began) {
			return false
		}
	}
	return true
}

// tidy forgets those that ended a while ago, and ends those that will not say it any more. It holds the lock.
func (ls *Lines) tidy(now time.Time) {
	for id, l := range ls.all {
		if l.ended.IsZero() && now.Sub(l.began) > lineAlive {
			l.over("limit", "")
		}
		if !l.ended.IsZero() && now.Sub(l.ended) > keptAfter {
			delete(ls.all, id)
		}
	}
}

func (s *Server) lineRoutes(m *http.ServeMux) {
	const at = "/hooks/machines/{id}"
	m.HandleFunc("GET /hooks/machines", s.lineRoom)
	m.HandleFunc("POST "+at+"/hello", s.lineHello)
	// The machine's.
	m.HandleFunc("POST "+at+"/state", s.lined(false, s.lineState))
	m.HandleFunc("POST "+at+"/next", s.lined(false, s.lineNext))
	m.HandleFunc("POST "+at+"/said/{n}", s.lined(false, s.lineSaid))
	m.HandleFunc("POST "+at+"/came/{n}", s.lined(false, s.lineCame))
	// The agent's.
	m.HandleFunc("GET "+at, s.lined(true, s.lineStands))
	m.HandleFunc("DELETE "+at, s.lined(true, s.lineEnd))
	m.HandleFunc("POST "+at+"/work", s.lined(true, s.lineWork))
	m.HandleFunc("GET "+at+"/work/{n}", s.lined(true, s.lineRead))
	// Both ways: what the one puts there, the other gets.
	m.HandleFunc("PUT "+at+"/files", s.lineFiles)
	m.HandleFunc("GET "+at+"/files", s.lineFiles)
}

func sent(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	_ = json.NewEncoder(w).Encode(v)
}

func lettered(w http.ResponseWriter, r *http.Request, into any) bool {
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, largestWork)).Decode(into); err != nil {
		plain(w, 400, "not what is said here")
		return false
	}
	return true
}

// full says why there should be no machine now, or nothing. `there` is asked of one that has its runner already:
// what waits for a runner is no reason to send it away again.
func (s *Server) full(ctx context.Context, system string, private, there bool) (string, error) {
	room, err := s.room(ctx)
	if err != nil {
		return "", err
	}
	places := room.Linux
	if system == "macos" {
		places = room.MacOS
	}
	switch {
	case private && room.Minutes.Left < counts[system]:
		return "this month's free minutes for private repositories are used up; they begin again on " + room.Minutes.Again.Format("2 January"), nil
	case !there:
		return places.Why, nil
	case len(places.Going) > places.Most:
		return "as many as there may be at once are there", nil
	}
	return "", nil
}

// lineRoom answers anybody: it says no more than whether to try.
func (s *Server) lineRoom(w http.ResponseWriter, r *http.Request) {
	why, err := s.full(r.Context(), r.URL.Query().Get("system"), r.URL.Query().Get("private") == "true", false)
	if err != nil {
		slog.Warn("whether there is room for a machine is not known", "error", err)
		plain(w, 503, "GitHub cannot be asked now")
		return
	}
	sent(w, map[string]any{"room": why == "", "why": why})
}

// lineHello: a machine is there, and shows by GitHub's word which run it is.
func (s *Server) lineHello(w http.ResponseWriter, r *http.Request) {
	id, now := r.PathValue("id"), time.Now()
	at, _ := url.Parse(s.address)
	c, err := s.progress.signedFor(r.Context(), bearer(r), at.Scheme+"://"+at.Host, now)
	if err != nil {
		plain(w, 401, "not signed by GitHub for this address")
		return
	}
	var said struct {
		Session string `json:"session"`
		System  string `json:"system"`
		Attempt int    `json:"attempt"`
	}
	if !lettered(w, r, &said) {
		return
	}
	s.watch.state.mu.RLock()
	repo := s.watch.state.Repos[c.Repository]
	private := repo != nil && repo.Private
	s.watch.state.mu.RUnlock()
	secret, err := hex.DecodeString(said.Session)
	switch {
	case repo == nil, c.Event != "workflow_dispatch", s.watch.whose() != "" && !strings.HasPrefix(c.Workflow, s.watch.whose()+"/.github/workflows/machine.yml@"):
		plain(w, 403, "not a machine of standards in a repository that is watched")
		return
	case err != nil || len(secret) != sha256.Size || len(id) < 16 || len(id) > 64 || counts[said.System] == 0:
		plain(w, 400, "its session is no fingerprint of a secret")
		return
	}
	why, err := s.full(r.Context(), said.System, private, true)
	if err != nil {
		slog.Warn("whether there is room for a machine is not known", "error", err)
	}
	key := random(32)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.tidy(now)
	if had := s.lines.all[id]; had != nil && (had.run != c.Run || had.attempt >= said.Attempt) {
		plain(w, 409, "this machine is there already")
		return
	}
	if len(s.lines.all) >= linesAtOnce {
		plain(w, 503, "too many machines")
		return
	}
	l := &line{secret: strings.ToLower(said.Session), key: fingerprint(key), repo: c.Repository, system: said.System, run: c.Run, attempt: said.Attempt,
		stands: Stands{State: "preparing"}, files: map[string]string{}, last: now, began: now, changed: make(chan struct{})}
	s.lines.all[id] = l
	defer s.lineShows(l)
	if why != "" {
		l.over("full", why)
		plain(w, 410, why)
		return
	}
	sent(w, map[string]string{"key": key})
}

// lined lets in whoever has the right word for a machine: its own key, or the secret it was started with.
func (s *Server) lined(agent bool, h func(http.ResponseWriter, *http.Request, *line)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, largestWork)) // before the lock: whoever is slow keeps nobody waiting
		if err != nil {
			plain(w, 413, "it did not come whole")
			return
		}
		r.Body = io.NopCloser(bytes.NewReader(body))
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		s.lines.tidy(time.Now())
		l := s.lines.all[r.PathValue("id")]
		if l == nil {
			plain(w, 404, "there is no such machine, or not any more")
			return
		}
		has, want := fingerprint(bearer(r)), l.key
		if agent {
			want = l.secret
		}
		if !same(has, want) {
			plain(w, 401, "not yours")
			return
		}
		if !agent && !l.ended.IsZero() {
			plain(w, 410, "nobody needs this machine any more")
			return
		}
		h(w, r, l)
		s.lineShows(l)
	}
}

// lineShows tells the owner's page when something it shows of this machine is not as it was. It holds the lock.
func (s *Server) lineShows(l *line) {
	state, what, _ := l.does()
	if now := strings.Join([]string{state, what, l.branch, strconv.FormatBool(l.ended.IsZero())}, "\n"); now != l.shown {
		l.shown = now
		s.hub.tell("machines")
	}
}

// until waits for something to be there: look answers whether it is. It holds the lock before and after, and not between.
func (s *Server) until(r *http.Request, l *line, look func() bool) {
	secs, _ := strconv.Atoi(r.URL.Query().Get("wait"))
	end := time.NewTimer(min(time.Duration(secs)*time.Second, waitsAtMost))
	defer end.Stop()
	for !look() {
		changed := l.changed
		s.lines.mu.Unlock()
		over := false
		select {
		case <-changed:
		case <-end.C:
			over = true
		case <-r.Context().Done():
			over = true
		}
		s.lines.mu.Lock()
		if over {
			return
		}
	}
}

func (s *Server) lineState(w http.ResponseWriter, r *http.Request, l *line) {
	var said Stands
	if !lettered(w, r, &said) {
		return
	}
	if said.State == "ended" {
		l.stands = said
		l.over(said.Why, said.Says)
	} else {
		l.stands, l.last = said, time.Now()
		if said.State == "ready" && l.ready.IsZero() {
			l.ready = l.last
		}
		l.tell()
	}
	sent(w, map[string]bool{})
}

// lineNext gives the machine its next piece of work, or nothing for now.
func (s *Server) lineNext(w http.ResponseWriter, r *http.Request, l *line) {
	next := func() *work {
		for _, x := range l.all {
			if !x.taken {
				return x
			}
		}
		return nil
	}
	s.until(r, l, func() bool { return next() != nil || !l.ended.IsZero() })
	if !l.works() && l.ended.IsZero() && time.Since(l.last) > l.patience() && !(s.lines.oldest(l) && s.agentsFirst()) && s.watch.waits(time.Now().UTC())[l.system] > 0 {
		l.over("full", "a pull request waits for a runner, and this machine had no work")
	}
	if !l.ended.IsZero() {
		plain(w, 410, "nobody needs this machine any more")
		return
	}
	x := next()
	if x == nil {
		sent(w, map[string]any{})
		return
	}
	x.taken = true
	if x.Do == "stop" { // it has no end of its own
		x.came = &Came{}
	}
	sent(w, map[string]any{"work": x.Work})
}

func (l *line) at(r *http.Request) *work {
	n, err := strconv.Atoi(r.PathValue("n"))
	if err != nil || n < 1 || n > len(l.all) {
		return nil
	}
	return l.all[n-1]
}

// lineSaid keeps what a command printed. `at` is where in its output this begins, so that a letter that is sent again counts once.
func (s *Server) lineSaid(w http.ResponseWriter, r *http.Request, l *line) {
	x := l.at(r)
	at, err := strconv.Atoi(r.URL.Query().Get("at"))
	if x == nil || err != nil {
		plain(w, 404, "no such work")
		return
	}
	said, _ := io.ReadAll(r.Body)
	have := x.from + len(x.output)
	if at < 0 || at > have {
		plain(w, 400, "something is missing before this")
		return
	}
	if new := min(have-at, len(said)); new < len(said) {
		x.output = append(x.output, said[new:]...)
		if more := len(x.output) - outputKept; more > 0 {
			x.output, x.from = append([]byte{}, x.output[more:]...), x.from+more
		}
		l.tell()
	}
	l.last = time.Now()
	sent(w, map[string]int{"have": x.from + len(x.output)})
}

func (s *Server) lineCame(w http.ResponseWriter, r *http.Request, l *line) {
	x := l.at(r)
	var came Came
	if x == nil {
		plain(w, 404, "no such work")
		return
	}
	if !lettered(w, r, &came) {
		return
	}
	if x.came == nil {
		x.came, l.last = &came, time.Now()
		l.tell()
	}
	sent(w, map[string]bool{})
}

// lineStands: how the machine stands. With `wait`, once it stands otherwise than `was`.
func (s *Server) lineStands(w http.ResponseWriter, r *http.Request, l *line) {
	was := r.URL.Query().Get("was")
	now := func() string { return l.stands.State + " " + l.stands.Doing }
	s.until(r, l, func() bool { return now() != was })
	going := []int{}
	for _, x := range l.all {
		if x.came == nil {
			going = append(going, x.N)
		}
	}
	sent(w, map[string]any{"stands": l.stands, "is": now(), "repository": l.repo, "system": l.system, "run": l.run, "began": l.began, "going": going})
}

func (s *Server) lineEnd(w http.ResponseWriter, _ *http.Request, l *line) {
	l.over("exit", "")
	sent(w, map[string]bool{})
}

func (s *Server) lineWork(w http.ResponseWriter, r *http.Request, l *line) {
	var x Work
	if !lettered(w, r, &x) {
		return
	}
	ok := map[string]bool{"run": x.Run != "", "take": x.Commit != "" && l.files["in"] != "", "give": len(x.Paths) > 0, "stop": x.Of > 0 && x.Of <= len(l.all)}
	if !l.ended.IsZero() {
		plain(w, 410, "the machine is gone: "+cmp.Or(l.stands.Says, l.stands.Why))
		return
	}
	if !ok[x.Do] {
		plain(w, 400, "nothing a machine does")
		return
	}
	for _, had := range l.all {
		if x.ID != "" && had.ID == x.ID {
			sent(w, map[string]int{"n": had.N})
			return
		}
	}
	x.N = len(l.all) + 1
	l.last = time.Now()
	l.all = append(l.all, &work{Work: x, left: l.last})
	if x.Branch != "" {
		l.branch = x.Branch
	}
	// (each request to a port of it is one: what they answered is not kept for as long as the machine is there)
	if n := len(l.all) - 1 - outputsKept; n >= 0 {
		if old := l.all[n]; old.came != nil {
			old.from, old.output, old.Input = old.from+len(old.output), nil, nil
		}
	}
	l.tell()
	sent(w, map[string]int{"n": x.N})
}

// lineRead: what a piece of work printed from a place on, once there is more or it has ended.
func (s *Server) lineRead(w http.ResponseWriter, r *http.Request, l *line) {
	x := l.at(r)
	from, _ := strconv.Atoi(r.URL.Query().Get("from"))
	if x == nil {
		plain(w, 404, "no such work")
		return
	}
	s.until(r, l, func() bool { return x.came != nil || x.from+len(x.output) > from })
	lost := max(0, x.from-from)
	from = min(max(from, x.from), x.from+len(x.output))
	part := x.output[from-x.from:]
	part = part[:min(len(part), 1<<20)]
	came := x.came
	if from+len(part) < x.from+len(x.output) {
		came = nil // the rest of it first
	}
	sent(w, map[string]any{"output": part, "next": from + len(part), "lost": lost, "came": came})
}

// lineFiles: a file on its way from one to the other. It lies here until the other has it, or the next takes its place.
func (s *Server) lineFiles(w http.ResponseWriter, r *http.Request) {
	s.lines.mu.Lock()
	l := s.lines.all[r.PathValue("id")]
	var mine, theirs string
	switch has := fingerprint(bearer(r)); {
	case l == nil || !l.ended.IsZero():
	case same(has, l.secret):
		mine, theirs = "in", "out"
	case same(has, l.key):
		mine, theirs = "out", "in"
	}
	s.lines.mu.Unlock()
	if mine == "" {
		plain(w, 404, "there is no such machine, or not any more")
		return
	}
	if r.Method == http.MethodGet {
		s.lines.mu.Lock()
		f, err := os.Open(l.files[theirs])
		s.lines.mu.Unlock()
		if err != nil {
			plain(w, 404, "nothing lies here")
			return
		}
		defer f.Close()
		w.Header().Set("Content-Type", "application/octet-stream")
		w.Header().Set("Cache-Control", "no-store")
		_, _ = io.Copy(w, f)
		return
	}
	f, err := os.CreateTemp(s.lines.dir, "line-")
	if err != nil {
		slog.Error("a file for a machine cannot be kept", "error", err)
		plain(w, 507, "there is no room for it here")
		return
	}
	_, err = io.Copy(f, http.MaxBytesReader(w, r.Body, largestFile))
	err = errors.Join(err, f.Close())
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if err != nil || !l.ended.IsZero() {
		_ = os.Remove(f.Name())
		plain(w, 413, "it did not come whole: 90 MB are the most")
		return
	}
	if old := l.files[mine]; old != "" {
		_ = os.Remove(old)
	}
	l.files[mine], l.last = f.Name(), time.Now()
	sent(w, map[string]bool{})
}
