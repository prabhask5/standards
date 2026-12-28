package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"
)

// Which services are connected (services.go), under Settings → Free machines: the owner pastes a key, and everything a
// machine needs is tried on the real service before one is used. The keys are in services.json, which nobody but this
// program reads, and no answer has one.

// Source is a service as the page shows it.
type Source struct {
	Name      string        `json:"name"`
	Title     string        `json:"title"`
	Size      string        `json:"size"`      // of a machine
	Connected bool          `json:"connected"` // there is a key
	Ready     bool          `json:"ready"`     // and it went through everything that was tried
	Trying    bool          `json:"trying"`
	Checks    []SourceCheck `json:"checks"`  // what was tried, in order
	Private   bool          `json:"private"` // private repositories' code may go there
	KVM       bool          `json:"kvm"`     // virtual machines and Android's emulator run there
	Hours     *SourceHours  `json:"hours"`   // nothing where there is no limit
	Going     []Machine     `json:"going"`
	Most      int           `json:"most"` // how many machines there may be at once
	Room      bool          `json:"room"`
	Why       string        `json:"why,omitempty"` // why there is none
}

// SourceHours are hours of one machine in this month.
type SourceHours struct {
	Used  float64   `json:"used"`
	Of    float64   `json:"of"`
	Left  float64   `json:"left"`
	Again time.Time `json:"again"`
}

// SourceCheck is one thing that was tried.
type SourceCheck struct {
	Name  string `json:"name" one:"key,start,reach,tools,kvm,sleep,remove"`
	State string `json:"state" one:"waits,running,passed,failed,without,skipped"` // without: it works, but not for everything
	Says  string `json:"says,omitempty"`
}

// SourceIn changes one: a new key, which is tried at once, or what may go there.
type SourceIn struct {
	Key     string `json:"key,omitempty"`
	Private *bool  `json:"private,omitempty"`
}

// account is one that is connected, as the file has it.
type account struct {
	Key     string        `json:"key"`
	Private bool          `json:"private,omitempty"`
	Ready   bool          `json:"ready,omitempty"`
	KVM     bool          `json:"kvm,omitempty"`
	Checks  []SourceCheck `json:"checks,omitempty"`

	Month   string  `json:"month,omitempty"` // what follows is of this one
	Seconds float64 `json:"seconds,omitempty"`
	Of      float64 `json:"of,omitempty"` // hours: the service said so

	Check string    `json:"check,omitempty"` // the machine it is tried with now, by its name
	Since time.Time `json:"since,omitzero"`  // when that began
	Left  []leftKey `json:"left,omitempty"`  // keys that are used no more, whose machines may not all be gone yet
}

// leftKey stays until nothing of this dashboard's is there any more: it alone can remove it.
type leftKey struct {
	Key string    `json:"key"`
	At  time.Time `json:"at"`
}

const (
	accountsFile = "services.json"
	useAtMost    = 0.95 // of a month's hours, before no other machine is started
	worthIt      = 0.25 // hours that have to be left
	tryLasts     = 10 * time.Minute
	sweptEvery   = 30 * time.Minute
	leftEvery    = time.Minute
	leftForSure  = 15 * time.Minute // a machine that was being made when its key was put away is there by then
)

var checksInOrder = []string{"key", "start", "reach", "tools", "kvm", "sleep", "remove"}

// Sources are all of them.
type Sources struct {
	mu     sync.Mutex
	store  *Store
	trying map[string]bool
	swept  map[string]time.Time           // when it was last looked for what nobody knows of
	open   func(name, key string) service // but for tests, what `offers` says
}

func newSources(store *Store) *Sources {
	return &Sources{store: store, trying: map[string]bool{}, swept: map[string]time.Time{}, open: func(name, key string) service {
		o := offered(name)
		return o.with(o.at, key)
	}}
}

func (x *Sources) all() (map[string]*account, error) {
	out := map[string]*account{}
	if err := x.store.load(accountsFile, &out); err != nil {
		slog.Error("the connected services cannot be read", "error", err)
		return map[string]*account{}, err
	}
	month := time.Now().UTC().Format("2006-01")
	for _, a := range out {
		if a.Month != month {
			a.Month, a.Seconds = month, 0
		}
	}
	return out, nil
}

// change writes one account anew. One without a key and without anything left behind is none.
func (x *Sources) change(name string, how func(a *account)) error {
	x.mu.Lock()
	defer x.mu.Unlock()
	all, err := x.all()
	if err != nil {
		return err // (or what could not be read would be gone)
	}
	a := all[name]
	if a == nil {
		a = &account{}
	}
	was := len(a.Left)
	if how(a); len(a.Left) > was {
		delete(x.swept, name) // (at once)
	}
	if all[name] = a; a.Key == "" && len(a.Left) == 0 {
		delete(all, name)
	}
	return x.store.save(accountsFile, all)
}

// account is one that is connected, or nothing.
func (x *Sources) account(name string) *account {
	x.mu.Lock()
	defer x.mu.Unlock()
	all, _ := x.all()
	if a := all[name]; a != nil && a.Key != "" {
		return a
	}
	return nil
}

func (x *Sources) tries(name string) bool {
	x.mu.Lock()
	defer x.mu.Unlock()
	return x.trying[name]
}

func (x *Sources) service(name string) service {
	if a := x.account(name); a != nil && offered(name) != nil {
		return x.open(name, a.Key)
	}
	return nil
}

// ran counts what a machine there used.
func (x *Sources) ran(name string, long time.Duration) {
	_ = x.change(name, func(a *account) {
		if a.Key != "" && long > 0 {
			a.Seconds += long.Seconds()
		}
	})
}

func (x *Sources) counted(name string, h hoursLeft) {
	if h.Known {
		_ = x.change(name, func(a *account) {
			if a.Key != "" {
				a.Of, a.Seconds = h.Of, h.Used*3600
			}
		})
	}
}

// hours is what is left of the month, or nothing where there is no limit.
func (a *account) hours(o *offer) *SourceHours {
	of := o.hours
	if a.Of > 0 {
		of = a.Of
	}
	if of == 0 {
		return nil
	}
	now := time.Now().UTC()
	used := a.Seconds / 3600
	return &SourceHours{Used: used, Of: of, Left: max(0, of*useAtMost-used), Again: time.Date(now.Year(), now.Month()+1, 1, 0, 0, 0, 0, time.UTC)}
}

// closed says why no machine is started there whoever asks, or nothing.
func (a *account) closed(o *offer) string {
	switch {
	case a == nil:
		return "it is not connected"
	case !a.Ready:
		return "it did not go through everything that was tried"
	}
	if h := a.hours(o); h != nil && h.Left < worthIt {
		return "this month's free hours are used up; they begin again on " + h.Again.Format("2 January")
	}
	return ""
}

// sources are all of them, or those that can be used. It takes the lock of the lines.
func (s *Server) sourceList(connected bool) []Source {
	out := []Source{}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	now := time.Now()
	s.sources.mu.Lock()
	all, _ := s.sources.all()
	trying := map[string]bool{}
	for k, v := range s.sources.trying {
		trying[k] = v
	}
	s.sources.mu.Unlock()
	for i := range offers {
		o := &offers[i]
		a := all[o.name]
		if a != nil && a.Key == "" {
			a = nil
		}
		if connected && (a == nil || !a.Ready) {
			continue
		}
		x := Source{Name: o.name, Title: o.title, Size: o.size, Connected: a != nil, Checks: []SourceCheck{}, Going: []Machine{}, Most: o.most, Trying: trying[o.name]}
		for _, l := range s.lines.of(o.name) {
			if l.ended.IsZero() {
				x.Going = append(x.Going, l.there(now))
			}
		}
		slices.SortFunc(x.Going, func(a, b Machine) int { return a.Created.Compare(b.Created) })
		if a != nil {
			x.Ready, x.Private, x.KVM, x.Hours, x.Checks = a.Ready, a.Private, a.KVM, a.hours(o), append(x.Checks, a.Checks...)
			for i := range x.Checks { // (a new version of this program came while it was tried)
				if c := &x.Checks[i]; !x.Trying && (c.State == "running" || c.State == "waits") {
					c.State, c.Says = "failed", "this was cut short; check it again"
				}
			}
		}
		if x.Why = a.closed(o); x.Why == "" && s.lines.fullAway(o, trying[o.name]) {
			x.Why = "as many as there may be at once are there"
		}
		x.Room = x.Why == ""
		out = append(out, x)
	}
	return out
}

func (s *Server) sourcesAre(http.ResponseWriter, *http.Request) ([]Source, error) {
	return s.sourceList(false), nil
}

func (s *Server) sourceChange(_ http.ResponseWriter, r *http.Request) ([]Source, error) {
	o := offered(r.PathValue("source"))
	var in SourceIn
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if o == nil {
		return nil, errNotThere
	}
	in.Key = strings.TrimSpace(in.Key)
	switch had := s.sources.account(o.name); {
	case in.Key == "" && in.Private == nil:
		return nil, say{status: 400, text: "Paste the key."}
	case strings.ContainsFunc(in.Key, func(c rune) bool { return c <= ' ' || c > '~' }) || len(in.Key) > 500:
		return nil, say{status: 400, text: "That is no key: it has no spaces, and is one line."}
	case in.Key == "" && had == nil:
		return nil, errNotThere
	}
	s.hiring.Lock() // (from seeing that there is a place until the check has it, nobody else gets it)
	defer s.hiring.Unlock()
	had := s.sources.account(o.name)
	other := had != nil && in.Key != "" && in.Key != had.Key
	if in.Key != "" && had != nil && !other {
		if err := s.free(o); err != nil {
			return nil, err
		}
	}
	err := s.sources.change(o.name, func(a *account) {
		if in.Key != "" {
			a.uses(in.Key)
		}
		if in.Private != nil {
			a.Private = *in.Private
		}
	})
	if other {
		s.leaves(o, func(*line) bool { return true }, "it has another key now")
	}
	if in.Private != nil && !*in.Private {
		s.leaves(o, func(l *line) bool { r, err := s.known(l.repo); return err != nil || r.Private }, "private repositories do not go there any more")
	}
	what := "connect a service"
	if in.Key == "" {
		what = "change a service"
	}
	s.done(r, what, o.title, err)
	if err != nil {
		return nil, err
	}
	if in.Key != "" {
		s.tries(o)
	}
	s.hub.tell("machines")
	return s.sourceList(false), nil
}

// free says no where a service has no place for the machine it is checked with. None is taken from anybody for that.
func (s *Server) free(o *offer) error {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if s.lines.taken(o) >= o.most {
		return say{status: 409, text: "All its machines are taken. Check it once one of them has ended."}
	}
	return nil
}

func (s *Server) sourceCheck(_ http.ResponseWriter, r *http.Request) ([]Source, error) {
	o := offered(r.PathValue("source"))
	if o == nil || s.sources.account(o.name) == nil {
		return nil, errNotThere
	}
	s.hiring.Lock()
	defer s.hiring.Unlock()
	if err := s.free(o); err != nil {
		return nil, err
	}
	s.done(r, "check a service", o.title, nil)
	s.tries(o)
	return s.sourceList(false), nil
}

// sourceDrop uses it no more. Its key is forgotten once nothing is left there.
func (s *Server) sourceDrop(_ http.ResponseWriter, r *http.Request) ([]Source, error) {
	o := offered(r.PathValue("source"))
	if o == nil || s.sources.account(o.name) == nil {
		return nil, errNotThere
	}
	err := s.sources.change(o.name, func(a *account) {
		a.uses("")
		a.Private = false
	})
	s.leaves(o, func(*line) bool { return true }, "it is not connected any more")
	s.done(r, "disconnect a service", o.title, err)
	if err != nil {
		return nil, err
	}
	s.hub.tell("machines")
	return s.sourceList(false), nil
}

// uses has it go on with another key, or with none. The one before stays until its machines are gone.
func (a *account) uses(key string) {
	if a.Key != "" && a.Key != key {
		a.Left = append(a.Left, leftKey{a.Key, time.Now().UTC()})
	}
	a.Left = slices.DeleteFunc(a.Left, func(k leftKey) bool { return k.Key == key })
	if a.Key != key {
		a.Key, a.Checks, a.Check = key, nil, ""
	}
	a.Ready = false
}

// leaves ends machines at a service.
func (s *Server) leaves(o *offer, which func(l *line) bool, why string) {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	for _, l := range s.lines.of(o.name) {
		if l.ended.IsZero() && which(l) {
			l.over("stopped", o.title+": "+why)
			s.lines.write(l)
			s.lineShows(l)
		}
	}
}

// namedAs is how the names of this dashboard's machines begin there; then comes the line's (called), or "check".
func (s *Server) namedAs() string { return "standards-" + fingerprint(s.address)[:8] + "-" }

func (l *line) called() string { return fingerprint(l.id)[:12] }

// of are the lines of one service, also those another version of this program has just written. It holds the lock.
func (ls *Lines) of(name string) (out []*line) {
	all, _ := filepath.Glob(ls.at("*.json"))
	for _, f := range all {
		ls.get(strings.TrimSuffix(filepath.Base(f), ".json"))
	}
	for id, l := range ls.all {
		if l.away == name {
			out = append(out, ls.get(id))
		}
	}
	return out
}

// knows says whether a machine there is somebody's: of a line that goes on or whose end is seen to, or the one it is
// tried with.
//
// With a key that is put away (old) one whose line has ended is nobody's: what sees to its end has another key now.
func (s *Server) knows(o *offer, name string, old bool) bool {
	name = strings.TrimPrefix(name, s.namedAs())
	if a := s.sources.account(o.name); a != nil && a.Check == name && time.Since(a.Since) < tryLasts+time.Minute {
		return true
	}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	return slices.ContainsFunc(s.lines.of(o.name), func(l *line) bool { return l.called() == name && (l.ended.IsZero() || l.vm != "" && !old) })
}

// sweep removes what is there and nobody here knows of: what was made when this program ended without a word. Whether
// somebody does is asked of each at the last moment, for one may have been made since the list came.
func (s *Server) sweep(ctx context.Context, o *offer, svc service, old bool) error {
	ctx, stop := context.WithTimeout(ctx, awayStarts)
	defer stop()
	all, err := svc.named(ctx, s.namedAs())
	for name, id := range all {
		if s.knows(o, name, old) {
			continue
		}
		slog.Info("a machine nobody knows of is removed", "service", o.name)
		err = errors.Join(err, svc.remove(ctx, id))
	}
	if err != nil {
		slog.Warn("a service may have machines nobody knows of", "service", o.name, "error", err)
	}
	return err
}

// sweeps looks at each service once in a while, and often where a key is put away: that one is forgotten once nothing
// is left there.
func (s *Server) sweeps(ctx context.Context, now time.Time) {
	x := s.sources
	x.mu.Lock()
	all, _ := x.all()
	due := []*offer{}
	for i := range offers {
		o := &offers[i]
		a := all[o.name]
		if a == nil || now.Sub(x.swept[o.name]) < sweptEvery && (len(a.Left) == 0 || now.Sub(x.swept[o.name]) < leftEvery) {
			continue
		}
		x.swept[o.name] = now
		due = append(due, o)
	}
	x.mu.Unlock()
	for _, o := range due {
		a := all[o.name]
		if a.Key != "" {
			_ = s.sweep(ctx, o, x.open(o.name, a.Key), false)
		}
		for _, k := range a.Left {
			err := s.sweep(ctx, o, x.open(o.name, k.Key), true)
			var no *notDone
			if over := errors.As(err, &no) && no.status == 401; err != nil && !over || !over && now.Sub(k.At) < leftForSure {
				continue // (one that is not accepted any more can do nothing)
			}
			_ = x.change(o.name, func(a *account) {
				a.Left = slices.DeleteFunc(a.Left, func(had leftKey) bool { return had.Key == k.Key })
			})
		}
	}
}

// tries goes through all a machine needs, on the real service. One at a time.
func (s *Server) tries(o *offer) {
	x := s.sources
	x.mu.Lock()
	if x.trying[o.name] {
		x.mu.Unlock()
		return
	}
	x.trying[o.name] = true
	x.mu.Unlock()
	checks := []SourceCheck{}
	for _, name := range checksInOrder {
		checks = append(checks, SourceCheck{Name: name, State: "waits"})
	}
	key, name := "", "check-"+strings.ToLower(fingerprint(random(12))[:8])
	put := func() {
		_ = x.change(o.name, func(a *account) {
			if key == "" {
				key, a.Check, a.Since = a.Key, name, time.Now().UTC()
			}
			if a.Key == key {
				a.Checks = slices.Clone(checks)
			}
		})
		s.hub.tell("machines")
	}
	put()
	go func() {
		ctx, stop := context.WithTimeout(context.Background(), tryLasts)
		defer stop()
		kvm := false
		good := key != "" && s.tried(ctx, o, x.open(o.name, key), name, func(name, state, says string) {
			i := slices.IndexFunc(checks, func(c SourceCheck) bool { return c.Name == name })
			checks[i].State, checks[i].Says = state, says
			kvm = kvm || name == "kvm" && state == "passed"
			put()
		})
		for i := range checks {
			if checks[i].State == "waits" {
				checks[i].State = "skipped"
			}
		}
		x.mu.Lock()
		delete(x.trying, o.name)
		x.mu.Unlock()
		_ = x.change(o.name, func(a *account) {
			if a.Key == key {
				a.Ready, a.KVM, a.Checks, a.Check = good, kvm, checks, ""
			}
		})
		s.hub.tell("machines")
		if a := x.account(o.name); a != nil && a.Key != key { // another was pasted meanwhile
			s.tries(o)
		}
	}()
}

// tried does it, and says how each went. What it made it removes again, whatever became of it.
func (s *Server) tried(ctx context.Context, o *offer, svc service, name string, went func(name, state, says string)) bool {
	step := func(name string, do func() (string, error)) bool {
		went(name, "running", "")
		says, err := do()
		if err != nil {
			went(name, "failed", err.Error())
			return false
		}
		went(name, "passed", says)
		return true
	}
	if !step("key", func() (string, error) {
		h, err := svc.free(ctx)
		s.sources.counted(o.name, h)
		return "", err
	}) {
		return false
	}
	var id string
	good := step("start", func() (string, error) {
		if err := s.roomFor(ctx, o, svc, true); err != nil {
			return "", err
		}
		began := time.Now()
		var err error
		id, err = svc.start(ctx, s.namedAs()+name, 30*time.Minute)
		return lasted(time.Since(began).Seconds()), err
	})
	began := time.Now()
	good = good && step("reach", func() (string, error) {
		_, err := svc.tell(ctx, id, "curl -fsS -m 30 --retry 2 -A standards-machine "+quoted(s.address+"/hooks/machines?system=linux")+" | grep -q '\"room\"' || { echo 'it does not reach this dashboard' >&2; exit 1; }")
		return "", err
	})
	good = good && step("tools", func() (string, error) {
		return svc.tell(ctx, id, `for x in git python3 tar setsid; do command -v $x >/dev/null || { echo "it has no $x" >&2; exit 1; }; done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "its Python is older than 3.11" >&2; exit 1; }
sudo -n true 2>/dev/null || { echo "its user is no administrator" >&2; exit 1; }
sudo systemctl start docker >/dev/null 2>&1; sudo docker info >/dev/null 2>&1 || { echo "Docker does not run there" >&2; exit 1; }
printf '%s cores, %s GB of memory, %s GB of disk free' "$(nproc)" "$(awk '/MemTotal/ {printf "%.0f", $2/1048576}' /proc/meminfo)" "$(df -BG --output=avail "$HOME" | tail -n 1 | tr -dc 0-9)"`)
	})
	if good {
		went("kvm", "running", "")
		if _, err := svc.tell(ctx, id, "[ -c /dev/kvm ]"); err == nil {
			went("kvm", "passed", "")
		} else {
			went("kvm", "without", "")
		}
	}
	good = good && step("sleep", func() (string, error) {
		if _, err := svc.tell(ctx, id, "setsid nohup sleep 3600 >/dev/null 2>&1 </dev/null & echo $! >/tmp/standards-asleep"); err != nil {
			return "", err
		}
		if err := svc.sleep(ctx, id); err != nil {
			return "", err
		}
		slept := time.Now()
		if on, err := svc.awake(ctx, id, false); err != nil || on {
			return "", errors.Join(err, ifTrue(on, "it does not go to sleep"))
		}
		if err := svc.wake(ctx, id); err != nil {
			return "", err
		}
		back := time.Since(slept)
		if _, err := svc.tell(ctx, id, `kill "$(cat /tmp/standards-asleep)"`); err != nil {
			return "", errors.New("what ran there was gone when it woke up")
		}
		return "back in " + lasted(back.Seconds()), nil
	})
	if id != "" {
		s.sources.ran(o.name, time.Since(began))
		removed := step("remove", func() (string, error) { return "", svc.remove(context.WithoutCancel(ctx), id) })
		good = good && removed
	}
	return good
}

func ifTrue(is bool, text string) error {
	if is {
		return errors.New(text)
	}
	return nil
}

func quoted(word string) string { return "'" + strings.ReplaceAll(word, "'", `'\''`) + "'" }

// roomFor waits until a service has a place: where all are taken, what sleeps longest ends, and what has ended is
// removed (tendsAway) before another is made. What nobody knows of goes too.
func (s *Server) roomFor(ctx context.Context, o *offer, svc service, check bool) error {
	if err := until(ctx, func() (bool, error) {
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		most, tried := o.most, s.sources.tries(o.name)
		if check || tried { // (whoever asks for a machine is counted already, and what a service is checked with is not)
			most--
		}
		var asleep *line
		there, going := 0, false
		for _, l := range s.lines.of(o.name) {
			switch {
			case !l.ended.IsZero() && l.vm == "":
				continue
			case !l.ended.IsZero():
				going = true
			case l.asleep && !l.works() && (asleep == nil || l.last.Before(asleep.last)):
				asleep = l
			}
			there++
		}
		switch {
		case there <= most:
			return true, nil
		case going: // one is on its way out
		case tried && !check: // the check ends soon
		case check:
			return false, errors.New("all its machines are taken")
		case asleep != nil:
			asleep.over("idle", "another job needed its place at "+o.title)
			s.lines.write(asleep)
			s.lineShows(asleep)
		default:
			return true, nil // (the service says so itself)
		}
		return false, nil
	}); err != nil {
		return fmt.Errorf("there is no place for another: %w", err)
	}
	_ = s.sweep(ctx, o, svc, false)
	return nil
}

// taken is how many machines a service has of ours, the sleeping ones too. It holds the lock.
func (ls *Lines) taken(o *offer) (n int) {
	for _, l := range ls.of(o.name) {
		if l.ended.IsZero() || l.vm != "" {
			n++
		}
	}
	return n
}

// fullAway says whether a service has no place for another, also not one that only sleeps in it. It holds the lock.
func (ls *Lines) fullAway(o *offer, tried bool) bool {
	if tried { // the machine it is checked with has a place, and takes none from those that sleep
		return ls.taken(o)+1 >= o.most
	}
	n := 0
	for _, l := range ls.of(o.name) {
		if l.ended.IsZero() && (!l.asleep || l.works()) {
			n++
		}
	}
	return n >= o.most
}
