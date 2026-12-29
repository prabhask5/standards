package main

import (
	"cmp"
	"context"
	"crypto"
	"crypto/hmac"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"
)

// What each test of a run did, as it ends, from the jobs themselves (ci/standards_ci/live.py). It is only
// ever shown, beside a run that goes on: what became of the run is read from GitHub. So it lives in
// memory, and what a repository could make up about its own tests would harm nobody.
//
// A run's plan, in which nothing of a repository runs, shows a word GitHub signed for it and gets a token
// for that run alone; its jobs send with that.

const (
	audience   = "standards-dashboard"
	keptRunsOf = 60 // runs whose tests are remembered
	keptLast   = 40 // of each job's tests, the newest that are shown by name
)

// Tests is one job's, while it runs.
type Tests struct {
	Job     string    `json:"job"`
	Suite   string    `json:"suite"`
	Began   time.Time `json:"began"`
	Passed  int       `json:"passed"`
	Failed  int       `json:"failed"`
	Skipped int       `json:"skipped"`
	Ended   bool      `json:"ended"`
	Doing   string    `json:"doing"`  // the step it is at before its tests, or nothing
	Steps   []Step    `json:"steps"`  // those that have ended, in their order, without what they printed
	Last    []Seen    `json:"last"`   // the newest first
	Broken  []Seen    `json:"broken"` // those that failed, in the order they did
}

type Seen struct {
	Name    string  `json:"name"`
	Verdict string  `json:"verdict"`
	Seconds float64 `json:"seconds"`
}

type Progress struct {
	Issuer
	mu    sync.Mutex
	runs  map[string]map[string]*Tests // owner/name/id → job
	order []string
}

// Issuer signs words for this dashboard, with keys it publishes: GitHub, and the page iPhone apps are
// installed from.
type Issuer struct {
	keyed  sync.Mutex
	issuer string
	keys   map[string]*rsa.PublicKey
	read   time.Time
}

// by is the issuer at an address. Where that is another one than before, its keys are other ones too.
func (p *Issuer) by(address string) *Issuer {
	p.keyed.Lock()
	defer p.keyed.Unlock()
	if p.issuer != address {
		p.issuer, p.keys, p.read = address, map[string]*rsa.PublicKey{}, time.Time{}
	}
	return p
}

// newProgress: GitHub signs as itself at api.github.com, and as the server it is elsewhere.
func newProgress(api string) *Progress {
	issuer := "https://token.actions.githubusercontent.com"
	if !strings.Contains(api, "://api.github.com") {
		issuer = strings.TrimSuffix(api, "/api/v3") + "/_services/token"
	}
	p := &Progress{runs: map[string]map[string]*Tests{}}
	p.by(issuer)
	return p
}

// claims of a signed word: whose it is, and which job GitHub signs it for.
type claims struct {
	Issuer       string `json:"iss"`
	Audience     string `json:"aud"`
	Expires      int64  `json:"exp"`
	Repository   string `json:"repository"`
	RepositoryID string `json:"repository_id"`
	Run          string `json:"run_id"`
	Workflow     string `json:"job_workflow_ref"`
	Event        string `json:"event_name"`
}

var errNotSigned = errors.New("not signed by GitHub for this dashboard")

// signedBy reads a token (a JWT, RS256) and checks it.
func (p *Issuer) signedBy(ctx context.Context, token string, now time.Time) (*claims, error) {
	return p.signedFor(ctx, token, audience, now)
}

// signedFor is the same, of a word that was made for another reader than `audience`.
func (p *Issuer) signedFor(ctx context.Context, token, reader string, now time.Time) (*claims, error) {
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return nil, errNotSigned
	}
	var head struct {
		Alg string `json:"alg"`
		Kid string `json:"kid"`
	}
	var c claims
	for i, into := range []any{&head, &c} {
		raw, err := base64.RawURLEncoding.DecodeString(parts[i])
		if err != nil || json.Unmarshal(raw, into) != nil {
			return nil, errNotSigned
		}
	}
	sig, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil || head.Alg != "RS256" {
		return nil, errNotSigned
	}
	key, err := p.key(ctx, head.Kid, now)
	if err != nil {
		return nil, err
	}
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if rsa.VerifyPKCS1v15(key, crypto.SHA256, sum[:], sig) != nil || c.Issuer != p.issuer || c.Audience != reader || now.Unix() > c.Expires {
		return nil, errNotSigned
	}
	return &c, nil
}

// key is one of the issuer's, read again when a new one is named, a minute apart at the most.
func (p *Issuer) key(ctx context.Context, id string, now time.Time) (*rsa.PublicKey, error) {
	p.keyed.Lock()
	defer p.keyed.Unlock()
	if k := p.keys[id]; k != nil {
		return k, nil
	}
	if now.Sub(p.read) < time.Minute {
		return nil, errNotSigned
	}
	p.read = now
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, p.issuer+"/.well-known/jwks", nil)
	if err != nil {
		return nil, err
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	var got struct {
		Keys []struct{ Kid, N, E string } `json:"keys"`
	}
	if err := json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&got); err != nil {
		return nil, err
	}
	for _, k := range got.Keys {
		n, err1 := base64.RawURLEncoding.DecodeString(k.N)
		e, err2 := base64.RawURLEncoding.DecodeString(k.E)
		if err1 == nil && err2 == nil {
			p.keys[k.Kid] = &rsa.PublicKey{N: new(big.Int).SetBytes(n), E: int(new(big.Int).SetBytes(e).Int64())}
		}
	}
	if k := p.keys[id]; k != nil {
		return k, nil
	}
	return nil, errNotSigned
}

func bearer(r *http.Request) string {
	return strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
}

// word is a run's token: it says nothing but that this dashboard gave it for that run.
func (s *Server) word(repo, run string) (string, error) {
	v, err := s.store.Settings()
	if err != nil {
		return "", err
	}
	key := v.RunKey
	if key == "" {
		err = s.store.Change(func(v *Settings) error {
			if v.RunKey == "" {
				v.RunKey = random(32)
			}
			key = v.RunKey
			return nil
		})
	}
	m := hmac.New(sha256.New, []byte(key))
	fmt.Fprintf(m, "%s/%s", repo, run)
	return hex.EncodeToString(m.Sum(nil)), err
}

// hookRun: a run begins, and shows that it is one of standards' in a repository that is watched.
func (s *Server) hookRun(w http.ResponseWriter, r *http.Request) {
	c, err := s.progress.signedBy(r.Context(), bearer(r), time.Now())
	if err != nil {
		plain(w, 401, "not signed by GitHub for this dashboard")
		return
	}
	s.watch.state.mu.RLock()
	known := s.watch.state.Repos[c.Repository]
	s.watch.state.mu.RUnlock()
	if known == nil || (s.watch.whose() != "" && !strings.HasPrefix(c.Workflow, s.watch.whose()+"/.github/workflows/standards.yml@")) {
		plain(w, 403, "not a run of standards in a repository that is watched")
		return
	}
	token, err := s.word(c.Repository, c.Run)
	if err != nil {
		plain(w, 503, "the settings cannot be written")
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]string{"token": token})
}

// letter is what a job sends every few seconds.
type letter struct {
	Repository string            `json:"repository"`
	Run        int64             `json:"run_id"`
	Job        string            `json:"job"`
	Suite      string            `json:"suite"`
	Doing      string            `json:"doing"`
	Steps      []json.RawMessage `json:"steps"` // [name, seconds, whether it went well, tries]
	Tests      []json.RawMessage `json:"tests"` // [name, verdict, seconds]
	Ended      bool              `json:"ended"`
}

func (s *Server) hookProgress(w http.ResponseWriter, r *http.Request) {
	var l letter
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&l); err != nil {
		plain(w, 400, "not a letter of a job's")
		return
	}
	want, err := s.word(l.Repository, itoa(l.Run))
	if err != nil || !hmac.Equal([]byte(want), []byte(bearer(r))) {
		plain(w, 401, "not this run's token")
		return
	}
	run := fmt.Sprintf("%s/%d", l.Repository, l.Run)
	for _, changed := range s.progress.take(run, l, time.Now()) {
		s.hub.tell("live:" + changed)
	}
	plain(w, 200, "ok")
}

// take keeps a letter, and says of which runs that changed something: of its own, and of one that is forgotten for it.
func (p *Progress) take(run string, l letter, now time.Time) (changed []string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.runs[run] == nil {
		p.runs[run] = map[string]*Tests{}
		p.order = append(p.order, run)
		for len(p.order) > keptRunsOf {
			delete(p.runs, p.order[0])
			changed = append(changed, p.order[0])
			p.order = p.order[1:]
		}
	}
	t := p.runs[run][l.Job]
	if t == nil || t.Ended && !l.Ended { // a job that is tried again starts from nothing
		if len(p.runs[run]) >= 300 {
			return changed
		}
		t = &Tests{Job: cut(l.Job, 200), Suite: cut(l.Suite, 200), Began: now.UTC(), Steps: []Step{}, Last: []Seen{}, Broken: []Seen{}}
		p.runs[run][l.Job] = t
	}
	for _, raw := range l.Tests {
		var one []any
		if json.Unmarshal(raw, &one) != nil || len(one) != 3 {
			continue
		}
		name, _ := one[0].(string)
		verdict, _ := one[1].(string)
		seconds, _ := one[2].(float64)
		seen := Seen{cut(name, 300), verdict, seconds}
		switch verdict {
		case "passed":
			t.Passed++
		case "skipped":
			t.Skipped++
		default:
			t.Failed++
			if len(t.Broken) < 100 {
				t.Broken = append(t.Broken, seen)
			}
		}
		t.Last = append([]Seen{seen}, t.Last[:min(len(t.Last), keptLast-1)]...)
	}
	for _, raw := range l.Steps {
		var one []any
		if json.Unmarshal(raw, &one) != nil || len(one) != 4 || len(t.Steps) >= 100 {
			continue
		}
		name, _ := one[0].(string)
		seconds, _ := one[1].(float64)
		good, _ := one[2].(bool)
		tries, _ := one[3].(float64)
		t.Steps = append(t.Steps, Step{Name: cut(name, 200), Seconds: seconds, OK: good, Tries: int(tries)})
	}
	if t.Doing, t.Ended = cut(l.Doing, 200), l.Ended; t.Ended {
		t.Doing = ""
	}
	return append(changed, run)
}

func cut(s string, most int) string {
	if len(s) > most {
		return s[:most]
	}
	return s
}

// of is what the jobs of a run have said so far.
func (p *Progress) of(run string) []Tests {
	p.mu.Lock()
	defer p.mu.Unlock()
	out := []Tests{}
	for _, t := range p.runs[run] {
		one := *t
		one.Last, one.Broken, one.Steps = slices.Clone(t.Last), slices.Clone(t.Broken), slices.Clone(t.Steps)
		out = append(out, one)
	}
	slices.SortFunc(out, func(a, b Tests) int { return cmp.Compare(a.Job, b.Job) })
	return out
}

func (s *Server) runLive(_ http.ResponseWriter, r *http.Request) ([]Tests, error) {
	return s.progress.of(r.PathValue("owner") + "/" + r.PathValue("name") + "/" + r.PathValue("id")), nil
}
