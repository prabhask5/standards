package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
)

// `standards setup dashboard`, run where a dashboard is already, gives it the owner's App from a terminal: nobody looks
// for a key or carries one. The terminal asks, the owner says yes on a page of the dashboard where they are signed in,
// and only that terminal, which knows the word it asked with, may bring it then.

const giveFor = 15 * time.Minute

// giving is the one terminal that asks now.
type giving struct {
	mu sync.Mutex
	asking
}

type asking struct {
	code, word, app, from string
	said                  string // yes or no
	until                 time.Time
}

// Giving is what the page asks about.
type Giving struct {
	App  string `json:"app"`
	From string `json:"from"` // the computer
	Said string `json:"said"`
	Now  string `json:"now"` // the App there is
}

const readable = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ" // none that looks like another

func easyWord() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	for i := range b {
		b[i] = readable[int(b[i])%len(readable)]
	}
	return string(b[:4]) + "-" + string(b[4:])
}

func (s *Server) giveRoutes(m *http.ServeMux) {
	m.HandleFunc("POST /hooks/setup/ask", s.giveAsk)
	m.HandleFunc("POST /hooks/setup/give", s.giveApp)
}

func (s *Server) giveAsk(w http.ResponseWriter, r *http.Request) {
	var in struct{ Word, App, From string }
	if json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&in) != nil || len(in.Word) < 32 {
		plain(w, 400, "not what standards setup asks")
		return
	}
	g := &s.giving
	g.mu.Lock()
	defer g.mu.Unlock()
	// (Anybody can ask, and nothing comes of it: the page is only shown to who opens its address. A second one takes the
	// place of the first, or a stranger could keep the owner's out.)
	g.asking = asking{code: easyWord(), word: fingerprint(in.Word), app: short100(in.App), from: short100(in.From), until: time.Now().Add(giveFor)}
	sent(w, map[string]string{"code": g.code})
}

func short100(s string) string {
	s = strings.Map(func(r rune) rune {
		if r < ' ' {
			return -1
		}
		return r
	}, s)
	return s[:min(len(s), 100)]
}

// giveSays is what the page shows; giveSay the owner's answer.
func (s *Server) giveSays(_ http.ResponseWriter, r *http.Request) (Giving, error) {
	v, err := s.store.Settings()
	if err != nil {
		return Giving{}, err
	}
	g := &s.giving
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.code == "" || g.code != r.PathValue("code") || time.Now().After(g.until) {
		return Giving{}, say{404, "Nobody asks for this any more. Run `standards setup dashboard` again.", 0}
	}
	out := Giving{App: g.app, From: g.from, Said: g.said}
	if v.App != nil {
		out.Now = v.App.Slug
	}
	return out, nil
}

// GiveDo is the answer.
type GiveDo struct {
	Yes bool `json:"yes"`
}

func (s *Server) giveSay(w http.ResponseWriter, r *http.Request) (Giving, error) {
	var in GiveDo
	if err := read(r, &in); err != nil {
		return Giving{}, err
	}
	if _, err := s.giveSays(w, r); err != nil {
		return Giving{}, err
	}
	s.giving.mu.Lock()
	s.giving.said = map[bool]string{true: "yes", false: "no"}[in.Yes]
	s.giving.mu.Unlock()
	return s.giveSays(w, r)
}

func (s *Server) giveApp(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Word string
		ID   int64
		Key  string
	}
	if json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&in) != nil {
		plain(w, 400, "not what standards setup gives")
		return
	}
	g := &s.giving
	g.mu.Lock()
	said, right := g.said, g.word != "" && fingerprint(in.Word) == g.word && time.Now().Before(g.until)
	if right && said == "yes" {
		g.asking = asking{} // once
	}
	g.mu.Unlock()
	switch {
	case !right:
		plain(w, 410, "nobody waits for this any more")
	case said == "":
		w.WriteHeader(202)
	case said == "no":
		plain(w, 403, "the owner said no")
	default:
		ctx, stop := context.WithTimeout(r.Context(), 50*time.Second)
		defer stop()
		err := s.useApp(ctx, in.ID, in.Key, true)
		s.done(r, "take the App a terminal gave", "the dashboard", err)
		if err != nil {
			plain(w, 409, err.Error())
			return
		}
		s.reconciles("") // the branch rules ask for this App's check from now on
		sent(w, map[string]bool{"done": true})
	}
}
