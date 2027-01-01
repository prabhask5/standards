package main

import "time"

// Record is what standards writes at the end of a run (ci/standards_ci/record.py). Only what is shown
// is read; the format grows and never changes a meaning.
type Record struct {
	Repository string    `json:"repository"`
	RunID      string    `json:"run_id"`
	Commit     string    `json:"commit"`
	Mode       string    `json:"mode"`
	Outcome    string    `json:"outcome"`
	Started    time.Time `json:"started"`
	Ended      time.Time `json:"ended"`
	Jobs       []JobRec  `json:"jobs"`
	Quarantine []Held    `json:"quarantine,omitempty"`
	Night      *Settled  `json:"night,omitempty"` // what it said of a night that failed
}

type JobRec struct {
	ID      string  `json:"id"`
	Suite   string  `json:"suite"`
	Tier    int     `json:"tier"`
	Seconds float64 `json:"runner_seconds"`
	Tests   []Test  `json:"tests"`
	Steps   []Step  `json:"steps"`
	Queue   float64 `json:"queue_seconds"`           // waited for a machine
	EndedAt float64 `json:"ended_seconds,omitempty"` // after the run began
	Hits    int     `json:"cache_hits,omitempty"`
	Misses  int     `json:"cache_misses,omitempty"`
}

type Test struct {
	ID       string  `json:"id,omitempty"`
	Name     string  `json:"name"`
	Seconds  float64 `json:"seconds"`
	Verdict  string  `json:"verdict" one:"passed,failed,flaky,quarantined,skipped,timed-out"`
	Attempts int     `json:"attempts"`
	File     string  `json:"file,omitempty"`
	Line     int     `json:"line,omitempty"`
	Message  string  `json:"message,omitempty"`
	Output   string  `json:"output,omitempty"`
	Command  string  `json:"command,omitempty"`
}

type Step struct {
	Name    string  `json:"name"`
	Seconds float64 `json:"seconds"`
	OK      bool    `json:"ok"`
	Tries   int     `json:"attempts,omitempty"`
	Error   string  `json:"error,omitempty"`
}

// Held is a quarantined test: since when, and how many clean runs it has had of the ones it needs.
type Held struct {
	Test  string `json:"test"`
	Since string `json:"since"`
	Clean int    `json:"clean"`
	Needs int    `json:"needs"`
}

// Failure is a failed test with the suite it belongs to.
type Failure struct {
	Suite string `json:"suite"`
	Test
}

// Run is one CI run of a repository.
type Run struct {
	Repo     string    `json:"repo"`
	ID       int64     `json:"id"`
	Attempt  int       `json:"attempt"`
	Title    string    `json:"title"`
	Branch   string    `json:"branch"`
	Commit   string    `json:"commit"`
	Event    string    `json:"event"`
	Mode     string    `json:"mode" one:"pr,main,nightly,release,one"`
	State    string    `json:"state" one:"queued,running,passed,failed,standards,cancelled"`
	Created  time.Time `json:"created"`
	Started  time.Time `json:"started"`
	Ended    time.Time `json:"ended,omitzero"`
	URL      string    `json:"url"`
	Pull     int       `json:"pull,omitempty"`
	PullIs   string    `json:"pull_is,omitempty" one:"closed,merged"` // what became of it; nothing for one that is open
	Recorded bool      `json:"recorded"`                              // the run's record is here
	Stopping bool      `json:"stopping,omitempty"`                    // it was asked to stop, and still goes on
	Adding   bool      `json:"adding,omitempty"`                      // everything passed: only the job that adds it up waits for a machine
	Held     bool      `json:"held,omitempty"`                        // it waits for another run of the same branch, not for a machine
	Again    bool      `json:"again,omitempty"`                       // nothing failed, something is missing: it is started again by itself
	Ours     bool      `json:"ours,omitempty"`                        // a night that failed only because standards has a newer version
	Checks   int64     `json:"checks,omitempty"`                      // the failed nightly run whose suites it runs again, on newer code
	Settled  *Settled  `json:"settled,omitempty"`                     // what it said of a failed night, as it ended
	// From the record: what the lists and the numbers need, without opening it.
	Tests     int      `json:"tests,omitempty"`
	Failed    int      `json:"failed,omitempty"`
	Flaky     int      `json:"flaky,omitempty"`
	Minutes   float64  `json:"minutes,omitempty"`
	Incidents []string `json:"incidents,omitempty"`  // standards' own steps that failed
	FirstFail float64  `json:"first_fail,omitempty"` // minutes to the first failed job
	Sums      *Sums    `json:"sums,omitempty"`
}

// heldUp says that it ended for a reason its repository could not fix. One in which something of the repository failed too
// is that repository's: it is red, whatever else went wrong in it.
func (r Run) heldUp() bool { return r.State == "standards" || r.Ours }

// Sums is what the metrics need of a run's record.
type Sums struct {
	Queue  float64            `json:"queue"`            // seconds its longest wait for a machine took
	Hits   int                `json:"hits,omitempty"`   // jobs that found their packages in the cache
	Misses int                `json:"misses,omitempty"` // and jobs that did not
	Again  map[string]int     `json:"again,omitempty"`  // what standards had to try again or gave up on
	Suites map[string]float64 `json:"suites,omitempty"` // minutes of each suite
	Tiers  map[int]float64    `json:"tiers,omitempty"`  // minutes until the last job of each tier ended
}

// Job is one of a run's, live.
type Job struct {
	ID      int64     `json:"id"`
	Name    string    `json:"name"`
	State   string    `json:"state"`
	Queued  time.Time `json:"queued"`
	Started time.Time `json:"started,omitzero"`
	Ended   time.Time `json:"ended,omitzero"`
	Runner  string    `json:"runner,omitempty"`
	URL     string    `json:"url"`
	Suites  []JobRec  `json:"suites,omitempty"`
}

// Pull is a pull request. Of one that is merged or closed only what a list shows is kept (state.go).
type Pull struct {
	Repo    string    `json:"repo"`
	Number  int       `json:"number"`
	Title   string    `json:"title"`
	Author  string    `json:"author"`
	Bot     bool      `json:"bot"`
	Draft   bool      `json:"draft"`
	State   string    `json:"state" one:"open,closed,merged"`
	Branch  string    `json:"branch"`
	Base    string    `json:"base"`
	Commit  string    `json:"commit"`
	Created time.Time `json:"created"`
	Updated time.Time `json:"updated"`
	Ended   time.Time `json:"ended,omitzero"` // when it was merged or closed
	Added   int       `json:"added"`
	Removed int       `json:"removed"`
	Files   int       `json:"files"`
	URL     string    `json:"url"`
	Merge   string    `json:"merge" one:"ready,checking,conflicts,behind,waiting,failing,standards,draft,review,finding"`
	CI      string    `json:"ci" one:"none,running,passed,failed,standards"`
	Review  string    `json:"review" one:"reviewed,due,open,none"` // by agents that did not write it (review.go)
	// Findings of that review are open.
	Findings int     `json:"findings,omitempty"`
	Checks   []Check `json:"checks,omitempty"`
	How      string  `json:"how,omitempty"` // GitHub's own word on whether it can merge
}

type Check struct {
	ID    int64     `json:"id"`
	Name  string    `json:"name"`
	State string    `json:"state"`
	URL   string    `json:"url,omitempty"`
	Ended time.Time `json:"ended,omitzero"`
}

// Repo is a repository standards manages.
type Repo struct {
	Name      string    `json:"name"`
	Private   bool      `json:"private"`
	About     string    `json:"about,omitempty"` // its description at GitHub
	Default   string    `json:"default"`
	Pushed    time.Time `json:"pushed"`
	Pipeline  string    `json:"pipeline" one:"standards,none"`
	Framework bool      `json:"framework,omitempty"` // it holds the pipeline the others call, and their settings
	Main      string    `json:"main"`                // the state of the default branch's last run
	MainRun   int64     `json:"main_run,omitempty"`
	Nightly   string    `json:"nightly,omitempty"`
	NightRun  int64     `json:"night_run,omitempty"`
	After     *After    `json:"after,omitempty"` // how that night stands since, where it failed
	Judged    *Judged   `json:"-"`
	Release   *Release  `json:"release,omitempty"`
	Since     int       `json:"since"` // commits on the default branch after the release
	Issues    []Issue   `json:"issues"`
	Suites    []Suite   `json:"suites"`
	Releases  bool      `json:"releases"`               // it says how it is released, so the dashboard can ask for one
	OnMerge   bool      `json:"on_merge,omitempty"`     // each merge that changes what ships is a release
	Releasing bool      `json:"releasing,omitempty"`    // one is being made, so no other can be asked for
	MakingRun int64     `json:"making_run,omitempty"`   // the run that makes it, once GitHub has one
	Asked     time.Time `json:"release_asked,omitzero"` // when one was asked for here
	OpenPulls int       `json:"open_pulls"`
	// What was put into quarantine or let out of it here, by test, for as long as no run has said so itself.
	Hands    map[string]Hand `json:"hands,omitempty"`
	Standard []Asked         `json:"standard"` // what of it is as the standard has it, as the reconciler last found it
}

type Suite struct {
	Systems []string `json:"systems,omitempty"` // those it runs on by night, where it is asked for each
	Name    string   `json:"name"`
	Tier    int      `json:"tier"`
	Tests   int      `json:"tests"`
	Seconds float64  `json:"seconds"`
}

// Asked is one thing the standard asks of a repository.
type Asked struct {
	Name  string `json:"name"`
	OK    bool   `json:"ok"`
	Says  string `json:"says,omitempty"`
	Pulls []int  `json:"pulls,omitempty"` // the pull requests that text names that are here too
	// Of the default branch's rule: the GitHub Apps it lets merge what is not green ("Merge anyway").
	Apps []int64 `json:"apps,omitzero"`
}

type Release struct {
	ID        int64     `json:"id"`
	Tag       string    `json:"tag"`
	Published time.Time `json:"published"`
	URL       string    `json:"url"`
	Draft     bool      `json:"draft"`
	Pre       bool      `json:"pre"`
}

type Issue struct {
	Repo    string    `json:"repo"`
	Number  int       `json:"number"`
	Title   string    `json:"title"`
	URL     string    `json:"url"`
	Created time.Time `json:"created"`
}

type Hand struct {
	In bool      `json:"in"`
	At time.Time `json:"at"`
}
