package main

import (
	"context"
	"fmt"
	"log/slog"
	"maps"
	"math"
	"net/http"
	"slices"
	"strings"
	"time"
)

// Machines (docs/machines.md): GitHub's runners that stay and take an agent's commands. Whoever starts one asks here
// first whether a runner is to spare, and what is left of the month's free minutes. They are no CI, so nothing else
// here shows them. What passes between an agent and its machine is in line.go.

const (
	freeMinutes = 2000 // what GitHub's Free plan gives private repositories each month
	countEvery  = 5 * time.Minute
	waitsAfter  = 20 * time.Second // a job that waits no longer than this only waits for its machine to start
	jobsHeldFor = 7 * time.Hour    // GitHub ends a job after six: one that is said to go on for longer has ended unheard
)

// What a machine of each system counts of the free minutes, and how many of them may be there at once: GitHub
// gives an account twenty jobs and five Macs, and a pull request comes first.
var (
	counts         = map[string]int{"linux": 1, "windows": 2, "macos": 10}
	machinesAtOnce = map[string]int{"linux": 10, "macos": 3}
)

// machineRun is one that is there, or about to be, as GitHub tells of it.
type machineRun struct {
	Repo    string    `json:"repo"`
	Run     int64     `json:"run"`
	System  string    `json:"system"`
	Created time.Time `json:"created"`

	Began    bool `json:"began,omitempty"`    // GitHub gave it a runner
	Stopping bool `json:"stopping,omitempty"` // the owner ended it, and GitHub has not said yet that it has
}

// Machine is one as the owner sees it: who has it and what it does.
type Machine struct {
	machineRun
	State  string    `json:"state" one:"queued,waits,preparing,works,idle,elsewhere,asleep,waking,stopping,ended"` // elsewhere: a program of its own hosts it, and tells nothing here
	Branch string    `json:"branch,omitempty"`                                                                     // of the checkout that has it
	What   string    `json:"what,omitempty"`                                                                       // the step it is at, or its command: the last one where it is idle
	Since  time.Time `json:"since"`                                                                                // when that began
	URL    string    `json:"url"`                                                                                  // of its run at GitHub; one of another service has none
	Mac    bool      `json:"mac,omitempty"`                                                                        // it is the owner's own (mac.go)
	On     string    `json:"on,omitempty"`                                                                         // that service (sources.go)

	Commands int        `json:"commands,omitempty"` // how many go on there, servers left out
	Ports    []int      `json:"ports,omitempty"`    // of the servers that run there
	Held     *time.Time `json:"held,omitempty"`     // until when nobody takes it, unless something is run there before
	Rests    *time.Time `json:"rests,omitempty"`    // it is to wake up, and its service lets it do so then
	Page     bool       `json:"page,omitempty"`     // there is more to see of it: the route `machine`
	Until    *time.Time `json:"until,omitempty"`    // of one that has ended: when what it left goes
}

// Spent is what private repositories used of a month, by run: those that have ended are not read again.
type Spent struct {
	Month string         `json:"month"`
	Runs  map[string]int `json:"runs"`
	At    time.Time      `json:"at,omitzero"`
	Sum   int            `json:"sum,omitempty"`
}

// machineOf says whether a run is a machine, by the name templates/ci.yml gives it, and of which system.
func machineOf(g ghRun) (system string, is bool) {
	rest, is := strings.CutPrefix(g.Title, "Machine (")
	return strings.TrimSuffix(rest, ")"), is && g.Event == "workflow_dispatch"
}

// apart says whether a run is none of the repository's CI: a new version of standards that is tried there, or a
// machine, which is kept as one. GitHub tells of a run before it has the name its workflow gives it, so one can be
// in the list by then: it is taken out, or it would wait there for ever.
func (w *Watcher) apart(repo string, g ghRun) bool {
	if !w.another(repo, g) {
		return false
	}
	w.dropRuns(repo, g.ID)
	return true
}

func (w *Watcher) another(repo string, g ghRun) bool {
	if strings.HasPrefix(g.Branch, canaries) {
		return true
	}
	system, is := machineOf(g)
	if !is {
		return false
	}
	key := runKey(repo, g.ID)
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	had, there := w.state.Machines[key]
	now := machineRun{repo, g.ID, system, g.Created, g.Status != "queued" || had.Began, had.Stopping}
	if there != (g.Status != "completed") || there && had != now {
		w.dirty.Store(true)
		defer w.hub.tell("machines")
	}
	maps.DeleteFunc(w.state.Machines, func(_ string, m machineRun) bool { return time.Since(m.Created) > 24*time.Hour }) // GitHub never said that it ended
	if g.Status == "completed" {
		if there && w.gone != nil {
			go w.gone(repo, itoa(g.ID))
		}
		delete(w.state.Machines, key)
	} else {
		w.state.Machines[key] = now
	}
	return true
}

func systemOf(labels []string) string {
	all := strings.ToLower(strings.Join(labels, " "))
	switch {
	case strings.Contains(all, "macos") || strings.Contains(all, "xcode"):
		return "macos"
	case strings.Contains(all, "windows"):
		return "windows"
	}
	return "linux"
}

// catchUp reads the jobs of the runs that go on and of which no webhook has told yet: what began before this
// program did.
func (w *Watcher) catchUp(ctx context.Context, now time.Time) error {
	ask := []func() error{}
	w.state.mu.RLock()
	for repo, runs := range w.state.Runs {
		for _, r := range runs {
			key := runKey(repo, r.ID)
			if !r.Ended.IsZero() || now.Sub(r.Created) > jobsHeldFor || w.jobsSeen[key] != nil {
				continue
			}
			ask = append(ask, func() error {
				jobs, err := Pages[ghJob](ctx, w.gh, "repos/"+repo+"/actions/runs/"+itoa(r.ID)+"/jobs", "jobs", 500)
				if missing(err) {
					return nil
				}
				for _, j := range jobs {
					j.Run = r.ID
					w.sawJob(repo, j)
				}
				return err
			})
		}
	}
	w.state.mu.RUnlock()
	for len(ask) > 0 {
		n := min(len(ask), atOnce)
		if err := together(ask[:n]...); err != nil {
			return err
		}
		ask = ask[n:]
	}
	return nil
}

// waits is how many jobs of CI have no runner yet, by system.
func (w *Watcher) waits(now time.Time) map[string]int {
	out := map[string]int{}
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	for repo, runs := range w.state.Runs {
		for _, r := range runs {
			if !r.Ended.IsZero() || now.Sub(r.Created) > jobsHeldFor {
				continue
			}
			for _, j := range w.jobsSeen[runKey(repo, r.ID)] {
				if j.Status == "queued" && now.Sub(j.Created) > waitsAfter {
					out[systemOf(j.Labels)]++
				}
			}
		}
	}
	return out
}

// Room is what whoever starts a machine has to know before.
type Room struct {
	Minutes Minutes `json:"minutes"`
	Linux   Places  `json:"linux"`
	MacOS   Places  `json:"macos"`

	Sources []Source `json:"sources"` // the other services that are connected, with the machines there

	Line  []Place   `json:"line"`  // who waits for one, the next one first
	Ended []Machine `json:"ended"` // those that left something to look at: what a command said, files, pictures

	Post string `json:"post,omitempty" one:"private,public"` // the owner's repository standards-line, over which whoever reaches only GitHub asks. A public one is not used
}

// Minutes are GitHub's free ones, which only private repositories use.
type Minutes struct {
	Used     int       `json:"used"` // counted here from their jobs, as GitHub counts: each to a whole minute, a Mac's ten times
	Included int       `json:"included"`
	Left     int       `json:"left"`
	Again    time.Time `json:"again"`   // when the count starts again
	MacIs    int       `json:"mac_is"`  // how many one minute of a Mac is
	Counted  time.Time `json:"counted"` // when that was
}

// Places are the machines of one system.
type Places struct {
	Going []Machine `json:"going"`
	Most  int       `json:"most"`
	Waits int       `json:"waits"` // jobs of CI that have no runner yet: a machine without work should end now
	Room  bool      `json:"room"`
	Why   string    `json:"why,omitempty"` // why there is none
}

func (s *Server) machines(_ http.ResponseWriter, r *http.Request) (Room, error) {
	return s.room(r.Context(), false)
}

// room is what is there and what is left. The minutes may be those of the last look, unless it is `exact`.
func (s *Server) room(ctx context.Context, exact bool) (Room, error) {
	now := time.Now().UTC()
	spent, err := s.watch.spent(ctx, now, exact)
	if err != nil {
		return Room{}, err
	}
	if err := s.watch.catchUp(ctx, now); err != nil {
		return Room{}, err
	}
	waits := s.watch.waits(now)
	places := func(system string) Places {
		p := Places{Going: []Machine{}, Most: machinesAtOnce[system], Waits: waits[system]}
		s.watch.state.mu.RLock()
		for _, m := range s.watch.state.Machines {
			if m.System == system && now.Sub(m.Created) < jobsHeldFor {
				p.Going = append(p.Going, Machine{machineRun: m, State: "waits", Since: m.Created, URL: "https://github.com/" + m.Repo + "/actions/runs/" + itoa(m.Run)})
			}
		}
		s.watch.state.mu.RUnlock()
		slices.SortFunc(p.Going, func(a, b Machine) int {
			if c := a.Created.Compare(b.Created); c != 0 {
				return c
			}
			return int(a.Run - b.Run)
		})
		switch {
		case p.Waits > 0:
			p.Why = "CI waits for a runner"
			if p.Waits > 1 {
				p.Why = fmt.Sprintf("%d jobs of CI wait for a runner", p.Waits)
			}
		case len(p.Going) >= p.Most:
			p.Why = "as many as there may be at once are there"
		default:
			p.Room = true
		}
		return p
	}
	out := Room{Minutes: spent, Linux: places("linux"), MacOS: places("macos"), Sources: s.sourceList(true), Line: []Place{}, Ended: []Machine{}, Post: s.posts()}
	s.lines.mu.Lock()
	defer s.lines.mu.Unlock()
	s.lines.tidy(now)
	out.Line = s.lines.places()
	by := map[string]*line{}
	for _, l := range s.lines.all {
		by[l.repo+"/"+l.run] = l
	}
	for _, all := range [][]Machine{out.Linux.Going, out.MacOS.Going} {
		for i := range all {
			m := &all[i]
			l := by[m.Repo+"/"+itoa(m.Run)]
			if l != nil {
				l.on(m, now)
			} else if m.Began {
				m.State = "elsewhere"
			}
			if m.Stopping || l != nil && !l.ended.IsZero() {
				m.State, m.What = "stopping", ""
				m.Commands, m.Ports, m.Held = 0, nil, nil
			}
		}
	}
	for _, l := range s.lines.all {
		if !l.ended.IsZero() && l.leaves() && !l.mine {
			out.Ended = append(out.Ended, l.after())
		}
	}
	slices.SortFunc(out.Ended, func(a, b Machine) int { return b.Since.Compare(a.Since) })
	return out, nil
}

// stopMachine ends one that is no CI's: whoever uses it hears so at once, and GitHub ends its run.
func (s *Server) stopMachine(_ http.ResponseWriter, r *http.Request) (Room, error) {
	repo, id := repoOf(r), r.PathValue("run")
	key := repo + "/" + id
	if s.stopAway(r, repo, id) {
		return s.room(r.Context(), false)
	}
	s.watch.state.mu.RLock()
	m, there := s.watch.state.Machines[key]
	s.watch.state.mu.RUnlock()
	if !there {
		return Room{}, errNotThere // (or a run of CI: that is stopped on its own page)
	}
	err := s.gh.Send(r.Context(), http.MethodPost, "repos/"+repo+"/actions/runs/"+itoa(m.Run)+"/cancel", nil, nil)
	s.done(r, "stop a machine", fmt.Sprintf("%s run %d", repo, m.Run), err)
	if err != nil {
		return Room{}, refused(err)
	}
	s.watch.state.mu.Lock()
	if m, there = s.watch.state.Machines[key]; there {
		m.Stopping = true
		s.watch.state.Machines[key] = m
	}
	s.watch.state.mu.Unlock()
	s.watch.dirty.Store(true)
	s.lines.mu.Lock()
	for _, l := range s.lines.all {
		if l.repo == repo && l.run == id && l.ended.IsZero() {
			l.over("stopped", "the owner ended it on the dashboard")
			s.lines.remember(l)
		}
	}
	s.lines.mu.Unlock()
	s.hub.tell("machines")
	return s.room(r.Context(), false)
}

// spent counts the minutes of the private repositories in this month. GitHub says them only to a person's own
// sign-in and not to an App, so they are counted from the jobs.
func (w *Watcher) spent(ctx context.Context, now time.Time, exact bool) (Minutes, error) {
	month := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	_, at, sum := w.spentIn(month)
	switch old := now.Sub(at) > countEvery; {
	case old && (exact || at.IsZero()):
		var err error
		if at, sum, err = w.minutes(ctx, month, now); err != nil {
			return Minutes{}, err
		}
	case old && w.recounts.CompareAndSwap(false, true):
		go func() {
			defer w.recounts.Store(false)
			ctx, stop := context.WithTimeout(behind(context.Background()), countEvery)
			defer stop()
			if _, n, err := w.minutes(ctx, month, now); err != nil {
				slog.Warn("the free minutes could not be counted", "error", err)
			} else if n != sum {
				w.hub.tell("machines")
			}
		}()
	}
	return Minutes{Used: sum, Included: freeMinutes, Left: max(0, freeMinutes-sum), Again: month.AddDate(0, 1, 0), MacIs: counts["macos"], Counted: at}, nil
}

// spentIn is what was counted of that month, and when.
func (w *Watcher) spentIn(month time.Time) (had *Spent, at time.Time, sum int) {
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	if w.state.Spent == nil || w.state.Spent.Month != month.Format("2006-01") {
		w.state.Spent = &Spent{Month: month.Format("2006-01"), Runs: map[string]int{}}
	}
	return w.state.Spent, w.state.Spent.At, w.state.Spent.Sum
}

func (w *Watcher) minutes(ctx context.Context, month, now time.Time) (time.Time, int, error) {
	w.counting.Lock()
	defer w.counting.Unlock()
	had, at, sum := w.spentIn(month)
	if now.Sub(at) <= countEvery {
		return at, sum, nil // somebody else counted while this one waited
	}
	private := []string{}
	w.state.mu.RLock()
	for name, r := range w.state.Repos {
		if r.Private {
			private = append(private, name)
		}
	}
	w.state.mu.RUnlock()
	slices.Sort(private)
	sum = 0
	for _, repo := range private {
		n, err := w.spentBy(ctx, repo, month, now, had)
		if err != nil {
			return at, 0, err
		}
		sum += n
	}
	w.state.mu.Lock()
	had.Sum, had.At = sum, now
	w.state.mu.Unlock()
	w.dirty.Store(true)
	return now, sum, nil
}

func (w *Watcher) spentBy(ctx context.Context, repo string, month, now time.Time, had *Spent) (sum int, err error) {
	// (A run that began in the last hours of the month before has its later jobs in this one.)
	runs, err := Pages[ghRun](ctx, w.gh, "repos/"+repo+"/actions/runs?created=%3E%3D"+month.Add(-jobsHeldFor).Format("2006-01-02T15:04:05Z"), "workflow_runs", 1000)
	if missing(err) {
		return 0, nil // Actions are off there
	}
	for _, r := range runs {
		key := runKey(repo, r.ID) + "/" + itoa(int64(r.Attempt))
		w.state.mu.RLock()
		n, known := had.Runs[key]
		w.state.mu.RUnlock()
		if !known {
			jobs, err := Pages[ghJob](ctx, w.gh, "repos/"+repo+"/actions/runs/"+itoa(r.ID)+"/jobs?filter=all", "jobs", 1000)
			if err != nil {
				return 0, err
			}
			for _, j := range jobs {
				n += minutesOf(j, month, now)
			}
			if r.Status == "completed" {
				w.state.mu.Lock()
				had.Runs[key] = n
				w.state.mu.Unlock()
				w.dirty.Store(true)
			}
		}
		sum += n
	}
	return sum, err
}

func minutesOf(j ghJob, month, now time.Time) int {
	if j.Runner == "" || j.Started == nil || j.Started.Before(month) || j.Group != "" && j.Group != "GitHub Actions" {
		return 0 // it never got a runner of GitHub's, or not in this month
	}
	end := now
	if j.Ended != nil {
		end = *j.Ended
	}
	return max(1, int(math.Ceil(end.Sub(*j.Started).Minutes()))) * counts[systemOf(j.Labels)]
}
