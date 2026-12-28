package main

import (
	"cmp"
	"slices"
	"sort"
	"strings"
	"time"
)

// TestLine is what one test did lately, over the runs whose records are here.
type TestLine struct {
	Repo     string    `json:"repo"`
	Suite    string    `json:"suite"`
	ID       string    `json:"id"`
	Name     string    `json:"name"`
	Runs     int       `json:"runs"`
	Failures int       `json:"failures"`
	Flakes   int       `json:"flakes"`
	Clean    int       `json:"clean"`   // how many of its last runs, in a row, passed at once
	Seconds  float64   `json:"seconds"` // the median
	Last     time.Time `json:"last"`
	Held     *Held     `json:"held,omitempty"`
	Trail    []Mark    `json:"trail,omitempty"` // oldest first; for one test only
}

// Mark is one run of a test.
type Mark struct {
	Run     int64     `json:"run"`
	At      time.Time `json:"at"`
	Mode    string    `json:"mode"`
	Verdict string    `json:"verdict"`
	Seconds float64   `json:"seconds"`
	Message string    `json:"message,omitempty"`
}

const steady = 20 // clean runs after which what a test did before is no trouble any more, as in ci/standards_ci/history.py

const looked = 40 // runs of each repository that the tests' numbers are taken from

// tests reads the last records of a repository into one line a test. `only` keeps one, with its trail.
func (s *Server) tests(repo, only string) []TestLine {
	s.watch.state.mu.RLock()
	runs, hands := slices.Clone(s.watch.state.Runs[repo]), map[string]Hand{}
	if r := s.watch.state.Repos[repo]; r != nil && r.Hands != nil {
		hands = r.Hands
	}
	s.watch.state.mu.RUnlock()
	var told time.Time // when the run began that last said what is quarantined
	lines, times := map[string]*TestLine{}, map[string][]float64{}
	n := 0
	var held []Held
	for _, r := range runs {
		if !r.Recorded || r.Mode == "one" { // a suite somebody asked for says nothing of how the others go
			continue
		}
		if n++; n > looked {
			break
		}
		rec := s.store.Record(repo, r.ID)
		if rec == nil {
			continue
		}
		if held == nil && r.Mode != "pr" {
			held, told = append([]Held{}, rec.Quarantine...), r.Created
		}
		for _, j := range rec.Jobs {
			for _, t := range j.Tests {
				key := j.Suite + "::" + t.ID
				if t.ID == "" || t.Verdict == "skipped" || only != "" && key != only {
					continue
				}
				l := lines[key]
				if l == nil {
					l = &TestLine{Repo: repo, Suite: j.Suite, ID: t.ID, Name: t.Name, Last: r.Created}
					lines[key] = l
				}
				if l.Runs++; l.Clean == l.Runs-1 && t.Verdict == "passed" { // (the newest run is read first)
					l.Clean++
				}
				switch t.Verdict {
				case "failed", "timed-out":
					l.Failures++
				case "flaky":
					l.Flakes++
				}
				times[key] = append(times[key], t.Seconds)
				if only != "" {
					l.Trail = append(l.Trail, Mark{r.ID, r.Created, r.Mode, t.Verdict, t.Seconds, t.Message})
				}
			}
		}
	}
	out := []TestLine{}
	for key, l := range lines {
		l.Seconds = median(times[key])
		slices.Reverse(l.Trail)
		for _, h := range held {
			if h.Test == key {
				l.Held = &h
			}
		}
		if by, ok := hands[key]; ok && by.At.After(told) { // no run has begun since that knows of it
			if !by.In {
				l.Held = nil
			} else if l.Held == nil {
				l.Held = &Held{Test: key}
			}
		}
		out = append(out, *l)
	}
	slices.SortFunc(out, func(a, b TestLine) int {
		return cmp.Or(cmp.Compare(b.Flakes, a.Flakes), cmp.Compare(b.Failures, a.Failures), cmp.Compare(b.Seconds, a.Seconds), byName(a, b))
	})
	return out
}

// byName has no two tests alike: two suites may each have one of the same name.
func byName(a, b TestLine) int {
	return cmp.Or(cmp.Compare(a.Name, b.Name), cmp.Compare(a.Repo, b.Repo), cmp.Compare(a.Suite, b.Suite), cmp.Compare(a.ID, b.ID))
}

func median(v []float64) float64 { return percentile(v, 0.5) }

func percentile(v []float64, p float64) float64 {
	if len(v) == 0 {
		return 0
	}
	v = slices.Clone(v)
	slices.Sort(v)
	return v[min(len(v)-1, int(float64(len(v))*p))]
}

// Week is one point of the metrics: a week, or a day where a shorter time is shown. A number nobody measured
// then is absent, not zero.
type Week struct {
	Start     time.Time `json:"start"`
	Main      *float64  `json:"main"`      // share of the default branch's runs that passed
	Answer    *float64  `json:"answer"`    // median minutes to the first failure of a failed pull request run
	Whole     *float64  `json:"whole"`     // median minutes of a pull request's run
	Rounds    *float64  `json:"rounds"`    // mean runs a pull request took until it was green
	Standards float64   `json:"standards"` // runs that ended for standards' own reason
	Minutes   float64   `json:"minutes"`   // runner minutes
	Runs      int       `json:"runs"`
	Slow      *float64  `json:"slow"`   // the minutes nine of ten pull request runs stayed under
	Queue     *float64  `json:"queue"`  // median seconds a run's longest wait for a machine took
	Cached    *float64  `json:"cached"` // share of the jobs that found their packages in the cache
	Checks    *float64  `json:"checks"` // the most checks a run of a default branch had
	Flaky     float64   `json:"flaky"`  // tests that failed once and then passed
	Passed    int       `json:"passed"`
	Failed    int       `json:"failed"`
	Pulls     int       `json:"pulls"` // pull requests that had a run
}

// midnight is when the day of a moment began, where that moment is.
func midnight(t time.Time) time.Time {
	return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, t.Location())
}

// weekly are the metrics of the last weeks, each from its Monday.
func weekly(runs []Run, weeks int, now time.Time) []Week {
	today := midnight(now)
	monday := today.AddDate(0, 0, -int(today.Weekday()+6)%7)
	edges := []time.Time{}
	for i := weeks - 1; i >= -1; i-- {
		edges = append(edges, monday.AddDate(0, 0, -7*i))
	}
	return metrics(runs, edges)
}

// daily are those of the last days, today being the last.
func daily(runs []Run, days int, now time.Time) []Week {
	edges := []time.Time{}
	for i := days - 1; i >= -1; i-- {
		edges = append(edges, midnight(now).AddDate(0, 0, -i))
	}
	return metrics(runs, edges)
}

// metrics are one point between each two of the edges, for one repository or all of them.
func metrics(runs []Run, edges []time.Time) []Week {
	weeks := len(edges) - 1
	out := make([]Week, weeks)
	type sums struct {
		mains, green  float64
		answer, whole []float64
		queue         []float64
		hits, misses  float64
		tries         map[string]float64
	}
	all := make([]sums, weeks)
	for i := range out {
		out[i].Start = edges[i]
		all[i].tries = map[string]float64{}
	}
	for _, r := range runs {
		i := sort.Search(len(edges), func(i int) bool { return edges[i].After(r.Created) }) - 1
		if i < 0 || i >= weeks || r.Ended.IsZero() || r.State == "cancelled" {
			continue
		}
		w, s := &out[i], &all[i]
		if r.heldUp() { // (of whatever kind: the page Standards has the same ones)
			w.Standards++
		}
		if r.Mode == "one" {
			continue
		}
		w.Runs++
		w.Minutes += r.Minutes
		w.Flaky += float64(r.Flaky)
		if r.Sums != nil {
			s.queue = append(s.queue, r.Sums.Queue)
			s.hits += float64(r.Sums.Hits)
			s.misses += float64(r.Sums.Misses)
		}
		if r.heldUp() {
			continue
		}
		if r.State == "passed" {
			w.Passed++
		} else {
			w.Failed++
		}
		switch r.Mode {
		case "main":
			if n := float64(r.Tests); n > 0 && (w.Checks == nil || n > *w.Checks) {
				w.Checks = &n
			}
			s.mains++
			if r.State == "passed" {
				s.green++
			}
		case "pr":
			s.whole = append(s.whole, r.took().Minutes())
			if r.State == "failed" && r.FirstFail > 0 {
				s.answer = append(s.answer, r.FirstFail)
			}
			s.tries[r.Repo+"\n"+r.Branch]++
		}
	}
	for i := range out {
		s := all[i]
		if s.mains > 0 {
			v := s.green / s.mains
			out[i].Main = &v
		}
		if len(s.answer) > 0 {
			v := median(s.answer)
			out[i].Answer = &v
		}
		if len(s.whole) > 0 {
			v, slow := median(s.whole), percentile(s.whole, 0.9)
			out[i].Whole, out[i].Slow = &v, &slow
		}
		if len(s.queue) > 0 {
			v := median(s.queue)
			out[i].Queue = &v
		}
		if all := s.hits + s.misses; all > 0 {
			v := s.hits / all
			out[i].Cached = &v
		}
		out[i].Pulls = len(s.tries)
		if len(s.tries) > 0 {
			total := 0.0
			for _, n := range s.tries {
				total += n
			}
			v := total / float64(len(s.tries))
			out[i].Rounds = &v
		}
	}
	return out
}

// How far back the page looks: a week or a month by the day, or twelve weeks.
var spans = []int{7, 30, 84}

// spanOf is the shortest of them that has a good part of the runs, so that a repository that began last week
// is not a clump at the end of three months.
func spanOf(runs []Run, now time.Time) int {
	last := spans[len(spans)-1]
	in := func(days int) (n int) {
		for _, r := range runs {
			if now.Sub(r.Created) < time.Duration(days)*24*time.Hour {
				n++
			}
		}
		return n
	}
	for _, days := range spans {
		if n := in(days); n >= 20 && float64(n) >= 0.4*float64(in(last)) {
			return days
		}
	}
	return last
}

// Numbers is everything the metrics page draws.
type Numbers struct {
	Days   int       `json:"days"` // how far back it looks
	Step   int       `json:"step"` // the days of each point of Weeks
	Weeks  []Week    `json:"weeks"`
	Now    Week      `json:"now"`    // the last seven days
	Before Week      `json:"before"` // and the seven before them
	Repos  []string  `json:"repos"`
	Runs   []Point   `json:"runs"` // oldest first
	Again  []Named   `json:"again"`
	Suites []Named   `json:"suites"`
	Tiers  []Tier    `json:"tiers"`
	Until  time.Time `json:"until"`
}

// Point is one run, small: there are thousands.
type Point struct {
	Repo    int     `json:"r"` // its place in Repos
	ID      int64   `json:"i"`
	At      int64   `json:"t"` // seconds
	Mode    string  `json:"m"`
	State   string  `json:"s"`
	Minutes float64 `json:"d"` // from its start to its verdict
}

type Named struct {
	Name  string  `json:"name"`
	Repo  string  `json:"repo,omitempty"`
	Value float64 `json:"value"`
}

// Tier is a group of suites and how its end compares with what is aimed at, in minutes.
type Tier struct {
	Tier   int     `json:"tier"`
	Target float64 `json:"target"`
	Middle float64 `json:"middle"`
	Slow   float64 `json:"slow"`
	Runs   int     `json:"runs"`
}

var targets = map[int]float64{1: 5, 2: 15, 3: 30} // ci/standards_ci/plan.py, TIERS

// numbers looks back over `days`, or over what suits the runs where that is none of the spans. Days begin
// where `now` is.
func numbers(runs []Run, days int, now time.Time) *Numbers {
	if !slices.Contains(spans, days) {
		days = spanOf(runs, now)
	}
	out := &Numbers{Days: days, Step: 1, Repos: []string{}, Runs: []Point{}, Again: []Named{}, Suites: []Named{}, Tiers: []Tier{}, Until: now.UTC().Truncate(time.Minute)}
	if days == 84 {
		out.Step, out.Weeks = 7, weekly(runs, days/7, now)
	} else {
		out.Weeks = daily(runs, days, now)
	}
	to := now.Truncate(time.Minute).Add(time.Minute) // to the minute: an answer nothing changed in stays the same
	week := metrics(runs, []time.Time{to.AddDate(0, 0, -14), to.AddDate(0, 0, -7), to})
	out.Before, out.Now = week[0], week[1]
	from := out.Weeks[0].Start
	for len(out.Weeks) > 7 && out.Weeks[0].Runs == 0 { // nothing had begun yet
		out.Weeks = out.Weeks[1:]
	}
	place, again, suites, tiers := map[string]int{}, map[string]float64{}, map[[2]string]float64{}, map[int][]float64{}
	for _, r := range runs {
		if r.Created.Before(from) || r.Ended.IsZero() || r.State == "cancelled" || r.Mode == "one" && !r.heldUp() {
			continue
		}
		at, known := place[r.Repo]
		if !known {
			at = len(out.Repos)
			place[r.Repo] = at
			out.Repos = append(out.Repos, r.Repo)
		}
		out.Runs = append(out.Runs, Point{at, r.ID, r.Created.Unix(), r.Mode, r.State, float64(int(r.took().Minutes()*10)) / 10})
		if r.Sums == nil {
			continue
		}
		for name, n := range r.Sums.Again {
			again[name] += float64(n)
		}
		for name, m := range r.Sums.Suites {
			suites[[2]string{r.Repo, name}] += m
		}
		if r.Mode == "pr" {
			for t, m := range r.Sums.Tiers {
				tiers[t] = append(tiers[t], m)
			}
		}
	}
	slices.Reverse(out.Runs)
	for name, n := range again {
		out.Again = append(out.Again, Named{Name: name, Value: n})
	}
	for key, m := range suites {
		out.Suites = append(out.Suites, Named{Name: key[1], Repo: key[0], Value: m})
	}
	most := func(a, b Named) int {
		return cmp.Or(cmp.Compare(b.Value, a.Value), cmp.Compare(a.Repo, b.Repo), cmp.Compare(a.Name, b.Name))
	}
	slices.SortFunc(out.Again, most)
	slices.SortFunc(out.Suites, most)
	out.Again, out.Suites = out.Again[:min(10, len(out.Again))], out.Suites[:min(12, len(out.Suites))]
	for t := 1; t <= 3; t++ {
		if v := tiers[t]; len(v) > 0 {
			out.Tiers = append(out.Tiers, Tier{t, targets[t], median(v), percentile(v, 0.9), len(v)})
		}
	}
	return out
}

// index is a repository's tests ready to be searched, kept until it has another run.
type index struct {
	hand     time.Time // when something of it was put into quarantine here, or let out
	last     int64
	runs     int
	lines    []TestLine
	names    []string // what is searched, in small letters
	slowness []int    // each one's place when the slowest come first
}

func (s *Server) index(repo string) *index {
	s.watch.state.mu.RLock()
	runs, last, hand := s.watch.state.Runs[repo], int64(0), time.Time{}
	if r := s.watch.state.Repos[repo]; r != nil {
		for _, h := range r.Hands {
			if h.At.After(hand) {
				hand = h.At
			}
		}
	}
	n := 0
	for _, r := range runs {
		if r.Recorded {
			if n++; last == 0 {
				last = r.ID
			}
		}
	}
	s.watch.state.mu.RUnlock()
	s.tested.Lock()
	defer s.tested.Unlock()
	if had := s.indexes[repo]; had != nil && had.last == last && had.runs == n && had.hand.Equal(hand) {
		return had
	}
	made := &index{last: last, runs: n, hand: hand, lines: s.tests(repo, "")}
	order := make([]int, len(made.lines))
	for i, l := range made.lines {
		order[i] = i
		made.names = append(made.names, strings.ToLower(repo[strings.LastIndex(repo, "/")+1:]+" "+l.Suite+" "+l.Name))
	}
	slices.SortStableFunc(order, func(a, b int) int { return cmp.Compare(made.lines[b].Seconds, made.lines[a].Seconds) })
	made.slowness = make([]int, len(order))
	for at, i := range order {
		made.slowness[i] = at
	}
	if s.indexes == nil {
		s.indexes = map[string]*index{}
	}
	s.indexes[repo] = made
	return made
}
