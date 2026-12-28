package main

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// How a failed night stands after it. What decides it is standards' (ci/standards_ci/night.py): each run that has a say
// writes into its record what is left of that night. Here it is read, and shown together with the check that goes on.

const (
	checkTitle = "Nightly fix: "  // what templates/ci.yml calls a check
	checkSoon  = 20 * time.Minute // what may lie between a run that asks for a check and that check
)

// Proof is a suite that failed at night, and the run in which it passed since.
type Proof struct {
	Suite string `json:"suite"` // `name`, or `name@system`
	Run   int64  `json:"run"`
}

// Settled is what a run said of a failed night, as it ended.
type Settled struct {
	Of    int64    `json:"of"`   // the nightly run
	Left  []string `json:"left"` // what has not passed since
	Fixed []Proof  `json:"fixed"`
	Gone  []string `json:"gone"`           // what is no suite any more
	Next  []string `json:"next,omitempty"` // what it has checked now, in a run of its own
}

// UnmarshalJSON reads it from a record as well, where ids are text and `fixed` is by suite.
func (s *Settled) UnmarshalJSON(data []byte) error {
	type plain Settled
	if json.Unmarshal(data, (*plain)(s)) == nil {
		return nil
	}
	var in struct {
		Of         string
		Left, Gone []string
		Next       []string
		Fixed      map[string]struct{ Run string }
	}
	if err := json.Unmarshal(data, &in); err != nil {
		return err
	}
	of, err := strconv.ParseInt(in.Of, 10, 64)
	*s = Settled{Of: of, Left: orNone(in.Left), Gone: orNone(in.Gone), Next: in.Next, Fixed: []Proof{}}
	for suite, x := range in.Fixed {
		run, _ := strconv.ParseInt(x.Run, 10, 64)
		s.Fixed = append(s.Fixed, Proof{suite, run})
	}
	slices.SortFunc(s.Fixed, func(a, b Proof) int { return cmp.Compare(a.Suite, b.Suite) })
	return err
}

func orNone(x []string) []string { return append([]string{}, x...) }

// After is how a night that failed stands now.
type After struct {
	State string   `json:"state" one:"failed,checking,fixed"`
	Run   int64    `json:"run,omitempty"` // the check that goes on (or the run that asks for one), else the run that said this
	Left  []string `json:"left"`          // the suites that have not passed since, as `name` or `name@system`
	Fixed []Proof  `json:"fixed"`
	Gone  []string `json:"gone"`
	Held  bool     `json:"held,omitempty"` // standards could not finish the last check: nothing new failed
	Off   string   `json:"off,omitempty"`  // why what is left cannot be checked now
}

// ofParts is the end of a job's id where its suite is split.
var ofParts = regexp.MustCompile(`-\d+of\d+$`)

func (r Run) checksNight() bool { return r.Mode == "one" && strings.HasPrefix(r.Title, checkTitle) }

// failedUnits are the suites a night leaves to prove, each with its system: those that failed, and those standards
// could not finish.
func failedUnits(rec *Record) []string {
	out := []string{}
	for _, j := range rec.Jobs {
		bad := slices.ContainsFunc(j.Tests, func(t Test) bool { return t.Verdict == "failed" || t.Verdict == "timed-out" }) || slices.ContainsFunc(j.Steps, func(s Step) bool { return !s.OK })
		if !bad {
			continue
		}
		name := j.Suite
		if on, has := strings.CutPrefix(ofParts.ReplaceAllString(j.ID, ""), j.Suite+"-"); has {
			name += "@" + on
		}
		if !slices.Contains(out, name) {
			out = append(out, name)
		}
	}
	slices.Sort(out)
	return out
}

// after is how the night stands, from all the runs of its repository, the newest first.
func after(all []Run, night Run, now time.Time) *After {
	if night.Mode != "nightly" || night.State != "failed" {
		return nil
	}
	out := &After{State: "failed", Left: []string{}, Fixed: []Proof{}, Gone: []string{}}
	var said, check *Run
	for i, r := range all {
		if r.Settled != nil && r.Settled.Of == night.ID && (said == nil || r.Ended.After(said.Ended)) {
			said = &all[i]
		}
		if check == nil && r.checksNight() && r.Checks == night.ID {
			check = &all[i]
		}
	}
	if said != nil {
		out.Left, out.Fixed, out.Gone = said.Settled.Left, said.Settled.Fixed, said.Settled.Gone
		if said.ID != night.ID {
			out.Run = said.ID
		}
	}
	switch {
	case said != nil && len(out.Left) == 0:
		out.State = "fixed"
	case check != nil && (check.Ended.IsZero() && !check.Stopping || check.State == "standards" && check.Again):
		out.State, out.Run = "checking", check.ID
	case said != nil && len(said.Settled.Next) > 0 && (check == nil || check.Created.Before(said.Ended.Add(-time.Minute))) && now.Sub(said.Ended) < checkSoon:
		out.State, out.Run = "checking", said.ID
	case check != nil && check.State == "standards":
		out.Held, out.Run = true, check.ID
	}
	return out
}

// nights says of each check which night it is of, where its record does not: the last one before it that ended. Call it
// with the state locked.
func nights(all []Run) {
	for i := range all {
		if !all[i].checksNight() || all[i].Checks != 0 {
			continue
		}
		for _, r := range all[i+1:] {
			if r.Mode == "nightly" && r.State != "cancelled" && !r.Ended.IsZero() {
				all[i].Checks = r.ID
				break
			}
		}
	}
}

// about is what a push or the first page says of what is left.
func (a *After) about() string {
	switch {
	case a.Held:
		return "Nothing new failed, but standards could not finish the check of " + strings.Join(a.Left, ", ") + "."
	case a.Run != 0 && len(a.Left) > 0:
		return "Still to pass: " + strings.Join(a.Left, ", ") + "."
	}
	return "Everything, on every system, once a night."
}

// settled tells the owner how a night went on, once for each run that has a say.
func (n *Notifier) settled(r Run, night *After) {
	if r.Settled == nil || night == nil || time.Since(r.Ended) > news {
		return
	}
	x := Notice{Kind: "ci", What: "nightly", Mood: "good", Title: short(r.Repo) + ": the nightly is fixed", Text: "Everything that failed has passed since.",
		Link: "/runs/" + r.Repo + "/" + itoa(r.ID), URL: r.URL, Repo: r.Repo, Run: r.ID}
	switch {
	case night.State == "fixed" && night.Run == r.ID:
		n.say("night "+r.Repo+itoa(r.Settled.Of), x)
	case r.checksNight() && r.State == "failed":
		x.Mood, x.Title, x.Text = "bad", short(r.Repo)+": the nightly still fails", n.why(r)
		n.say("run "+itoa(r.ID)+"."+itoa(int64(r.Attempt)), x)
	}
}

// waited looks again at the nights whose check was to begin and has not: with no event, only time tells.
func (w *Watcher) waited() {
	w.state.mu.Lock()
	for name, r := range w.state.Repos {
		if r.After != nil && r.After.State == "checking" {
			w.headline(name)
		}
	}
	w.state.mu.Unlock()
	w.show()
}

// checkNight starts the check of what is left of the last night, on the default branch as it is now.
func (s *Server) checkNight(ctx context.Context, repo Repo) error {
	switch a := repo.After; {
	case a == nil || a.State == "fixed":
		return errors.New("no nightly run is left that failed")
	case a.State == "checking":
		return errors.New("it is being checked already")
	case a.Off != "":
		return errors.New(a.Off)
	default:
		err := s.dispatch(ctx, repo.Name, "ci.yml", repo.Default, map[string]string{"suite": strings.Join(a.Left, ", "), "night": itoa(repo.NightRun)})
		var no *Refusal
		if errors.As(err, &no) && no.Status == 422 {
			return errors.New("its ci.yml cannot check a nightly yet: standards brings the newest one in a pull request")
		}
		return err
	}
}
