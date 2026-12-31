package main

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"time"
)

// The line for a machine (docs/machines.md). Where none is free, whoever asked has a place, and the machine comes to
// it by itself when it is its turn: this program asks for it, so nobody has to be there at that moment. A place is a
// machine's line (line.go) from the beginning, in the state `queued`: a command can be left already, and whoever was
// cut off goes on with it.
//
// CI goes before all of them, and each repository has one turn after the other, so ten commands of one hold up nobody.

const (
	placeKept   = 10 * time.Minute // nobody asked for it any more
	macKept     = 35 * time.Minute // … for a Mac: whoever asks for one goes on with other work, and comes back
	placesMost  = 60
	turnsEvery  = 10 * time.Second // what changes a turn rings; this is for what does not
	askedAgain  = time.Minute
	droppedMost = 5 // GitHub gives up on a run it has no runner for
)

// Wants is what somebody in line waits for.
type Wants struct {
	On      string    `json:"on,omitempty"`
	Long    bool      `json:"long,omitempty"`
	Private bool      `json:"private,omitempty"`
	What    string    `json:"what,omitempty"` // the command it is for, as the owner sees it
	Since   time.Time `json:"since"`
	Front   time.Time `json:"front,omitzero"` // the owner moved it there
	Not     time.Time `json:"not,omitzero"`   // before this GitHub is not asked again
	Dropped int       `json:"dropped,omitempty"`
	For     []string  `json:"for,omitempty"` // why there is none now, one of those that have machines after the other
	Run     string    `json:"run,omitempty"` // what its page is called, since before it had a run of GitHub's
}

// Place is somebody who waits, as the owner sees it.
type Place struct {
	ID     string    `json:"id"`
	Repo   string    `json:"repo"`
	Branch string    `json:"branch,omitempty"`
	System string    `json:"system" one:"linux,macos"`
	What   string    `json:"what,omitempty"`
	Since  time.Time `json:"since"`
	Number int       `json:"number"`
	For    []string  `json:"for"`           // what it waits for
	Moved  bool      `json:"moved"`         // the owner put it to the front
	Run    int64     `json:"run,omitempty"` // it has a page: the owner asked for it there
}

func (l *line) queued() bool { return l.ended.IsZero() && l.stands.State == "queued" }

func (l *line) wantsWhat() string {
	for _, x := range l.all {
		if x.Do == "run" {
			return cmp.Or(x.Name, firstLine(x.Run))
		}
	}
	return l.wants.What
}

func (l *line) title() string {
	if o := offered(l.away); o != nil {
		return o.title
	}
	return "GitHub"
}

// asked: somebody is there for its place. It holds the lock.
func (l *line) asked(s *Server) {
	if l.queued() {
		l.last = time.Now()
		s.lines.remember(l)
	}
}

// inLine are those who wait, the next one first. It holds the lock.
func (ls *Lines) inLine() []*line {
	all, turn := []*line{}, map[*line]int{}
	for _, l := range ls.all {
		if l.queued() {
			all = append(all, l)
		}
	}
	slices.SortFunc(all, func(a, b *line) int {
		return cmp.Or(a.wants.Since.Compare(b.wants.Since), strings.Compare(a.id, b.id))
	})
	had := map[string]int{}
	for _, l := range all {
		turn[l] = had[l.repo]
		had[l.repo]++
	}
	slices.SortStableFunc(all, func(a, b *line) int {
		return cmp.Or(b.wants.Front.Compare(a.wants.Front), turn[a]-turn[b])
	})
	return all
}

// places are they as the owner sees them. It holds the lock.
func (ls *Lines) places() []Place {
	out := []Place{}
	for i, l := range ls.inLine() {
		p := Place{ID: l.called(), Repo: l.repo, Branch: l.branch, System: l.system, What: l.wantsWhat(), Since: l.wants.Since, Number: i + 1, For: append([]string{}, l.wants.For...), Moved: !l.wants.Front.IsZero()}
		if l.own {
			p.Run, _ = strconv.ParseInt(l.run, 10, 64)
		}
		out = append(out, p)
	}
	return out
}

// placeOf is one's own, for whoever waits there. It holds the lock.
func (s *Server) placeOf(l *line) *Place {
	for _, p := range s.lines.places() {
		if p.ID == l.called() {
			return &p
		}
	}
	return nil
}

// aheadOf are those in line who wait already for what is wanted. It holds the lock.
func (s *Server) aheadOf(x wanted) []*line {
	return slices.DeleteFunc(s.lines.inLine(), func(l *line) bool {
		return l.system != x.system || l.wants.On != "" && x.on != "" && l.wants.On != x.on || !time.Now().After(l.wants.Not)
	})
}

func (s *Server) ahead(x wanted) bool {
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	return len(s.aheadOf(x)) > 0
}

// before says who has the next turn, to whoever asks. Anybody may ask, so a private repository is not named.
func (s *Server) before(x wanted) string {
	s.lines.mu.Lock()
	all := s.aheadOf(x)
	names := make([]string, len(all))
	for i, l := range all {
		names[i] = l.repo
	}
	s.lines.mu.Unlock()
	if len(names) == 0 {
		return "others wait for one"
	}
	first := "a private repository"
	if r, err := s.known(names[0]); err == nil && !r.Private {
		first = short(r.Name)
	}
	if len(names) == 1 {
		return first + " waits for the next one"
	}
	return fmt.Sprintf("%d wait for one, %s first", len(names), first)
}

func keptFor(system string) time.Duration {
	if system == "macos" {
		return macKept
	}
	return placeKept
}

// waitsInLine gives it a place. It holds the lock.
func (s *Server) waitsInLine(l *line, w Wants) {
	w.Run = l.run
	l.wants, l.stands = &w, Stands{State: "queued"}
	s.lines.write(l)
	s.lineShows(l)
}

func (s *Server) mayTurn() {
	select {
	case s.turn <- struct{}{}:
	default:
	}
}

func (s *Server) turns(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case <-s.turn:
		case <-time.After(turnsEvery):
		}
		s.gives(ctx)
	}
}

// gives has a machine asked for by everybody in line whose turn it is, and says to the others what they wait for.
func (s *Server) gives(ctx context.Context) {
	s.hiring.Lock()
	defer s.hiring.Unlock()
	for s.givesOne(ctx) {
	}
}

func (s *Server) givesOne(ctx context.Context) (again bool) {
	now := time.Now()
	type one struct {
		id, repo string
		want     wanted
		not      bool
	}
	line := []one{}
	s.lines.mu.Lock()
	s.lines.tidy(now)
	for i, l := range s.lines.inLine() {
		l = s.lines.get(l.id)
		if !l.queued() { // (the version of this program before this one gave it one)
			continue
		}
		line = append(line, one{l.id, l.repo, wanted{l.system, l.wants.On, l.wants.Private, l.wants.Long}, now.Before(l.wants.Not)})
		if is := strconv.Itoa(i + 1); l.stands.Doing != is {
			l.stands.Doing = is
			l.tell()
		}
	}
	s.lines.mu.Unlock()
	said := map[wanted][]notNow{}
	for _, x := range line {
		no, known := said[x.want]
		on := ""
		if !known {
			var err error
			if on, no, err = s.places(ctx, x.want); err != nil {
				slog.Warn("whether there is room for a machine is not known", "error", err)
				return false
			}
			if len(no) > 0 {
				said[x.want] = no
			}
		}
		if len(no) == 0 && x.not {
			continue
		}
		if len(no) == 0 {
			s.takes(ctx, x.id, on)
			return true
		}
		s.lines.mu.Lock()
		if l := s.lines.get(x.id); l != nil && l.queued() {
			why := []string{}
			for _, n := range no {
				why = append(why, n.says())
			}
			switch {
			case hopeless(no):
				l.over("full", whyNot(no))
				s.lines.write(l)
				s.lineShows(l)
			case !slices.Equal(why, l.wants.For):
				l.wants.For = why
				s.lines.write(l)
				s.hub.tell("machines")
			}
		}
		s.lines.mu.Unlock()
	}
	return false
}

func (n notNow) says() string {
	if n.title == "" || n.title == "GitHub" && strings.HasPrefix(n.why, "GitHub") {
		return n.why
	}
	return n.title + ": " + cmp.Or(n.now, n.why)
}

// takes: it is somebody's turn.
func (s *Server) takes(ctx context.Context, id, on string) {
	s.lines.mu.Lock()
	l := s.lines.get(id)
	if l == nil || !l.queued() {
		s.lines.mu.Unlock()
		return
	}
	repo, err := s.known(l.repo)
	if err != nil {
		l.over("failed", l.repo+" is not watched any more")
		s.lines.write(l)
		s.lineShows(l)
		s.lines.mu.Unlock()
		return
	}
	for _, x := range l.all { // on a machine nobody else works on, a command of the page runs on its branch
		if l.own && x.Do == "run" {
			x.From = l.branch
		}
	}
	if on != "github" {
		s.madeBy(offered(on), l, repo)
		s.lines.mu.Unlock()
		return
	}
	system, secret := l.system, l.secret
	l.stands, l.last, l.began = Stands{State: "asked"}, time.Now(), time.Now()
	l.tell()
	s.lines.write(l) // (before GitHub is asked: whoever reads this next does not ask it too)
	s.lines.mu.Unlock()
	run, err := s.dispatches(ctx, repo, system, id, secret)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if l = s.lines.get(id); l == nil {
		return
	}
	var g *Refusal
	switch {
	case err == nil && !l.ended.IsZero(): // whoever wanted it left in this moment
		go s.unhires(repo.Name, run)
	case err == nil:
		l.run = itoa(run)
		s.expects(repo.Name, run, system)
	case errors.As(err, &g) && g.Status == 422:
		l.over("failed", l.repo+" cannot start a machine: its .github/workflows/ci.yml is an older one; the standard's pull request there brings the new one")
	case l.ended.IsZero():
		slog.Warn("GitHub gave no machine", "error", err)
		l.stands, l.wants.Not, l.wants.For = Stands{State: "queued"}, time.Now().Add(askedAgain), []string{"GitHub: it did not answer, and is asked again in a minute"}
		l.tell()
	}
	s.lines.write(l)
	s.lineShows(l)
}

// dispatches has GitHub start a machine; the run it becomes.
func (s *Server) dispatches(ctx context.Context, repo Repo, system, id, session string) (int64, error) {
	var began struct {
		Run int64 `json:"workflow_run_id"`
	}
	if err := s.gh.Send(ctx, http.MethodPost, "repos/"+repo.Name+"/actions/workflows/ci.yml/dispatches", map[string]any{"ref": repo.Default, "return_run_details": true,
		"inputs": map[string]string{"system": system, "address": s.address + "/hooks/machines/" + id, "session": session}}, &began); err != nil {
		return 0, err
	}
	if began.Run == 0 {
		return 0, say{status: 502, text: "GitHub did not say which run becomes the machine."}
	}
	return began.Run, nil
}

// expects has a run known as a machine: GitHub's own word of it comes a moment later.
func (s *Server) expects(repo string, run int64, system string) {
	s.watch.state.mu.Lock()
	if key := repo + "/" + itoa(run); s.watch.state.Machines[key].Run == 0 {
		s.watch.state.Machines[key] = machineRun{Repo: repo, Run: run, System: system, Created: time.Now().UTC()}
	}
	s.watch.state.mu.Unlock()
	s.watch.dirty.Store(true)
}

// unhires takes one back that nobody needs any more.
func (s *Server) unhires(repo string, run int64) {
	ctx, stop := context.WithTimeout(context.Background(), time.Minute)
	defer stop()
	if err := s.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/actions/runs/"+itoa(run)+"/cancel", nil, nil); err != nil && !missing(err) {
		slog.Warn("a machine nobody needs was not ended", "repository", repo, "error", err)
	}
}

// dropped: GitHub gave up on it before it was there. It has its place again, the one it had. It holds the lock.
func (s *Server) dropped(l *line) bool {
	if l.wants == nil || l.stands.State != "asked" || !l.ended.IsZero() || l.wants.Dropped >= droppedMost {
		return false
	}
	l.wants.Dropped++
	l.stands, l.run, l.last = Stands{State: "queued"}, cmp.Or(l.wants.Run, l.run), time.Now()
	l.wants.For = []string{"GitHub: it had none to give, and is asked again"}
	l.tell()
	s.lines.write(l)
	s.lineShows(l)
	return true
}

// lineWaits: an agent wants to wait for a machine. It shows that it may write to the repository as for one of another
// service (lineAway).
func (s *Server) lineWaits(w http.ResponseWriter, r *http.Request) {
	var said struct {
		asksFor
		What   string
		Waited int // seconds it did so already, for a machine GitHub then had not
	}
	if !lettered(w, r, &said) {
		return
	}
	id := r.PathValue("id")
	repo, had, ok := s.may(w, r, id, &said.asksFor)
	if !ok {
		return
	}
	if had == nil {
		defer func() { go s.unnames(repo.Name, id, said.Session) }()
		want := wanted{said.System, said.On, repo.Private, said.Long}
		if counts[said.System] == 0 {
			plain(w, 400, "there is no such system")
			return
		}
		if _, no, err := s.places(r.Context(), want); err == nil && hopeless(no) {
			plain(w, 409, whyNot(no))
			return
		}
		s.lines.mu.Lock()
		if len(s.lines.inLine()) >= placesMost {
			s.lines.mu.Unlock()
			plain(w, 409, "too many wait already")
			return
		}
		l := s.lines.new(id, said.Session, repo.Name, said.System, said.Branch)
		s.waitsInLine(l, Wants{On: said.On, Long: said.Long, Private: repo.Private, What: firstLine(said.What), Since: l.began.Add(-time.Duration(min(max(said.Waited, 0), 3600)) * time.Second)})
		s.lines.mu.Unlock()
	}
	s.gives(r.Context()) // (it may be its turn at once)
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	if l := s.lines.get(id); l != nil {
		sent(w, map[string]any{"stands": l.stands, "place": s.placeOf(l)})
		return
	}
	plain(w, 404, "there is no such place, or not any more")
}

// placeDo is what the owner does with somebody who waits.
var placeDoes = map[string]string{"front": "move to the front of the line", "out": "take out of the line"}

// macPlaceDo is the same for a command that waits for the Mac. It gives the lines' lock back.
func (s *Server) macPlaceDo(r *http.Request, id, number, action string) (Room, error) {
	for _, w := range s.lines.macWaits() {
		if w.l.called() != id || strconv.Itoa(w.x.N) != number {
			continue
		}
		if action == "front" {
			w.x.Front = time.Now().UTC()
		} else {
			w.x.came, w.x.ended, w.x.stopped = &Came{Code: 3, Says: "the owner took it out of the line. Ask before you try again"}, time.Now(), true
		}
		w.l.tell()
		s.lines.write(w.l)
		s.lineShows(w.l)
		s.lines.mu.Unlock()
		s.mac.mu.Lock()
		s.mac.rings()
		s.mac.mu.Unlock()
		s.hub.tell("mac", "machines")
		s.done(r, placeDoes[action], w.l.repo+": "+w.x.said(), nil)
		return s.room(r.Context(), false)
	}
	s.lines.mu.Unlock()
	return Room{}, say{status: 409, text: "It does not wait any more."}
}

func (s *Server) placeDo(_ http.ResponseWriter, r *http.Request) (Room, error) {
	action := r.PathValue("action")
	s.lines.mu.Lock()
	if id, n, of := strings.Cut(r.PathValue("place"), "-"); of {
		return s.macPlaceDo(r, id, n, action)
	}
	all := s.lines.inLine()
	i := slices.IndexFunc(all, func(l *line) bool { return l.called() == r.PathValue("place") })
	if i < 0 {
		s.lines.mu.Unlock()
		return Room{}, say{status: 409, text: "It does not wait any more."}
	}
	l := all[i]
	switch action {
	case "front":
		l.wants.Front = time.Now().UTC()
	case "out":
		l.over("stopped", "the owner took it out of the line")
	}
	s.lines.write(l)
	s.lineShows(l)
	s.hub.tell("machines")
	s.lines.mu.Unlock()
	s.done(r, placeDoes[action], fmt.Sprintf("%s: %s", l.repo, l.wantsWhat()), nil)
	s.mayTurn()
	return s.room(r.Context(), false)
}
