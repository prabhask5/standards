package main

import (
	"context"
	"encoding/json"
	"log/slog"
	"maps"
	"regexp"
	"slices"
	"strings"
	"time"
)

// The keeper starts what has to be started for every repository: the reconciler, as soon as a repository is made or its
// main moved, and every six hours for all of them; the nights; the run that signs a version of an iPhone app, once it is
// tagged; and the update of a copy of the framework, once there is a version. GitHub's own schedule is late or skipped on a busy day, and knows nothing of a new repository. It stays
// for whoever has no dashboard.

const (
	sweepEvery = 6 * time.Hour
	looksEvery = 10 * time.Minute             // for a new version of the framework, which nobody tells of
	nightHour  = 7*time.Hour + 31*time.Minute // UTC: neither full nor half, when everybody's begin
	nightEnds  = 8 * time.Hour                // so long after that it is no longer made up for, had this been off
)

// kept is what was started last, on the disk: a restart is no reason to start it again.
type kept struct {
	Swept time.Time `json:"swept"`
	Night string    `json:"night"`           // its day
	Newer string    `json:"newer,omitempty"` // the version whose update was started, and when
	Begun time.Time `json:"begun,omitzero"`
}

var iphoneTag = regexp.MustCompile(`^refs/tags/iphone-v\d`)

// starts begins what an event of GitHub's asks for.
func (s *Server) starts(kind string, body []byte) {
	var e struct {
		Action     string `json:"action"`
		Ref        string `json:"ref"`
		Deleted    bool   `json:"deleted"`
		Repository struct {
			Name    string `json:"name"`
			Full    string `json:"full_name"`
			Default string `json:"default_branch"`
			Fork    bool   `json:"fork"`
		} `json:"repository"`
		Run struct {
			Branch     string `json:"head_branch"`
			Conclusion string `json:"conclusion"`
		} `json:"workflow_run"`
		Added []struct {
			Full string `json:"full_name"`
		} `json:"repositories_added"`
	}
	if json.Unmarshal(body, &e) != nil {
		return
	}
	repo := e.Repository.Full
	switch {
	case kind == "push" && !e.Deleted && iphoneTag.MatchString(e.Ref):
		s.signs()
	case kind == "push" && !e.Deleted && !e.Repository.Fork && e.Ref == "refs/heads/"+e.Repository.Default,
		kind == "repository" && slices.Contains([]string{"created", "transferred", "unarchived"}, e.Action) && !e.Repository.Fork:
		// (A push of standards itself is looked after by its own CI; what is only carried has nothing to be held to.)
		if repo != s.watch.whose() && e.Repository.Name != postRepo {
			s.reconciles(short(repo))
		}
	case kind == "workflow_run" && e.Action == "completed" && e.Run.Branch == "standard/files" && e.Run.Conclusion == "success":
		s.reconciles(short(repo)) // the reconciler's own pull request passed: it merges it
	case kind == "installation_repositories" && e.Action == "added" && len(e.Added) == 1:
		if repo := e.Added[0].Full; repo != s.watch.whose() && short(repo) != postRepo {
			s.reconciles(short(repo))
		}
	case kind == "installation_repositories" && e.Action == "added" && len(e.Added) > 1, kind == "installation" && e.Action == "created":
		s.reconciles("")
	}
}

// reconciles has the reconciler look at one repository, or at all of them.
func (s *Server) reconciles(repo string) {
	go func() {
		ctx, done := context.WithTimeout(context.Background(), 30*time.Second)
		defer done()
		if whose := s.watch.whose(); whose != "" {
			if err := s.dispatch(ctx, whose, "reconcile.yml", "main", map[string]string{"repo": s.unnamed(ctx, whose, repo)}); err != nil {
				slog.Warn("the reconciler was not started, and looks within six hours", "repository", repo, "error", err)
			}
		}
	}()
}

// unnamed is how a repository is spoken of to a workflow of the standards repository, whose runs everybody can read:
// a private one by its number.
func (s *Server) unnamed(ctx context.Context, whose, repo string) string {
	var is struct {
		ID      int64
		Private bool
	}
	if owner, _, _ := strings.Cut(whose, "/"); repo != "" && s.gh.Get(ctx, "repos/"+owner+"/"+repo, &is) == nil && is.Private {
		return "id:" + itoa(is.ID)
	}
	return repo
}

// tendKeeper starts what is due.
func (s *Server) tendKeeper(ctx context.Context) {
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Minute):
			s.due(ctx, time.Now())
		}
	}
}

func (s *Server) due(ctx context.Context, now time.Time) {
	whose := s.watch.whose()
	if v, err := s.store.Settings(); err != nil || whose == "" || v.App == nil {
		return // GitHub's own schedule does it
	}
	var last kept
	if err := s.store.load("keeper.json", &last); err != nil {
		slog.Warn("what was started last cannot be read", "error", err)
	}
	was := last
	if now.Sub(last.Swept) >= sweepEvery {
		s.reconciles("")
		last.Swept = now
	}
	if now.Sub(s.upstream) >= looksEvery {
		s.upstream = now
		// (An update that broke off is started again with the next sweep, and by itself every hour.)
		if _, newer := s.version(ctx, whose); newer.sha != "" && (newer.sha != last.Newer || now.Sub(last.Begun) >= sweepEvery) {
			if err := s.dispatch(ctx, whose, "update.yml", "main", map[string]string{}); err != nil {
				slog.Warn("the update was not started, and starts itself within the hour", "error", err)
			} else {
				last.Newer, last.Begun = newer.sha, now
			}
		}
	}
	now = now.UTC()
	begins := now.Truncate(24 * time.Hour).Add(nightHour)
	if day := now.Format(time.DateOnly); day != last.Night && now.After(begins) {
		last.Night = day
		if now.Sub(begins) < nightEnds {
			s.night(ctx, begins)
		}
	}
	if last != was {
		if err := s.store.save("keeper.json", last); err != nil {
			slog.Error("what was started could not be kept", "error", err)
		}
	}
}

// night starts tonight's run in every repository that calls standards and has none yet.
func (s *Server) night(ctx context.Context, begins time.Time) {
	had, branch := map[string]bool{}, map[string]string{}
	s.watch.state.mu.RLock()
	for repo, runs := range s.watch.state.Runs {
		had[repo] = slices.ContainsFunc(runs, func(r Run) bool { return r.Mode == "nightly" && r.Created.After(begins.Add(-time.Hour)) })
	}
	for name, r := range s.watch.state.Repos {
		if r.Pipeline == "standards" {
			branch[name] = r.Default
		}
	}
	s.watch.state.mu.RUnlock()
	if is, err := s.standard(ctx); err == nil {
		for _, r := range is.Repos {
			if !r.Nightly || !r.Held {
				delete(branch, r.Name)
			}
		}
	}
	for _, name := range slices.Sorted(maps.Keys(branch)) {
		if had[name] {
			continue
		}
		if err := s.dispatch(ctx, name, "ci.yml", branch[name], map[string]string{"mode": "nightly"}); err != nil {
			slog.Warn("a night was not started; the reconciler starts it", "repository", name, "error", strings.TrimSpace(err.Error()))
		}
	}
}
