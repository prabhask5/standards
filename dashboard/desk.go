package main

import (
	"cmp"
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
// try` and the like. Whoever may write to a repository may have these done to it, and shows that each time, by a name
// that is pushed there; a request with an API token needs no more. Each is an action of the connector's (mcp_deeds.go).

// fromCheckout is what may be asked for there, of the repository or of its app. Nothing that merges, releases or takes back.
var fromCheckout = map[string]string{"join": "repo", "app": "app", "try": "app", "send": "app"}

// withToken is what lasts, and needs an API token of the owner's.
var withToken = map[string]string{"back": "app", "people": "", "share": "", "link": "", "unshare": ""}

// finding keeps nobody who is nobody from asking GitHub something, and them from asking it all the time.
type finding struct {
	mu   sync.Mutex
	last time.Time
}

func (f *finding) may(pause time.Duration) bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	if time.Since(f.last) < pause {
		return false
	}
	f.last = time.Now()
	return true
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
	in, err := s.who(r)
	if err != nil {
		w.Header().Set("Retry-After", "5")
		plain(w, errUntold.status, errUntold.text)
		return
	}
	kind, id := fromCheckout[said.Do], r.PathValue("id")
	of, lasts := withToken[said.Do]
	said.Session = strings.ToLower(said.Session)
	switch {
	case lasts && in.token == nil:
		plain(w, 403, "only the owner does that: under iPhone apps on "+s.address+", or with an API token of the dashboard in STANDARDS_TOKEN")
		return
	case lasts:
		kind = of
	case kind == "":
		plain(w, 400, "that is not done from a checkout")
		return
	}
	if lasts && kind == "" { // (of no repository)
		a := &agentAsk{s: s, me: in, ctx: r.Context()}
		a.in.With = said.With
		text, err := a.fromLine(said.Do)
		if err != nil {
			plain(w, 409, err.Error())
			return
		}
		sent(w, map[string]string{"says": text})
		return
	}
	if !aRepo.MatchString(said.Repository) || strings.Contains(said.Repository, "..") {
		plain(w, 400, "say which repository, as owner/name")
		return
	}
	for _, x := range s.repoList() { // (a checkout may write it otherwise than GitHub)
		if strings.EqualFold(x.Name, said.Repository) {
			said.Repository = x.Name
		}
	}
	me := in
	if in.token == nil { // (shown anew each time, whatever machine there is by that name)
		if !lineID.MatchString(id) || !aPrint.MatchString(said.Session) {
			plain(w, 400, "its session is no fingerprint of a secret")
			return
		}
		if !s.proving.TryLock() {
			plain(w, 503, "somebody else asks just now")
			return
		}
		ok := s.showsIt(w, r, &said.asksFor, id, said.Do == "join")
		s.proving.Unlock()
		if !ok {
			return
		}
		defer func() { go s.unnames(said.Repository, id, said.Session) }()
		me = who{token: &Token{Name: "standards, in a checkout of " + short(said.Repository)}}
	}
	if said.Do == "join" {
		if err := s.finds(r.Context(), said.Repository); err != nil {
			plain(w, 409, err.Error())
			return
		}
	}
	repo, err := s.known(said.Repository)
	if err != nil {
		plain(w, 403, "not a repository that is watched")
		return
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
	} else if text, err = a.act(lasts || said.Do == "join"); err == nil {
		text = map[string]string{"join": repo.Name + " is held to the standard from now on. Within a few minutes it has the workflow, the hook and its settings: " + s.address + "/repos/" + repo.Name,
			"try": "It is being signed, which takes a few minutes: " + a.s.address + a.in.Link, "send": "The owner's iPhones ring.", "back": said.With.Version + " comes out again, as the next version: " + a.s.address + a.in.Link}[said.Do]
	}
	if err != nil {
		plain(w, 409, err.Error())
		return
	}
	sent(w, map[string]string{"says": text})
}

// showsIt asks GitHub for the name. Where the App may not see the repository there is none, and that is what is said.
func (s *Server) showsIt(w http.ResponseWriter, r *http.Request, said *asksFor, id string, joins bool) bool {
	if _, err := s.known(said.Repository); err != nil {
		if !joins {
			plain(w, 403, "not a repository that is watched")
			return false
		}
		if !s.finding.may(findPause) {
			plain(w, 503, "somebody else asks just now")
			return false
		}
		var is struct {
			Name string `json:"full_name"`
		}
		if err := s.gh.Get(r.Context(), "repos/"+said.Repository, &is); err != nil {
			plain(w, 409, s.unseen(said.Repository))
			return false
		}
		said.Repository = cmp.Or(is.Name, said.Repository) // (it may have had another name)
	}
	return s.shown(w, r, said.Repository, id, said.Session)
}

var findPause = 2 * time.Second

// finds looks for a repository that was made a moment ago.
func (s *Server) finds(ctx context.Context, name string) error {
	if _, err := s.known(name); err == nil {
		return nil
	}
	if _, err := s.watch.repos(ctx); err != nil {
		return errors.New("GitHub cannot be asked now: try it again in a minute")
	}
	if _, err := s.known(name); err != nil {
		return errors.New(s.unseen(name))
	}
	return nil
}

// unseen says what the owner has to do where the App may not see a repository.
func (s *Server) unseen(name string) string {
	v, _ := s.store.Settings()
	if v.App == nil || v.App.Slug == "" {
		return fmt.Sprintf("this dashboard does not see %s: the token it was started with may not read it", name)
	}
	return fmt.Sprintf("the App %s may not see %s yet. Its owner lets it in on this page, under Repository access: https://github.com/apps/%s/installations/new. Then ask again", v.App.Slug, name, v.App.Slug)
}
