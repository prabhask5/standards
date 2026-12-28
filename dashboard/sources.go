package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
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
}

const (
	accountsFile = "services.json"
	useAtMost    = 0.95 // of a month's hours, before no other machine is started
	worthIt      = 0.25 // hours that have to be left
	tryLasts     = 10 * time.Minute
)

var checksInOrder = []string{"key", "start", "reach", "tools", "kvm", "sleep", "remove"}

// Sources are all of them.
type Sources struct {
	mu     sync.Mutex
	store  *Store
	trying map[string]bool
	open   func(name, key string) service // but for tests, what `offers` says
}

func newSources(store *Store) *Sources {
	return &Sources{store: store, trying: map[string]bool{}, open: func(name, key string) service {
		o := offered(name)
		return o.with(o.at, key)
	}}
}

func (x *Sources) all() map[string]*account {
	out := map[string]*account{}
	if err := x.store.load(accountsFile, &out); err != nil {
		slog.Error("the connected services cannot be read", "error", err)
	}
	month := time.Now().UTC().Format("2006-01")
	for _, a := range out {
		if a.Month != month {
			a.Month, a.Seconds = month, 0
		}
	}
	return out
}

// change writes one account anew; nil takes it away.
func (x *Sources) change(name string, how func(a *account) *account) error {
	x.mu.Lock()
	defer x.mu.Unlock()
	all := x.all()
	if a := how(all[name]); a != nil {
		all[name] = a
	} else {
		delete(all, name)
	}
	return x.store.save(accountsFile, all)
}

func (x *Sources) account(name string) *account {
	x.mu.Lock()
	defer x.mu.Unlock()
	return x.all()[name]
}

func (x *Sources) service(name string) service {
	if a := x.account(name); a != nil && offered(name) != nil {
		return x.open(name, a.Key)
	}
	return nil
}

// ran counts what a machine there used.
func (x *Sources) ran(name string, long time.Duration) {
	_ = x.change(name, func(a *account) *account {
		if a != nil && long > 0 {
			a.Seconds += long.Seconds()
		}
		return a
	})
}

func (x *Sources) counted(name string, h hoursLeft) {
	if h.Known {
		_ = x.change(name, func(a *account) *account {
			if a != nil {
				a.Of, a.Seconds = h.Of, h.Used*3600
			}
			return a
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
	all, trying := s.sources.all(), map[string]bool{}
	for k, v := range s.sources.trying {
		trying[k] = v
	}
	s.sources.mu.Unlock()
	for i := range offers {
		o := &offers[i]
		a := all[o.name]
		if connected && (a == nil || !a.Ready) {
			continue
		}
		x := Source{Name: o.name, Title: o.title, Size: o.size, Connected: a != nil, Checks: []SourceCheck{}, Going: []Machine{}, Most: o.most, Trying: trying[o.name]}
		for _, l := range s.lines.all {
			if l.away == o.name && l.ended.IsZero() {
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
		if x.Why = a.closed(o); x.Why == "" && s.lines.fullAway(o) {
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
	err := s.sources.change(o.name, func(a *account) *account {
		if a == nil {
			a = &account{}
		}
		if in.Key != "" {
			a.Key, a.Ready = in.Key, false
		}
		if in.Private != nil {
			a.Private = *in.Private
		}
		return a
	})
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

func (s *Server) sourceCheck(_ http.ResponseWriter, r *http.Request) ([]Source, error) {
	o := offered(r.PathValue("source"))
	if o == nil || s.sources.account(o.name) == nil {
		return nil, errNotThere
	}
	s.done(r, "check a service", o.title, nil)
	s.tries(o)
	return s.sourceList(false), nil
}

// sourceDrop forgets the key, once the machines there are gone.
func (s *Server) sourceDrop(_ http.ResponseWriter, r *http.Request) ([]Source, error) {
	o := offered(r.PathValue("source"))
	if o == nil {
		return nil, errNotThere
	}
	svc := s.sources.service(o.name)
	if svc == nil {
		return nil, errNotThere
	}
	s.lines.mu.Lock()
	for _, l := range s.lines.all {
		if l.away == o.name {
			if l.ended.IsZero() {
				l.over("stopped", o.title+" is not connected any more")
			}
			l.vm = "" // (all of them go below)
			s.lines.write(l)
			s.lineShows(l)
		}
	}
	s.lines.mu.Unlock()
	err := s.sources.change(o.name, func(*account) *account { return nil })
	s.done(r, "disconnect a service", o.title, err)
	if err != nil {
		return nil, err
	}
	go func() {
		ctx, stop := context.WithTimeout(context.Background(), tryLasts)
		defer stop()
		s.sweep(ctx, o, svc, map[string]bool{})
	}()
	s.hub.tell("machines")
	return s.sourceList(false), nil
}

// namedAs is how the names of this dashboard's machines begin there; then comes the line's (called), or "check".
func (s *Server) namedAs() string { return "standards-" + fingerprint(s.address)[:8] + "-" }

func (l *line) called() string { return fingerprint(l.id)[:12] }

// sweep removes what is there and nobody here knows of: what was made when this program ended without a word.
func (s *Server) sweep(ctx context.Context, o *offer, svc service, known map[string]bool) {
	all, err := svc.named(ctx, s.namedAs())
	if err != nil {
		slog.Warn("a service's machines are not known", "service", o.name, "error", err)
	}
	for name, id := range all {
		if known[strings.TrimPrefix(name, s.namedAs())] {
			continue
		}
		slog.Info("a machine nobody knows of is removed", "service", o.name)
		if err := svc.remove(ctx, id); err != nil {
			slog.Warn("a machine was not removed", "service", o.name, "error", err)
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
	put := func() {
		_ = x.change(o.name, func(a *account) *account {
			if a != nil {
				a.Checks = slices.Clone(checks)
			}
			return a
		})
		s.hub.tell("machines")
	}
	put()
	go func() {
		ctx, stop := context.WithTimeout(context.Background(), tryLasts)
		defer stop()
		a := x.account(o.name)
		if a == nil {
			return
		}
		key, kvm := a.Key, false
		good := s.tried(ctx, o, x.open(o.name, key), func(name, state, says string) {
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
		_ = x.change(o.name, func(a *account) *account {
			if a != nil && a.Key == key {
				a.Ready, a.KVM, a.Checks = good, kvm, checks
			}
			return a
		})
		s.hub.tell("machines")
		if a := x.account(o.name); a != nil && a.Key != key { // another was pasted meanwhile
			s.tries(o)
		}
	}()
}

// tried does it, and says how each went. What it made it removes again, whatever became of it.
func (s *Server) tried(ctx context.Context, o *offer, svc service, went func(name, state, says string)) bool {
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
		s.roomFor(ctx, o, svc, true)
		began := time.Now()
		var err error
		id, err = svc.start(ctx, s.namedAs()+"check", 30*time.Minute)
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

// roomFor has a service that gives few machines give one: what sleeps longest ends. And what is there unknown goes.
func (s *Server) roomFor(ctx context.Context, o *offer, svc service, check bool) {
	known, vm := map[string]bool{}, ""
	_ = until(ctx, func() (bool, error) {
		s.sources.mu.Lock()
		known = map[string]bool{"check": s.sources.trying[o.name] && !check}
		s.sources.mu.Unlock()
		s.lines.mu.Lock()
		defer s.lines.mu.Unlock()
		var asleep *line
		going, most := 0, o.most
		if check { // (whoever asks for a machine is counted already)
			most--
		}
		for _, l := range s.lines.all {
			if l.away != o.name || l.vm == "" && !l.ended.IsZero() {
				continue
			}
			known[l.called()] = true
			going++
			if l.ended.IsZero() && l.asleep && !l.works() && (asleep == nil || l.last.Before(asleep.last)) {
				asleep = l
			}
		}
		switch {
		case going <= most || asleep == nil:
			return true, nil
		case asleep.acts: // it is on its way there
			return false, nil
		}
		vm = asleep.vm
		asleep.over("idle", "another job needed its place at "+o.title)
		asleep.vm = ""
		s.lines.write(asleep)
		s.lineShows(asleep)
		return true, nil
	})
	if vm != "" {
		if err := svc.remove(ctx, vm); err != nil {
			slog.Warn("a machine was not removed", "service", o.name, "error", err)
		}
	}
	s.sweep(ctx, o, svc, known)
}

// fullAway says whether a service has no place for another, also not one that only sleeps in it. It holds the lock.
func (ls *Lines) fullAway(o *offer) bool {
	n := 0
	for _, l := range ls.all {
		if l.away == o.name && l.ended.IsZero() && (!l.asleep || l.works()) {
			n++
		}
	}
	return n >= o.most
}
