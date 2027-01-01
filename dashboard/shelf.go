package main

import (
	"cmp"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/netip"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Where the owner's iPhone apps are installed from, without the App Store (ARCHITECTURE.md § iPhone apps). The
// pipeline brings what it built, standards' `iphone` workflow signs it and brings it back, and an iPhone fetches it.
// The pages are the dashboard's like any other, behind its sign-in. What stands under /hooks/apps cannot sign in, and
// proves itself another way:
//
//	/hooks/apps/ci/…             runs of standards, by GitHub's word
//	/hooks/apps/i/<link>/…       what iOS fetches: a link is good for ten minutes
//	/hooks/apps/u/<app>          what an app asks when it opens, with the key that was signed into it
//	/hooks/apps/u/<app>/push     and for the address where its own server rings it (relay.go)
//	/hooks/apps/push/<address>   which that one uses
//	/hooks/apps/add/<invite>     the profile that asks an iPhone who it is, and its answer

const (
	appsFile      = "apps.json"
	linkLasts     = 10 * time.Minute
	linkStuck     = 2 * time.Minute
	inviteLasts   = 30 * time.Minute
	versionsKept  = 10
	previewsKept  = 30 * 24 * time.Hour
	largestApp    = 100_000_000
	saidEvery     = 250 * time.Millisecond // how often a page hears of bytes
	hooksOfTheApp = "/hooks/apps"
)

// some is an answer to a program of standards' own: none of it is the dashboard's API.
type some map[string]any

// Shelf holds the apps, their files, and the iPhones. One lock around all of it: nothing in it can be half true.
type Shelf struct {
	mu    sync.Mutex
	is    shelf
	asked []askedWord // apps that were sent to a browser, to learn whose iPhone they are on (guests.go)
	said  time.Time   // when a page last heard of bytes
}

type shelf struct {
	Apps    []*shelfApp            `json:"apps"`
	Phones  []*shelfPhone          `json:"phones"`
	People  []*shelfPerson         `json:"people,omitempty"` // whom apps are shared with (people.go)
	Owner   string                 `json:"owner,omitempty"`  // what they are told the owner is called
	On      map[string]string      `json:"on"`               // which iPhone a signed-in browser is on
	Devices map[string]string      `json:"devices"`          // which iPhone calls itself this, to its apps
	Sure    map[string]bool        `json:"sure,omitempty"`   // of those, the ones that a browser on it said, or that were there before anything was shared
	Keys    map[string]shelfKey    `json:"keys"`             // by the sha256 of what was signed into an app
	Links   map[string]*shelfLink  `json:"links"`
	Invites map[string]shelfInvite `json:"invites"`
	Apple   struct {
		Trouble    *phoneTrouble `json:"trouble,omitempty"`
		Membership string        `json:"membership,omitempty"`
	} `json:"apple"`

	near map[string]map[string]time.Time // when somebody's page was last open in which network, by their iPhone. It is not kept
}

// shelfFile is a file of an app, in `apps/`.
type shelfFile struct {
	Name string `json:"name,omitempty"`
	Size int64  `json:"size,omitempty"`
	SHA  string `json:"sha,omitempty"`
}

type shelfNote struct {
	Text string `json:"text"`
	Pull int    `json:"pull,omitempty"`
	Fix  bool   `json:"fix,omitempty"`
}

type shelfApp struct {
	ID       string               `json:"id"`
	Number   int                  `json:"number"` // what a public run calls it
	Repo     string               `json:"repo"`
	RepoID   string               `json:"repo_id"`
	Name     string               `json:"name"`
	Icon     int64                `json:"icon,omitempty"` // when it changed
	Ended    bool                 `json:"ended,omitempty"`
	Builds   int                  `json:"builds"`
	Built    []*shelfBuilt        `json:"built"` // and not signed yet
	Versions []*shelfVersion      `json:"versions"`
	Previews []*shelfPreview      `json:"previews"`
	Making   map[int]*boardMaking `json:"making"` // by pull request; 0 is the app itself
	Ends     map[int]string       `json:"ends"`   // by build: the last day it opens
	Here     []*shelfHere         `json:"here"`
	Wanted   []shelfWant          `json:"wanted"`
}

type shelfBuilt struct {
	Pull   int         `json:"pull,omitempty"`
	Commit string      `json:"commit"`
	Title  string      `json:"title,omitempty"`
	Notes  []shelfNote `json:"notes"`
	At     int64       `json:"at"`
	File   shelfFile   `json:"file"`
}

type shelfVersion struct {
	Version string      `json:"version"`
	Build   int         `json:"build"`
	Commit  string      `json:"commit"`
	At      int64       `json:"at"`
	Ends    string      `json:"ends"`
	Notes   []shelfNote `json:"notes"`
	File    shelfFile   `json:"file"`
	Gone    bool        `json:"gone,omitempty"` // withdrawn
	Bundle  string      `json:"bundle"`
	Phones  []string    `json:"phones"`          // that it was signed for
	Needs   string      `json:"needs,omitempty"` // the iOS it needs at least
}

type shelfPreview struct {
	Pull    int         `json:"pull"`
	Title   string      `json:"title"`
	Notes   []shelfNote `json:"notes"`
	Commit  string      `json:"commit"`
	At      int64       `json:"at"`
	State   string      `json:"state"` // open, merged, closed
	Version string      `json:"version,omitempty"`
	Over    int64       `json:"over,omitempty"`
	Build   int         `json:"build,omitempty"`
	Ends    string      `json:"ends,omitempty"`
	File    shelfFile   `json:"file"`
	Signed  string      `json:"signed,omitempty"` // the commit that is in the file
	Bundle  string      `json:"bundle,omitempty"`
}

func (p *shelfPreview) ready() bool { return p.File.Name != "" && p.Signed == p.Commit }

type shelfHere struct {
	Phone   string `json:"phone"`
	Pull    int    `json:"pull,omitempty"`
	Version string `json:"version"`
	Build   int    `json:"build"`
	At      int64  `json:"at"`
	Seen    int64  `json:"seen,omitempty"` // when it was opened last
}

// shelfWant is what somebody pressed, and the next signing does.
type shelfWant struct {
	Pull int    `json:"pull,omitempty"`
	Back string `json:"back,omitempty"`
}

type shelfPhone struct {
	ID    string `json:"id"`
	UDID  string `json:"udid"`
	Model string `json:"model"`
	Name  string `json:"name"`
	IOS   string `json:"ios"`
	Added int64  `json:"added"`
	Seen  int64  `json:"seen"`
	State string `json:"state"`           // `asks`: somebody's new one, that the owner has not allowed yet
	Guest bool   `json:"guest,omitempty"` // somebody's an app is shared with, and not the owner's
	Was   string `json:"was,omitempty"`   // the fingerprint of one that is gone
	Gone  int64  `json:"gone,omitempty"`
	Back  bool   `json:"back,omitempty"` // it was gone once: what is on it is still told so when it goes again
}

type shelfKey struct {
	App  string `json:"app"`
	Pull int    `json:"pull,omitempty"`
}

type shelfLink struct {
	App   string    `json:"app"`
	Pull  int       `json:"pull,omitempty"`
	File  shelfFile `json:"file"`
	Build int       `json:"build"`
	Phone string    `json:"phone,omitempty"`
	Made  time.Time `json:"made"`
	Bytes int64     `json:"bytes,omitempty"`
	Ended time.Time `json:"ended,omitzero"`
}

type shelfInvite struct {
	Until   time.Time `json:"until"`
	Browser string    `json:"browser"`          // that asked for it
	Person  string    `json:"person,omitempty"` // or whom it is for
	Guest   string    `json:"guest,omitempty"`  // and which browser of theirs
}

func (s *Server) loadApps() error {
	is := &s.shelf.is
	if err := s.store.load(appsFile, is); err != nil {
		return fmt.Errorf("%s cannot be read: %w", appsFile, err)
	}
	is.whole()
	s.watch.state.Board = is.board()
	return nil
}

// whole has no map that is nothing.
func (h *shelf) whole() {
	for _, m := range []*map[string]string{&h.On, &h.Devices} {
		if *m == nil {
			*m = map[string]string{}
		}
	}
	if h.Keys == nil {
		h.Keys = map[string]shelfKey{}
	}
	if h.Sure == nil {
		h.Sure = map[string]bool{}
	}
	if h.near == nil {
		h.near = map[string]map[string]time.Time{}
	}
	if h.Links == nil {
		h.Links = map[string]*shelfLink{}
	}
	if h.Invites == nil {
		h.Invites = map[string]shelfInvite{}
	}
	for _, p := range h.People {
		for _, m := range []*map[string]int64{&p.Apps, &p.Left} {
			if *m == nil {
				*m = map[string]int64{}
			}
		}
		if p.Took == nil {
			p.Took = map[string]int{}
		}
	}
	for _, a := range h.Apps {
		if a.Making == nil {
			a.Making = map[int]*boardMaking{}
		}
		if a.Ends == nil {
			a.Ends = map[int]string{}
		}
	}
}

func (h *shelf) app(id string) *shelfApp {
	for _, a := range h.Apps {
		if a.ID == id {
			return a
		}
	}
	return nil
}

func (h *shelf) phone(id string) *shelfPhone {
	for _, p := range h.Phones {
		if p.ID == id {
			return p
		}
	}
	return nil
}

func (a *shelfApp) preview(pull int) *shelfPreview {
	for _, p := range a.Previews {
		if p.Pull == pull {
			return p
		}
	}
	return nil
}

func (a *shelfApp) has(phone string, pull int) *shelfHere {
	for _, h := range a.Here {
		if h.Phone == phone && h.Pull == pull {
			return h
		}
	}
	return nil
}

func numbered(version string) (n [3]int) {
	for i, p := range strings.SplitN(version, ".", 3) {
		n[i], _ = strconv.Atoi(p)
	}
	return n
}

func byVersion(a, b string) int {
	x, y := numbered(a), numbered(b)
	return cmp.Or(x[0]-y[0], x[1]-y[1], x[2]-y[2])
}

// offered is every version an iPhone may get, the newest first.
func (a *shelfApp) offered() []*shelfVersion {
	out := []*shelfVersion{}
	for _, v := range a.Versions {
		if !v.Gone {
			out = append(out, v)
		}
	}
	slices.SortFunc(out, func(x, y *shelfVersion) int { return byVersion(y.Version, x.Version) })
	return out
}

// board is what the rest of the dashboard knows of the apps: no file, no key and no iPhone's own number.
func (h *shelf) board() *phoneBoard {
	b := &phoneBoard{Phones: []boardPhone{}, Apps: []boardApp{}}
	b.Apple.Trouble, b.Apple.Membership = h.Apple.Trouble, h.Apple.Membership
	guest := map[string]bool{} // (those are shown with whom they belong to)
	for _, p := range h.Phones {
		if guest[p.ID] = p.Guest || p.Gone != 0; guest[p.ID] {
			continue
		}
		b.Phones = append(b.Phones, boardPhone{ID: p.ID, Name: p.Name, State: p.State, Added: p.Added, IOS: p.IOS, Seen: p.Seen})
	}
	for _, a := range h.Apps {
		one := boardApp{ID: a.ID, Number: a.Number, Name: a.Name, Repo: a.Repo, Icon: a.Icon, Ended: a.Ended, Making: a.Making[0], Earlier: []boardEarlier{}, Here: []boardHere{}, Previews: []boardPreview{}}
		for i, v := range a.offered() {
			if i == 0 {
				one.Newest, one.Bundle = &boardVersion{Version: v.Version, Build: v.Build, At: v.At, Ends: v.Ends, Size: v.File.Size, Notes: v.Notes}, v.Bundle
			} else {
				one.Earlier = append(one.Earlier, boardEarlier{v.Version, v.At})
			}
		}
		for _, x := range a.Here {
			if guest[x.Phone] {
				continue
			}
			one.Here = append(one.Here, boardHere{Phone: x.Phone, Pull: x.Pull, Version: x.Version, Build: x.Build, At: x.At, Ends: a.Ends[x.Build]})
		}
		for _, p := range a.Previews {
			one.Previews = append(one.Previews, boardPreview{Pull: p.Pull, Title: p.Title, State: p.State, Ready: p.ready(), Build: p.Build, Bundle: p.Bundle, At: p.At, Size: p.File.Size, Making: a.Making[p.Pull]})
		}
		slices.SortFunc(one.Previews, func(x, y boardPreview) int { return cmp.Compare(y.At, x.At) })
		b.Apps = append(b.Apps, one)
	}
	slices.SortStableFunc(b.Apps, func(x, y boardApp) int { return strings.Compare(strings.ToLower(x.Name), strings.ToLower(y.Name)) })
	return b
}

// changes does something to the shelf, keeps it, and says so everywhere.
func (s *Server) shelves(change func(h *shelf) error) error {
	raw, err := s.changed(change)
	if err != nil {
		return err
	}
	var b phoneBoard
	_ = json.Unmarshal(raw, &b)
	s.phonesSaid(&b)
	s.hub.tell("iphone")
	return nil
}

// changed is what is shown after a change that was kept. (Whatever happens inside, the lock is given back.)
func (s *Server) changed(change func(h *shelf) error) ([]byte, error) {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	if err := change(&s.shelf.is); err != nil {
		return nil, err
	}
	if err := s.store.save(appsFile, &s.shelf.is); err != nil {
		slog.Error("the iPhone apps cannot be kept", "error", err)
		return nil, errors.New("the data directory cannot be written")
	}
	return json.Marshal(s.shelf.is.board()) // (a copy: what is shown is read without this lock)
}

// shelfHas reads the shelf.
func (s *Server) shelfHas(at func(h *shelf)) {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	at(&s.shelf.is)
}

// ---- Files ------------------------------------------------------------------------------------------

func (s *Server) appFile(f shelfFile) string { return filepath.Join(s.store.dir, "apps", f.Name) }

// keeps writes what comes in to a file of its own.
func (s *Server) keeps(from io.Reader) (shelfFile, error) {
	f := shelfFile{Name: random(12)}
	if err := os.MkdirAll(filepath.Dir(s.appFile(f)), 0o700); err != nil {
		return f, err
	}
	to, err := os.OpenFile(s.appFile(f), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return f, err
	}
	sum := sha256.New()
	f.Size, err = io.Copy(io.MultiWriter(to, sum), from)
	if err == nil {
		err = to.Sync()
	}
	if cerr := to.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		s.drop(f)
	}
	f.SHA = hex.EncodeToString(sum.Sum(nil))
	return f, err
}

func (s *Server) drop(f shelfFile) {
	if f.Name != "" {
		_ = os.Remove(s.appFile(f))
	}
}

// prune takes away the files nobody can ask for any more.
func (s *Server) prune(a *shelfApp, now time.Time) {
	kept := slices.Clone(a.Versions)
	slices.SortFunc(kept, func(x, y *shelfVersion) int { return byVersion(y.Version, x.Version) })
	for i, v := range kept {
		if i >= versionsKept && !slices.ContainsFunc(a.Here, func(h *shelfHere) bool { return h.Pull == 0 && h.Version == v.Version }) {
			s.drop(v.File)
			a.Versions = slices.DeleteFunc(a.Versions, func(x *shelfVersion) bool { return x == v })
		}
	}
	built := func(which func(*shelfBuilt) bool) {
		a.Built = slices.DeleteFunc(a.Built, func(b *shelfBuilt) bool {
			if which(b) {
				s.drop(b.File)
				return true
			}
			return false
		})
	}
	a.Previews = slices.DeleteFunc(a.Previews, func(p *shelfPreview) bool {
		over := p.Over != 0 && now.Sub(at(p.Over)) > 24*time.Hour || now.Sub(at(p.At)) > previewsKept
		if over {
			s.drop(p.File)
			built(func(b *shelfBuilt) bool { return b.Pull == p.Pull })
			delete(a.Making, p.Pull)
		}
		return over
	})
	// What the default branch built and never became a version: the last three.
	mine := slices.DeleteFunc(slices.Clone(a.Built), func(b *shelfBuilt) bool { return b.Pull != 0 })
	slices.SortFunc(mine, func(x, y *shelfBuilt) int { return cmp.Compare(y.At, x.At) })
	built(func(b *shelfBuilt) bool { return b.Pull == 0 && slices.Index(mine, b) >= 3 })
}

// tidyApps forgets what has run out, and files no app has.
func (s *Server) tidyApps(now time.Time) {
	s.shelf.mu.Lock()
	h, old := &s.shelf.is, false
	for k, l := range h.Links {
		// (what was fetched whole says for longer whose iPhone an app is on, once that is opened: `which`)
		if age := now.Sub(l.Made); age > 24*time.Hour && l.Ended.IsZero() || age > fetchedKnown {
			delete(h.Links, k)
			old = true
		}
	}
	for k, i := range h.Invites {
		if now.After(i.Until) {
			delete(h.Invites, k)
			old = true
		}
	}
	last := map[string]string{} // (of what was fetched whole, the last of each app on each iPhone says enough)
	for k, l := range h.Links {
		if l.Ended.IsZero() || now.Sub(l.Made) < time.Hour {
			continue
		}
		of := l.App + " " + itoa(int64(l.Pull)) + " " + l.Phone
		if had := h.Links[last[of]]; had != nil && had.Ended.After(l.Ended) {
			delete(h.Links, k)
		} else {
			if had != nil {
				delete(h.Links, last[of])
			}
			last[of] = k
			continue
		}
		old = true
	}
	old = h.peopleTidy(now) || old
	known := map[string]bool{}
	for _, a := range h.Apps {
		s.prune(a, now)
		for _, b := range a.Built {
			known[b.File.Name] = true
		}
		for _, v := range a.Versions {
			known[v.File.Name] = true
		}
		for _, p := range a.Previews {
			known[p.File.Name] = true
		}
	}
	s.shelf.mu.Unlock()
	files, _ := os.ReadDir(filepath.Join(s.store.dir, "apps"))
	for _, f := range files {
		if i, err := f.Info(); err == nil && !known[f.Name()] && now.Sub(i.ModTime()) > time.Hour {
			_ = os.Remove(filepath.Join(s.store.dir, "apps", f.Name()))
		}
	}
	if old {
		_ = s.shelves(func(*shelf) error { return nil })
	}
}

// ---- Runs of standards --------------------------------------------------------------------------------

// appRun is a run of standards' own workflow: the pipeline, in any repository that is watched, or the one place with
// Apple's keys, on the default branch of standards alone.
func (s *Server) appRun(r *http.Request) (c *claims, signs bool) {
	c, err := s.progress.signedBy(r.Context(), bearer(r), time.Now())
	if err != nil {
		return nil, false
	}
	whose := s.watch.whose()
	s.watch.state.mu.RLock()
	known := s.watch.state.Repos[c.Repository]
	s.watch.state.mu.RUnlock()
	switch {
	case whose == "" || known == nil:
		return nil, false
	case c.Workflow == whose+"/.github/workflows/iphone.yml@refs/heads/main" && c.Repository == whose:
		return c, true
	case s.watch.runsOurs(c.Workflow, "standards.yml"):
		return c, false // whichever commit of standards it is at, it says only what its own repository built
	}
	return nil, false
}

// appAbout is what stands beside a file that comes in.
type appAbout struct {
	App     string      `json:"app"`
	Name    string      `json:"name"`
	Commit  string      `json:"commit"`
	Pull    int         `json:"pull"`
	Title   string      `json:"title"`
	Notes   []shelfNote `json:"notes"`
	Version string      `json:"version"`
	Build   int         `json:"build"`
	Ends    string      `json:"ends"`
	Bundle  string      `json:"bundle"`
	Key     string      `json:"key"`
	Needs   string      `json:"needs"`
	Phones  []string    `json:"phones"`
	SHA     string      `json:"sha"`
}

func stated(r *http.Request) (a appAbout, ok bool) {
	raw, err := base64.StdEncoding.DecodeString(r.Header.Get("X-About"))
	ok = err == nil && json.Unmarshal(raw, &a) == nil && anApp.MatchString(a.App) && a.App != "phones" && a.Pull >= 0
	return a, ok
}

func (s *Server) appsCI(w http.ResponseWriter, r *http.Request) {
	run, signs := s.appRun(r)
	if run == nil {
		plain(w, 403, "not a run of standards in a repository that is watched")
		return
	}
	what, more := r.PathValue("what"), r.PathValue("more")
	refuses := func(text string) { w.WriteHeader(409); reply(w, some{"refused": text}) }
	switch {
	case r.Method == "POST" && what == "built":
		said, ok := stated(r)
		if !ok || r.ContentLength > largestApp {
			plain(w, 400, "not an app")
			return
		}
		f, err := s.keeps(http.MaxBytesReader(w, r.Body, largestApp))
		if err != nil {
			plain(w, 503, "it did not arrive whole")
			return
		}
		if text := s.built(said, run, f); text != "" {
			s.drop(f)
			refuses(text)
			return
		}
		reply(w, f)
	case r.Method == "POST" && what == "icon" && anApp.MatchString(more):
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 300_000))
		if err != nil || !strings.HasPrefix(string(data), "\x89PNG\r\n\x1a\n") {
			plain(w, 400, "not an icon")
			return
		}
		_ = s.shelves(func(h *shelf) error {
			a := h.app(more)
			if a == nil || a.RepoID != run.RepositoryID || r.URL.Query().Has("pull") && a.Icon != 0 {
				return errNotThere // (a pull request's only while there is no other)
			}
			if err := s.store.write(iconName(more), data); err != nil {
				return err
			}
			a.Icon = time.Now().UnixMilli()
			return nil
		})
		reply(w, some{})
	case !signs:
		plain(w, 403, "not allowed")
	case r.Method == "GET" && what == "work":
		reply(w, s.appsWork())
	case r.Method == "GET" && what == "file" && regexp.MustCompile(`^[\w-]{8,40}$`).MatchString(more):
		http.ServeFile(w, r, s.appFile(shelfFile{Name: more}))
	case r.Method == "POST" && what == "number":
		var in struct {
			App string `json:"app"`
		}
		n := 0
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<10)).Decode(&in); err == nil {
			_ = s.shelves(func(h *shelf) error {
				if a := h.app(in.App); a != nil {
					a.Builds++
					n = a.Builds
				}
				return nil
			})
		}
		reply(w, some{"build": n})
	case r.Method == "POST" && what == "told":
		var in appsTold
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&in); err != nil {
			plain(w, 400, "not what is said here")
			return
		}
		if err := s.shelves(func(h *shelf) error { h.told(in, time.Now()); return nil }); err != nil {
			plain(w, 503, err.Error())
			return
		}
		reply(w, some{})
	case r.Method == "POST" && what == "push-key":
		var in AppleKept
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<10)).Decode(&in); err != nil {
			plain(w, 400, "not a key")
			return
		}
		if err := s.appleKeyComes(in); err != nil {
			refuses(err.Error())
			return
		}
		reply(w, some{})
	case r.Method == "POST" && what == "signed":
		said, ok := stated(r)
		if !ok {
			plain(w, 400, "not an app")
			return
		}
		f, err := s.keeps(http.MaxBytesReader(w, r.Body, 2*largestApp))
		if err != nil {
			plain(w, 503, "it did not arrive whole")
			return
		}
		if text := s.signedApp(said, f); text != "" {
			s.drop(f)
			refuses(text)
			return
		}
		reply(w, f)
	default:
		plain(w, 404, "not found")
	}
}

// built keeps an app that is not signed yet. The first one ties its name to its repository.
func (s *Server) built(said appAbout, run *claims, f shelfFile) (refused string) {
	err := s.shelves(func(h *shelf) error {
		a := h.app(said.App)
		if a != nil && a.RepoID != run.RepositoryID {
			return errors.New(said.App + " is " + a.Repo + "'s")
		}
		now := time.Now()
		if a == nil {
			a = &shelfApp{ID: said.App, RepoID: run.RepositoryID, Name: said.Name, Making: map[int]*boardMaking{}, Ends: map[int]string{}}
			for _, x := range h.Apps {
				a.Number = max(a.Number, x.Number)
			}
			a.Number++
			h.Apps = append(h.Apps, a)
		}
		a.Repo, a.Ended = run.Repository, false
		if said.Pull == 0 {
			a.Name = cmp.Or(said.Name, a.Name)
		}
		a.Built = slices.DeleteFunc(a.Built, func(b *shelfBuilt) bool {
			same := b.Pull == said.Pull && (b.Pull > 0 || b.Commit == said.Commit)
			if same {
				s.drop(b.File)
			}
			return same
		})
		a.Built = append(a.Built, &shelfBuilt{said.Pull, said.Commit, said.Title, said.Notes, now.UnixMilli(), f})
		if said.Pull > 0 {
			p := a.preview(said.Pull)
			if p == nil {
				p = &shelfPreview{Pull: said.Pull}
				a.Previews = append(a.Previews, p)
			}
			p.Title, p.Notes, p.Commit, p.At, p.State, p.Over = cmp.Or(said.Title, fmt.Sprintf("Pull request %d", said.Pull)), said.Notes, said.Commit, now.UnixMilli(), "open", 0
		}
		s.prune(a, now)
		return nil
	})
	if err != nil {
		return err.Error()
	}
	return ""
}

// signedApp keeps a signed app: the newest of its version, or of its pull request.
func (s *Server) signedApp(said appAbout, f shelfFile) (refused string) {
	err := s.shelves(func(h *shelf) error {
		a, now := h.app(said.App), time.Now()
		switch {
		case a == nil:
			return errors.New("no such app")
		case said.SHA != "" && said.SHA != f.SHA:
			return errors.New("it arrived broken")
		}
		if said.Pull > 0 {
			p := a.preview(said.Pull)
			if p == nil {
				return errors.New("that pull request is over")
			}
			s.drop(p.File)
			p.Build, p.Ends, p.File, p.Signed, p.Bundle = said.Build, said.Ends, f, said.Commit, said.Bundle
		} else {
			if !appVersion.MatchString(said.Version) {
				return errors.New("no such version")
			}
			v := &shelfVersion{said.Version, said.Build, said.Commit, now.UnixMilli(), said.Ends, said.Notes, f, false, said.Bundle, said.Phones, said.Needs}
			a.Versions = slices.DeleteFunc(a.Versions, func(x *shelfVersion) bool {
				if x.Version == v.Version {
					s.drop(x.File)
					v.At, v.Gone = x.At, x.Gone // (withdrawn, it stays so however often it is signed)
					return true
				}
				return false
			})
			a.Versions = append(a.Versions, v)
			a.Built = slices.DeleteFunc(a.Built, func(b *shelfBuilt) bool {
				if b.Pull == 0 && b.Commit == said.Commit {
					s.drop(b.File)
					return true
				}
				return false
			})
		}
		h.Keys[fingerprint(said.Key)] = shelfKey{said.App, said.Pull}
		a.Ends[said.Build] = said.Ends
		delete(a.Making, said.Pull)
		s.prune(a, now)
		return nil
	})
	if err != nil {
		return err.Error()
	}
	return ""
}

// appsWork is all that signing has to know to see what is due.
func (s *Server) appsWork() some {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	h := &s.shelf.is
	phones, wanted, apps := []some{}, []some{}, []some{}
	mine := []string{} // what is tried is for the owner alone
	for _, p := range h.allowed() {
		if !p.Guest {
			mine = append(mine, p.ID)
		}
		phones = append(phones, some{"id": p.ID, "udid": p.UDID, "name": p.Name, "state": p.State})
	}
	for _, a := range h.Apps {
		for _, x := range a.Wanted {
			one := some{"app": a.ID}
			if x.Pull > 0 {
				one["pull"] = x.Pull
			} else {
				one["back"] = x.Back
			}
			wanted = append(wanted, one)
		}
		built, versions, previews := []some{}, []some{}, []some{}
		for _, b := range a.Built {
			built = append(built, some{"pull": b.Pull, "commit": b.Commit, "title": b.Title, "notes": notNil(b.Notes), "file": b.File.Name, "sha": b.File.SHA})
		}
		for _, v := range a.Versions {
			versions = append(versions, some{"version": v.Version, "build": v.Build, "commit": v.Commit, "at": v.At, "ends": v.Ends, "file": v.File.Name, "sha": v.File.SHA, "gone": v.Gone, "notes": notNil(v.Notes), "phones": notNil(v.Phones)})
		}
		for _, p := range a.Previews {
			previews = append(previews, some{"pull": p.Pull, "state": p.State, "build": p.Build, "ends": p.Ends, "commit": p.Commit, "signed": p.Signed, "file": p.File.Name, "version": p.Version})
		}
		apps = append(apps, some{"id": a.ID, "number": a.Number, "repo": a.Repo, "name": a.Name, "ended": a.Ended, "builds": a.Builds, "built": built, "versions": versions, "previews": previews, "phones": h.phonesOf(a.ID), "mine": mine})
	}
	return some{"apple": h.Apple, "push": s.notify.apple.called(), "push_refused": s.notify.apple.refusal(), "phones": phones, "wanted": wanted, "apps": apps}
}

func notNil[T any](x []T) []T {
	if x == nil {
		return []T{}
	}
	return x
}

// appsTold is what signing says as it goes.
type appsTold struct {
	Apple *struct {
		Trouble    json.RawMessage `json:"trouble"` // nothing, or that there is none any more
		Membership string          `json:"membership"`
	} `json:"apple"`
	Making *struct {
		App  string `json:"app"`
		Pull int    `json:"pull"`
		boardMaking
	} `json:"making"`
	Made *struct {
		App  string `json:"app"`
		Pull int    `json:"pull"`
	} `json:"made"`
	Unwanted *struct {
		App  string    `json:"app"`
		What shelfWant `json:"what"`
	} `json:"unwanted"`
	Phones []struct {
		ID    string `json:"id"`
		State string `json:"state"`
	} `json:"phones"`
	Pull *struct {
		App     string `json:"app"`
		Pull    int    `json:"pull"`
		State   string `json:"state"`
		Version string `json:"version"`
	} `json:"pull"`
	Ended *struct {
		App string `json:"app"`
	} `json:"ended"`
}

func (h *shelf) told(in appsTold, now time.Time) {
	if in.Apple != nil {
		if len(in.Apple.Trouble) > 0 {
			var t *phoneTrouble
			_ = json.Unmarshal(in.Apple.Trouble, &t)
			if t != nil {
				t.Since = now.UnixMilli()
				if had := h.Apple.Trouble; had != nil && had.Title == t.Title {
					t.Since = had.Since
				}
			}
			h.Apple.Trouble = t
		}
		h.Apple.Membership = cmp.Or(in.Apple.Membership, h.Apple.Membership)
	}
	if m := in.Making; m != nil {
		if a := h.app(m.App); a != nil {
			one := m.boardMaking
			one.Of, one.Word, one.At = cmp.Or(one.Of, 26), cmp.Or(one.Word, "signing"), now.UnixMilli()
			if t := one.Trouble; t != nil {
				t.Since, t.Tries = now.UnixMilli(), 1
				if had := a.Making[m.Pull]; had != nil && had.Trouble != nil && had.Trouble.Title == t.Title {
					t.Since, t.Tries = had.Trouble.Since, had.Trouble.Tries+1
				}
			}
			a.Making[m.Pull] = &one
		}
	}
	if in.Made != nil {
		if a := h.app(in.Made.App); a != nil {
			delete(a.Making, in.Made.Pull)
		}
	}
	if in.Unwanted != nil {
		if a := h.app(in.Unwanted.App); a != nil {
			a.Wanted = slices.DeleteFunc(a.Wanted, func(x shelfWant) bool { return x == in.Unwanted.What })
		}
	}
	for _, p := range in.Phones {
		if x := h.phone(p.ID); x != nil && slices.Contains([]string{"new", "checking", "signing", "ready"}, p.State) {
			x.State = p.State
		}
	}
	if in.Pull != nil {
		if a := h.app(in.Pull.App); a != nil {
			if p := a.preview(in.Pull.Pull); p != nil {
				p.State, p.Version = in.Pull.State, cmp.Or(in.Pull.Version, p.Version)
				if p.State != "open" && p.Over == 0 {
					p.Over = now.UnixMilli()
				}
			}
		}
	}
	if in.Ended != nil {
		if a := h.app(in.Ended.App); a != nil {
			a.Ended = true
		}
	}
}

// ---- Installing ---------------------------------------------------------------------------------------

// link is where iOS gets an app from, for ten minutes.
func (h *shelf) link(app string, pull int, phone string, now time.Time) string {
	a := h.app(app)
	if a == nil {
		return ""
	}
	l := &shelfLink{App: app, Pull: pull, Phone: phone, Made: now}
	if pull > 0 {
		if p := a.preview(pull); p != nil {
			l.File, l.Build = p.File, p.Build
		}
	} else if all := a.offered(); len(all) > 0 {
		l.File, l.Build = all[0].File, all[0].Build
	}
	if l.File.Name == "" {
		return ""
	}
	return h.linked(l)
}

// linkTo is the same for one version, on the iPhone of somebody it was signed for.
func (h *shelf) linkTo(a *shelfApp, v *shelfVersion, phone string, now time.Time) string {
	return h.linked(&shelfLink{App: a.ID, Phone: phone, Made: now, File: v.File, Build: v.Build})
}

func (h *shelf) linked(l *shelfLink) string {
	for k, x := range h.Links { // (what was pressed before, and is not being fetched, is not said any more)
		if x.App == l.App && x.Pull == l.Pull && x.Phone == l.Phone && x.Bytes == 0 {
			delete(h.Links, k)
		}
	}
	word := random(24)
	h.Links[word] = l
	return word
}

// phonesOf are the iPhones an app is signed for.
func (h *shelf) phonesOf(app string) []string {
	out := []string{}
	for _, p := range h.allowed() {
		if h.shares(app, p.ID) {
			out = append(out, p.ID)
		}
	}
	return out
}

func (s *Server) itms(word string) string {
	return "itms-services://?action=download-manifest&url=" + strings.ReplaceAll(strings.ReplaceAll(s.address+hooksOfTheApp+"/i/"+word+"/app.plist", ":", "%3A"), "/", "%2F")
}

func escaped(text string) string {
	var b strings.Builder
	_ = xml.EscapeText(&b, []byte(text))
	return b.String()
}

const plistHead = `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">`

func (s *Server) appsFetch(w http.ResponseWriter, r *http.Request) {
	word, now := r.PathValue("link"), time.Now()
	s.shelf.mu.Lock()
	l := s.shelf.is.Links[word]
	if l == nil || now.Sub(l.Made) > linkLasts {
		s.shelf.mu.Unlock()
		plain(w, 404, "this link has ended")
		return
	}
	link := *l
	a := s.shelf.is.app(link.App)
	if p := s.shelf.is.phone(link.Phone); a == nil || p != nil && p.Guest && !s.shelf.is.shares(link.App, link.Phone) {
		s.shelf.mu.Unlock()
		plain(w, 404, "this link has ended") // (it was stopped since it was pressed)
		return
	}
	name, version, bundle := a.Name, "0.0.0", ""
	if link.Pull > 0 {
		name += fmt.Sprintf(" #%d", link.Pull)
		if p := a.preview(link.Pull); p != nil && p.File == link.File {
			bundle = p.Bundle
		}
	}
	for _, v := range a.Versions {
		if link.Pull == 0 && v.File == link.File {
			version, bundle = v.Version, v.Bundle
		}
	}
	s.shelf.mu.Unlock()
	if bundle == "" {
		plain(w, 404, "this link has ended")
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	base := s.address + hooksOfTheApp + "/i/" + word
	switch r.PathValue("what") {
	case "app.plist":
		w.Header().Set("Content-Type", "text/xml; charset=utf-8")
		_, _ = fmt.Fprintf(w, plistHead+`<dict><key>items</key><array><dict>
<key>assets</key><array>
<dict><key>kind</key><string>software-package</string><key>url</key><string>%s/app.ipa</string></dict>
<dict><key>kind</key><string>display-image</string><key>url</key><string>%s/icon.png</string></dict>
</array>
<key>metadata</key><dict>
<key>bundle-identifier</key><string>%s</string>
<key>bundle-version</key><string>%s</string>
<key>kind</key><string>software</string>
<key>title</key><string>%s</string>
</dict></dict></array></dict></plist>
`, base, base, escaped(bundle), escaped(version), escaped(name))
	case "icon.png":
		data, err := s.store.read(iconName(link.App))
		if err != nil {
			plain(w, 404, "it has none")
			return
		}
		w.Header().Set("Content-Type", "image/png")
		_, _ = w.Write(data)
	case "app.ipa":
		f, err := os.Open(s.appFile(link.File))
		if err != nil {
			plain(w, 404, "this link has ended")
			return
		}
		defer f.Close()
		w.Header().Set("Content-Type", "application/octet-stream")
		if r.Method == http.MethodHead {
			http.ServeContent(w, r, "", time.Time{}, f)
			return
		}
		http.ServeContent(&fetches{ResponseWriter: w, taken: func(to int64) { s.taken(word, to) }}, r, "", time.Time{}, f)
	default:
		plain(w, 404, "not found")
	}
}

// fetches tells how far into the file whoever fetches it has come.
type fetches struct {
	http.ResponseWriter
	taken func(to int64)
	at    int64
}

var fromByte = regexp.MustCompile(`^bytes (\d+)-`)

func (c *fetches) WriteHeader(code int) {
	if m := fromByte.FindStringSubmatch(c.Header().Get("Content-Range")); m != nil {
		c.at, _ = strconv.ParseInt(m[1], 10, 64)
	}
	c.ResponseWriter.WriteHeader(code)
}

func (c *fetches) Write(p []byte) (int, error) {
	n, err := c.ResponseWriter.Write(p)
	c.at += int64(n)
	c.taken(c.at)
	return n, err
}

func (s *Server) taken(word string, to int64) {
	s.shelf.mu.Lock()
	l := s.shelf.is.Links[word]
	if l == nil || to <= l.Bytes {
		s.shelf.mu.Unlock()
		return
	}
	first := l.Bytes == 0
	l.Bytes = to
	ends := to >= l.File.Size && l.Ended.IsZero()
	if ends {
		l.Ended = time.Now()
	}
	tells := first || ends || time.Since(s.shelf.said) > saidEvery
	if tells {
		s.shelf.said = time.Now()
	}
	s.shelf.mu.Unlock()
	if ends {
		_ = s.shelves(func(h *shelf) error {
			for _, p := range h.People { // (iOS does not say that it is installed: what arrived whole is taken to be)
				if p.Phone != "" && p.Phone == l.Phone && l.Pull == 0 {
					p.Took[l.App] = l.Build
				}
			}
			return nil
		})
	} else if tells {
		s.hub.tell("iphone")
	}
}

// OnThis is what this iPhone has of an app, or gets now.
type OnThis struct {
	State   string    `json:"state" one:"none,asked,stuck,sending,finishing,has"`
	Version string    `json:"version,omitempty"`
	Ends    string    `json:"ends,omitempty"` // the last day it opens
	Newer   bool      `json:"newer"`          // there is a newer version, or a newer signature
	Share   float64   `json:"share,omitempty"`
	Since   time.Time `json:"since,omitzero"` // when Install was pressed
}

// onThis is how one app, or one of its pull requests, stands on one iPhone.
func (h *shelf) onThis(a *shelfApp, pull int, phone string, now time.Time) *OnThis {
	if h.phone(phone) == nil {
		return nil
	}
	newest := 0
	if pull > 0 {
		if p := a.preview(pull); p != nil {
			newest = p.Build
		}
	} else if all := a.offered(); len(all) > 0 {
		newest = all[0].Build
	}
	out, has := &OnThis{State: "none"}, a.has(phone, pull)
	if has != nil {
		out = &OnThis{State: "has", Version: has.Version, Ends: a.Ends[has.Build], Newer: newest > has.Build}
	}
	var l *shelfLink
	for _, x := range h.Links {
		if x.App == a.ID && x.Pull == pull && x.Phone == phone && (l == nil || x.Made.After(l.Made)) {
			l = x
		}
	}
	if l == nil || has != nil && has.Build >= l.Build {
		return out
	}
	state := ""
	switch ago := now.Sub(l.Made); {
	case !l.Ended.IsZero():
		if now.Sub(l.Ended) < linkLasts {
			state, out.Share = "finishing", 1
		}
	case ago > time.Hour:
	case l.Bytes > 0:
		state, out.Share = "sending", min(1, float64(l.Bytes)/float64(max(1, l.File.Size)))
	case ago >= linkStuck:
		state = "stuck"
	default:
		state = "asked"
	}
	if state != "" {
		out.State, out.Since = state, l.Made
	}
	return out
}

// ---- What an app asks --------------------------------------------------------------------------------

func (s *Server) appAsks(w http.ResponseWriter, r *http.Request) {
	id, key := r.PathValue("app"), bearer(r)
	var said struct {
		Build   int    `json:"build"`
		Version string `json:"version"`
		Phone   string `json:"phone"` // what iOS calls the iPhone to the owner's apps
		Model   string `json:"model"`
		Install bool   `json:"install"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<10)).Decode(&said); err != nil || len(key) < 20 || len(said.Version) > 20 || len(said.Phone) > 60 || len(said.Model) > 40 {
		plain(w, 404, "not found")
		return
	}
	s.shelf.mu.Lock()
	k, known := s.shelf.is.Keys[fingerprint(key)]
	s.shelf.mu.Unlock()
	if !known || k.App != id {
		plain(w, 404, "not found")
		return
	}
	out := some{"version": said.Version, "build": said.Build, "notes": []string{}, "page": s.address + "/apps/" + id}
	_ = s.shelves(func(h *shelf) error {
		a, now := h.app(id), time.Now()
		if a == nil {
			return errNotThere
		}
		phone, may := h.which(said.Phone, said.Model, k, said.Build, network(cameFrom(r)))
		p := h.phone(phone)
		if p != nil {
			p.Seen = now.UnixMilli()
			if k.Pull > 0 { // one name for all previews: the one before is gone
				a.Here = slices.DeleteFunc(a.Here, func(x *shelfHere) bool { return x.Phone == phone && x.Pull > 0 && x.Pull != k.Pull })
			}
			if had := a.has(phone, k.Pull); had == nil {
				a.Here = append(a.Here, &shelfHere{phone, k.Pull, said.Version, said.Build, now.UnixMilli(), 0})
			} else if had.Build != said.Build {
				had.Version, had.Build, had.At = said.Version, said.Build, now.UnixMilli()
			}
			a.has(phone, k.Pull).Seen = now.UnixMilli()
			may = []string{phone}
		}
		have, guests := 0, false
		for _, x := range may {
			if h.shares(id, x) {
				have++
			}
			guests = guests || h.phone(x).Guest
		}
		sure := len(h.People) == 0 || p != nil && !p.Guest && h.Sure[said.Phone]
		switch {
		case p != nil && p.Guest:
			out["page"] = h.guestPageOf(s, phone)
		case !sure && said.Phone != "": // its browser may know more (guests.go, guestMine)
			out["page"] = s.address + "/get/mine?d=" + s.asksWhose(said.Phone, said.Model, id)
		}
		out["shared"] = guests || p == nil && len(h.People) > 0
		// The key is in every copy of the app, and what else is said here anybody can say. So nothing can be fetched by it
		// once the app is somebody's too: Install leads to a page, whose cookie shows more. Whoever is taken for somebody with whom
		// it is not shared any more hears of nothing new, and one that surely is closes (iphone/Standards/Updates.swift).
		if len(h.People) > 0 && have < max(1, len(may)) {
			if len(may) > 0 && have == 0 {
				out["closed"], out["by"] = true, h.Owner
			}
			return nil
		}
		notes := []shelfNote{}
		if k.Pull > 0 {
			if p := a.preview(k.Pull); p != nil && p.File.Name != "" {
				out["version"], out["build"], notes = "0.0.0", p.Build, p.Notes
			}
		} else if all := a.offered(); len(all) > 0 {
			v := all[0]
			if p != nil && p.Guest {
				v = a.newest(phone) // (what is not signed for them yet is no news)
			}
			if v != nil {
				out["version"], out["build"], notes = v.Version, v.Build, v.Notes
			}
		}
		texts := []string{}
		for _, n := range notes {
			texts = append(texts, n.Text)
		}
		out["notes"] = texts
		if said.Install && sure {
			if word := h.link(id, k.Pull, phone, now); word != "" {
				out["install"] = s.itms(word)
			}
		}
		return nil
	})
	w.Header().Set("Cache-Control", "no-store")
	reply(w, out)
}

const fetchedKnown = 60 * 24 * time.Hour

// which iPhone it is. Apps don't know the number it is on the list with. It is the one that says the same name for itself
// as before; else one of this model that fetched this app and was not opened since. Where that can be more than one,
// the one whose page was open in the same network a moment ago, where no other's ever was; else all of them are the answer, and nothing is kept: a guess
// would be believed for ever.
func (h *shelf) which(device, model string, k shelfKey, build int, from string) (is string, may []string) {
	if device == "" {
		return "", nil
	}
	if p := h.Devices[device]; h.phone(p) != nil {
		return p, nil
	}
	named := map[string]bool{}
	for _, p := range h.Devices {
		named[p] = true
	}
	alike, last := []string{}, map[string]time.Time{}
	for _, p := range h.Phones {
		if p.Model == model && p.State != "asks" {
			alike = append(alike, p.ID)
		}
	}
	for _, l := range h.Links {
		if l.App == k.App && l.Pull == k.Pull && l.Ended.After(last[l.Phone]) {
			last[l.Phone] = l.Ended
		}
	}
	if len(h.People) == 0 {
		// (all of them are the owner's: the one that fetched last)
		for _, p := range alike {
			if is == "" || last[p].After(last[is]) {
				is = p
			}
		}
		if is != "" && (len(alike) == 1 || !last[is].IsZero()) {
			h.names(device, is)
			return is, nil
		}
		return "", nil
	}
	a := h.app(k.App)
	fetched := func(p string) bool {
		seen := time.Time{}
		if x := a.has(p, k.Pull); x != nil {
			seen = at(cmp.Or(x.Seen, x.At))
		}
		if named[p] {
			return last[p].After(seen) // (it was deleted and fetched again, and calls itself something new)
		}
		return !last[p].IsZero() || slices.ContainsFunc(h.People, func(x *shelfPerson) bool { return x.Phone == p && x.Took[k.App] == build })
	}
	for _, p := range alike {
		if fetched(p) {
			may = append(may, p)
		}
	}
	near := slices.DeleteFunc(slices.Clone(may), func(p string) bool { return from == "" || h.near[p][from].IsZero() })
	if len(near) == 1 && time.Since(h.near[near[0]][from]) < linkLasts {
		may = near
	}
	if len(may) == 1 {
		h.names(device, may[0])
		return may[0], nil
	}
	if len(may) == 0 && len(alike) == 1 && !h.phone(alike[0]).Guest { // the owner's own, after it was set up anew
		return "", alike
	}
	return "", may
}

// openIn remembers where a page was open.
func (h *shelf) openIn(phone, network string, now time.Time) {
	if len(h.near[phone]) >= 50 || h.near[phone] == nil {
		h.near[phone] = map[string]time.Time{}
	}
	h.near[phone][network] = now
}

// names keeps what an iPhone calls itself to the owner's apps, which is one thing at a time.
func (h *shelf) names(device, phone string) {
	for k, p := range h.Devices {
		if p == phone {
			delete(h.Devices, k)
			delete(h.Sure, k)
		}
	}
	h.Devices[device] = phone
}

// network is what the requests of one iPhone have in common, also where each has an address of its own (IPv6).
func network(from string) string {
	at, err := netip.ParseAddr(from)
	if err != nil {
		return ""
	}
	if at = at.Unmap(); at.Is6() {
		p, _ := at.Prefix(64)
		return p.String()
	}
	return at.String()
}

// ---- The iPhones --------------------------------------------------------------------------------------

var models = map[string]string{
	"iPhone19,2": "iPhone 18 Pro", "iPhone19,3": "iPhone 18 Pro Max", "iPhone19,7": "iPhone 18 Pro Max",
	"iPhone18,1": "iPhone 17 Pro", "iPhone18,2": "iPhone 17 Pro Max", "iPhone18,3": "iPhone 17", "iPhone18,4": "iPhone Air",
	"iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max", "iPhone17,3": "iPhone 16", "iPhone17,4": "iPhone 16 Plus", "iPhone17,5": "iPhone 16e",
	"iPhone16,1": "iPhone 15 Pro", "iPhone16,2": "iPhone 15 Pro Max", "iPhone15,4": "iPhone 15", "iPhone15,5": "iPhone 15 Plus",
}

// PhoneInvite is where an iPhone is asked which one it is.
type PhoneInvite struct {
	Profile string    `json:"profile"` // to open in Safari, on the iPhone itself
	Until   time.Time `json:"until"`
}

func (s *Server) phoneInvite(_ http.ResponseWriter, r *http.Request) (PhoneInvite, error) {
	me, err := s.who(r)
	if err != nil {
		return PhoneInvite{}, err
	}
	word, until := random(24), time.Now().Add(inviteLasts).UTC()
	err = s.shelves(func(h *shelf) error { h.Invites[word] = shelfInvite{Until: until, Browser: me.id()}; return nil })
	return PhoneInvite{s.address + hooksOfTheApp + "/add/" + word, until}, err
}

// invited is whether an invite is good.
func (s *Server) invited(word string) bool {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	i, ok := s.shelf.is.Invites[word]
	return ok && time.Now().Before(i.Until)
}

func (s *Server) phoneProfile(w http.ResponseWriter, r *http.Request) {
	word := r.PathValue("invite")
	if !s.invited(word) {
		sentencePage(w, 404, "This link has ended", "Go back to the page you came from, and ask for it once more.")
		return
	}
	host := strings.TrimPrefix(strings.TrimPrefix(s.address, "https://"), "http://")
	parts := strings.Split(strings.Split(host, ":")[0], ".")
	slices.Reverse(parts)
	id := strings.ToUpper(hex.EncodeToString([]byte(random(12)))[:32])
	w.Header().Set("Content-Type", "application/x-apple-aspen-config")
	w.Header().Set("Content-Disposition", `attachment; filename="add-this-iphone.mobileconfig"`)
	w.Header().Set("Cache-Control", "no-store")
	_, _ = fmt.Fprintf(w, plistHead+`<dict>
<key>PayloadContent</key><dict>
<key>URL</key><string>%s</string>
<key>DeviceAttributes</key><array><string>UDID</string><string>PRODUCT</string><string>VERSION</string></array>
</dict>
<key>PayloadOrganization</key><string>%s</string>
<key>PayloadDisplayName</key><string>Add this iPhone</string>
<key>PayloadDescription</key><string>Tells %s this iPhone's ID and model, once. It installs nothing and stays nowhere.</string>
<key>PayloadVersion</key><integer>1</integer>
<key>PayloadUUID</key><string>%s-%s-%s-%s-%s</string>
<key>PayloadIdentifier</key><string>%s.add</string>
<key>PayloadType</key><string>Profile Service</string>
</dict></plist>
`, escaped(s.address+hooksOfTheApp+"/add/"+word), escaped(host), escaped(host), id[:8], id[8:12], id[12:16], id[16:20], id[20:32], escaped(strings.Join(parts, ".")))
}

var aUDID = regexp.MustCompile(`^[0-9A-Fa-f]{8}-?[0-9A-Fa-f]{16,32}$`)

// phoneAnswers: an iPhone says which one it is. The answer is signed by it and holds a property list as it is written.
func (s *Server) phoneAnswers(w http.ResponseWriter, r *http.Request) {
	word := r.PathValue("invite")
	raw, _ := io.ReadAll(io.LimitReader(r.Body, 100_000))
	said := func(key string) string {
		m := regexp.MustCompile(`<key>` + key + `</key>\s*<string>([\w,.-]{1,64})</string>`).FindSubmatch(raw)
		if m == nil {
			return ""
		}
		return string(m[1])
	}
	udid, model := said("UDID"), said("PRODUCT")
	if !s.invited(word) {
		plain(w, 404, "this link has ended")
		return
	}
	if !aUDID.MatchString(udid) || !strings.HasPrefix(model, "iPhone") {
		plain(w, 400, "this is not an iPhone")
		return
	}
	news, asks := Notice{}, false
	err := s.shelves(func(h *shelf) error {
		i, ok := h.Invites[word]
		if !ok {
			return errNotThere
		}
		delete(h.Invites, word)
		if x := h.person(i.Person); i.Person != "" && (x == nil || x.Over != 0) {
			return errNotThere // (stopped since: its number is not kept)
		}
		now := time.Now().UnixMilli()
		is := fingerprint(strings.ToUpper(udid))
		at := slices.IndexFunc(h.Phones, func(p *shelfPhone) bool { return strings.EqualFold(p.UDID, udid) || p.Was == is })
		if at < 0 {
			h.Phones = append(h.Phones, &shelfPhone{ID: random(9), UDID: udid, Model: model, Name: cmp.Or(models[model], "iPhone"), Added: now, State: "new", Guest: i.Person != ""})
			at = len(h.Phones) - 1
			if i.Person != "" {
				h.Phones[at].State = "asks"
			}
		}
		p := h.Phones[at]
		if p.Gone != 0 { // it was here once
			p.Back = true
			p.UDID, p.Was, p.Gone, p.State = udid, "", 0, map[bool]string{true: "asks", false: "new"}[i.Person != ""]
		}
		p.IOS, p.Seen = said("VERSION"), now
		if i.Person != "" {
			news = h.claims(i, p, time.UnixMilli(now))
			asks = p.State == "asks"
			return nil
		}
		h.On[i.Browser] = p.ID
		if p.Guest = false; p.State == "asks" {
			p.State = "new"
		}
		return nil
	})
	if err != nil {
		plain(w, 404, "this link has ended")
		return
	}
	if news.Title != "" {
		s.notify.say("person "+word, news)
	}
	if !asks { // (Apple hears of it once the owner said yes)
		s.signs()
	}
	http.Redirect(w, r, s.address+hooksOfTheApp+"/added", http.StatusMovedPermanently)
}

func (s *Server) phoneAdded(w http.ResponseWriter, _ *http.Request) {
	sentencePage(w, 200, "This iPhone is added", "The page you came from has gone on by itself: open it again.")
}

// sentencePage is a page for somebody who is not signed in: a sentence.
func sentencePage(w http.ResponseWriter, code int, title, text string, press ...string) {
	form := ""
	for _, x := range press { // (it is sent to where the page is)
		form = `<form method="post"><button>` + escaped(x) + `</button></form>`
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_, _ = fmt.Fprintf(w, `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,viewport-fit=cover"><title>%s</title><style>:root{color-scheme:light dark}body{font:17px/1.5 system-ui;margin:0;min-height:100svh;display:grid;place-content:center;padding:2rem;max-width:24rem;margin-inline:auto}h1{font-size:1.5rem;margin:0 0 .5rem}p{margin:0 0 1rem;opacity:.8}button{font:inherit;font-weight:600;min-height:3rem;width:100%%;border:0;border-radius:6px;background:#17473d;color:#fff}</style><h1>%s</h1><p>%s</p>%s</html>`, escaped(title), escaped(title), escaped(text), form)
}

// PhoneNamed changes an iPhone: its name, or that this browser is on it.
type PhoneNamed struct {
	Name string `json:"name,omitempty"`
	This bool   `json:"this,omitempty"`
}

func (s *Server) phoneChange(_ http.ResponseWriter, r *http.Request) (Phones, error) {
	var in PhoneNamed
	if err := read(r, &in); err != nil {
		return Phones{}, err
	}
	me, err := s.who(r)
	if err != nil {
		return Phones{}, err
	}
	err = s.shelves(func(h *shelf) error {
		p := h.phone(r.PathValue("id"))
		if p == nil {
			return errNotThere
		}
		if name := strings.TrimSpace(in.Name); name != "" {
			p.Name = string([]rune(name)[:min(40, len([]rune(name)))])
		}
		if in.This {
			h.On[me.id()] = p.ID
		}
		return nil
	})
	return s.phonesFor(r), err
}

func (s *Server) phoneRemove(_ http.ResponseWriter, r *http.Request) (Phones, error) {
	name := ""
	err := s.shelves(func(h *shelf) error {
		id := r.PathValue("id")
		p := h.phone(id)
		if p == nil {
			return errNotThere
		}
		name = p.Name
		h.Phones = slices.DeleteFunc(h.Phones, func(x *shelfPhone) bool { return x.ID == id })
		for _, x := range h.People { // (somebody's link that was tried on it)
			if x.Asks == id {
				x.Asks = ""
			}
			if x.Phone == id {
				x.Phone, x.Took = "", map[string]int{}
			}
			x.Keys = slices.DeleteFunc(x.Keys, func(k shelfGuest) bool { return k.Phone == id })
		}
		for _, a := range h.Apps {
			a.Here = slices.DeleteFunc(a.Here, func(x *shelfHere) bool { return x.Phone == id })
		}
		for _, m := range []map[string]string{h.On, h.Devices} {
			for k, v := range m {
				if v == id {
					delete(m, k)
				}
			}
		}
		for k, l := range h.Links {
			if l.Phone == id {
				delete(h.Links, k)
			}
		}
		return nil
	})
	if err == nil {
		s.done(r, "remove iPhone", name, nil)
	}
	return s.phonesFor(r), err
}

// AppInstall is what is installed: the app itself, or what a pull request makes of it.
type AppInstall struct {
	Pull int `json:"pull,omitempty"`
}

// AppLink opens iOS's own question on an iPhone.
type AppLink struct {
	Link string `json:"link"`
}

func (s *Server) appInstall(_ http.ResponseWriter, r *http.Request) (AppLink, error) {
	var in AppInstall
	if r.ContentLength != 0 {
		if err := read(r, &in); err != nil {
			return AppLink{}, err
		}
	}
	me, err := s.who(r)
	if err != nil {
		return AppLink{}, err
	}
	word := ""
	err = s.shelves(func(h *shelf) error {
		phone := ""
		if me.id() != "" {
			phone = h.On[me.id()]
		}
		if h.app(r.PathValue("id")) == nil {
			return errNotThere
		}
		if word = h.link(r.PathValue("id"), in.Pull, phone, time.Now()); word == "" {
			return say{409, "There is nothing signed to install.", 0}
		}
		return nil
	})
	if err != nil {
		return AppLink{}, err
	}
	time.AfterFunc(linkStuck+time.Second, func() { s.hub.tell("iphone") })
	return AppLink{s.itms(word)}, nil
}

// sendToPhone rings the owner's iPhones: whoever presses it there installs it.
func (s *Server) sendToPhone(ctx context.Context, app PhoneApp, pull int) error {
	a, err := s.store.Access()
	if err != nil {
		return err
	}
	s.shelf.mu.Lock()
	on := map[string]bool{}
	for b := range s.shelf.is.On {
		on[b] = true
	}
	s.shelf.mu.Unlock()
	x := Notice{Kind: "iphone", What: "app", Mood: "good", Title: app.Name, Text: "Press to install it on this iPhone.", Link: "/apps/" + app.ID, Repo: app.Repo, Thing: "send " + app.ID}
	if pull > 0 {
		x.Title, x.Link = fmt.Sprintf("%s #%d", app.Name, pull), fmt.Sprintf("/apps/%s/%d", app.ID, pull)
	} else if app.Newest != nil {
		x.Title += " " + app.Newest.Version
	}
	sent := 0
	for _, b := range a.Browsers {
		if b.Push == nil || time.Now().After(b.Until) || !on[b.ID] && !strings.Contains(b.Name, "iPhone") {
			continue
		}
		ctx, done := context.WithTimeout(ctx, 20*time.Second)
		err := s.notify.deliver(ctx, *b.Push, x)
		done()
		s.notify.settle(b, err, x.Title)
		if err == nil {
			sent++
		}
	}
	if sent == 0 {
		return say{409, "No iPhone takes this dashboard's notifications yet. Open " + strings.TrimPrefix(s.address, "https://") + x.Link + " on it instead.", 0}
	}
	return nil
}

// signs has standards look at once at what there is to sign. It looks every hour anyway.
func (s *Server) signs() {
	go func() {
		ctx, done := context.WithTimeout(context.Background(), 30*time.Second)
		defer done()
		if whose := s.watch.whose(); whose != "" {
			if err := s.dispatch(ctx, whose, "iphone.yml", "main", map[string]string{}); err != nil {
				slog.Warn("signing was not started, and is found within the hour", "error", err)
			}
		}
	}()
}

func (s *Server) appRoutes(m *http.ServeMux) {
	m.HandleFunc(hooksOfTheApp+"/ci/{what}", s.appsCI)
	m.HandleFunc(hooksOfTheApp+"/ci/{what}/{more}", s.appsCI)
	m.HandleFunc("GET "+hooksOfTheApp+"/i/{link}/{what}", s.appsFetch)
	m.HandleFunc("POST "+hooksOfTheApp+"/u/{app}", s.appAsks)
	m.HandleFunc("POST "+hooksOfTheApp+"/u/{app}/push", s.relayJoin)
	m.HandleFunc("DELETE "+hooksOfTheApp+"/u/{app}/push", s.relayLeave)
	m.HandleFunc("POST "+hooksOfTheApp+"/push/{key}", s.relayTakes)
	m.HandleFunc("GET "+hooksOfTheApp+"/add/{invite}", s.phoneProfile)
	m.HandleFunc("POST "+hooksOfTheApp+"/add/{invite}", s.phoneAnswers)
	m.HandleFunc("GET "+hooksOfTheApp+"/added", s.phoneAdded)
}
