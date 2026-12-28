package main

import (
	"net/http"
	"net/url"
	"slices"
	"sync"
	"time"
)

// Questions are the questions a passkey answers, each once and for five minutes. A restart forgets them: the page asks
// again.
type Questions struct {
	mu  sync.Mutex
	all map[string]time.Time
}

const answerWithin = 5 * time.Minute

func (a *Questions) ask() []byte {
	q := []byte(random(32))
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.all == nil || len(a.all) > 1000 { // (a stranger may ask as often as they like: what waits is only the newest)
		a.all = map[string]time.Time{}
	}
	for k, until := range a.all {
		if time.Now().After(until) {
			delete(a.all, k)
		}
	}
	a.all[string(q)] = time.Now().Add(answerWithin)
	return q
}

func (a *Questions) take(q []byte) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	until, there := a.all[string(q)]
	delete(a.all, string(q))
	return there && time.Now().Before(until)
}

// party is who a passkey is for: the address the dashboard is reached at, and no other.
func (s *Server) party() party {
	u, err := url.Parse(s.address)
	if err != nil {
		return party{}
	}
	return party{ID: u.Hostname(), Origins: []string{u.Scheme + "://" + u.Host}}
}

// PasskeyAsk is what a browser is asked, to make one or to use one.
type PasskeyAsk struct {
	Challenge  Bytes   `json:"challenge"`
	Host       string  `json:"host"`
	Name       string  `json:"name"`
	User       Bytes   `json:"user"` // the same for all: there is one owner
	Algorithms []int   `json:"algorithms"`
	Known      []Bytes `json:"known"` // of whoever is signed in: a device makes no second one
}

func (s *Server) passkeyAsk(_ http.ResponseWriter, r *http.Request) (PasskeyAsk, error) {
	p := s.party()
	out := PasskeyAsk{Challenge: s.asked.ask(), Host: p.ID, Name: "standards", User: Bytes("owner"), Algorithms: algorithms, Known: []Bytes{}}
	if !s.signedIn(r) {
		return out, nil
	}
	a, err := s.store.Access()
	for _, k := range a.Passkeys {
		if k.Host == p.ID {
			out.Known = append(out.Known, k.Key.ID)
		}
	}
	return out, err
}

// PasskeyIn is one a browser made.
type PasskeyIn struct {
	Challenge Bytes  `json:"challenge"`
	Made      NewKey `json:"made"`
}

// PasskeyUse is one a browser used.
type PasskeyUse struct {
	Challenge Bytes   `json:"challenge"`
	Used      UsedKey `json:"used"`
}

var errTooLate = say{409, "That took too long. Try again.", 0}

func (s *Server) passkeyAdd(w http.ResponseWriter, r *http.Request) ([]PasskeyLine, error) {
	var in PasskeyIn
	if err := read(r, &in); err != nil {
		return nil, err
	}
	if !s.asked.take(in.Challenge) {
		return nil, errTooLate
	}
	key, err := s.party().create(in.Made, in.Challenge)
	if err != nil {
		return nil, say{422, "This passkey was not taken: " + err.Error() + ".", 0}
	}
	name := machineOfAgent(r.UserAgent())
	if name == "" {
		name = "A passkey"
	}
	err = s.store.ChangeAccess(func(a *Access) error {
		if slices.ContainsFunc(a.Passkeys, func(p Passkey) bool { return slices.Equal(p.Key.ID, key.ID) }) {
			return say{409, "This passkey is there already.", 0}
		}
		a.Passkeys = append(a.Passkeys, Passkey{ID: random(6), Name: name, Host: s.party().ID, Key: *key, Made: time.Now().UTC()})
		return nil
	})
	s.done(r, "add a passkey", name, err)
	if err != nil {
		return nil, err
	}
	s.hub.tell("passkeys")
	return s.passkeys(w, r)
}

// passkeyIn lets the owner in. Wrong passcodes of somebody else do not hold it up.
func (s *Server) passkeyIn(w http.ResponseWriter, r *http.Request) (Session, error) {
	var in PasskeyUse
	if err := read(r, &in); err != nil {
		return Session{}, err
	}
	if !s.asked.take(in.Challenge) {
		return Session{}, errTooLate
	}
	no := say{401, "That passkey opens nothing here.", 0}
	err := s.store.ChangeAccess(func(a *Access) error {
		i := slices.IndexFunc(a.Passkeys, func(p Passkey) bool { return slices.Equal(p.Key.ID, in.Used.ID) && p.Host == s.party().ID })
		if i < 0 {
			return no
		}
		count, err := s.party().use(in.Used, a.Passkeys[i].Key, in.Challenge)
		if err != nil {
			return no
		}
		a.Passkeys[i].Key.Count, a.Passkeys[i].Seen = count, time.Now().UTC()
		return nil
	})
	if err != nil {
		return Session{}, err
	}
	s.hub.tell("passkeys")
	return s.enter(w, r)
}

// PasskeyLine is one as Settings lists it.
type PasskeyLine struct {
	ID   string     `json:"id"`
	Name string     `json:"name"`
	Made time.Time  `json:"made"`
	Seen *time.Time `json:"seen"` // nothing where it was never used
}

func (s *Server) passkeys(_ http.ResponseWriter, _ *http.Request) ([]PasskeyLine, error) {
	a, err := s.store.Access()
	out := []PasskeyLine{}
	for _, p := range a.Passkeys {
		if p.Host != s.party().ID {
			continue
		}
		one := PasskeyLine{p.ID, p.Name, p.Made, nil}
		if !p.Seen.IsZero() {
			one.Seen = &p.Seen
		}
		out = append(out, one)
	}
	return out, err
}

func (s *Server) passkeyDrop(w http.ResponseWriter, r *http.Request) ([]PasskeyLine, error) {
	name := ""
	err := s.store.ChangeAccess(func(a *Access) error {
		i := slices.IndexFunc(a.Passkeys, func(p Passkey) bool { return p.ID == r.PathValue("id") })
		if i < 0 {
			return errNotThere
		}
		name = a.Passkeys[i].Name
		a.Passkeys = slices.Delete(a.Passkeys, i, i+1)
		return nil
	})
	if err != nil {
		return nil, err
	}
	s.done(r, "remove a passkey", name, nil)
	s.hub.tell("passkeys")
	return s.passkeys(w, r)
}
