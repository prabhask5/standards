package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"
)

// What the command has the dashboard do, from a checkout (ci/standards_ci/desk.py): `standards join`, `standards iphone
// try` and the like. Whoever may write to a repository may have these done to it, and shows that as for a machine
// (line.go, `may`); a request with an API token needs no more. Each is an action of the connector's (mcp_deeds.go).

// fromCheckout is what may be asked for there, of the repository or of its app. Nothing that merges, releases or takes back.
var fromCheckout = map[string]string{"join": "repo", "app": "app", "try": "app", "send": "app", "back": "app"}

type finding struct {
	mu   sync.Mutex
	last time.Time
}

func (s *Server) lineDoes(w http.ResponseWriter, r *http.Request) {
	var said struct {
		asksFor
		Do   string `json:"do"`
		With Args   `json:"with"`
	}
	if !lettered(w, r, &said) {
		return
	}
	kind := fromCheckout[said.Do]
	if kind == "" {
		plain(w, 400, "that is not done from a checkout")
		return
	}
	if said.Do == "join" {
		if err := s.finds(r.Context(), said.Repository); err != nil {
			plain(w, 409, err.Error())
			return
		}
	}
	me := who{token: &Token{Name: "standards, in a checkout of " + short(said.Repository)}}
	repo, err := s.known(said.Repository)
	if in, _ := s.who(r); in.token != nil {
		if me = in; err != nil {
			plain(w, 403, "not a repository that is watched")
			return
		}
	} else {
		var ok bool
		if repo, _, ok = s.may(w, r, r.PathValue("id"), &said.asksFor); !ok {
			return
		}
		defer func() { go s.unnames(repo.Name, r.PathValue("id"), said.Session) }()
	}
	a := &agentAsk{s: s, me: me, ctx: r.Context()}
	a.in.Link, a.in.Do, a.in.With = repo.Name, said.Do, said.With
	if kind == "app" {
		all := s.phones()
		at := slices.IndexFunc(all.Apps, func(x PhoneApp) bool { return x.Repo == repo.Name })
		if at < 0 {
			plain(w, 409, repo.Name+" has no iPhone app here yet: the first one comes with a pull request that has ios/ in it")
			return
		}
		a.in.Link = "/apps/" + all.Apps[at].ID
	}
	var text string
	if said.Do == "app" {
		text, err = a.open()
		text, _, _ = strings.Cut(text, "\n\nWith standards_do")
	} else if text, err = a.act(said.Do == "back" || said.Do == "join"); err == nil {
		text = map[string]string{"join": repo.Name + " is held to the standard from now on. Within a few minutes it has the workflow, the hook and its settings: " + s.address + "/repos/" + repo.Name,
			"try": "It is being signed, which takes a few minutes: " + a.s.address + a.in.Link, "send": "The owner's iPhones ring.", "back": said.With.Version + " comes out again, as the next version: " + a.s.address + a.in.Link}[said.Do]
	}
	if err != nil {
		plain(w, 409, err.Error())
		return
	}
	sent(w, map[string]string{"says": text})
}

// finds looks for a repository that was made a moment ago, and says what the owner has to do where the App may not see it.
func (s *Server) finds(ctx context.Context, name string) error {
	if _, err := s.known(name); err == nil {
		return nil
	}
	if s.finding.mu.TryLock() {
		defer s.finding.mu.Unlock()
		if time.Since(s.finding.last) > 5*time.Second { // (whoever is nobody cannot have GitHub asked all the time)
			s.finding.last = time.Now()
			if _, err := s.watch.repos(ctx); err != nil {
				return errors.New("GitHub cannot be asked now: try it again in a minute")
			}
			s.watch.poke("*")
		}
	}
	if _, err := s.known(name); err == nil {
		return nil
	}
	v, _ := s.store.Settings()
	if v.App == nil || v.App.Slug == "" {
		return fmt.Errorf("this dashboard does not see %s: the token it was started with may not read it", name)
	}
	return fmt.Errorf("the App %s may not see %s yet. Its owner lets it in on this page, under Repository access: https://github.com/apps/%s/installations/new. Then ask again", v.App.Slug, name, v.App.Slug)
}
