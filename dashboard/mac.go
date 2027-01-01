package main

import (
	"cmp"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"maps"
	"math"
	"net/http"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The owner's own Mac (docs/mac.md). A program there, the bridge (mac/bridge.py), calls this one and does what lies
// here for it. What a session may ask for is a list the bridge has itself: whatever is let through here by mistake is
// refused there. Each checkout that uses the Mac is a line (line.go) like that of a hired machine, `mine`, so its
// commands, what they print, its files and pictures are kept and shown as any other's are; what is different is that
// all of them are the same computer's, which gives a command out when there is room (`macWhy`).
//
// Nothing here can be asked for by a command that does not name the Mac, and one that does goes nowhere else.

const (
	macSilent    = 75 * time.Second // the bridge asks at least every 30
	macCode      = 10 * time.Minute
	macAtOnce    = 4 // commands, servers and what is done with an iPhone left out
	macSession   = 24 * time.Hour
	macWatched   = 6 * time.Second // after somebody looked at an iPhone's picture its pictures go on coming
	macPhones    = 3
	macPhonesMax = 12
	macDisk      = 20 // GB of its disk, unless its owner says otherwise
	macDiskLeast = 5  // (iOS, an iPhone and an app are about four)
	macDiskMost  = 1000
)

// Mac is what is kept of it, in mac.json.
type Mac struct {
	Name   string      `json:"name"`
	Key    string      `json:"key"` // the fingerprint: the key itself was made there and never leaves it
	Since  time.Time   `json:"since"`
	Set    MacSettings `json:"set"`
	Allow  []string    `json:"allow,omitempty"` // of the list, what came with a new version and the owner said yes to
	Paused time.Time   `json:"paused,omitzero"`
	Heard  time.Time   `json:"heard,omitzero"`
	Bye    bool        `json:"bye,omitempty"` // it said that it goes, so it does not only sleep
	Says   MacSays     `json:"says"`
	Quiet  time.Time   `json:"quiet,omitzero"` // since when it is not heard of
	Told   string      `json:"told,omitempty"` // the trouble the owner was told of
	Code   string      `json:"code,omitempty"` // of a line to paste that nobody used yet
	Until  time.Time   `json:"until,omitzero"`
	Log    []MacEvent  `json:"log,omitempty"` // the newest last
}

// MacEvent is something that happened to the Mac by no command: an iPhone went off, it slept, a new version came.
type MacEvent struct {
	At   time.Time `json:"at"`
	Text string    `json:"text"`
	Repo string    `json:"repo,omitempty"` // whose iPhone
}

const macEvents = 1000

// notes writes down what happened to it. It holds the Mac's lock.
func (m *Mac) notes(repo, text string) {
	now := time.Now().UTC()
	m.Log = append(m.Log, MacEvent{now, text, repo})
	m.Log = slices.DeleteFunc(m.Log[max(0, len(m.Log)-macEvents):], func(e MacEvent) bool { return now.Sub(e.At) > leftFor })
}

// notesNews compares what the Mac says of itself with what it said before.
func (m *Mac) notesNews(was, is MacSays, slept time.Duration, whose func(line string) string) {
	if slept > 0 {
		m.notes("", "Awake again, after "+longer(slept))
	}
	if was.Version != "" && is.Version != was.Version {
		m.notes("", "Updated itself to version "+is.Version)
	}
	if is.Trouble != was.Trouble {
		if is.Trouble != "" {
			m.notes("", "Does nothing: "+is.Trouble)
		} else {
			m.notes("", "Works again")
		}
	}
	if is.Full != was.Full {
		if is.Full {
			m.notes("", fmt.Sprintf("Its %d GB are full, so nothing new begins", m.Set.Disk))
		} else {
			m.notes("", "It has room again")
		}
	}
	on := func(in []MacPhone, line string) bool {
		return slices.ContainsFunc(in, func(p MacPhone) bool { return p.Line == line })
	}
	for _, p := range was.Phones {
		if repo := whose(p.Line); !on(is.Phones, p.Line) && repo != "" {
			m.notes(repo, "Its iPhone was turned off")
		}
	}
	for _, p := range is.Phones {
		if repo := whose(p.Line); !on(was.Phones, p.Line) && repo != "" {
			m.notes(repo, "Its iPhone is on")
		}
	}
}

// longer is a time as one says it, hours too.
func longer(d time.Duration) string {
	if d >= 2*time.Hour {
		return fmt.Sprintf("%d hours", int(d.Round(time.Hour).Hours()))
	}
	return spoken(d)
}

// MacSettings is what the owner chose for it.
type MacSettings struct {
	Phones  int      `json:"phones"`  // iPhones at once
	Battery bool     `json:"battery"` // it works on battery, too
	Off     []string `json:"off"`     // the repositories that may not use it
	Disk    int      `json:"disk"`    // GB of its disk that standards may take
}

// MacSays is what the Mac tells of itself with each question.
type MacSays struct {
	Version  string     `json:"version"`
	Chip     string     `json:"chip"`
	MacOS    string     `json:"macos"`
	Xcode    string     `json:"xcode"`
	IOS      string     `json:"ios"`
	Memory   float64    `json:"memory"` // GB
	Used     float64    `json:"used"`
	Load     float64    `json:"load"`           // of all its processors, in percent
	Free     float64    `json:"free"`           // of the disk, GB
	Ours     float64    `json:"ours"`           // of it what is standards', GB
	Full     bool       `json:"full,omitempty"` // that is over the limit, and nothing more can go
	Goes     []string   `json:"goes,omitempty"` // lines nobody uses, whose copies have to go for that
	Battery  int        `json:"battery"`        // percent; -1 where it has none
	Plugged  bool       `json:"plugged"`
	List     []string   `json:"list"`              // what may be asked for
	Wants    []string   `json:"wants,omitempty"`   // what a new version adds to that, and does not do yet
	Apps     bool       `json:"apps"`              // iPhone apps, whose switch is only there
	Trouble  string     `json:"trouble,omitempty"` // why it does nothing
	Do       string     `json:"do,omitempty"`      // what helps
	Tried    MacTried   `json:"tried"`
	Checks   []MacCheck `json:"checks"`
	Checking bool       `json:"checking,omitempty"`
	Phones   []MacPhone `json:"phones"`
}

// MacTried is how the lock held when the bridge last tried to break out of it.
type MacTried struct {
	At     time.Time `json:"at"`
	Ways   int       `json:"ways"`
	Worked []string  `json:"worked"`
}

// MacCheck is one thing a session needs, tried there.
type MacCheck struct {
	Name string `json:"name"`
	OK   bool   `json:"ok"`
	Says string `json:"says,omitempty"`
}

// MacPhone is a simulated iPhone that is on.
type MacPhone struct {
	Line  string    `json:"line"` // whose
	Name  string    `json:"name"`
	Shows string    `json:"shows"` // an address, or the app
	Since time.Time `json:"since"`
}

// theMac is it, and who waits for a word of it.
type theMac struct {
	mu      sync.Mutex
	is      *Mac
	changed chan struct{}
	shots   map[string]macShot
	looked  map[string]time.Time // when somebody looked at a line's iPhone
	word    string               // something for all of it to do: check, clean
	phoneOf map[string]bool      // lines whose iPhone is to be turned off
	saved   time.Time
}

type macShot struct {
	data []byte
	at   time.Time
}

func (s *Server) loadMac() error {
	s.mac.changed, s.mac.shots, s.mac.looked, s.mac.phoneOf = make(chan struct{}), map[string]macShot{}, map[string]time.Time{}, map[string]bool{}
	is := &Mac{}
	if err := s.store.load("mac.json", is); err != nil {
		return err
	}
	if is.Key != "" || is.Code != "" {
		is.Set.Disk = cmp.Or(is.Set.Disk, macDisk) // (one that was connected before there was a limit)
		s.mac.is = is
	}
	return nil
}

// connected says whether there is one. It holds the lock.
func (m *theMac) connected() bool { return m.is != nil && m.is.Key != "" }

func (m *theMac) rings() {
	close(m.changed)
	m.changed = make(chan struct{})
}

// keepMac writes it down. It holds the lock.
func (s *Server) keepMac() {
	s.mac.saved = time.Now()
	is := s.mac.is
	if is == nil {
		is = &Mac{}
	}
	if err := s.store.save("mac.json", is); err != nil {
		slog.Error("the Mac is not written down", "error", err)
	}
}

// silent says whether it is not heard of any more.
func (m *Mac) silent(now time.Time) bool { return m.Bye || now.Sub(m.Heard) > macSilent }

func (m *Mac) state(now time.Time, works int) (state string, since time.Time) {
	switch {
	case m.Bye:
		return "off", m.Heard
	case m.silent(now):
		return "asleep", m.Heard
	case m.Says.Trouble != "":
		return "broken", m.Heard
	case !m.Paused.IsZero():
		return "paused", m.Paused
	case works > 0:
		return "works", m.Heard
	}
	return "idle", m.Heard
}

// ---- What a command waits for ---------------------------------------------------------------------

// ofMac says whether a piece of work is one a person or an agent asked for.
func (x *work) ofMac() bool { return x.Do == "mac" }

func (x *work) needsPhone() bool {
	return x.ofMac() && len(x.Args) > 1 && x.Args[0] == "iphone" && x.Args[1] != "signal"
}

// macLines are those that use the Mac now. It holds the lines' lock.
func (ls *Lines) macLines() (out []*line) {
	for _, l := range ls.all {
		if l.mine && l.ended.IsZero() {
			out = append(out, l)
		}
	}
	slices.SortFunc(out, func(a, b *line) int { return cmp.Or(a.began.Compare(b.began), strings.Compare(a.id, b.id)) })
	return out
}

// macWork is a command, and whose.
type macWork struct {
	l *line
	x *work
}

// macWaits are the commands nobody has begun, the next one first: who the owner put to the front, then each
// repository in turn. Of one session its commands stay in their order. It holds the lines' lock.
func (ls *Lines) macWaits() []macWork {
	all := []macWork{}
	for _, l := range ls.macLines() {
		for _, x := range l.all {
			if x.ofMac() && !x.taken && x.came == nil {
				all = append(all, macWork{l, x})
			}
		}
	}
	slices.SortStableFunc(all, func(a, b macWork) int { return a.x.left.Compare(b.x.left) })
	had, turn := map[string]int{}, map[*work]int{}
	for _, w := range all {
		turn[w.x] = had[w.l.repo]
		had[w.l.repo]++
	}
	slices.SortStableFunc(all, func(a, b macWork) int {
		return cmp.Or(b.x.Front.Compare(a.x.Front), turn[a.x]-turn[b.x])
	})
	return all
}

// macWhy says why a command cannot begin now, or nothing. It holds both locks.
func (s *Server) macWhy(w macWork, now time.Time) string {
	m := s.mac.is
	switch state, _ := m.state(now, 0); {
	case state == "asleep":
		return "Your Mac sleeps"
	case state == "off":
		return "Your Mac is off"
	case state == "broken":
		return "Your Mac does nothing until it is mended: " + m.Says.Trouble
	case state == "paused":
		return "Your Mac was paused by its owner"
	case !m.Says.Plugged && m.Says.Battery >= 0 && !m.Set.Battery:
		return "Your Mac is on battery, and works only when it is plugged in"
	}
	if m.Says.Full && !(w.x.Serve == 0 && w.x.Args[0] == "get") {
		return fmt.Sprintf("Your Mac: the %d GB that standards may take there are full", m.Set.Disk)
	}
	on, works := map[string]bool{}, 0
	for _, p := range m.Says.Phones {
		on[p.Line] = true
	}
	for _, l := range s.lines.macLines() {
		for _, x := range l.all {
			switch {
			case !x.taken || x.came != nil:
			case x.needsPhone():
				on[l.id] = true
				if l == w.l && w.x.needsPhone() && x.Args[1] != "record" { // (a recording is of what the next ones do)
					return "The command before it is still at work on this iPhone"
				}
			case x.ofMac() && x.Serve == 0 && x.Args[0] != "up":
				works++
			}
		}
	}
	if w.x.needsPhone() && !on[w.l.id] && len(on) >= m.Set.Phones {
		return fmt.Sprintf("Your Mac: %d of %d iPhones are in use", len(on), m.Set.Phones)
	}
	if !w.x.needsPhone() && w.x.Serve == 0 && w.x.Args[0] != "up" && works >= macAtOnce {
		return fmt.Sprintf("Your Mac: %d commands are at work", works)
	}
	return ""
}

// macPlaces are the commands that wait for the Mac, as the owner and whoever waits see them. It holds both locks.
func (s *Server) macPlaces(now time.Time) []Place {
	out := []Place{}
	if !s.mac.connected() {
		return out
	}
	for _, w := range s.lines.macWaits() {
		why := s.macWhy(w, now)
		if why == "" {
			continue // (it is about to begin)
		}
		p := Place{ID: w.l.called() + "-" + strconv.Itoa(w.x.N), Repo: w.l.repo, Branch: w.l.branch, System: "macos", What: w.x.said(), Since: w.x.left, Number: len(out) + 1, For: []string{why}, Moved: !w.x.Front.IsZero()}
		p.Run, _ = strconv.ParseInt(w.l.run, 10, 64)
		out = append(out, p)
	}
	return out
}

func (x *work) said() string { return cmp.Or(x.Name, strings.Join(x.Args, " "), firstLine(x.Run)) }

func (s *Server) macPlaceOf(l *line, x *work, now time.Time) *Place {
	id := l.called() + "-" + strconv.Itoa(x.N)
	all := s.macPlaces(now)
	if i := slices.IndexFunc(all, func(p Place) bool { return p.ID == id }); i >= 0 {
		return &all[i]
	}
	return nil
}

// ---- A session ------------------------------------------------------------------------------------

// may says why something is not on the list, or nothing. The bridge has the last word.
func (m *Mac) may(args []string) string {
	if len(args) == 0 || len(args) > 40 || slices.ContainsFunc(args, func(a string) bool { return len(a) > 4000 || strings.ContainsRune(a, 0) }) {
		return "that is no command"
	}
	word := args[0]
	if word == "iphone" && len(args) > 1 {
		word += " " + args[1]
	}
	if slices.Contains(m.Says.Wants, word) {
		return fmt.Sprintf("`%s` came with a new version, and the Mac's owner has not said yes to it yet", word)
	}
	if !slices.Contains(m.Says.List, word) || strings.HasPrefix(word, "reach ") {
		return fmt.Sprintf("`%s` is not on the list of what may happen on the Mac", word)
	}
	if word == "iphone app" && !m.Says.Apps {
		return "iPhone apps are off on this Mac. Its owner turns them on there: `~/.standards-mac/mac iphone-apps on`"
	}
	return ""
}

// lineMac: a session wants to use the owner's Mac. It shows that it may write to the repository, as for any machine.
func (s *Server) lineMac(w http.ResponseWriter, r *http.Request) {
	var said asksFor
	if !lettered(w, r, &said) {
		return
	}
	id := r.PathValue("id")
	s.mac.mu.Lock()
	there := s.mac.connected()
	s.mac.mu.Unlock()
	if !there {
		// (whoever asked left a name in the repository, which goes away again)
		if repo, err := s.known(said.Repository); err == nil && lineID.MatchString(id) && aPrint.MatchString(strings.ToLower(said.Session)) && s.finding.may(10*time.Second) {
			go s.unnames(repo.Name, id, strings.ToLower(said.Session))
		}
		plain(w, 409, "no Mac is connected to this dashboard. Its owner does that under Settings, Your Mac")
		return
	}
	repo, had, ok := s.may(w, r, id, &said)
	if !ok {
		return
	}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	if !s.mac.connected() {
		plain(w, 409, "no Mac is connected any more")
		return
	}
	if had == nil {
		defer func() { go s.unnames(repo.Name, id, said.Session) }()
		if slices.Contains(s.mac.is.Set.Off, repo.Name) {
			plain(w, 409, repo.Name+" may not use the Mac: its owner took it out of the list (Settings, Your Mac)")
			return
		}
		l := s.lines.new(id, said.Session, repo.Name, "macos", said.Branch)
		l.mine, l.key, l.stands, l.ready, l.attempt = true, s.mac.is.Key, Stands{State: "ready"}, time.Now(), 1
		s.lines.write(l)
		s.mac.rings()
	}
	sent(w, map[string]any{"name": s.mac.is.Name, "list": s.mac.is.Says.List, "apps": s.mac.is.Says.Apps})
}

// tidyMac ends the sessions nobody uses, and lets go of commands nobody waits for any more. It holds the lines' lock.
func (ls *Lines) tidyMac(l *line, now time.Time) {
	for _, x := range l.all {
		if x.ofMac() && !x.taken && x.came == nil && !x.Stays && now.Sub(x.asked) > placeKept && now.Sub(x.left) > placeKept {
			x.came, x.ended = &Came{Code: 3, Says: "nobody asked for it for ten minutes"}, now
			ls.write(l)
			l.tell()
		}
	}
	if !l.works() && now.Sub(l.last) > macSession {
		l.over("idle", "a day without a command")
		ls.write(l)
	}
}

// ---- The bridge's side ----------------------------------------------------------------------------

func (s *Server) macRoutes(m *http.ServeMux) {
	m.HandleFunc("GET /hooks/mac/{code}", s.macLine)
	m.HandleFunc("GET /hooks/mac", s.macLine)
	m.HandleFunc("POST /hooks/mac/hello", s.macHello)
	m.HandleFunc("POST /hooks/mac/next", s.macNext)
	m.HandleFunc("POST /hooks/mac/says", s.macTells)
	m.HandleFunc("POST /hooks/mac/bye", s.macBye)
	m.HandleFunc("PUT /hooks/mac/picture/{id}", s.macPicture)
	m.HandleFunc("POST /hooks/machines/{id}/mac", s.lineMac)
}

var aCode = regexp.MustCompile(`^[A-Z0-9]{4}-[A-Z0-9]{4}$`)

// macLine is what the owner pastes into the Mac's Terminal: a few lines that fetch the bridge from standards' own
// repository, and not from here, and start it with the code.
func (s *Server) macLine(w http.ResponseWriter, r *http.Request) {
	code := r.PathValue("code")
	if code != "" {
		s.mac.mu.Lock()
		good := aCode.MatchString(code) && s.mac.is != nil && same(s.mac.is.Code, fingerprint(code)) && time.Now().Before(s.mac.is.Until)
		s.mac.mu.Unlock()
		if !good {
			w.Header().Set("Content-Type", "text/plain; charset=utf-8")
			_, _ = io.WriteString(w, "echo 'This line was used already, or ten minutes are over. The dashboard gives a new one: Settings, Your Mac.' >&2\nexit 1\n")
			return
		}
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = fmt.Fprintf(w, macScript, quoted(s.address), quoted(code), quoted(cmp.Or(s.watch.whose(), "prabhask5/standards")))
}

const macScript = `set -eu
address=%s code=%s from=%s
[ "$(uname -s)" = Darwin ] || { echo "This is for a Mac." >&2; exit 1; }
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Xcode is not on this Mac. It is in the App Store: install it, open it once, and paste this line again (it is good for ten minutes; the dashboard gives a new one)." >&2
  exit 1
fi
d="$HOME/.standards-mac"
if [ "${1:-}" = remove ]; then
  [ -f "$d/bridge.py" ] || { echo "Nothing of standards is on this Mac."; exit 0; }
  exec /usr/bin/python3 "$d/bridge.py" remove </dev/tty
fi
[ -n "$code" ] || { echo "The dashboard gives the line that connects this Mac: Settings, Your Mac." >&2; exit 1; }
t="$(mktemp -d)"
trap 'rm -rf "$t"' EXIT
at="${STANDARDS_MAC_FROM:-https://raw.githubusercontent.com/$from/v2/mac}"
for f in bridge.py lock.c; do curl -fsSL --retry 3 "$at/$f" -o "$t/$f" || { echo "GitHub did not give $f. Try the same line again." >&2; exit 1; }; done
/usr/bin/python3 "$t/bridge.py" connect --address "$address" --code "$code" --from "$from" </dev/tty
`

// macHello: the bridge was started with the code, and says what its key's fingerprint is.
func (s *Server) macHello(w http.ResponseWriter, r *http.Request) {
	var said struct {
		Code, Key, Name string
	}
	if !lettered(w, r, &said) {
		return
	}
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	is := s.mac.is
	if is == nil || is.Code == "" || !same(is.Code, fingerprint(said.Code)) || time.Now().After(is.Until) {
		plain(w, 403, "this line was used already, or ten minutes are over")
		return
	}
	if !aPrint.MatchString(said.Key) {
		plain(w, 400, "its key is no fingerprint")
		return
	}
	s.macEnds("another connection took its place")
	set := is.Set
	if set.Phones == 0 {
		set.Phones = macPhones
	}
	set.Disk = cmp.Or(set.Disk, macDisk)
	now := time.Now().UTC()
	s.mac.is = &Mac{Name: short60(said.Name), Key: said.Key, Since: now, Heard: now, Set: set}
	s.keepMac()
	s.mac.rings()
	s.done(r, "connect a Mac", s.mac.is.Name, nil)
	s.hub.tell("mac")
	sent(w, map[string]string{"address": s.address})
}

func short60(text string) string {
	if r := []rune(strings.TrimSpace(text)); len(r) > 60 {
		return string(r[:60])
	}
	return cmp.Or(strings.TrimSpace(text), "A Mac")
}

// isMac lets in whoever has the Mac's key. Without the lock.
func (s *Server) isMac(w http.ResponseWriter, r *http.Request) bool {
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	if s.mac.connected() && same(s.mac.is.Key, fingerprint(bearer(r))) {
		return true
	}
	plain(w, 410, "this Mac is not connected any more")
	return false
}

// macGiven is what the bridge is answered.
type macGiven struct {
	Work     []macPiece  `json:"work"`
	Set      MacSettings `json:"set"`
	Paused   bool        `json:"paused"`
	Allow    []string    `json:"allow"`
	Sessions []string    `json:"sessions"` // whose folders and iPhones stay
	Watch    []string    `json:"watch"`    // whose iPhone somebody looks at
	PhoneOff []string    `json:"phone_off"`
	Do       string      `json:"do,omitempty"`
	Pipes    []string    `json:"pipes"` // sessions with something for a port (pipe.go)
}

type macPiece struct {
	Line   string `json:"line"`
	Repo   string `json:"repo"`
	Branch string `json:"branch"`
	Work   Work   `json:"work"`
}

// macNext gives the Mac what it is to do now. It waits for something new as long as whoever asks says.
func (s *Server) macNext(w http.ResponseWriter, r *http.Request) {
	if !s.isMac(w, r) {
		return
	}
	var says MacSays
	if !lettered(w, r, &says) {
		return
	}
	first := r.URL.Query().Get("was")
	secs, _ := strconv.Atoi(r.URL.Query().Get("wait"))
	end := time.NewTimer(min(time.Duration(secs)*time.Second, waitsAtMost))
	defer end.Stop()
	s.macSaid(says)
	for {
		s.lines.mu.Lock()
		s.mac.mu.Lock()
		if !s.mac.connected() {
			s.mac.mu.Unlock()
			s.lines.mu.Unlock()
			plain(w, 410, "this Mac is not connected any more")
			return
		}
		s.mac.is.Heard, s.mac.is.Bye = time.Now().UTC(), false
		given := s.macGives(time.Now())
		is := fingerprint(fmt.Sprint(given.Set, given.Paused, given.Allow, given.Sessions, given.Watch))[:12]
		changed := s.mac.changed
		something := len(given.Work) > 0 || len(given.PhoneOff) > 0 || given.Do != "" || len(given.Pipes) > 0 || is != first
		s.mac.mu.Unlock()
		s.lines.mu.Unlock()
		over := false
		if !something {
			select {
			case <-changed:
				continue
			case <-end.C:
				over = true
			case <-r.Context().Done():
				return
			}
		}
		if something || over {
			sent(w, map[string]any{"given": given, "is": is})
			return
		}
	}
}

// macGives takes out of the line what can begin. It holds both locks.
func (s *Server) macGives(now time.Time) macGiven {
	out := macGiven{Work: []macPiece{}, Set: s.mac.is.Set, Paused: !s.mac.is.Paused.IsZero(), Allow: append([]string{}, s.mac.is.Allow...), Sessions: []string{}, Watch: []string{}, PhoneOff: []string{}, Do: s.mac.word, Pipes: []string{}}
	s.mac.word = ""
	give := func(l *line, x *work) {
		x.taken = true
		if x.Do == "stop" {
			x.came = &Came{}
		}
		out.Work = append(out.Work, macPiece{l.id, l.repo, l.branch, x.Work})
		s.lines.write(l)
		s.lineShows(l)
	}
	for _, l := range s.lines.macLines() {
		out.Sessions = append(out.Sessions, l.id)
		if s.lines.pipes.waits(l.id) {
			out.Pipes = append(out.Pipes, l.id)
		}
		if now.Sub(s.mac.looked[l.id]) < macWatched {
			out.Watch = append(out.Watch, l.id)
		}
		if s.mac.phoneOf[l.id] {
			out.PhoneOff = append(out.PhoneOff, l.id)
			delete(s.mac.phoneOf, l.id)
		}
		for _, x := range l.all { // (an end, or files, waits for nothing)
			if !x.taken && x.came == nil && !x.ofMac() {
				give(l, x)
			}
		}
	}
	for again := true; again; {
		again = false
		for _, w := range s.lines.macWaits() {
			if s.macWhy(w, now) == "" {
				give(w.l, w.x)
				again = true
				break
			}
		}
	}
	return out
}

// macTells is the same without a question: what has just changed there.
func (s *Server) macTells(w http.ResponseWriter, r *http.Request) {
	var says MacSays
	if !s.isMac(w, r) || !lettered(w, r, &says) {
		return
	}
	s.macSaid(says)
	s.mac.mu.Lock()
	s.mac.is.Heard = time.Now().UTC()
	s.mac.rings() // (what waited for room may have it now)
	s.mac.mu.Unlock()
	sent(w, map[string]bool{})
}

// macSaid keeps what the Mac tells of itself, and tells the owner of what needs him.
func (s *Server) macSaid(says MacSays) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	if !s.mac.connected() {
		return
	}
	m, was := s.mac.is, s.mac.is.Says
	says.Checks, says.Phones = says.Checks[:min(len(says.Checks), 20)], says.Phones[:min(len(says.Phones), macPhonesMax)]
	woke, slept := m.silent(time.Now()), time.Duration(0)
	if woke && !m.Heard.IsZero() {
		slept = time.Since(m.Heard)
	}
	m.Says = says
	had := len(m.Log)
	for _, id := range says.Goes { // (the Mac takes its copy away once it hears that the session is over)
		if l := s.lines.all[id]; l != nil && l.mine && l.ended.IsZero() && !slices.ContainsFunc(l.all, func(x *work) bool { return x.came == nil }) {
			m.notes(l.repo, "Its copy went, to make room")
			l.over("idle", fmt.Sprintf("the Mac made room: standards may take %d GB there. The next command sends the checkout again", m.Set.Disk))
			s.lines.write(l)
		}
	}
	m.notesNews(was, says, slept, func(id string) string {
		if l := s.lines.all[id]; l != nil {
			return l.repo
		}
		return ""
	})
	round := func(x MacSays) string { // (a moment's load is no news)
		x.Load, x.Used, x.Free = math.Round(x.Load/10), math.Round(x.Used), math.Round(x.Free/5)
		text, _ := json.Marshal(x)
		return string(text)
	}
	if news := round(was) != round(says) || len(m.Log) != had; news || woke {
		s.hub.tell("mac")
		if news {
			s.keepMac()
		}
	} else if time.Since(s.mac.saved) > time.Minute {
		s.keepMac()
	}
	n, about := macNotice(says), ""
	if n != nil {
		if about = n.Title + n.Text; about != m.Told {
			go s.notify.say("mac "+about, *n)
		}
	}
	if about != m.Told {
		m.Told = about
		s.keepMac()
	}
}

// macNotice is what the owner has to hear of: that it does nothing, or that a new version wants more. That it sleeps
// is no news.
func macNotice(says MacSays) *Notice {
	n := Notice{Kind: "needs", What: "mac", Mood: "bad", Title: "Your Mac does nothing", Link: "/machines/mac", Thing: "mac"}
	switch {
	case says.Trouble != "":
		n.Text = sentence(says.Trouble)
	case len(says.Wants) > 0:
		n.Mood, n.Title, n.Text = "caution", "A new version may do more on your Mac", "It waits for your yes. Until then it does what the one before did."
	default:
		return nil
	}
	return &n
}

func (s *Server) macBye(w http.ResponseWriter, r *http.Request) {
	if !s.isMac(w, r) {
		return
	}
	s.mac.mu.Lock()
	if r.URL.Query().Get("gone") != "" { // standards was taken off it
		s.drops()
		s.mac.mu.Unlock()
		sent(w, map[string]bool{})
		return
	}
	s.mac.is.Heard, s.mac.is.Bye, s.mac.is.Says.Phones = time.Now().UTC(), true, nil
	s.keepMac()
	s.mac.mu.Unlock()
	s.lines.mu.Lock() // what ran there has ended with it, and what waits waits on
	for _, l := range s.lines.macLines() {
		for _, x := range l.all {
			if x.taken && x.came == nil {
				x.came, x.ended = &Came{Code: -1, Says: "the Mac was turned off"}, time.Now()
			}
		}
		l.tell()
		s.lines.write(l)
	}
	s.lines.mu.Unlock()
	s.hub.tell("mac")
	sent(w, map[string]bool{})
}

// macPicture is how a session's iPhone looks now. It is shown and not kept.
func (s *Server) macPicture(w http.ResponseWriter, r *http.Request) {
	if !s.isMac(w, r) {
		return
	}
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 3<<20))
	if err != nil {
		plain(w, 413, "that is no picture")
		return
	}
	s.mac.mu.Lock()
	id := r.PathValue("id")
	s.mac.shots[id] = macShot{data, time.Now()}
	for old, x := range s.mac.shots {
		if time.Since(x.at) > time.Hour {
			delete(s.mac.shots, old)
		}
	}
	watched := time.Since(s.mac.looked[id]) < macWatched
	s.mac.mu.Unlock()
	sent(w, map[string]bool{"more": watched})
}

// macEnds ends every session on it. It holds the Mac's lock, and takes the lines'.
func (s *Server) macEnds(why string) {
	go func() {
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		for _, l := range s.lines.macLines() {
			l.over("stopped", why)
			s.lines.write(l)
		}
		s.hub.tell("machines", "mac")
	}()
}

// ---- The owner's side -----------------------------------------------------------------------------

// MacPage is the Mac as the owner sees it.
type MacPage struct {
	Connected bool            `json:"connected"`
	Name      string          `json:"name,omitempty"`
	Since     time.Time       `json:"since,omitzero"` // connected
	State     string          `json:"state" one:"none,idle,works,paused,asleep,off,broken"`
	When      time.Time       `json:"when,omitzero"` // since when it is so, where that says something
	Set       MacSettings     `json:"set"`
	Says      MacSays         `json:"says"`
	Phones    []MacPhoneShown `json:"phones"`
	Works     []MacCommand    `json:"works"`
	Line      []Place         `json:"line"`
	Past      []MacCommand    `json:"past"` // of the last seven days, the newest first
	Week      []MacWeek       `json:"week"`
	Asked     time.Time       `json:"asked,omitzero"` // a line to paste is good until then
	Repos     []string        `json:"repos"`
	Suggested int             `json:"suggested"` // iPhones at once, from its memory
}

// MacPhoneShown is an iPhone that is on, and whose.
type MacPhoneShown struct {
	Repo  string    `json:"repo"`
	Run   int64     `json:"run"` // the session's page
	Name  string    `json:"name"`
	Shows string    `json:"shows"`
	Since time.Time `json:"since"`
}

// MacCommand is a command of the Mac's, and whose.
type MacCommand struct {
	Command
	Repo   string `json:"repo"`
	Branch string `json:"branch,omitempty"`
	Run    int64  `json:"session"`
}

// MacWeek is what a repository had of it in seven days.
type MacWeek struct {
	Repo     string  `json:"repo"`
	Commands int     `json:"commands"`
	Seconds  float64 `json:"seconds"`
	Part     float64 `json:"part"` // of all the time that was used
}

func suggested(memory float64) int {
	return max(1, min(macPhonesMax, int((memory-12)/4))) // (what is left beside the owner's own work, at 4 GB an iPhone)
}

func (s *Server) macIs(http.ResponseWriter, *http.Request) (MacPage, error) { return s.macPage(), nil }

func (s *Server) macPage() MacPage {
	now := time.Now()
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.tidy(now)
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	out := MacPage{State: "none", Phones: []MacPhoneShown{}, Works: []MacCommand{}, Line: []Place{}, Past: []MacCommand{}, Week: []MacWeek{}, Repos: s.repoNames()}
	out.Set.Off = []string{}
	m := s.mac.is
	if m != nil && m.Code != "" && now.Before(m.Until) {
		out.Asked = m.Until
	}
	if !s.mac.connected() {
		return out
	}
	out.Connected, out.Name, out.Since, out.Set, out.Says, out.Suggested = true, m.Name, m.Since, m.Set, m.Says, suggested(m.Says.Memory)
	out.Set.Off = append([]string{}, m.Set.Off...)
	out.Says.Checks, out.Says.List, out.Says.Tried.Worked = append([]MacCheck{}, m.Says.Checks...), append([]string{}, m.Says.List...), append([]string{}, m.Says.Tried.Worked...)
	out.Says.Phones = []MacPhone{}
	by := map[string]*line{}
	week := map[string]*MacWeek{}
	for _, l := range s.lines.all {
		if !l.mine {
			continue
		}
		by[l.id] = l
		run, _ := strconv.ParseInt(l.run, 10, 64)
		for _, x := range l.all {
			if !x.ofMac() || !x.taken || now.Sub(x.left) > 7*24*time.Hour {
				continue
			}
			c := MacCommand{x.shown(l), l.repo, l.branch, run}
			if x.came == nil {
				out.Works = append(out.Works, c)
				c.Seconds = now.Sub(x.left).Seconds()
			} else {
				out.Past = append(out.Past, c)
			}
			w := week[l.repo]
			if w == nil {
				w = &MacWeek{Repo: l.repo}
				week[l.repo] = w
			}
			w.Commands++
			w.Seconds += c.Seconds
		}
	}
	newest := func(a, b MacCommand) int { return b.Began.Compare(a.Began) }
	slices.SortFunc(out.Works, newest)
	slices.SortFunc(out.Past, newest)
	out.Past = out.Past[:min(len(out.Past), 200)]
	all := 0.0
	for _, w := range week {
		all += w.Seconds
	}
	for _, w := range week {
		if all > 0 {
			w.Part = w.Seconds / all
		}
		out.Week = append(out.Week, *w)
	}
	slices.SortFunc(out.Week, func(a, b MacWeek) int {
		return cmp.Or(cmp.Compare(b.Seconds, a.Seconds), strings.Compare(a.Repo, b.Repo))
	})
	if !m.silent(now) {
		for _, p := range m.Says.Phones {
			if l := by[p.Line]; l != nil {
				run, _ := strconv.ParseInt(l.run, 10, 64)
				out.Phones = append(out.Phones, MacPhoneShown{l.repo, run, p.Name, p.Shows, p.Since})
			}
		}
	}
	out.Line = s.macPlaces(now)
	out.State, out.When = m.state(now, len(out.Works))
	return out
}

// MacLogged is one line of what happened on the Mac: a command, somebody who waits, or an event of its own.
type MacLogged struct {
	At      time.Time   `json:"at"`
	Command *MacCommand `json:"command,omitempty"`
	Waits   *Place      `json:"waits,omitempty"`
	Event   *MacEvent   `json:"event,omitempty"`
}

// MacLog is a page of all that happened there in seven days: on the first one what runs, then who waits, then the
// newest.
type MacLog struct {
	Page    int         `json:"page"`
	Pages   int         `json:"pages"`
	Next    int         `json:"next,omitempty"` // `from` of the page after it, where there is one
	Entries []MacLogged `json:"entries"`
	Repos   []string    `json:"repos"` // that are in it
	Until   time.Time   `json:"until"` // `until` of the pages after it
}

// macLog answers with one page. With `until` nothing that came or ended later is in it, so that a page stands still
// while more happens. The first page says it: a browser's clock is not this one.
func (s *Server) macLog(_ http.ResponseWriter, r *http.Request) (MacLog, error) {
	q, most, now := r.URL.Query(), 10, time.Now()
	if n, err := strconv.Atoi(q.Get("most")); err == nil {
		most = min(max(n, 1), 200)
	}
	from, _ := strconv.Atoi(q.Get("from"))
	until, err := time.Parse(time.RFC3339Nano, q.Get("until"))
	if err != nil {
		until = now
	}
	repo, repos := q.Get("repo"), map[string]bool{}
	first, past := []MacLogged{}, []MacLogged{}
	its := func(of string) bool {
		if of != "" {
			repos[of] = true
		}
		return repo == "" || of == repo
	}
	s.lines.mu.Lock()
	s.lines.tidy(now)
	s.mac.mu.Lock()
	for _, l := range s.lines.all {
		if !l.mine {
			continue
		}
		run, _ := strconv.ParseInt(l.run, 10, 64)
		for _, x := range l.all {
			if !x.ofMac() || x.came == nil && !x.taken || now.Sub(x.left) > leftFor || !its(l.repo) {
				continue
			}
			one := MacLogged{At: x.left, Command: &MacCommand{x.shown(l), l.repo, l.branch, run}}
			if x.came == nil {
				first = append(first, one)
			} else if !x.ended.After(until) {
				past = append(past, one)
			}
		}
	}
	byTime := func(a, b MacLogged) int { return b.At.Compare(a.At) }
	slices.SortStableFunc(first, byTime)
	if s.mac.connected() {
		for _, p := range s.macPlaces(now) {
			if its(p.Repo) {
				first = append(first, MacLogged{At: p.Since, Waits: &p})
			}
		}
		for _, e := range s.mac.is.Log {
			if now.Sub(e.At) <= leftFor && its(e.Repo) && !e.At.After(until) {
				past = append(past, MacLogged{At: e.At, Event: &e})
			}
		}
	}
	s.mac.mu.Unlock()
	s.lines.mu.Unlock()
	slices.SortStableFunc(past, byTime)
	// (what runs and who waits come and go: they take room on the first page alone, and move no other)
	from = min(max(from, 0), len(past))
	out := MacLog{Page: 1, Until: until, Entries: first, Repos: slices.AppendSeq([]string{}, slices.Values(slices.Sorted(maps.Keys(repos))))}
	room := max(most-len(first), 1)
	if from > 0 {
		out.Page, out.Entries, room = 1+(from+most-1)/most, []MacLogged{}, most
	}
	to := min(from+room, len(past))
	out.Entries = append(out.Entries, past[from:to]...)
	out.Pages = out.Page + (len(past)-to+most-1)/most
	if to < len(past) {
		out.Next = to
	}
	return out, nil
}

func (s *Server) repoNames() []string {
	out := []string{}
	for _, r := range s.repoList() {
		if r.Pipeline != "none" {
			out = append(out, r.Name)
		}
	}
	return out
}

// MacLine is what connects a Mac, once.
type MacLine struct {
	Line  string    `json:"line"`
	Until time.Time `json:"until"`
}

func (s *Server) macConnect(_ http.ResponseWriter, r *http.Request) (MacLine, error) {
	const letters = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
	raw := random(32)
	code := make([]byte, 0, 9)
	for i, b := range []byte(fingerprint(raw))[:16] {
		if i%2 == 1 {
			continue
		}
		if len(code) == 4 {
			code = append(code, '-')
		}
		code = append(code, letters[(int(b)*31+int(fingerprint(raw)[i+1])*7+int(raw[i]))%len(letters)])
	}
	s.mac.mu.Lock()
	defer s.mac.mu.Unlock()
	if s.mac.is == nil {
		s.mac.is = &Mac{}
	}
	s.mac.is.Code, s.mac.is.Until = fingerprint(string(code)), time.Now().UTC().Add(macCode)
	s.keepMac()
	s.done(r, "make a line that connects a Mac", "good for ten minutes", nil)
	s.hub.tell("mac")
	return MacLine{"curl -fsSL " + s.address + "/hooks/mac/" + string(code) + " | sh", s.mac.is.Until}, nil
}

func (s *Server) macSet(_ http.ResponseWriter, r *http.Request) (MacPage, error) {
	var in MacSettings
	if err := json.NewDecoder(http.MaxBytesReader(nil, r.Body, 64<<10)).Decode(&in); err != nil || in.Phones < 1 || in.Phones > macPhonesMax {
		return MacPage{}, say{status: 400, text: fmt.Sprintf("One to %d iPhones at once.", macPhonesMax)}
	}
	if in.Disk != 0 && (in.Disk < macDiskLeast || in.Disk > macDiskMost) {
		return MacPage{}, say{status: 400, text: fmt.Sprintf("%d to %d GB of its disk.", macDiskLeast, macDiskMost)}
	}
	for _, name := range in.Off {
		if _, err := s.known(name); err != nil {
			return MacPage{}, say{status: 400, text: name + " is no repository of yours."}
		}
	}
	s.lines.mu.Lock()
	s.mac.mu.Lock()
	if !s.mac.connected() {
		s.mac.mu.Unlock()
		s.lines.mu.Unlock()
		return MacPage{}, errNoMac
	}
	in.Off = append([]string{}, in.Off...)
	in.Disk = cmp.Or(in.Disk, s.mac.is.Set.Disk) // (an app that knows of no limit changes none)
	s.mac.is.Set = in
	for _, l := range s.lines.macLines() {
		if slices.Contains(in.Off, l.repo) {
			l.over("stopped", "the owner took "+l.repo+" out of the list")
			s.lines.write(l)
		}
	}
	s.keepMac()
	s.mac.rings()
	s.mac.mu.Unlock()
	s.lines.mu.Unlock()
	s.done(r, "change what the Mac may be used for", fmt.Sprintf("%d iPhones, %d GB, on battery %t, %d repositories out", in.Phones, in.Disk, in.Battery, len(in.Off)), nil)
	s.hub.tell("mac")
	return s.macPage(), nil
}

var errNoMac = say{status: 409, text: "No Mac is connected."}

// MacDo is what goes with a button.
type MacDo struct {
	Now bool `json:"now,omitempty"` // with pause: what runs ends, too
}

var macDoes = map[string]string{"pause": "pause the Mac", "resume": "let the Mac go on", "stop": "stop everything on the Mac", "check": "check the Mac", "clean": "clean the Mac up"}

func (s *Server) macAct(_ http.ResponseWriter, r *http.Request) (MacPage, error) {
	action := r.PathValue("action")
	var in MacDo
	_ = json.NewDecoder(http.MaxBytesReader(nil, r.Body, 1<<10)).Decode(&in)
	s.lines.mu.Lock()
	s.mac.mu.Lock()
	if !s.mac.connected() {
		s.mac.mu.Unlock()
		s.lines.mu.Unlock()
		return MacPage{}, errNoMac
	}
	switch action {
	case "pause":
		if s.mac.is.Paused.IsZero() {
			s.mac.is.Paused = time.Now().UTC()
			s.mac.is.notes("", "Paused")
		}
	case "resume":
		if !s.mac.is.Paused.IsZero() {
			s.mac.is.notes("", "Went on after the pause")
		}
		s.mac.is.Paused = time.Time{}
	case "check", "clean":
		s.mac.word = action
	}
	if action == "stop" {
		s.mac.is.notes("", "Everything was stopped")
	}
	if action == "stop" || action == "pause" && in.Now {
		for _, l := range s.lines.macLines() {
			for _, x := range slices.Clone(l.all) {
				if x.ofMac() && x.taken && x.came == nil && !x.stopped {
					x.stopped = true
					l.adds(Work{Do: "stop", Of: x.N})
				}
			}
			s.lines.write(l)
		}
	}
	s.keepMac()
	s.mac.rings()
	s.mac.mu.Unlock()
	s.lines.mu.Unlock()
	s.done(r, macDoes[action], "", nil)
	s.hub.tell("mac")
	return s.macPage(), nil
}

// macAllow is the owner's yes to what a new version of the bridge adds to its list.
func (s *Server) macAllow(_ http.ResponseWriter, r *http.Request) (MacPage, error) {
	s.mac.mu.Lock()
	if !s.mac.connected() || len(s.mac.is.Says.Wants) == 0 {
		s.mac.mu.Unlock()
		return MacPage{}, say{status: 409, text: "Nothing waits for your yes."}
	}
	new := s.mac.is.Says.Wants
	for _, w := range new {
		if !slices.Contains(s.mac.is.Allow, w) {
			s.mac.is.Allow = append(s.mac.is.Allow, w)
		}
	}
	s.mac.is.Says.Wants = nil
	s.keepMac()
	s.mac.rings()
	s.mac.mu.Unlock()
	s.done(r, "allow more on the Mac", strings.Join(new, ", "), nil)
	s.hub.tell("mac")
	return s.macPage(), nil
}

func (s *Server) macDrop(_ http.ResponseWriter, r *http.Request) (MacPage, error) {
	s.mac.mu.Lock()
	if !s.mac.connected() {
		s.mac.mu.Unlock()
		return MacPage{}, errNoMac
	}
	name := s.mac.is.Name
	s.drops()
	s.mac.mu.Unlock()
	s.done(r, "disconnect the Mac", name, nil)
	return s.macPage(), nil
}

// drops lets go of it. It holds the Mac's lock.
func (s *Server) drops() {
	s.mac.is = &Mac{Set: s.mac.is.Set}
	s.macEnds("the owner disconnected the Mac")
	s.keepMac()
	s.mac.rings()
	s.hub.tell("mac")
}

// macPhoneOff turns a session's iPhone off. The next command that needs one turns it on again.
func (s *Server) macPhoneOff(_ http.ResponseWriter, r *http.Request) (MacPage, error) {
	s.lines.mu.Lock()
	l := s.lines.theLine(repoOf(r), r.PathValue("run"))
	if l == nil || !l.mine || !l.ended.IsZero() {
		s.lines.mu.Unlock()
		return MacPage{}, errNotThere
	}
	s.mac.mu.Lock()
	s.mac.phoneOf[l.id] = true
	if s.mac.is != nil {
		if slices.ContainsFunc(s.mac.is.Says.Phones, func(p MacPhone) bool { return p.Line == l.id }) {
			s.mac.is.notes(l.repo, "Its iPhone was turned off, by you")
		}
		s.mac.is.Says.Phones = slices.DeleteFunc(slices.Clone(s.mac.is.Says.Phones), func(p MacPhone) bool { return p.Line == l.id })
	}
	s.mac.rings()
	s.mac.mu.Unlock()
	s.lines.mu.Unlock()
	s.done(r, "turn an iPhone off", l.repo, nil)
	s.hub.tell("mac")
	return s.macPage(), nil
}

// macLooks answers with how a session's iPhone looks now, and has more of its pictures come.
func (s *Server) macLooks(w http.ResponseWriter, r *http.Request) {
	if err := s.notIn(r); err != nil {
		fail(w, err)
		return
	}
	s.lines.mu.Lock()
	l := s.lines.theLine(repoOf(r), r.PathValue("run"))
	s.lines.mu.Unlock()
	if l == nil || !l.mine {
		fail(w, errNotThere)
		return
	}
	s.mac.mu.Lock()
	if time.Since(s.mac.looked[l.id]) > macWatched {
		defer func() { s.mac.mu.Lock(); s.mac.rings(); s.mac.mu.Unlock() }()
	}
	s.mac.looked[l.id] = time.Now()
	shot := s.mac.shots[l.id]
	s.mac.mu.Unlock()
	if shot.data == nil {
		fail(w, say{status: 404, text: "no picture has come yet"})
		return
	}
	h := w.Header()
	h.Set("Content-Type", "image/jpeg")
	h.Set("Cache-Control", "no-store")
	h.Set("Content-Security-Policy", "default-src 'none'; sandbox")
	h.Set("X-At", shot.at.UTC().Format(time.RFC3339Nano))
	_, _ = w.Write(shot.data)
}
