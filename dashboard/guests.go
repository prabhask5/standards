package main

import (
	"cmp"
	"context"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"log/slog"
	"net/http"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The page of somebody who has a link (people.go): /get/xxxx-xxxx. Nobody signs in there. The link says whose it is, and
// a cookie which browser is on their iPhone: without it the page says no more than whose iPhone the link belongs to.
// Each app has a state of its own and is taken by itself.

//go:embed get
var getFiles embed.FS

var aLinkCode = regexp.MustCompile(`^[a-z0-9]{4}-[a-z0-9]{4}$`)

const guestPolicy = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"

// Got is all their page is told.
type Got struct {
	Is    string    `json:"is" one:"none,ended,over,new,adding,whose,asks,checking,yours"`
	Owner string    `json:"owner,omitempty"`
	Name  string    `json:"name,omitempty"`
	Note  string    `json:"note,omitempty"`
	Phone string    `json:"phone,omitempty"`
	Since time.Time `json:"since,omitzero"` // of what they wait for
	Apps  []GotApp  `json:"apps,omitempty"`
	Needs int       `json:"needs,omitempty"` // the iOS that all of them need at least
	Home  string    `json:"home,omitempty"`  // opens the page from the Home Screen, where Safari's cookie is not
	Rings bool      `json:"rings,omitempty"`
	Push  string    `json:"push,omitempty"` // the key a browser makes its address with
	App   string    `json:"program,omitempty"`
}

// GotApp is one app, by itself.
type GotApp struct {
	ID      string  `json:"id"`
	Name    string  `json:"name"`
	Icon    string  `json:"icon,omitempty"`
	Says    string  `json:"says,omitempty"`
	State   string  `json:"state" one:"sign,get,update,renew,back,in,left"`
	Version string  `json:"version,omitempty"` // that they have, or would get
	Newer   string  `json:"newer,omitempty"`
	New     string  `json:"new,omitempty"` // what is new in it, in a line
	Fresh   bool    `json:"fresh,omitempty"`
	Size    int64   `json:"size,omitempty"`
	Ends    string  `json:"ends,omitempty"`
	Then    string  `json:"then,omitempty"` // until when it opens once it is renewed
	Going   string  `json:"going,omitempty" one:"asked,sending"`
	Share   float64 `json:"share,omitempty"`
}

// misses keeps whoever guesses links from guessing fast: by address, as the proxy in front says it.
type misses struct {
	mu   sync.Mutex
	from time.Time
	n    map[string]int
}

const missesMost = 20 // a minute, from one address

// more counts one that led nowhere; slow says whether there were too many.
func (m *misses) more(from string, now time.Time) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.n == nil || now.Sub(m.from) > time.Minute || len(m.n) > 10_000 {
		m.from, m.n = now, map[string]int{}
	}
	m.n[from]++
}

func (m *misses) slow(from string, now time.Time) bool {
	m.mu.Lock()
	defer m.mu.Unlock()
	return now.Sub(m.from) <= time.Minute && m.n[from] >= missesMost
}

// lets says whether a link is looked at at all, and answers where it is not: one nobody has, or somebody who guesses.
// Whoever's browser is known by the link is never held up by others at the same address.
func (s *Server) lets(w http.ResponseWriter, r *http.Request) bool {
	code, now, from := r.PathValue("code"), time.Now(), cameFrom(r)
	there, known := false, false
	if aLinkCode.MatchString(code) {
		s.shelfHas(func(h *shelf) {
			if p := h.byCode(code); p != nil {
				there, known = true, p.guest(guestWord(r)) != nil
			}
		})
	}
	switch {
	case known:
		return true
	case s.missed.slow(from, now):
		w.Header().Set("Retry-After", "60")
		plain(w, 429, "too many")
		return false
	case !there:
		s.missed.more(from, now)
	}
	return true
}

func (p *shelfPerson) guest(word string) *shelfGuest {
	if word == "" {
		return nil
	}
	mark := fingerprint(word)
	for i := range p.Keys {
		if p.Keys[i].Print == mark {
			return &p.Keys[i]
		}
	}
	return nil
}

func guestWord(r *http.Request) string {
	if c, err := r.Cookie(guestCookie); err == nil {
		return c.Value
	}
	return ""
}

func (s *Server) givesGuest(w http.ResponseWriter, r *http.Request, word string) {
	http.SetCookie(w, &http.Cookie{Name: guestCookie, Value: word, Path: "/get/", MaxAge: 400 * 24 * 3600, HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: secure(r)})
}

// newest is what this iPhone can have of an app now: signed for it.
func (a *shelfApp) newest(phone string) *shelfVersion {
	for _, v := range a.offered() {
		if slices.Contains(v.Phones, phone) && v.File.Name != "" {
			return v
		}
	}
	return nil
}

func (h *shelf) got(a *shelfApp, p *shelfPerson, now time.Time) GotApp {
	out := GotApp{ID: a.ID, Name: a.Name, State: "sign"}
	if a.Icon != 0 {
		out.Icon = fmt.Sprintf("/get/%s/icon/%s?%d", p.Code, a.ID, a.Icon)
	}
	can := a.newest(p.Phone)
	version, build := "", 0
	if x := a.has(p.Phone, 0); x != nil {
		version, build = x.Version, x.Build
	}
	if n := p.Took[a.ID]; n > build {
		for _, v := range a.Versions {
			if v.Build == n {
				version, build = v.Version, n
			}
		}
	}
	if can != nil {
		out.Size, out.Then = can.File.Size, can.Ends
		if len(can.Notes) > 0 {
			out.New = can.Notes[0].Text
		}
	}
	if p.Apps[a.ID] == 0 {
		out.State, out.Version = "left", version
		return out
	}
	if build == 0 {
		if can != nil {
			out.State, out.Version = "get", can.Version
			out.Fresh = p.Apps[a.ID] > p.Made+60_000 && now.Sub(at(p.Apps[a.ID])) < 14*24*time.Hour
		}
	} else {
		out.State, out.Version, out.Ends = "in", version, a.Ends[build]
		over := out.Ends != "" && day(out.Ends).Before(now.UTC().Truncate(24*time.Hour))
		switch newer := can != nil && can.Build > build; {
		case over && can != nil:
			out.State = "back"
		case newer && can.Version != version:
			out.State, out.Newer = "update", can.Version
		case newer && out.Ends != "" && left(out.Ends, now) <= renewDays:
			out.State = "renew"
		}
	}
	out.Going, out.Share = h.coming(a.ID, p.Phone, now)
	return out
}

// coming is how far iOS is with an app that was pressed: also with one that is there, and is fetched anew.
func (h *shelf) coming(app, phone string, now time.Time) (string, float64) {
	var l *shelfLink
	for _, x := range h.Links {
		if x.App == app && x.Pull == 0 && x.Phone == phone && (l == nil || x.Made.After(l.Made)) {
			l = x
		}
	}
	switch {
	case l == nil || !l.Ended.IsZero() || now.Sub(l.Made) > time.Hour:
	case l.Bytes > 0:
		return "sending", min(1, float64(l.Bytes)/float64(max(1, l.File.Size)))
	case now.Sub(l.Made) < linkStuck:
		return "asked", 0
	}
	return "", 0
}

// guestSees is the page as one browser sees it.
func (h *shelf) guestSees(s *Server, code, word string, now time.Time) Got {
	p := h.byCode(code)
	switch {
	case p == nil:
		return Got{Is: "none"}
	case p.Over != 0:
		return Got{Is: "over", Owner: h.Owner}
	}
	out := Got{Owner: cmp.Or(h.Owner, "The owner"), Name: p.Name}
	me, phone := p.guest(word), h.phone(p.Phone)
	switch {
	case phone == nil && me == nil && p.ended(now):
		return Got{Is: "ended", Owner: out.Owner}
	case phone == nil:
		out.Is, out.Note = map[bool]string{true: "adding", false: "new"}[me != nil], p.Note
		for _, a := range h.Apps {
			if p.Apps[a.ID] != 0 {
				if all := a.offered(); len(all) > 0 && all[0].Needs != "" {
					n, _, _ := strings.Cut(all[0].Needs, ".")
					if ios, err := strconv.Atoi(n); err == nil && (len(out.Apps) == 0 || ios < out.Needs) {
						out.Needs = ios
					}
				}
				x := h.got(a, p, now)
				out.Apps = append(out.Apps, GotApp{ID: x.ID, Name: x.Name, Icon: x.Icon, State: "sign"})
			}
		}
		return out
	case me != nil && h.phone(p.Asks) != nil && me.Phone == p.Asks:
		out.Is, out.Phone, out.Since = "asks", h.phone(p.Asks).Name, at(h.phone(p.Asks).Added)
		return out
	case me == nil || me.Phone != p.Phone:
		out.Is, out.Phone = "whose", phone.Name
		if me != nil && me.Phone == "" {
			out.Is = "adding"
		}
		return out
	}
	out.Note, out.Phone, out.Since = p.Note, phone.Name, at(phone.Added)
	out.Is, out.Rings = "yours", me.Push != nil
	if phone.State == "new" || phone.State == "checking" {
		out.Is = "checking"
	}
	for _, a := range h.Apps {
		if p.Apps[a.ID] != 0 || p.Left[a.ID] != 0 {
			out.Apps = append(out.Apps, h.got(a, p, now))
		}
	}
	return out
}

func (s *Server) guestPage(w http.ResponseWriter, r *http.Request) {
	code, file := r.PathValue("code"), "index.html"
	if code == "mine" {
		s.guestMine(w, r)
		return
	}
	if !aLinkCode.MatchString(code) && code != "demo" { // (get/demo.js: the page with invented apps)
		file = code
	}
	data, err := fs.ReadFile(getFiles, path.Join("get", path.Clean("/"+file)))
	if err != nil {
		w.WriteHeader(404)
		data, file = must404, "index.html"
	}
	w.Header().Set("Content-Security-Policy", guestPolicy)
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("X-Robots-Tag", "noindex, nofollow")
	switch path.Ext(file) {
	case ".html":
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		data = []byte(strings.ReplaceAll(string(data), "{version}", version()))
		if k := r.URL.Query().Get("k"); k != "" { // from the Home Screen, which has cookies of its own
			known := false
			s.shelfHas(func(h *shelf) {
				p := h.byCode(code)
				known = p != nil && p.guest(k) != nil
			})
			if known {
				s.givesGuest(w, r, k)
			}
		}
	case ".js":
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	case ".css":
		w.Header().Set("Content-Type", "text/css; charset=utf-8")
	case ".png":
		w.Header().Set("Content-Type", "image/png")
	case ".woff2":
		w.Header().Set("Content-Type", "font/woff2")
	}
	if path.Ext(file) != ".html" && file != "worker.js" && r.URL.Query().Has("v") {
		w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
	}
	_, _ = w.Write(data)
}

var must404 = []byte("<!doctype html><title>Not here</title><p>There is nothing at this address.")

// guestSaid answers with how the page is now, or that nothing changed.
func (s *Server) guestSaid(w http.ResponseWriter, r *http.Request, word string) {
	if !s.lets(w, r) {
		return
	}
	var out Got
	s.shelfHas(func(h *shelf) {
		out = h.guestSees(s, r.PathValue("code"), word, time.Now())
		if p := h.byCode(r.PathValue("code")); p != nil && (out.Is == "yours" || out.Is == "checking") {
			h.openIn(p.Phone, network(cameFrom(r)), time.Now())
		}
	})
	s.watch.state.mu.RLock()
	for i := range out.Apps {
		for _, x := range s.watch.state.Repos {
			if a := s.watch.state.Board.app(out.Apps[i].ID); a != nil && a.Repo == x.Name {
				out.Apps[i].Says = x.About
			}
		}
	}
	s.watch.state.mu.RUnlock()
	if out.Is == "yours" || out.Is == "checking" {
		out.Push, _ = s.notify.pushPublic()
	}
	if len(out.Apps) > 0 && out.Is != "new" {
		out.Home = word
	}
	out.App = version()
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Robots-Tag", "noindex, nofollow")
	reply(w, out)
}

var errNotTheirs = say{403, "This link belongs to another iPhone.", 0}

// guests is what they press.
func (s *Server) guests(w http.ResponseWriter, r *http.Request) {
	code, what, word, now := r.PathValue("code"), r.PathValue("what"), guestWord(r), time.Now()
	if !aLinkCode.MatchString(code) {
		plain(w, 404, "not found")
		return
	}
	if o := r.Header.Get("Origin"); o != "" && o != s.address {
		plain(w, 403, "from another site")
		return
	}
	if !s.lets(w, r) {
		return
	}
	r.Body = http.MaxBytesReader(w, r.Body, 8<<10)
	// theirs does something as whoever is on the iPhone of this link.
	theirs := func(do func(h *shelf, p *shelfPerson, me *shelfGuest) error) error {
		return s.shelves(func(h *shelf) error {
			p := h.byCode(code)
			if p == nil || p.Over != 0 {
				return errNotThere
			}
			me := p.guest(word)
			if me == nil || p.Phone == "" || me.Phone != p.Phone {
				return errNotTheirs
			}
			return do(h, p, me)
		})
	}
	var err error
	var out any = some{}
	switch what {
	case "add":
		profile := random(24)
		if word == "" {
			word = random(24)
		}
		err = s.shelves(func(h *shelf) error {
			p := h.byCode(code)
			switch {
			case p == nil || p.Over != 0:
				return errNotThere
			case p.ended(now):
				return say{409, "This link has ended.", 0}
			case p.guest(word) == nil:
				if len(p.Keys) >= 20 { // the oldest that never came to an iPhone goes, and one that is on theirs last
					i := slices.IndexFunc(p.Keys, func(k shelfGuest) bool { return k.Phone == "" })
					if i < 0 {
						i = max(0, slices.IndexFunc(p.Keys, func(k shelfGuest) bool { return k.Phone != p.Phone }))
					}
					p.Keys = slices.Delete(p.Keys, i, i+1)
				}
				p.Keys = append(p.Keys, shelfGuest{Print: fingerprint(word), Made: now.UnixMilli()})
			}
			h.invites(p.ID, fingerprint(word))
			h.Invites[profile] = shelfInvite{Until: now.Add(inviteLasts), Person: p.ID, Guest: fingerprint(word)}
			return nil
		})
		if err == nil {
			s.givesGuest(w, r, word)
			out = some{"profile": s.address + hooksOfTheApp + "/add/" + profile}
		}
	case "install":
		var in struct {
			App string `json:"app"`
		}
		if err = read(r, &in); err != nil {
			break
		}
		err = theirs(func(h *shelf, p *shelfPerson, _ *shelfGuest) error {
			a := h.app(in.App)
			if a == nil || p.Apps[in.App] == 0 {
				return say{409, "It is not shared any more.", 0}
			}
			v := a.newest(p.Phone)
			if v == nil {
				return say{409, "It is not signed for this iPhone yet.", 0}
			}
			out = some{"link": s.itms(h.linkTo(a, v, p.Phone, now))}
			return nil
		})
		if err == nil {
			time.AfterFunc(linkStuck+time.Second, func() { s.hub.tell("iphone") })
		}
	case "push":
		var in struct {
			Subscription
			Zone int `json:"zone"`
		}
		if err = read(r, &in); err != nil {
			break
		}
		if in.check() != nil || in.Zone < -14*60 || in.Zone > 14*60 {
			err = say{400, "This iPhone gave no address that notifications can go to.", 0}
			break
		}
		err = theirs(func(h *shelf, p *shelfPerson, me *shelfGuest) error {
			me.Push, me.Zone = &in.Subscription, in.Zone
			h.toldNow(p, now) // (what they can see now is no news)
			return nil
		})
	case "off":
		name := ""
		err = theirs(func(h *shelf, p *shelfPerson, _ *shelfGuest) error {
			name = p.Name
			h.ends(p, true, now)
			return nil
		})
		if err == nil {
			s.notify.say("left "+code, leftNotice(name, code))
		}
	default:
		plain(w, 404, "not found")
		return
	}
	if err != nil {
		var no say
		if errors.Is(err, errNotThere) {
			no = say{404, "This link leads nowhere.", 0}
		} else if !errors.As(err, &no) {
			no = say{503, "That could not be done just now.", 0}
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(no.status)
		reply(w, some{"says": no.text})
		return
	}
	reply(w, out)
}

// invites makes room for one more of a person's: one for each browser, and ten at all.
func (h *shelf) invites(person, guest string) {
	theirs := []string{}
	for k, i := range h.Invites {
		if i.Person == person && i.Guest == guest {
			delete(h.Invites, k)
		} else if i.Person == person {
			theirs = append(theirs, k)
		}
	}
	slices.SortFunc(theirs, func(x, y string) int { return h.Invites[x].Until.Compare(h.Invites[y].Until) })
	for _, k := range theirs[:max(0, len(theirs)-9)] {
		delete(h.Invites, k)
	}
}

// appAsked is an app that asked which iPhone it is on, and was sent to a browser there.
type appAsked struct {
	device, model, app string
	until              time.Time
}

func (s *Server) asksWhose(device, model, app string) string {
	word, now := random(16), time.Now()
	s.shelf.asked = slices.DeleteFunc(s.shelf.asked, func(x askedWord) bool { return now.After(x.until) || x.device == device })
	if len(s.shelf.asked) > 200 {
		s.shelf.asked = s.shelf.asked[1:]
	}
	s.shelf.asked = append(s.shelf.asked, askedWord{word, appAsked{device, model, app, now.Add(linkLasts)}})
	return word
}

type askedWord struct {
	word string
	appAsked
}

// guestMine is where an app leads that does not know whose it is: Safari's cookie says which iPhone this is. Then the
// app is known by it from now on, and whoever pressed is on the page they install from. The owner is asked first: an
// app that is taken for theirs can fetch.
func (s *Server) guestMine(w http.ResponseWriter, r *http.Request) {
	word, now, d := guestWord(r), time.Now(), r.URL.Query().Get("d")
	me, _ := s.who(r)
	yes := r.Method == http.MethodPost && sameSite(r)
	to, asks := "", false
	_ = s.shelves(func(h *shelf) error {
		phone := ""
		for _, p := range h.People {
			if k := p.guest(word); p.Over == 0 && k != nil && k.Phone != "" && k.Phone == p.Phone {
				phone, to = p.Phone, s.guestLink(p)
			}
		}
		i := slices.IndexFunc(s.shelf.asked, func(x askedWord) bool { return x.word == d && now.Before(x.until) })
		own := phone == "" && me.browser != nil && h.On[me.browser.ID] != ""
		if own {
			phone, to = h.On[me.browser.ID], s.address+"/apps"
		}
		x := h.phone(phone)
		if i < 0 || x == nil || x.Model != s.shelf.asked[i].model {
			return errNotThere // (nothing is learned, and the page is shown all the same)
		}
		if own {
			to += "/" + s.shelf.asked[i].app
			if asks = !yes; asks {
				return errNotThere
			}
		}
		h.names(s.shelf.asked[i].device, phone)
		h.Sure[s.shelf.asked[i].device] = own
		s.shelf.asked = slices.Delete(s.shelf.asked, i, i+1)
		return nil
	})
	switch {
	case asks:
		sentencePage(w, 200, "Did you press Install in an app?", "Then this iPhone is known by it from now on. If you came here another way, close this page.", "Yes, go on")
	case to == "":
		sentencePage(w, 200, "Open the page it came from", "Updates of this app are on the page you installed it from.")
	default:
		http.Redirect(w, r, to, http.StatusSeeOther)
	}
}

func leftNotice(name, id string) Notice {
	return Notice{Kind: "iphone", What: "person", Mood: "good", Title: name + " took their iPhone off", Text: "Nothing is shared with them any more.", Link: "/apps", Thing: "person " + id}
}

// claims: an iPhone answered a profile that somebody's page gave out. It becomes theirs, or asks to.
func (h *shelf) claims(i shelfInvite, phone *shelfPhone, now time.Time) (x Notice) {
	p := h.person(i.Person)
	if p == nil || p.Over != 0 {
		return
	}
	for k := range p.Keys {
		if p.Keys[k].Print == i.Guest {
			p.Keys[k].Phone = phone.ID
		}
	}
	x = Notice{Kind: "iphone", What: "person", Mood: "good", Link: "/apps/people/" + p.ID, Thing: "person " + p.ID}
	switch {
	case p.Phone == "":
		p.Phone = phone.ID
		if phone.State == "asks" {
			phone.State = "new"
		}
		x.Title, x.Text = p.Name+" opened your link", "Their "+phone.Name+" is on the list now. Apple is told by itself."
	case p.Phone == phone.ID:
		return Notice{}
	default:
		if h.phone(p.Asks) != nil && p.Asks != phone.ID { // (one at a time: a yes is for the one the owner was told of)
			h.lets(phone.ID, now)
			return Notice{}
		}
		if p.Asks == phone.ID {
			return Notice{}
		}
		p.Asks = phone.ID
		x.Kind, x.Mood, x.Title, x.Text = "needs", "caution", p.Name+" has a new iPhone", "Their "+phone.Name+" waits until you allow it. Their apps then move there."
	}
	return x
}

func (s *Server) guestIcon(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("app")
	if !s.lets(w, r) {
		return
	}
	ok := false
	s.shelfHas(func(h *shelf) {
		p := h.byCode(r.PathValue("code"))
		ok = p != nil && p.Over == 0 && (p.Apps[id] != 0 || p.Left[id] != 0)
	})
	if !ok || !anApp.MatchString(id) {
		plain(w, 404, "not found")
		return
	}
	data, err := s.store.read(iconName(id))
	if err != nil {
		plain(w, 404, "not found")
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("Cache-Control", "private, max-age=604800")
	_, _ = w.Write(data)
}

func (s *Server) guestManifest(w http.ResponseWriter, r *http.Request) {
	code, k := r.PathValue("code"), r.URL.Query().Get("k")
	if !aLinkCode.MatchString(code) || !regexp.MustCompile(`^[\w-]{0,64}$`).MatchString(k) {
		plain(w, 404, "not found")
		return
	}
	owner := ""
	s.shelfHas(func(h *shelf) { owner = h.Owner })
	w.Header().Set("Content-Type", "application/manifest+json")
	w.Header().Set("Cache-Control", "no-store")
	reply(w, some{"name": "Apps from " + cmp.Or(owner, "a friend"), "short_name": "Apps", "id": "/get/" + code, "start_url": "/get/" + code + "?k=" + k, "scope": "/get/", "display": "standalone", "orientation": "portrait",
		"background_color": "#0f1718", "theme_color": "#0f1718", "icons": []some{{"src": "/get/icon.png", "sizes": "180x180", "type": "image/png"}}})
}

func (s *Server) guestRoutes(m *http.ServeMux) {
	m.HandleFunc("GET /get/{code}", s.guestPage)
	m.HandleFunc("GET /get/{code}/state", func(w http.ResponseWriter, r *http.Request) { s.guestSaid(w, r, guestWord(r)) })
	m.HandleFunc("GET /get/{code}/icon/{app}", s.guestIcon)
	m.HandleFunc("GET /get/{code}/app.webmanifest", s.guestManifest)
	m.HandleFunc("POST /get/{code}/{what}", s.guests)
	m.HandleFunc("POST /get/mine", s.guestMine)
}

// ---- What they are told -------------------------------------------------------------------------------

// news is what a notification may say to them now, by the app it is about.
func (h *shelf) news(p *shelfPerson, now time.Time) map[string]Pushed {
	out := map[string]Pushed{}
	phone := h.phone(p.Phone)
	if phone == nil || phone.State == "new" || phone.State == "checking" {
		return out
	}
	page := "/get/" + p.Code
	for _, a := range h.Apps {
		if p.Apps[a.ID] == 0 {
			continue
		}
		switch x := h.got(a, p, now); x.State {
		case "get":
			out[a.ID+" get"] = Pushed{Title: h.Owner + " added " + a.Name, Text: "It is here if you want it.", Link: page, Tag: a.ID}
		case "update":
			out[a.ID+" "+x.Newer] = Pushed{Title: a.Name + " " + x.Newer + " is here", Text: cmp.Or(x.New, "It takes a minute."), Link: page, Tag: a.ID}
		case "renew", "back":
			if left(x.Ends, now) <= 14 {
				out[a.ID+" ends "+x.Ends] = Pushed{Title: a.Name + " needs renewing by " + spokenDay(x.Ends, now), Text: "Nothing in it changes. It takes a minute.", Link: page, Tag: a.ID}
			}
		}
	}
	return out
}

func (h *shelf) toldNow(p *shelfPerson, now time.Time) {
	if p.Told == nil {
		p.Told = map[string]string{}
	}
	for k := range h.news(p, now) {
		p.Told[k] = "seen"
	}
}

// awake says whether it is a time to be told something, where they are.
func awake(now time.Time, zone int) bool {
	hour := now.UTC().Add(time.Duration(zone) * time.Minute).Hour()
	return hour >= 9 && hour < 21
}

// toldTries is how often something is said that did not arrive.
const toldTries = 5

// tellGuests rings those who asked for it: once for each thing, and never at night. What did not arrive is said again.
func (s *Server) tellGuests(ctx context.Context, now time.Time) {
	type ring struct {
		person, print, news string
		to                  Subscription
		what                Pushed
	}
	rings, old := []ring{}, false
	s.shelfHas(func(h *shelf) {
		for _, p := range h.People {
			if p.Over != 0 {
				continue
			}
			news := h.news(p, now)
			for k := range p.Told { // (what is over may be said again one day)
				if _, still := news[k]; !still && strings.HasSuffix(k, " get") {
					delete(p.Told, k)
					old = true
				}
			}
			for _, g := range p.Keys {
				if g.Push == nil || g.Phone != p.Phone || !awake(now, g.Zone) {
					continue
				}
				for k, x := range news {
					if n, err := strconv.Atoi(cmp.Or(p.Told[k], "0")); err == nil && n < toldTries {
						rings = append(rings, ring{p.ID, g.Print, k, *g.Push, x})
					}
				}
			}
		}
	})
	if len(rings) == 0 && !old {
		return
	}
	type heard struct {
		ring
		err error
	}
	all := []heard{}
	for _, x := range rings {
		err := s.notify.hand(ctx, x.to, x.what, false)
		if err != nil && !errors.Is(err, errPushGone) {
			slog.Warn("somebody an app is shared with was not told", "error", err)
		}
		all = append(all, heard{x, err})
	}
	_ = s.shelves(func(h *shelf) error {
		tried := map[string]bool{}
		for _, x := range all {
			p := h.person(x.person)
			if p == nil {
				continue
			}
			if p.Told == nil {
				p.Told = map[string]string{}
			}
			switch one := x.person + x.news; {
			case x.err == nil:
				p.Told[x.news] = "told"
			case errors.Is(x.err, errPushGone):
				if k := slices.IndexFunc(p.Keys, func(k shelfGuest) bool { return k.Print == x.print }); k >= 0 {
					p.Keys[k].Push = nil
				}
			case !tried[one]:
				if n, err := strconv.Atoi(cmp.Or(p.Told[x.news], "0")); err == nil {
					tried[one], p.Told[x.news] = true, itoa(int64(n+1))
				}
			}
		}
		return nil
	})
}
