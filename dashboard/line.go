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
	"fmt"
	"io"
	"log/slog"
	"maps"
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
// is theirs; a file lies here until the other has it. All of it is on the disk too (remember.go), so that a new
// version of this program ends nobody's work.
//
// Nobody is let in by this program's own sign-in. The agent makes a secret and starts the machine with that secret's
// fingerprint, which GitHub lets only somebody do who may write to the repository; GitHub signs for the machine which
// run it is; and then whoever has the secret has the machine.

const (
	linesAtOnce  = 40
	outputKept   = 4 << 20          // of each piece of work, the newest
	largestFile  = 90 << 20         // Cloudflare takes no more than 100 MB
	outputsKept  = 60               // pieces of work that have ended and can still be read again
	largestWork  = 2 << 20          // what a command is given to read is in it
	waitsAtMost  = 25 * time.Second // for something to say: under what a proxy allows
	idleWhenFull = time.Minute      // a machine without work goes when CI waits for a runner (patience)
	patienceMost = 10 * time.Minute
	longestHold  = time.Hour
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

	Serve int      `json:"serve,omitempty"` // it is a server at this port: it stays, and alone is no reason to keep the machine
	Hold  int      `json:"hold,omitempty"`  // with do = hold: how many seconds after its last work nobody takes the machine
	Keep  []string `json:"keep,omitempty"`  // what lies here once the command has ended, for whoever comes later
	Tell  bool     `json:"tell,omitempty"`  // the owner wants to know when it has ended
	For   int      `json:"for,omitempty"`   // a give this program asked for: the command whose files they are
	From  string   `json:"from,omitempty"`  // the branch whose files it runs on, on a machine the page asked for (command.go)

	// For the owner's page (machines.go): on which branch it is done, and what it is called where its command says little.
	Branch string `json:"branch,omitempty"`
	Name   string `json:"name,omitempty"`

	// For the owner's own Mac (mac.go).
	Args  []string          `json:"args,omitempty"`
	Vars  map[string]string `json:"vars,omitempty"`  // what the command finds in its environment
	Stays bool              `json:"stays,omitempty"` // it waits also where nobody asks for it
	Front time.Time         `json:"front,omitzero"`
	Pipe  bool              `json:"pipe,omitempty"` // whoever asks knows that a tunnel has a pipe of its own (pipe.go)
}

// Came is how a piece of work ended.
type Came struct {
	Code    int     `json:"code"`
	Seconds float64 `json:"seconds"`
	Says    string  `json:"says,omitempty"`
}

type work struct {
	Work
	taken   bool
	stopped bool // the owner ended it
	unsaid  bool // the disk has not all of its output
	gap     bool // this program began anew meanwhile: what the disk has of its output may not be all of it
	ended   time.Time
	left    time.Time // when it was left here
	asked   time.Time // somebody waited for it
	output  []byte
	from    int // where output begins: what came before was let go
	came    *Came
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
	id           string
	secret, key  string                 // fingerprints
	from         time.Time              // when what was read of it was written
	unsaved      bool                   // the disk has not all of it
	matters      bool                   // it must be there before anybody is answered
	told         func(l *line, x *work) // as Lines.say, for the commands that end with the machine
	own          bool                   // the owner had it started, on the page
	mine         bool                   // it is the owner's Mac (mac.go)
	hold         time.Duration
	moved        int // the command that last brought the branch's newest commit (command.go)
	kept         []Kept
	pictures     []MachineShot
	repo, system string
	run          string
	away         string    // the service it is of, where it is none of GitHub's (away.go)
	vm           string    // which it is there; nothing before it is made and once it is removed
	asleep       bool      // it has nothing to do, and uses none of the month's hours
	counted      time.Time // until when its hours are counted
	rests        time.Time // before this the service is not asked again
	looked       time.Time
	slept        bool      // the service has it asleep for sure
	failed       int       // how often in a row it did not wake up
	fails        time.Time // since when
	acts         bool      // something is done to it now
	attempt      int
	wants        *Wants // it waits, or waited, in line for a machine (waiting.go)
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
	mu    sync.Mutex
	dir   string
	all   map[string]*line
	say   func(l *line, x *work) // a command the owner waits for has ended
	pipes Pipes
}

func same(a, b string) bool { return subtle.ConstantTimeCompare([]byte(a), []byte(b)) == 1 }

func (l *line) tell() {
	close(l.changed)
	l.changed = make(chan struct{})
}

func (l *line) over(why, says string) {
	l.unsaved = true
	if l.stands.State != "ended" {
		l.stands = Stands{State: "ended", Why: why, Says: says}
	}
	if l.ended.IsZero() {
		l.ended = time.Now()
	}
	for _, x := range l.all {
		if x.came == nil {
			if x.For > 0 {
				l.kept = append(l.kept, Kept{Of: x.For, Paths: x.Paths, At: l.ended, Says: "the machine ended before they were here"})
			}
			x.came, x.ended = &Came{Code: -1, Says: "the machine is gone: " + cmp.Or(l.stands.Says, l.stands.Why)}, l.ended
			if x.Tell && l.told != nil {
				l.told(l, x)
			}
		}
	}
	l.hold = 0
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
	return max(min(most, patienceMost), l.hold)
}

// held says whether nobody may take it now, though CI waits: whoever tries an app on it thinks between two commands.
func (l *line) held(now time.Time) bool {
	return l.hold > 0 && l.away == "" && l.ended.IsZero() && (l.works() || now.Sub(l.last) < l.hold)
}

// does is what it does now, for the owner's page: its state, what of, and since when.
func (l *line) does() (state, what string, since time.Time) {
	if l.stands.State == "queued" {
		return "queued", l.wantsWhat(), l.wants.Since
	}
	if l.stands.State != "ready" {
		return "preparing", l.stands.Doing, l.began
	}
	if l.asleep && l.works() {
		return "waking", "", l.last
	}
	for _, x := range slices.Backward(l.all) {
		if x.Do != "run" && !x.ofMac() || x.Serve > 0 {
			continue
		}
		what = x.said()
		if x.came == nil {
			return "works", what, x.left
		}
		break
	}
	if l.asleep {
		return "asleep", what, l.last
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

// works says whether anything but a server goes on there.
func (l *line) works() bool {
	for _, x := range l.all {
		if x.came == nil && x.Serve == 0 {
			return true
		}
	}
	return false
}

// tidy forgets those that ended a while ago, and ends those that will not say it any more. It holds the lock.
func (ls *Lines) tidy(now time.Time) {
	for id, l := range ls.all {
		if l.ended.IsZero() && l.away == "" && !l.mine && l.stands.State != "queued" && now.Sub(l.began) > lineAlive {
			l.over("limit", "")
		}
		if l.mine && l.ended.IsZero() {
			ls.tidyMac(l, now)
		}
		if l.queued() && !l.own && now.Sub(l.last) > keptFor(l.system) {
			l.over("left", "nobody asked for it for "+spoken(keptFor(l.system))+", so the place went to whoever came after")
			ls.write(l)
		}
		if !l.ended.IsZero() && now.Sub(l.ended) > keptAfter {
			l.shortened()
		}
		if !l.ended.IsZero() && l.vm == "" && now.Sub(l.ended) > l.keptFor() {
			delete(ls.all, id)
			ls.forget(l)
		}
	}
}

func (s *Server) lineRoutes(m *http.ServeMux) {
	const at = "/hooks/machines/{id}"
	m.HandleFunc("GET /hooks/machines", s.lineRoom)
	m.HandleFunc("POST "+at+"/hello", s.lineHello)
	m.HandleFunc("POST "+at+"/away", s.lineAway)
	m.HandleFunc("POST "+at+"/wait", s.lineWaits)
	m.HandleFunc("POST "+at+"/do", s.lineDoes)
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
	m.HandleFunc("POST "+at+"/pipe", s.linePipe)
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
func (s *Server) full(ctx context.Context, system string, private, there bool) (no notNow, err error) {
	room, err := s.room(ctx, true)
	if err != nil {
		return notNow{}, err
	}
	places := room.Linux
	if system == "macos" {
		places = room.MacOS
	}
	no.title = "GitHub"
	switch {
	case private && room.Minutes.Left < counts[system]:
		no.why, no.never = "this month's free minutes for private repositories are used up; they begin again on "+room.Minutes.Again.Format("2 January"), true
	case !there:
		no.why, no.now = places.Why, places.now()
	case len(places.Going) > places.Most:
		no.why = "as many as there may be at once are there"
	}
	return no, nil
}

// now is how it stands, for whoever waits.
func (p Places) now() string {
	says := fmt.Sprintf("%d of %d in use", len(p.Going), p.Most)
	switch p.Waits {
	case 0:
	case 1:
		says += ", and a CI job goes first"
	default:
		says += fmt.Sprintf(", and %d CI jobs go first", p.Waits)
	}
	return says
}

// lineRoom answers anybody: it says no more than whether to try.
//
// With `away` whoever asks can also be given a machine of another service (away.go), and is told of which.
func (s *Server) lineRoom(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	want := wanted{system: q.Get("system"), private: q.Get("private") == "true", on: "github"}
	if q.Get("away") == "true" {
		want.on, want.long = q.Get("on"), q.Get("long") == "true"
	}
	on, no, err := s.places(r.Context(), want)
	if err == nil && len(no) == 0 && s.ahead(want) { // whoever waits goes first
		no = []notNow{{title: "GitHub", why: s.before(want)}}
	}
	if err != nil {
		slog.Warn("whether there is room for a machine is not known", "error", err)
		plain(w, 503, "GitHub cannot be asked now")
		return
	}
	// (`never`: no waiting helps. An older dashboard has no such word, and nobody can wait in line there.)
	sent(w, map[string]any{"room": len(no) == 0, "why": whyNot(no), "on": on, "never": hopeless(no)})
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
	case repo == nil, c.Event != "workflow_dispatch", !s.watch.runsOurs(c.Workflow, "machine.yml"):
		plain(w, 403, "not a machine of standards in a repository that is watched")
		// Whoever waits for it hears that it came and was turned away, and does not take it for GitHub's having none.
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		if l := s.lines.get(id); l != nil && l.ended.IsZero() && l.repo == c.Repository && same(l.secret, strings.ToLower(said.Session)) {
			l.over("refused", "GitHub gave one, and the dashboard turned it away: "+c.Repository+"'s machine.yml calls another standards than the repositories it watches")
			s.lines.write(l)
			s.lineShows(l)
		}
		return
	case err != nil || len(secret) != sha256.Size || !lineID.MatchString(id) || counts[said.System] == 0:
		plain(w, 400, "its session is no fingerprint of a secret")
		return
	}
	full, err := s.full(r.Context(), said.System, private, true)
	if err != nil {
		slog.Warn("whether there is room for a machine is not known", "error", err)
	}
	key := random(32)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.tidy(now)
	if had := s.lines.get(id); had != nil && (had.run != c.Run || had.attempt >= said.Attempt) {
		plain(w, 409, "this machine is there already")
		return
	}
	if s.lines.going() >= linesAtOnce {
		plain(w, 503, "too many machines")
		return
	}
	l := s.lines.all[id]
	switch {
	case l == nil || l.stands.State != "asked":
		if l != nil {
			s.lines.forget(l)
		}
		l = &line{id: id, secret: strings.ToLower(said.Session), repo: c.Repository, system: said.System, run: c.Run, files: map[string]string{}, changed: make(chan struct{})}
		s.lines.all[id] = l
	case !same(l.secret, strings.ToLower(said.Session)) || l.repo != c.Repository || l.system != said.System:
		plain(w, 403, "not the machine that was asked for here")
		return
	}
	// (one the page asked for has its work already)
	l.key, l.attempt, l.stands, l.last, l.began = fingerprint(key), said.Attempt, Stands{State: "preparing"}, now, now
	l.told = s.lines.say
	defer func() { s.lines.write(l); s.lineShows(l) }()
	if full.why != "" {
		l.over("full", full.why)
		plain(w, 410, full.why)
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
		l := s.lines.get(r.PathValue("id"))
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
		if last := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]; l.mine && !agent && (last == "next" || last == "state") {
			plain(w, 400, "the Mac is given its work by /hooks/mac/next alone") // (which looks whether it may begin)
			return
		}
		h(w, r, l)
		s.lines.remember(l)
		s.lineShows(l)
	}
}

// lineShows tells the owner's page when something it shows of this machine is not as it was. It holds the lock.
func (s *Server) lineShows(l *line) {
	state, what, _ := l.does()
	ended := 0
	for _, x := range l.all {
		if x.came != nil {
			ended++
		}
	}
	s.mayTurn()
	if now := strings.Join([]string{state, what, l.branch, strconv.FormatBool(l.ended.IsZero()), l.hold.String(), strconv.Itoa(len(l.all)), strconv.Itoa(ended), strconv.Itoa(len(l.kept)), strconv.Itoa(len(l.pictures))}, "\n"); now != l.shown {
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
	l.matters = said.State != l.stands.State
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
			if !x.taken && x.came == nil {
				return x
			}
		}
		return nil
	}
	s.until(r, l, func() bool { return next() != nil || l.asleep || !l.ended.IsZero() })
	if l.asleep && l.ended.IsZero() { // it is about to be: what it is given now it might never read
		sent(w, map[string]any{"nap": true})
		return
	}
	if l.away == "" && !l.works() && l.ended.IsZero() && time.Since(l.last) > l.patience() && s.watch.waits(time.Now().UTC())[l.system] > 0 {
		l.over("full", "a pull request waits for a runner, and this machine had no work")
	}
	if !l.ended.IsZero() {
		l.matters = true
		plain(w, 410, "nobody needs this machine any more")
		return
	}
	// (the machine ends by itself after ten minutes without work: `stay` says that this is not yet that)
	x, stay := next(), l.held(time.Now())
	if x == nil {
		sent(w, map[string]any{"stay": stay})
		return
	}
	x.taken = true
	give := x.Work
	if x.From != "" {
		give.Run = l.onBranch(x)
	}
	l.matters = l.matters || !x.passes()
	if x.Do == "stop" { // it has no end of its own
		x.came = &Came{}
	}
	sent(w, map[string]any{"work": give, "stay": stay})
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
	if at < 0 || at > have && !x.gap {
		plain(w, 400, "something is missing before this")
		return
	}
	if at > have { // it was said to this program before it ended without a word: it is lost, and what comes now is not
		x.output, x.from, have = nil, at, at
	}
	x.gap = false
	if new := min(have-at, len(said)); new < len(said) {
		x.output = append(x.output, said[new:]...)
		if more := len(x.output) - outputKept; more > 0 {
			x.output, x.from = append([]byte{}, x.output[more:]...), x.from+more
		}
		x.unsaid = true
		l.tell()
	}
	if x.Serve == 0 { // (what a server prints is no work, as the server is none)
		l.last = time.Now()
	}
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
	l.matters = l.matters || !x.passes()
	if x.came == nil {
		l.last = time.Now()
		x.came, x.ended = &came, l.last
		if len(x.Keep) > 0 {
			l.all = append(l.all, &work{Work: Work{N: len(l.all) + 1, Do: "give", Paths: x.Keep, For: x.N}, left: l.last})
		}
		if x.For > 0 {
			s.lines.kept(l, x, came)
		}
		if x.Tell {
			s.lines.say(l, x)
		}
		if l.mine {
			s.mac.mu.Lock()
			s.mac.rings()
			s.mac.mu.Unlock()
			s.hub.tell("mac")
		}
		l.tell()
	}
	sent(w, map[string]bool{})
}

// lineStands: how the machine stands. With `wait`, once it stands otherwise than `was`.
func (s *Server) lineStands(w http.ResponseWriter, r *http.Request, l *line) {
	was := r.URL.Query().Get("was")
	now := func() string { return l.stands.State + " " + l.stands.Doing }
	l.asked(s)
	s.until(r, l, func() bool { return now() != was })
	l.asked(s)
	going, commands := []int{}, []int{}
	for _, x := range l.all {
		if l.mine && x.ofMac() && x.came != nil && x.Args[0] != "up" { // (what the last one said can be asked for again)
			commands = append(commands, x.N)
			continue
		}
		if x.came == nil {
			going = append(going, x.N)
			if (x.Do == "run" && !x.passes() || x.ofMac()) && x.Serve == 0 {
				commands = append(commands, x.N)
			}
		}
	}
	hinders, more := "", map[string]any{}
	if l.mine {
		s.mac.mu.Lock()
		// (what a session was told when it began may be days old: the owner has turned iPhone apps on since)
		more = map[string]any{"apps": s.mac.is.Says.Apps, "list": s.mac.is.Says.List}
		if hinders = "No Mac is connected any more"; s.mac.connected() {
			hinders = s.macWhy(macWork{l, &work{Work: Work{Do: "mac", Args: []string{"iphone", "on"}}}}, time.Now())
		}
		s.mac.mu.Unlock()
	}
	said := map[string]any{"hinders": hinders, "stands": l.stands, "is": now(), "repository": l.repo, "system": l.system, "run": l.run, "began": l.began, "on": l.away, "title": l.title(), "asleep": l.asleep, "going": going, "commands": commands, "place": s.placeOf(l)}
	maps.Copy(said, more)
	sent(w, said)
}

func (s *Server) lineEnd(w http.ResponseWriter, _ *http.Request, l *line) {
	l.matters = true
	if run, err := strconv.ParseInt(l.run, 10, 64); err == nil && l.wants != nil && l.stands.State == "asked" && l.run != l.wants.Run {
		go s.unhires(l.repo, run)
	}
	l.over("exit", "")
	sent(w, map[string]bool{})
}

func (s *Server) lineWork(w http.ResponseWriter, r *http.Request, l *line) {
	var x Work
	if !lettered(w, r, &x) {
		return
	}
	ok := map[string]bool{"run": x.Run != "", "take": x.Commit != "" && l.files["in"] != "", "give": len(x.Paths) > 0, "stop": x.Of > 0 && x.Of <= len(l.all), "hold": x.Hold >= 0 && !l.mine}
	if !l.ended.IsZero() {
		plain(w, 410, "the machine is gone: "+cmp.Or(l.stands.Says, l.stands.Why))
		return
	}
	if l.mine {
		ok["run"], ok["mac"] = false, x.Do == "mac"
	}
	if !ok[x.Do] {
		plain(w, 400, "nothing a machine does")
		return
	}
	if x.Do == "mac" {
		s.mac.mu.Lock()
		why := "no Mac is connected any more"
		if s.mac.connected() {
			why = s.mac.is.may(x.Args)
		}
		s.mac.mu.Unlock()
		if why != "" {
			plain(w, 422, why)
			return
		}
	}
	x.Front, x.Stays = time.Time{}, false
	for _, had := range l.all {
		if x.ID != "" && had.ID == x.ID {
			sent(w, map[string]int{"n": had.N})
			return
		}
	}
	if x.Do == "hold" {
		s.lineHold(w, l, time.Duration(x.Hold)*time.Second)
		return
	}
	if x.Do == "stop" && l.unasks(x.Of) {
		s.lines.write(l)
		s.lineShows(l)
		if l.mine {
			s.hub.tell("mac", "machines")
		}
		sent(w, map[string]int{"n": x.Of})
		return
	}
	x.For, x.From = 0, ""
	n := l.adds(x)
	if x.Branch != "" {
		l.branch = x.Branch
	}
	l.matters = l.matters || !l.all[n-1].passes()
	if l.mine {
		s.mac.mu.Lock()
		s.mac.rings()
		s.mac.mu.Unlock()
		s.hub.tell("mac")
	}
	sent(w, map[string]int{"n": n})
}

// unasks ends a command nobody has begun, and says whether it did: the machine knows nothing of it yet, and would have
// nothing to stop. It holds the lock.
func (l *line) unasks(n int) bool {
	x := l.all[n-1]
	if x.taken || x.came != nil {
		return false
	}
	x.stopped, x.came, x.ended = true, &Came{Code: 130, Says: "it was stopped before it began"}, time.Now()
	l.last = x.ended
	l.tell()
	return true
}

// adds leaves work for the machine; its number. It holds the lock.
func (l *line) adds(x Work) int {
	x.N, l.last = len(l.all)+1, time.Now()
	new := &work{Work: x, left: l.last}
	l.all = append(l.all, new)
	// (each request to a port of it is one: what they answered is not kept for as long as the machine is there, and
	// takes no place from what commands said)
	of := 0
	for _, old := range slices.Backward(l.all) {
		if old.passes() != new.passes() {
			continue
		}
		if of++; of > outputsKept && old.came != nil && (old.output != nil || old.Input != nil) {
			old.from, old.output, old.Input, old.unsaid = old.from+len(old.output), nil, nil, true
			if old.passes() {
				old.Run = ""
			}
		}
	}
	l.tell()
	return x.N
}

// packs says whether what a command was to keep is still on its way.
func (l *line) packs(x *work) bool {
	return len(x.Keep) > 0 && x.came != nil && slices.ContainsFunc(l.all[x.N:], func(g *work) bool { return g.For == x.N && g.came == nil })
}

// lineHold keeps the machine for whoever has it, or lets it go again. One at a time: a held one is a runner that CI
// does not get.
func (s *Server) lineHold(w http.ResponseWriter, l *line, long time.Duration) {
	now := time.Now()
	for _, x := range s.lines.all {
		if long > 0 && l.away == "" && x.away == "" && x != l && x.held(now) {
			plain(w, 409, "another machine is held, of "+x.repo+", and there is one at a time")
			return
		}
	}
	l.matters = true
	l.hold, l.last = min(long, longestHold), now
	l.tell()
	sent(w, map[string]int{"hold": int(l.hold.Seconds())})
}

// lineRead: what a piece of work printed from a place on, once there is more or it has ended.
func (s *Server) lineRead(w http.ResponseWriter, r *http.Request, l *line) {
	x := l.at(r)
	from, _ := strconv.Atoi(r.URL.Query().Get("from"))
	if x == nil {
		plain(w, 404, "no such work")
		return
	}
	x.asked = time.Now()
	place := func() (p *Place) {
		if l.mine && !x.taken && x.came == nil {
			s.mac.mu.Lock()
			p = s.macPlaceOf(l, x, time.Now())
			s.mac.mu.Unlock()
		}
		return p
	}
	if p := place(); p != nil && r.URL.Query().Get("place") != fmt.Sprint(p.Number, p.For) { // (whoever waits hears so at once)
		sent(w, map[string]any{"output": nil, "next": from, "lost": 0, "came": nil, "place": p, "is": fmt.Sprint(p.Number, p.For)})
		return
	}
	// (it has ended once what it was to keep is here: whoever hears of the end may end the machine)
	s.until(r, l, func() bool { return x.came != nil && !l.packs(x) || x.from+len(x.output) > from })
	x.asked = time.Now()
	lost := max(0, x.from-from)
	from = min(max(from, x.from), x.from+len(x.output))
	part := x.output[from-x.from:]
	part = part[:min(len(part), 1<<20)]
	came := x.came
	if l.packs(x) || from+len(part) < x.from+len(x.output) {
		came = nil // the rest of it first
	}
	sent(w, map[string]any{"output": part, "next": from + len(part), "lost": lost, "came": came, "place": place(), "begun": x.taken})
}

// lineFiles: a file on its way from one to the other. It lies here until the other has it, or the next takes its place.
func (s *Server) lineFiles(w http.ResponseWriter, r *http.Request) {
	s.lines.mu.Lock()
	l := s.lines.get(r.PathValue("id"))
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
		from := l.files[theirs]
		if n, _ := strconv.Atoi(r.URL.Query().Get("n")); n > 0 && theirs == "out" { // what one command made, though another has made more since
			from = ""
			for _, k := range l.kept {
				if k.Of == n && k.Name != "" {
					from = s.lines.at(k.Name)
				}
			}
		}
		f, err := os.Open(from)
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
	f, err := os.CreateTemp(s.lines.dir, l.id+"-file-")
	if err != nil {
		slog.Error("a file for a machine cannot be kept", "error", err)
		plain(w, 507, "there is no room for it here")
		return
	}
	_, err = io.Copy(f, http.MaxBytesReader(w, r.Body, largestFile))
	err = errors.Join(err, f.Close())
	var found scanned
	if err == nil && mine == "out" { // what an agent fetches to look at, the owner may look at too
		found = s.lines.looks(l.id, f.Name())
	}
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
	l.last = time.Now()
	s.lines.shows(l, found.pictures)
	n, _ := strconv.Atoi(r.URL.Query().Get("n"))
	if mine == "out" && n > 0 && n <= len(l.all) && l.all[n-1].For > 0 {
		s.lines.keep(l, l.all[n-1], f.Name(), found.files)
	} else if mine == "out" && n > 0 && n <= len(l.all) && l.all[n-1].ofMac() {
		names := l.all[n-1].Args
		s.lines.keep(l, &work{Work: Work{For: n, Paths: names[min(2, len(names)):min(3, len(names))]}}, f.Name(), found.files)
	} else {
		l.files[mine] = f.Name()
	}
	s.lines.remember(l)
	s.lineShows(l)
	sent(w, map[string]bool{})
}
