package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

// Apps: another program that shows what the page shows, on a phone say. It is let in from the page, where
// the owner has signed in, and has a token of its own from then on. The passcode is never asked for under
// /api/v1, which may be open to the internet while everything else has a sign-in in front of it.
//
//  1. The app opens /pair in a browser, with the SHA-256 of a secret it made (PKCE, as in OAuth) and an
//     address of its own to come back to. The owner says yes there.
//  2. It comes back with a code that works once, for two minutes, and only with that secret.
//  3. POST /api/v1/pair gives a token for the two.
//
// An app no browser can come back to (one in a terminal, or on another machine) leaves `back` out: the owner says
// yes just the same, after comparing six signs of the challenge with what the app shows, and the app asks
// POST /api/v1/pair with its secret alone until it gets the token. Settings makes a code to type, too.

const (
	deviceLife = 90 * 24 * time.Hour // without being used
	askedLife  = 2 * time.Minute
	typedLife  = 10 * time.Minute
)

// Device is one app that was let in. It is kept without its token.
type Device struct {
	ID    string    `json:"id"`
	Name  string    `json:"name"`
	Print string    `json:"print"` // sha256 of its token
	Made  time.Time `json:"made"`
	Seen  time.Time `json:"seen"` // to the hour
}

// DeviceLine is a Device as Settings lists it.
type DeviceLine struct {
	ID   string    `json:"id"`
	Name string    `json:"name"`
	Made time.Time `json:"made"`
	Seen time.Time `json:"seen"`
}

// Pairing is what waits for its app.
type pairing struct {
	name, challenge string
	until           time.Time
	refused         bool
}

// Pairs are the codes that were given out. A restart forgets them: whoever waits asks again.
type Pairs struct {
	mu  sync.Mutex
	all map[string]pairing // by the code's fingerprint
}

func (p *Pairs) give(x pairing) string {
	code := random(24)
	p.put(fingerprint(code), x)
	return code
}

func (p *Pairs) put(key string, x pairing) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.all == nil {
		p.all = map[string]pairing{}
	}
	for k, had := range p.all {
		if time.Now().After(had.until) {
			delete(p.all, k)
		}
	}
	p.all[key] = x
}

// under is how what waits is found by the secret alone. No code is like it.
func under(challenge string) string { return "challenge:" + challenge }

// taken is the answer for a secret, once there is one.
func (p *Pairs) taken(verifier string) (x pairing, there bool) {
	sum := sha256.Sum256([]byte(verifier))
	key := under(base64.RawURLEncoding.EncodeToString(sum[:]))
	p.mu.Lock()
	defer p.mu.Unlock()
	x, there = p.all[key]
	delete(p.all, key)
	return x, there && time.Now().Before(x.until)
}

// take uses a code up, whether or not the secret fits: nobody has two tries.
func (p *Pairs) take(code, verifier string) (pairing, bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	x, there := p.all[fingerprint(code)]
	delete(p.all, fingerprint(code))
	if !there || time.Now().After(x.until) {
		return x, false
	}
	if x.challenge == "" {
		return x, true
	}
	sum := sha256.Sum256([]byte(verifier))
	return x, subtle.ConstantTimeCompare([]byte(base64.RawURLEncoding.EncodeToString(sum[:])), []byte(x.challenge)) == 1
}

var challenge = regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`)

// An app's own address begins with a scheme only it answers. One of the web would hand the code to a site.
var ownScheme = regexp.MustCompile(`^[a-z][a-z0-9+.-]*$`)
var notOwn = []string{"http", "https", "ws", "wss", "ftp", "file", "data", "blob", "about", "javascript", "vbscript", "mailto", "tel", "sms"}

// PairAsk is what /pair was opened with, and the owner's answer.
type PairAsk struct {
	Name      string `json:"name"`
	Challenge string `json:"challenge"`
	Back      string `json:"back"`
	State     string `json:"state"`
	Yes       bool   `json:"yes"`
}

// PairGo is where the browser goes with the answer: nowhere, for an app that asks for it.
type PairGo struct {
	Go string `json:"go"`
}

func called(name string) string {
	name = strings.Join(strings.Fields(name), " ")
	if r := []rune(name); len(r) > 60 {
		name = string(r[:60])
	}
	if name == "" {
		return "An app"
	}
	return name
}

func (s *Server) pairAsk(_ http.ResponseWriter, r *http.Request) (PairGo, error) {
	var in PairAsk
	if err := read(r, &in); err != nil {
		return PairGo{}, err
	}
	if in.Back == "" && challenge.MatchString(in.Challenge) {
		s.pairs.put(under(in.Challenge), pairing{called(in.Name), in.Challenge, time.Now().Add(askedLife), !in.Yes})
		return PairGo{}, nil
	}
	to, err := url.Parse(in.Back)
	if err != nil || !ownScheme.MatchString(to.Scheme) || slices.Contains(notOwn, to.Scheme) || !challenge.MatchString(in.Challenge) {
		return PairGo{}, say{400, "This address is not complete. Please start again in the app."}
	}
	q := to.Query()
	if in.State != "" {
		q.Set("state", in.State)
	}
	if in.Yes {
		q.Set("code", s.pairs.give(pairing{called(in.Name), in.Challenge, time.Now().Add(askedLife), false}))
	} else {
		q.Set("error", "refused")
	}
	to.RawQuery = q.Encode()
	return PairGo{to.String()}, nil
}

// PairCode is one that is typed or pasted into an app.
type PairCode struct {
	Code  string    `json:"code"`
	Until time.Time `json:"until"`
}

func (s *Server) pairCode(_ http.ResponseWriter, _ *http.Request) (PairCode, error) {
	end := time.Now().Add(typedLife).UTC()
	return PairCode{s.pairs.give(pairing{until: end}), end}, nil
}

// PairIn is an app with its code.
type PairIn struct {
	Code     string `json:"code,omitempty"`     // left out by an app that waits for the owner's yes
	Verifier string `json:"verifier,omitempty"` // the secret whose SHA-256 /pair was opened with
	Name     string `json:"name,omitempty"`     // how Settings lists it, where /pair was not told
}

// Paired is the token, said this once.
type Paired struct {
	Token string `json:"token"`
	ID    string `json:"id"`
	Name  string `json:"name"`
}

func (s *Server) pairDone(_ http.ResponseWriter, r *http.Request) (Paired, error) {
	var in PairIn
	if err := read(r, &in); err != nil {
		return Paired{}, err
	}
	var x pairing
	var ok bool
	if in.Code == "" {
		if x, ok = s.pairs.taken(in.Verifier); !ok {
			return Paired{}, errNotYet
		}
	} else {
		x, ok = s.pairs.take(in.Code, in.Verifier)
	}
	if !ok || x.refused {
		return Paired{}, errOldCode
	}
	if x.name == "" {
		x.name = called(in.Name)
	}
	t, now := random(32), time.Now().UTC()
	d := Device{ID: random(6), Name: x.name, Print: fingerprint(t), Made: now, Seen: now}
	err := s.store.Change(func(v *Settings) error {
		v.Devices = append(slices.DeleteFunc(v.Devices, func(d Device) bool { return time.Since(d.Seen) > deviceLife }), d)
		return nil
	})
	s.done(r, "let an app in", d.Name, err)
	if err != nil {
		return Paired{}, err
	}
	s.hub.tell("devices")
	return Paired{t, d.ID, d.Name}, nil
}

func (s *Server) devices(_ http.ResponseWriter, _ *http.Request) ([]DeviceLine, error) {
	v, err := s.store.Settings()
	out := []DeviceLine{}
	for _, d := range v.Devices {
		if time.Since(d.Seen) < deviceLife {
			out = append(out, DeviceLine{d.ID, d.Name, d.Made, d.Seen})
		}
	}
	slices.SortStableFunc(out, func(a, b DeviceLine) int { return b.Seen.Compare(a.Seen) })
	return out, err
}

func (s *Server) removeDevice(w http.ResponseWriter, r *http.Request) ([]DeviceLine, error) {
	if err := s.drop(r, r.PathValue("id")); err != nil {
		return nil, err
	}
	return s.devices(w, r)
}

// leave is an app that signs itself out.
func (s *Server) leave(_ http.ResponseWriter, r *http.Request) (Done, error) {
	d, err := s.device(r)
	if err != nil {
		return Done{}, err
	}
	if d == nil {
		return Done{}, say{409, "that is for an app: a browser signs out in Settings"}
	}
	return Done{true}, s.drop(r, d.ID)
}

func (s *Server) drop(r *http.Request, id string) error {
	name := ""
	err := s.store.Change(func(v *Settings) error {
		at := slices.IndexFunc(v.Devices, func(d Device) bool { return d.ID == id })
		if at < 0 {
			return errNotThere
		}
		name = v.Devices[at].Name
		v.Devices = slices.Delete(v.Devices, at, at+1)
		return nil
	})
	if err != nil {
		return err
	}
	s.hub.check()
	s.done(r, "remove an app", name, nil)
	s.hub.tell("devices")
	return nil
}

// device is the app a request comes from, or nil.
func (s *Server) device(r *http.Request) (*Device, error) {
	t, cookie := token(r)
	if t == "" || cookie {
		return nil, nil
	}
	v, err := s.store.Settings()
	if err != nil {
		return nil, err
	}
	mark := fingerprint(t)
	for _, d := range v.Devices {
		if d.Print != mark || time.Since(d.Seen) > deviceLife {
			continue
		}
		if time.Since(d.Seen) > time.Hour {
			_ = s.store.Change(func(v *Settings) error {
				for i := range v.Devices {
					if v.Devices[i].Print == mark {
						v.Devices[i].Seen = time.Now().UTC()
					}
				}
				return nil
			})
			s.hub.tell("devices")
		}
		return &d, nil
	}
	return nil, nil
}

// Instance is what anyone may know of this server, and all an app needs to begin from its address.
type Instance struct {
	Name  string `json:"name"`  // always standards-dashboard
	API   int    `json:"api"`   // of /api/v1: it grows, and never takes away or changes a meaning
	Build string `json:"build"` // another one after each deployment
	Ready bool   `json:"ready"` // it has been set up
	Pair  string `json:"pair"`  // the page that lets an app in
}

func (s *Server) instance(_ http.ResponseWriter, _ *http.Request) (Instance, error) {
	v, err := s.store.Settings()
	return Instance{"standards-dashboard", 1, build(), v.Passcode != "", "/pair"}, err
}
