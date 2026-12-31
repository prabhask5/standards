package main

import (
	"cmp"
	"context"
	"crypto/subtle"
	"errors"
	"fmt"
	"log/slog"
	"maps"
	"net/http"
	"slices"
	"strings"
	"time"
)

// Sharing apps with chosen people (docs/iphone.md § Sharing an app). The owner says a name and which apps; whoever it is
// gets one link, for as long as anything is shared with them. The first iPhone that opens it is theirs, by its own
// number at Apple, and only the versions they were given are signed for it. Their page is in guests.go.

const (
	linkOpens    = 7 * 24 * time.Hour // a link nobody opened ends
	peopleMost   = 60
	phonesApple  = 100 // new iPhones that Apple takes in a year of its membership
	leftShows    = 30 * 24 * time.Hour
	tombsStay    = 400 * 24 * time.Hour // longer than any signature: an app of somebody's who is gone is still told so
	renewDays    = 30
	guestCookie  = "standards-get"
	guestsLetter = "abcdefghjkmnpqrstuvwxyz23456789" // what nobody mistakes for another
)

type shelfPerson struct {
	ID     string            `json:"id"`
	Name   string            `json:"name"`
	Note   string            `json:"note,omitempty"`
	Code   string            `json:"code"` // the end of the link: it stays the same
	Made   int64             `json:"made"`
	Apps   map[string]int64  `json:"apps"`            // what is shared, and since when
	Left   map[string]int64  `json:"left,omitempty"`  // what was, and until when
	Phone  string            `json:"phone,omitempty"` // theirs
	Asks   string            `json:"asks,omitempty"`  // a new one, that the owner has not allowed yet
	Keys   []shelfGuest      `json:"keys,omitempty"`  // the browsers on it
	Took   map[string]int    `json:"took,omitempty"`  // the build each app was fetched whole at, which may never have been opened
	Told   map[string]string `json:"told,omitempty"`  // what a notification said already
	Over   int64             `json:"over,omitempty"`  // since when nothing is shared any more
	Theirs bool              `json:"theirs,omitempty"`
}

type shelfGuest struct {
	Print string        `json:"print"` // of what is in its cookie
	Phone string        `json:"phone,omitempty"`
	Made  int64         `json:"made"`
	Push  *Subscription `json:"push,omitempty"`
	Zone  int           `json:"zone,omitempty"` // minutes ahead of UTC
}

func (h *shelf) person(id string) *shelfPerson {
	for _, p := range h.People {
		if p.ID == id {
			return p
		}
	}
	return nil
}

func (h *shelf) byCode(code string) *shelfPerson {
	for _, p := range h.People {
		if subtle.ConstantTimeCompare([]byte(p.Code), []byte(code)) == 1 {
			return p
		}
	}
	return nil
}

// sharing is with how many something is shared now.
func (h *shelf) sharing() (n int) {
	for _, p := range h.People {
		if p.Over == 0 {
			n++
		}
	}
	return n
}

func (p *shelfPerson) ended(now time.Time) bool {
	return p.Phone == "" && p.Over == 0 && now.Sub(at(p.Made)) > linkOpens
}

// shares says whether an iPhone may have an app: the owner's own have all of them.
func (h *shelf) shares(app, phone string) bool {
	p := h.phone(phone)
	switch {
	case p == nil || p.Gone != 0:
		return false
	case !p.Guest:
		return true
	}
	return slices.ContainsFunc(h.People, func(x *shelfPerson) bool { return x.Over == 0 && x.Phone == phone && x.Apps[app] != 0 })
}

// allowed are the iPhones at all that anything is signed for.
func (h *shelf) allowed() []*shelfPhone {
	out := []*shelfPhone{}
	for _, p := range h.Phones {
		if p.Gone == 0 && (!p.Guest || slices.ContainsFunc(h.People, func(x *shelfPerson) bool { return x.Over == 0 && x.Phone == p.ID && len(x.Apps) > 0 })) {
			out = append(out, p)
		}
	}
	return out
}

// guestPageOf is where the apps of somebody's iPhone come from.
func (h *shelf) guestPageOf(s *Server, phone string) string {
	at := s.address
	for _, p := range h.People { // (one that is over says so)
		if p.Phone == phone && (p.Over == 0 || at == s.address) {
			at = s.guestLink(p)
		}
	}
	return at
}

// used is how many iPhones count for Apple in a year: one that is gone counts until the next.
func (h *shelf) used(now time.Time) int {
	n := 0
	for _, p := range h.Phones {
		if p.State != "asks" && now.Sub(at(p.Added)) < 365*24*time.Hour {
			n++
		}
	}
	return n
}

func newCode() string {
	raw, out := random(16), []byte{}
	for i := 0; len(out) < 8; i++ {
		if i == len(raw) {
			raw, i = random(16), 0
		}
		if n := strings.IndexByte("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_", raw[i]); n < 2*len(guestsLetter) {
			out = append(out, guestsLetter[n%len(guestsLetter)])
		}
	}
	return string(out[:4]) + "-" + string(out[4:])
}

// ---- What the owner sees ------------------------------------------------------------------------------

// Person is somebody apps are shared with.
type Person struct {
	ID    string      `json:"id"`
	Name  string      `json:"name"`
	Note  string      `json:"note,omitempty"` // what stands on their page
	Link  string      `json:"link"`           // to give to them: always the same one
	State string      `json:"state" one:"waiting,ended,checking,ready,asks,left"`
	Until time.Time   `json:"until,omitzero"` // when a link that nobody opened ends
	Phone string      `json:"phone,omitempty"`
	IOS   string      `json:"ios,omitempty"`
	Since time.Time   `json:"since,omitzero"`   // of that state
	New   string      `json:"new,omitempty"`    // the iPhone that waits to be allowed
	NewID string      `json:"new_id,omitempty"` // which one: it goes along with a yes
	Apps  []PersonApp `json:"apps"`
}

// PersonApp is how one app stands with them.
type PersonApp struct {
	ID      string    `json:"id"`
	Name    string    `json:"name"`
	State   string    `json:"state" one:"none,signing,taken,has,old,over"`
	Version string    `json:"version,omitempty"` // that they have
	Newest  string    `json:"newest,omitempty"`
	Seen    time.Time `json:"seen,omitzero"` // when they last opened it with a signal
	Ends    string    `json:"ends,omitempty"`
}

func (s *Server) guestLink(p *shelfPerson) string { return s.address + "/get/" + p.Code }

func (h *shelf) seen(s *Server, p *shelfPerson, now time.Time) Person {
	out := Person{ID: p.ID, Name: p.Name, Note: p.Note, Link: s.guestLink(p), Apps: []PersonApp{}}
	phone := h.phone(p.Phone)
	switch asks := h.phone(p.Asks); {
	case p.Over != 0:
		out.State, out.Since = "left", at(p.Over)
	case asks != nil:
		out.State, out.New, out.NewID, out.Since = "asks", asks.Name, asks.ID, at(asks.Added)
	case p.ended(now):
		out.State, out.Since = "ended", at(p.Made).Add(linkOpens)
	case phone == nil:
		out.State, out.Until, out.Since = "waiting", at(p.Made).Add(linkOpens), at(p.Made)
	case phone.State == "new" || phone.State == "checking":
		out.State, out.Since = "checking", at(phone.Added)
	default:
		out.State, out.Since = "ready", at(phone.Added)
	}
	if phone != nil {
		out.Phone, out.IOS = phone.Name, phone.IOS
	}
	for _, a := range h.Apps {
		if p.Apps[a.ID] == 0 || p.Over != 0 {
			continue
		}
		one := PersonApp{ID: a.ID, Name: a.Name, State: "none"}
		all := a.offered()
		if len(all) > 0 {
			one.Newest = all[0].Version
			if phone != nil && !slices.Contains(all[0].Phones, phone.ID) {
				one.State = "signing"
			}
		}
		if has := a.has(p.Phone, 0); has != nil && phone != nil {
			one.State, one.Version, one.Seen, one.Ends = "has", has.Version, at(cmp.Or(has.Seen, has.At)), a.Ends[has.Build]
			if one.Newest != "" && one.Newest != has.Version {
				one.State = "old"
			}
			if one.Ends != "" && day(one.Ends).Before(now.UTC().Truncate(24*time.Hour)) {
				one.State = "over"
			}
		} else if n := p.Took[a.ID]; n != 0 {
			one.State = "taken"
			for _, v := range a.Versions {
				if v.Build == n {
					one.Version = v.Version
				}
			}
		}
		out.Apps = append(out.Apps, one)
	}
	return out
}

// people is what is shared, and how many iPhones that is for Apple.
func (s *Server) people() (all []Person, used int) {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	h, now := &s.shelf.is, time.Now()
	all = []Person{}
	for _, p := range h.People {
		if p.Over == 0 || p.Theirs {
			all = append(all, h.seen(s, p, now))
		}
	}
	slices.SortStableFunc(all, func(a, b Person) int { return strings.Compare(strings.ToLower(a.Name), strings.ToLower(b.Name)) })
	return all, h.used(now)
}

// ---- What the owner does ------------------------------------------------------------------------------

// Sharing is with whom, and what. What is not sent stays as it is.
type Sharing struct {
	Name *string  `json:"name,omitempty"`
	Note *string  `json:"note,omitempty"` // a line of the owner's, which stands on their page
	Apps []string `json:"apps,omitempty"` // all of the apps that are shared from now on
	None bool     `json:"none,omitempty"` // with `apps` empty: that is meant
	Link bool     `json:"link,omitempty"` // a new link, where the one before ended without having been opened
}

func inShort(text string, most int) string {
	r := []rune(strings.Join(strings.Fields(text), " "))
	return string(r[:min(most, len(r))])
}

func (h *shelf) changes(p *shelfPerson, in Sharing, now time.Time) error {
	if in.Name != nil {
		name := inShort(*in.Name, 40)
		if name == "" {
			return say{400, "Say who it is for.", 0}
		}
		if slices.ContainsFunc(h.People, func(x *shelfPerson) bool {
			return x != p && (x.Over == 0 || x.Theirs) && strings.EqualFold(x.Name, name)
		}) {
			return say{409, "Something is shared with a " + name + " already. Use another name, or open theirs.", 0}
		}
		p.Name = name
	}
	if in.Note != nil {
		p.Note = inShort(*in.Note, 300)
	}
	if in.Link && p.ended(now) {
		p.Code, p.Made, p.Keys = newCode(), now.UnixMilli(), nil
	}
	if len(in.Apps) == 0 && !in.None {
		return nil
	}
	for _, id := range in.Apps {
		if a := h.app(id); a == nil || a.Ended {
			return say{409, "There is no app called " + id + ".", 0}
		}
		if p.Apps[id] == 0 {
			p.Apps[id] = now.UnixMilli()
		}
		delete(p.Left, id)
	}
	for id := range p.Apps {
		if !slices.Contains(in.Apps, id) {
			delete(p.Apps, id)
			delete(p.Took, id)
			if a := h.app(id); a != nil && a.has(p.Phone, 0) != nil {
				p.Left[id] = now.UnixMilli()
			}
		}
	}
	return nil
}

func (s *Server) shareMade(_ http.ResponseWriter, r *http.Request) (Person, error) {
	var in Sharing
	if err := read(r, &in); err != nil {
		return Person{}, err
	}
	out, now := Person{}, time.Now()
	owner := s.ownersName(r.Context())
	err := s.shelves(func(h *shelf) error {
		h.Owner = cmp.Or(owner, h.Owner)
		p := &shelfPerson{ID: random(9), Code: newCode(), Made: now.UnixMilli(), Apps: map[string]int64{}, Left: map[string]int64{}, Took: map[string]int{}, Told: map[string]string{}}
		switch {
		case in.Name == nil:
			return say{400, "Say who it is for.", 0}
		case len(in.Apps) == 0:
			return say{400, "Choose an app.", 0}
		case h.sharing() >= peopleMost || len(h.People) >= 10*peopleMost:
			return say{409, fmt.Sprintf("%d people are the most.", peopleMost), 0}
		}
		if err := h.changes(p, in, now); err != nil {
			return err
		}
		if len(h.People) == 0 { // (until now every iPhone was the owner's own)
			for k := range h.Devices {
				h.Sure[k] = true
			}
		}
		h.People = append(h.People, p)
		out = h.seen(s, p, now)
		return nil
	})
	s.done(r, "share", sharedNames(cmp.Or(out.Name, "somebody"), out.Apps), err)
	return out, err
}

func sharedNames(name string, apps []PersonApp) string {
	all := []string{}
	for _, a := range apps {
		all = append(all, a.Name)
	}
	if len(all) == 0 {
		return name
	}
	return name + ": " + strings.Join(all, ", ")
}

func (s *Server) shareChanged(_ http.ResponseWriter, r *http.Request) (Person, error) {
	var in Sharing
	if err := read(r, &in); err != nil {
		return Person{}, err
	}
	out, signs := Person{}, false
	err := s.shelves(func(h *shelf) error {
		p := h.person(r.PathValue("id"))
		if p == nil || p.Over != 0 {
			return errNotThere
		}
		// (all of it or nothing: a name that is taken leaves the apps as they were)
		was := *p
		was.Apps, was.Left, was.Took = maps.Clone(p.Apps), maps.Clone(p.Left), maps.Clone(p.Took)
		if err := h.changes(p, in, time.Now()); err != nil {
			*p = was
			return err
		}
		signs = p.Phone != "" && slices.ContainsFunc(in.Apps, func(id string) bool { return was.Apps[id] == 0 })
		out = h.seen(s, p, time.Now())
		return nil
	})
	if !errors.Is(err, errNotThere) {
		s.done(r, "change sharing", sharedNames(out.Name, out.Apps), err)
	}
	if signs {
		s.signs()
	}
	return out, err
}

// lets go of an iPhone that somebody had or asked for, but where it is the owner's own or another's too.
func (h *shelf) lets(id string, now time.Time) {
	x := h.phone(id)
	switch {
	case x == nil || !x.Guest || x.Gone != 0:
	case slices.ContainsFunc(h.People, func(y *shelfPerson) bool { return y.Over == 0 && (y.Phone == id || y.Asks == id) }):
	case x.State == "asks" && !x.Back: // (it never had anything)
		h.Phones = slices.DeleteFunc(h.Phones, func(y *shelfPhone) bool { return y == x })
	default:
		x.goes(now)
	}
}

// ends takes a person off: nothing is shared from now on, and what tells their iPhone goes with it.
func (h *shelf) ends(p *shelfPerson, theirs bool, now time.Time) {
	p.Over, p.Theirs, p.Keys, p.Note = now.UnixMilli(), theirs, nil, ""
	asked := p.Asks
	p.Asks = ""
	h.lets(p.Phone, now)
	h.lets(asked, now)
	maps.DeleteFunc(h.Invites, func(_ string, i shelfInvite) bool { return i.Person == p.ID })
}

// goes forgets an iPhone but for its fingerprint, with which its apps can be told that they are shared no more.
func (x *shelfPhone) goes(now time.Time) {
	x.Was, x.UDID, x.Gone, x.IOS = fingerprint(strings.ToUpper(x.UDID)), "", now.UnixMilli(), ""
}

func (s *Server) shareEnded(_ http.ResponseWriter, r *http.Request) (Phones, error) {
	name := ""
	err := s.shelves(func(h *shelf) error {
		p := h.person(r.PathValue("id"))
		if p == nil || p.Over != 0 && !p.Theirs {
			return errNotThere
		}
		name = p.Name
		if p.Over != 0 { // they left by themselves, and the owner has seen it
			p.Theirs = false
			return nil
		}
		h.ends(p, false, time.Now())
		return nil
	})
	if name != "" {
		s.done(r, "stop sharing", name, err)
	}
	return s.phonesFor(r), err
}

// Allowing is the owner's word on somebody's new iPhone.
type Allowing struct {
	Yes   bool   `json:"yes"`
	Phone string `json:"phone"` // `new_id`: a yes is for the one that was seen
}

func (s *Server) shareAllowed(_ http.ResponseWriter, r *http.Request) (Person, error) {
	var in Allowing
	if err := read(r, &in); err != nil {
		return Person{}, err
	}
	out := Person{}
	err := s.shelves(func(h *shelf) error {
		p, now := h.person(r.PathValue("id")), time.Now()
		if p == nil || p.Over != 0 {
			return errNotThere
		}
		x := h.phone(p.Asks)
		if x == nil {
			return say{409, "No new iPhone waits any more.", 0}
		}
		if in.Yes && in.Phone != x.ID {
			return say{409, "Another iPhone asks by now. Look again.", 0}
		}
		goes := x.ID
		if in.Yes {
			if x.State == "asks" {
				x.State, x.Added = "new", now.UnixMilli()
			}
			goes, p.Phone, p.Took, p.Left = p.Phone, x.ID, map[string]int{}, map[string]int64{}
		}
		p.Asks = ""
		h.lets(goes, now)
		p.Keys = slices.DeleteFunc(p.Keys, func(k shelfGuest) bool { return k.Phone != p.Phone })
		out = h.seen(s, p, now)
		return nil
	})
	if !errors.Is(err, errNotThere) {
		s.done(r, map[bool]string{true: "allow iPhone", false: "refuse iPhone"}[in.Yes], out.Name, err)
	}
	if err == nil && in.Yes {
		s.signs()
	}
	return out, err
}

// ownersName is what the owner is called on somebody's page: the first of their names at GitHub.
func (s *Server) ownersName(ctx context.Context) string {
	login, _, _ := strings.Cut(s.watch.whose(), "/")
	if login == "" {
		return ""
	}
	var is struct {
		Name string `json:"name"`
	}
	ctx, done := context.WithTimeout(ctx, 5*time.Second)
	defer done()
	if err := s.gh.Get(ctx, "users/"+login, &is); err != nil {
		slog.Info("the owner's name was not read", "error", err)
	}
	first, _, _ := strings.Cut(strings.TrimSpace(is.Name), " ")
	return cmp.Or(inShort(first, 30), strings.ToUpper(login[:1])+login[1:])
}

// peopleTidy forgets what has run out.
func (h *shelf) peopleTidy(now time.Time) (old bool) {
	n := len(h.People) + len(h.Phones)
	h.People = slices.DeleteFunc(h.People, func(p *shelfPerson) bool {
		for id, when := range p.Left {
			if now.Sub(at(when)) > leftShows {
				delete(p.Left, id)
				old = true
			}
		}
		p.Keys = slices.DeleteFunc(p.Keys, func(k shelfGuest) bool { return k.Phone == "" && now.Sub(at(k.Made)) > 24*time.Hour })
		return p.Over != 0 && !p.Theirs && now.Sub(at(p.Over)) > tombsStay || p.ended(now) && now.Sub(at(p.Made)) > linkOpens+tombsStay/4
	})
	h.Phones = slices.DeleteFunc(h.Phones, func(p *shelfPhone) bool { return p.Gone != 0 && now.Sub(at(p.Gone)) > tombsStay })
	for k, id := range h.Devices {
		if h.phone(id) == nil {
			delete(h.Devices, k)
			delete(h.Sure, k)
			old = true
		}
	}
	return old || n != len(h.People)+len(h.Phones)
}
