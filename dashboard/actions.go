package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"time"
)

// What the owner can do. Each is one or two calls to GitHub and is written into the audit log. Once GitHub has
// taken it the pages show what it changed (events.go, after), and GitHub is read again behind that.

var errNotThere = errors.New("there is nothing like that here")

type pullAction func(ctx context.Context, s *Server, p *Pull) error

func pullPath(p *Pull) string { return "repos/" + p.Repo + "/pulls/" + itoa(int64(p.Number)) }

func branchPath(p *Pull) string { return "repos/" + p.Repo + "/git/refs/heads/" + p.Branch }

var pullActions = map[string]pullAction{
	"merge": func(ctx context.Context, s *Server, p *Pull) error {
		shown := p.Commit
		for try := 0; p.Merge == "checking" && try < 4; try++ { // GitHub works it out within a second or two
			time.Sleep(700 * time.Millisecond)
			var err error
			if p, err = s.watch.pull(ctx, p.Repo, p.Number); err != nil {
				return err
			}
			if p.Commit != shown {
				return errMoved
			}
		}
		if p.Merge != "ready" {
			return fmt.Errorf("It cannot be merged now. %s.", words.NotYet[p.Merge])
		}
		return s.merge(ctx, p)
	},
	// Only where nothing of the change failed and standards or GitHub could not finish. The ruleset lets
	// the dashboard's App through where the owner turned this on (anyway.go).
	"merge-anyway": func(ctx context.Context, s *Server, p *Pull) error {
		if p.CI != "standards" && p.CI != "running" {
			return fmt.Errorf("only a pull request that waits for standards can be merged anyway: this one's CI is %s", p.CI)
		}
		for _, c := range p.Checks {
			if c.State == "failed" && !strings.HasSuffix(c.Name, "/ required") {
				return fmt.Errorf("%s failed: that is the change's own", c.Name)
			}
		}
		if err := s.mayAnyway(); err != nil {
			return err
		}
		return s.merge(ctx, p)
	},
	"update": func(ctx context.Context, s *Server, p *Pull) error {
		return s.gh.Send(ctx, http.MethodPut, pullPath(p)+"/update-branch", map[string]string{"expected_head_sha": p.Commit}, nil)
	},
	"close": func(ctx context.Context, s *Server, p *Pull) error {
		return s.gh.Send(ctx, http.MethodPatch, pullPath(p), map[string]string{"state": "closed"}, nil)
	},
	"reopen": func(ctx context.Context, s *Server, p *Pull) error {
		return s.gh.Send(ctx, http.MethodPatch, pullPath(p), map[string]string{"state": "open"}, nil)
	},
	"delete-branch": func(ctx context.Context, s *Server, p *Pull) error {
		if p.State == "open" {
			return errors.New("the pull request is open: its branch is still needed")
		}
		return s.gh.Send(ctx, http.MethodDelete, branchPath(p), nil, nil)
	},
	"revert": func(ctx context.Context, s *Server, p *Pull) error {
		if p.State != "merged" {
			return errors.New("only a merged pull request can be reverted")
		}
		var node struct {
			ID string `json:"node_id"`
		}
		if err := s.gh.Get(ctx, pullPath(p), &node); err != nil {
			return err
		}
		var said struct {
			Errors []struct {
				Message string `json:"message"`
			} `json:"errors"`
		}
		err := s.gh.Send(ctx, http.MethodPost, "graphql", map[string]any{
			"query":     `mutation($id: ID!) { revertPullRequest(input: {pullRequestId: $id}) { revertPullRequest { number } } }`,
			"variables": map[string]string{"id": node.ID}}, &said)
		if err == nil && len(said.Errors) > 0 {
			err = errors.New("GitHub: " + said.Errors[0].Message)
		}
		return err
	},
	"rerun": func(ctx context.Context, s *Server, p *Pull) error {
		for _, r := range s.watch.runsOf(p.Repo) {
			if r.Commit == p.Commit {
				return s.runAction(ctx, r, "rerun-failed")
			}
		}
		return errNotThere
	},
}

func names[T any](of map[string]T) []string { return slices.Sorted(maps.Keys(of)) }

func (s *Server) merge(ctx context.Context, p *Pull) error {
	return s.gh.Send(ctx, http.MethodPut, pullPath(p)+"/merge", map[string]string{"merge_method": "squash", "sha": p.Commit}, nil)
}

func (w *Watcher) runsOf(repo string) []Run {
	w.state.mu.RLock()
	defer w.state.mu.RUnlock()
	return slices.Clone(w.state.Runs[repo])
}

// What can be done to a run, and what GitHub calls it.
var runActions = map[string]string{"rerun": "rerun", "rerun-failed": "rerun-failed-jobs", "cancel": "cancel"}

func (s *Server) runAction(ctx context.Context, r Run, what string) error {
	path := runActions[what]
	if path == "" {
		return errNotThere
	}
	err := s.gh.Send(ctx, http.MethodPost, "repos/"+r.Repo+"/actions/runs/"+itoa(r.ID)+"/"+path, nil, nil)
	if err == nil {
		s.watch.afterRun(what, r)
	}
	return err
}

func (s *Server) dispatch(ctx context.Context, repo, workflow, branch string, inputs map[string]string) error {
	return s.gh.Send(ctx, http.MethodPost, "repos/"+repo+"/actions/workflows/"+workflow+"/dispatches", map[string]any{"ref": branch, "inputs": inputs}, nil)
}

var repoActions = []string{"nightly", "reconcile", "release", "suite", "withdraw"}

var releaseKinds = []string{"patch", "minor", "major", "pre"}

func (s *Server) repoAction(ctx context.Context, repo Repo, what string, args RepoDo) error {
	switch what {
	case "nightly":
		return s.dispatch(ctx, repo.Name, "ci.yml", repo.Default, map[string]string{"mode": "nightly"})
	case "suite":
		return s.oneSuite(ctx, repo, args.Suite, args.System, args.Ref)
	case "reconcile":
		return s.dispatch(ctx, s.watch.whose(), "reconcile.yml", "main", map[string]string{"repo": short(repo.Name)})
	case "release":
		if !slices.Contains(releaseKinds, args.Kind) {
			return errors.New("a release is a patch, a minor, a major or a pre-release")
		}
		if !repo.Releases {
			return errors.New("this repository does not say how it is released ([release] in tests/ci.toml)")
		}
		if err := s.watch.claim(ctx, repo.Name); err != nil {
			return err
		}
		err := s.dispatch(ctx, repo.Name, "ci.yml", repo.Default, map[string]string{"mode": "release", "release": args.Kind})
		if err != nil {
			s.watch.unclaim(repo.Name)
			return err
		}
		return nil
	case "withdraw":
		// Installers and updaters no longer see it, and "latest" is the one before.
		if repo.Release == nil || args.Tag != repo.Release.Tag {
			return errors.New("that is not the latest release any more")
		}
		err := s.gh.Send(ctx, http.MethodPatch, "repos/"+repo.Name+"/releases/"+itoa(repo.Release.ID), map[string]bool{"draft": true}, nil)
		if err == nil {
			s.watch.set(repo.Name, func(r *Repo) { r.Release, r.Since = nil, 0 })
		}
		return err
	}
	return errNotThere
}

// oneSuite runs a suite by itself on the default branch or on a pull request's.
func (s *Server) oneSuite(ctx context.Context, repo Repo, suite, system, ref string) error {
	at := slices.IndexFunc(repo.Suites, func(x Suite) bool { return x.Name == suite })
	if at < 0 {
		return errors.New("this repository has no suite of that name")
	}
	if system != "" {
		if !slices.Contains(repo.Suites[at].Systems, system) {
			return errors.New(suite + " does not run on " + system)
		}
		suite += "@" + system
	}
	if ref == "" {
		ref = repo.Default
	}
	s.watch.state.mu.RLock()
	known := ref == repo.Default
	for _, p := range s.watch.state.Pulls {
		known = known || p.Repo == repo.Name && p.State == "open" && p.Branch == ref
	}
	s.watch.state.mu.RUnlock()
	if !known {
		return errors.New("that branch has no open pull request")
	}
	err := s.dispatch(ctx, repo.Name, "ci.yml", ref, map[string]string{"suite": suite})
	var no *Refusal
	if errors.As(err, &no) && no.Status == 422 {
		return errors.New("that branch has a ci.yml that cannot run one suite yet: merge " + repo.Default + " into it")
	}
	return err
}

// Hold is what the owner says about quarantine, kept as a variable of the repository, where every run
// reads it: tests put there by hand, and tests let out though standards would keep them.
type Hold struct {
	Add     []string `json:"add"`
	Release []string `json:"release"`
	// When each was let out. What it did before no longer counts, and it can come back.
	At map[string]time.Time `json:"at,omitempty"`
}

const holdVariable = "STANDARDS_QUARANTINE"

// held reads it.
func (w *Watcher) held(ctx context.Context, repo string) (h Hold, err error) {
	var v struct {
		Value string `json:"value"`
	}
	h = Hold{Add: []string{}, Release: []string{}}
	if err := w.gh.Get(ctx, "repos/"+repo+"/actions/variables/"+holdVariable, &v); missing(err) {
		return h, nil
	} else if err != nil {
		return h, err
	}
	if v.Value != "" {
		if err := json.Unmarshal([]byte(v.Value), &h); err != nil {
			return h, fmt.Errorf("the variable %s of %s is not JSON: %w", holdVariable, repo, err)
		}
	}
	return h, nil
}

// setVariable writes a variable of a repository, whether there is one yet or not.
func (g *GitHub) setVariable(ctx context.Context, repo, name, value string) error {
	path, body := "repos/"+repo+"/actions/variables", map[string]string{"name": name, "value": value}
	err := g.Send(ctx, http.MethodPatch, path+"/"+name, body, nil)
	if missing(err) {
		err = g.Send(ctx, http.MethodPost, path, body, nil)
	}
	return err
}

func (s *Server) quarantine(ctx context.Context, repo string, in bool, tests ...string) error {
	h, err := s.watch.held(ctx, repo)
	if err != nil {
		return err
	}
	out := func(l []string) []string {
		return slices.DeleteFunc(slices.Clone(l), func(x string) bool { return slices.Contains(tests, x) })
	}
	h.Add, h.Release = out(h.Add), out(h.Release)
	if h.At == nil {
		h.At = map[string]time.Time{}
	}
	now := time.Now().UTC().Truncate(time.Second)
	for _, test := range tests {
		if in {
			h.Add = append(h.Add, test)
			delete(h.At, test)
		} else {
			h.Release = append(h.Release, test)
			h.At[test] = now
		}
	}
	value, err := json.Marshal(h)
	if err != nil {
		return err
	}
	if err = s.gh.setVariable(ctx, repo, holdVariable, string(value)); err == nil {
		s.watch.set(repo, func(r *Repo) {
			hands := map[string]Hand{}
			for k, v := range r.Hands {
				if time.Since(v.At) < 7*24*time.Hour {
					hands[k] = v
				}
			}
			for _, test := range tests {
				hands[test] = Hand{in, time.Now().UTC()}
			}
			r.Hands = hands
		})
	}
	return err
}

// Channel is the tag every repository calls standards at.
type Channel struct {
	Tag    string   `json:"tag"`
	Commit string   `json:"commit"`
	Behind int      `json:"behind"` // commits of main it has not taken
	Past   []Commit `json:"past"`   // main's last commits, where it can be moved back to
}

type Commit struct {
	SHA     string `json:"sha"`
	Title   string `json:"title"`
	Pull    int    `json:"pull,omitempty"` // it was made of, where that is here too
	At      string `json:"at"`
	Current bool   `json:"current"`
	Newer   bool   `json:"newer"`
}

func (s *Server) channel(ctx context.Context) (*Channel, error) {
	var ref struct {
		Object struct {
			SHA string `json:"sha"`
		} `json:"object"`
	}
	c := &Channel{Tag: "v2", Past: []Commit{}}
	var list []struct {
		SHA    string `json:"sha"`
		Commit struct {
			Message   string `json:"message"`
			Committer struct {
				Date string `json:"date"`
			} `json:"committer"`
		} `json:"commit"`
	}
	if err := together(func() error { return s.gh.Get(ctx, "repos/"+s.watch.whose()+"/git/ref/tags/v2", &ref) },
		func() error { return s.gh.Get(ctx, "repos/"+s.watch.whose()+"/commits?per_page=30", &list) }); err != nil {
		return nil, err
	}
	for _, g := range list {
		title, _, _ := strings.Cut(g.Commit.Message, "\n")
		c.Past = append(c.Past, Commit{SHA: g.SHA, Title: title, Pull: s.watch.madeOf(s.watch.whose(), title), At: g.Commit.Committer.Date})
	}
	return c.at(ref.Object.SHA), nil
}

// at is the same list with the tag on another commit of it.
func (c *Channel) at(commit string) *Channel {
	c.Commit, c.Behind = commit, 0
	newer := true
	for i := range c.Past {
		x := &c.Past[i]
		x.Current = x.SHA == commit
		newer = newer && !x.Current
		if x.Newer = newer; newer {
			c.Behind++
		}
	}
	return c
}

var sha = regexp.MustCompile(`^[0-9a-f]{40}$`)

// moveChannel puts the tag on another commit of main: back when a change of standards did harm.
func (s *Server) moveChannel(ctx context.Context, to string) (*Channel, error) {
	c, err := s.channel(ctx)
	if err != nil {
		return nil, err
	}
	if !sha.MatchString(to) || !slices.ContainsFunc(c.Past, func(x Commit) bool { return x.SHA == to }) {
		return nil, errors.New("that is not one of the last commits of standards' main")
	}
	err = s.gh.Send(ctx, http.MethodPatch, "repos/"+s.watch.whose()+"/git/refs/tags/v2", map[string]any{"sha": to, "force": true}, nil)
	if err != nil {
		return nil, err
	}
	return c.at(to), nil
}

var bump = regexp.MustCompile(`(?i)\bfrom v?(\d+)\.(\d+)\.(\d+)\S* to v?(\d+)\.(\d+)\.(\d+)\b`)

// patchBump says whether a Dependabot pull request only raises patch versions.
func patchBump(p *Pull) bool {
	if p.Author != "dependabot[bot]" {
		return false
	}
	m := bump.FindStringSubmatch(p.Title)
	return m != nil && m[1] == m[4] && m[2] == m[5]
}
