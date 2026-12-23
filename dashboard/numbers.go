package main

import (
	"cmp"
	"slices"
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

const looked = 40 // runs of each repository that the tests' numbers are taken from

// tests reads the last records of a repository into one line a test. `only` keeps one, with its trail.
func (s *Server) tests(repo, only string) []TestLine {
	s.watch.state.mu.RLock()
	runs := slices.Clone(s.watch.state.Runs[repo])
	s.watch.state.mu.RUnlock()
	lines, times := map[string]*TestLine{}, map[string][]float64{}
	n := 0
	var held []Held
	for _, r := range runs {
		if !r.Recorded {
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
			held = append([]Held{}, rec.Quarantine...)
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
				l.Runs++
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
		out = append(out, *l)
	}
	slices.SortFunc(out, func(a, b TestLine) int {
		return cmp.Or(cmp.Compare(b.Flakes, a.Flakes), cmp.Compare(b.Failures, a.Failures), cmp.Compare(b.Seconds, a.Seconds), cmp.Compare(a.Name, b.Name))
	})
	return out
}

func median(v []float64) float64 {
	if len(v) == 0 {
		return 0
	}
	v = slices.Clone(v)
	slices.Sort(v)
	return v[len(v)/2]
}

// Week is one point of the metrics. A number nobody measured that week is absent, not zero.
type Week struct {
	Start     time.Time `json:"start"`
	Main      *float64  `json:"main"`      // share of the default branch's runs that passed
	Answer    *float64  `json:"answer"`    // median minutes to the first failure of a failed pull request run
	Whole     *float64  `json:"whole"`     // median minutes of a pull request's run
	Rounds    *float64  `json:"rounds"`    // mean runs a pull request took until it was green
	Standards float64   `json:"standards"` // runs that ended for standards' own reason
	Minutes   float64   `json:"minutes"`   // runner minutes
	Runs      int       `json:"runs"`
}

// metrics are weekly, over the last weeks, for one repository or all of them.
func metrics(runs []Run, weeks int, now time.Time) []Week {
	start := now.UTC().Truncate(24 * time.Hour)
	start = start.AddDate(0, 0, -int(start.Weekday()+6)%7-7*(weeks-1)) // a Monday
	out := make([]Week, weeks)
	type sums struct {
		mains, green  float64
		answer, whole []float64
		tries         map[string]float64
	}
	all := make([]sums, weeks)
	for i := range out {
		out[i].Start = start.AddDate(0, 0, 7*i)
		all[i].tries = map[string]float64{}
	}
	for _, r := range runs {
		i := int(r.Created.Sub(start).Hours() / (7 * 24))
		if r.Created.Before(start) || i >= weeks || r.Ended.IsZero() || r.State == "cancelled" {
			continue
		}
		w, s := &out[i], &all[i]
		w.Runs++
		w.Minutes += r.Minutes
		if r.State == "standards" {
			w.Standards++
			continue
		}
		switch r.Mode {
		case "main":
			s.mains++
			if r.State == "passed" {
				s.green++
			}
		case "pr":
			s.whole = append(s.whole, r.Ended.Sub(r.Created).Minutes())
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
			v := median(s.whole)
			out[i].Whole = &v
		}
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
