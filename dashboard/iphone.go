package main

import (
	"cmp"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"maps"
	"net/http"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// The owner's iPhone apps, as the page they are installed from has them (get, ARCHITECTURE.md § iPhone apps).
// That page says all of it whenever something changes, with a word it signs itself; nothing of it is decided
// here. What is pressed here starts standards' `iphone` workflow, like what is pressed there.

// phoneBoard is what the page says, and phonesFile where it is kept.
type phoneBoard struct {
	Phones []struct {
		ID    string `json:"id"`
		Name  string `json:"name"`
		State string `json:"state"`
		Added int64  `json:"added"`
	} `json:"phones"`
	Apple struct {
		Trouble    *phoneTrouble `json:"trouble"`
		Membership string        `json:"membership"`
	} `json:"apple"`
	Apps []boardApp `json:"apps"`
}

const phonesFile = "iphone.json"

type phoneTrouble struct {
	Title string `json:"title"`
	Text  string `json:"text"`
	Link  *struct {
		Name string `json:"name"`
		URL  string `json:"url"`
	} `json:"link"`
	Again bool  `json:"again"`
	Tries int   `json:"tries"`
	Since int64 `json:"since"`
}

type boardMaking struct {
	Version string        `json:"version"`
	Step    int           `json:"step"`
	Of      int           `json:"of"`
	Word    string        `json:"word"`
	Trouble *phoneTrouble `json:"trouble"`
	At      int64         `json:"at"`
}

type boardApp struct {
	ID     string `json:"id"`
	Number int    `json:"number"`
	Name   string `json:"name"`
	Repo   string `json:"repo"`
	Icon   int64  `json:"icon"` // when it changed
	Ended  bool   `json:"ended"`
	Newest *struct {
		Version string `json:"version"`
		Build   int    `json:"build"`
		At      int64  `json:"at"`
		Ends    string `json:"ends"`
		Size    int64  `json:"size"`
		Notes   []struct {
			Text string `json:"text"`
			Pull int    `json:"pull"`
		} `json:"notes"`
	} `json:"newest"`
	Earlier []struct {
		Version string `json:"version"`
		At      int64  `json:"at"`
	} `json:"earlier"`
	Making *boardMaking `json:"making"`
	Here   []struct {
		Phone   string `json:"phone"`
		Pull    int    `json:"pull"`
		Version string `json:"version"`
		Build   int    `json:"build"`
		At      int64  `json:"at"`
		Ends    string `json:"ends"`
	} `json:"here"`
	Previews []struct {
		Pull   int          `json:"pull"`
		State  string       `json:"state"`
		Ready  bool         `json:"ready"`
		At     int64        `json:"at"`
		Size   int64        `json:"size"`
		Making *boardMaking `json:"making"`
	} `json:"previews"`
}

// ---- What the API says of it ------------------------------------------------------------------------

// Phones is all there is to know of the owner's iPhone apps.
type Phones struct {
	Page       string     `json:"page"` // where they are installed from; nothing until there is one
	Phones     []Phone    `json:"phones"`
	Apps       []PhoneApp `json:"apps"`
	Trouble    *Trouble   `json:"trouble,omitempty"`    // Apple's own, which holds up every app
	Membership string     `json:"membership,omitempty"` // the day Apple's membership has to go on
}

type Phone struct {
	ID    string    `json:"id"`
	Name  string    `json:"name"`
	State string    `json:"state" one:"new,checking,signing,ready"`
	Added time.Time `json:"added"`
}

type PhoneApp struct {
	ID        string       `json:"id"`
	Name      string       `json:"name"`
	Repo      string       `json:"repo"`
	Icon      string       `json:"icon,omitempty"` // takes the same token
	Page      string       `json:"page"`           // its own there
	Newest    *AppVersion  `json:"newest,omitempty"`
	Earlier   []AppVersion `json:"earlier"` // that can come back, the newest first
	Changes   int          `json:"changes"` // on the default branch that no version has yet
	Making    *Making      `json:"making,omitempty"`
	Trouble   *Trouble     `json:"trouble,omitempty"`
	Installed []Installed  `json:"installed"`
	Pushes    bool         `json:"pushes"` // whether the owner hears of it on the phone
}

type AppVersion struct {
	Version  string    `json:"version"`
	Released time.Time `json:"released"`
	Ends     string    `json:"ends,omitempty"` // the last day it opens
	Size     int64     `json:"size,omitempty"`
	Notes    []string  `json:"notes,omitempty"`
}

// Making is a signature that is being made.
type Making struct {
	Version string    `json:"version,omitempty"`
	State   string    `json:"state" one:"waiting,signing"`
	Step    int       `json:"step"`
	Of      int       `json:"of"`
	At      time.Time `json:"at"`
}

type Trouble struct {
	Title string    `json:"title"`
	Text  string    `json:"text"`
	Link  string    `json:"link,omitempty"` // where the owner puts it right
	Again bool      `json:"again"`          // it is tried again by itself
	Since time.Time `json:"since,omitzero"`
}

// Installed is what one iPhone has, as the app said when it was last opened.
type Installed struct {
	Phone   string    `json:"phone"`
	Name    string    `json:"name"`
	Version string    `json:"version"`
	Since   time.Time `json:"since"`
	Ends    string    `json:"ends,omitempty"`
	Newer   bool      `json:"newer"` // there is a newer version, or a newer signature
}

// PullPhone is what a pull request makes of the app.
type PullPhone struct {
	App      *PhoneApp `json:"app,omitempty"`
	State    string    `json:"state" one:"none,try,waiting,signing,ready,installed"`
	Page     string    `json:"page,omitempty"` // where it is installed from
	Size     int64     `json:"size,omitempty"`
	Making   *Making   `json:"making,omitempty"`
	Trouble  *Trouble  `json:"trouble,omitempty"`
	Pictures *Pictures `json:"pictures,omitempty"`
}

// Pictures are the steps of the app's own demo, beside main's.
type Pictures struct {
	Commit  string    `json:"commit"`  // of the pull request, that they were taken of
	Taken   int       `json:"taken"`   // how many there are
	Changed int       `json:"changed"` // and how many of them differ or are new
	Steps   []Picture `json:"steps"`   // where any does
	Gone    []string  `json:"gone"`    // steps that the demo no longer has
}

type Picture struct {
	Name  string `json:"name"`
	Day   *Shot  `json:"day,omitempty"`
	Night *Shot  `json:"night,omitempty"`
}

// Shot is one of them, under `/api/v1/pictures/`, which takes the same token.
type Shot struct {
	Before string `json:"before,omitempty"` // nothing for one that is new
	Now    string `json:"now"`
}

func at(ms int64) time.Time {
	if ms == 0 {
		return time.Time{}
	}
	return time.UnixMilli(ms).UTC()
}

func (t *phoneTrouble) said() *Trouble {
	if t == nil {
		return nil
	}
	out := &Trouble{Title: t.Title, Text: t.Text, Again: t.Again, Since: at(t.Since)}
	if t.Link != nil && strings.HasPrefix(t.Link.URL, "https://") {
		out.Link = t.Link.URL
	}
	return out
}

func (m *boardMaking) said() *Making {
	if m == nil || m.Trouble != nil {
		return nil
	}
	state := "signing"
	if m.Word == "waiting" {
		state = "waiting"
	}
	return &Making{Version: m.Version, State: state, Step: m.Step, Of: m.Of, At: at(m.At)}
}

func (m *boardMaking) trouble() *Trouble {
	if m == nil {
		return nil
	}
	return m.Trouble.said()
}

// phones is all of it, as it stands.
func (s *Server) phones() Phones {
	v, _ := s.store.Settings()
	s.watch.state.mu.RLock()
	defer s.watch.state.mu.RUnlock()
	return s.watch.state.phonesNow(v.Silent)
}

func (st *State) phonesNow(silent []string) Phones {
	out := Phones{Page: st.AppsPage, Phones: []Phone{}, Apps: []PhoneApp{}}
	b := st.Board
	if b == nil || st.AppsPage == "" {
		return out
	}
	out.Page, out.Trouble, out.Membership = st.AppsPage+"/apps", b.Apple.Trouble.said(), b.Apple.Membership
	names := map[string]string{}
	for _, p := range b.Phones {
		names[p.ID] = p.Name
		out.Phones = append(out.Phones, Phone{p.ID, p.Name, p.State, at(p.Added)})
	}
	for _, a := range b.Apps {
		if a.Ended {
			continue
		}
		one := PhoneApp{ID: a.ID, Name: a.Name, Repo: a.Repo, Page: out.Page + "/" + a.ID, Earlier: []AppVersion{}, Installed: []Installed{},
			Making: a.Making.said(), Trouble: a.Making.trouble(), Changes: st.AppChanges[a.Repo], Pushes: !slices.Contains(silent, a.ID)}
		if drawn := st.Icons[a.ID]; drawn != 0 {
			one.Icon = fmt.Sprintf("/api/v1/iphone/%s/icon?%d", a.ID, drawn)
		}
		if n := a.Newest; n != nil {
			one.Newest = &AppVersion{Version: n.Version, Released: at(n.At), Ends: n.Ends, Size: n.Size, Notes: []string{}}
			for _, x := range n.Notes {
				one.Newest.Notes = append(one.Newest.Notes, x.Text)
			}
		}
		for _, e := range a.Earlier {
			one.Earlier = append(one.Earlier, AppVersion{Version: e.Version, Released: at(e.At)})
		}
		for _, h := range a.Here {
			if h.Pull == 0 && names[h.Phone] != "" {
				one.Installed = append(one.Installed, Installed{h.Phone, names[h.Phone], h.Version, at(h.At), h.Ends, a.Newest != nil && a.Newest.Build > h.Build})
			}
		}
		out.Apps = append(out.Apps, one)
	}
	return out
}

func (p Phones) of(repo string) *PhoneApp {
	for i := range p.Apps {
		if p.Apps[i].Repo == repo {
			return &p.Apps[i]
		}
	}
	return nil
}

// ---- What the page says ------------------------------------------------------------------------------

const appID = `[a-z][a-z0-9-]{1,29}`

var anApp = regexp.MustCompile(`^` + appID + `$`)

func iconName(id string) string { return filepath.Join("icons", id+".png") }

// hookPhone is the page: everything it has, or an icon that was asked for in the answer to that.
func (s *Server) hookPhone(w http.ResponseWriter, r *http.Request) {
	s.watch.state.mu.RLock()
	page := s.watch.state.AppsPage
	s.watch.state.mu.RUnlock()
	if page == "" {
		plain(w, 503, "standard.toml names no page for iPhone apps, or it has not been read yet")
		return
	}
	if _, err := s.appsKey.by(page).signedBy(r.Context(), bearer(r), time.Now()); err != nil {
		plain(w, 401, "not signed by "+page)
		return
	}
	if id := r.URL.Query().Get("icon"); id != "" {
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 300_000))
		if err != nil || !anApp.MatchString(id) || !strings.HasPrefix(string(data), "\x89PNG\r\n\x1a\n") {
			plain(w, 400, "not an icon")
			return
		}
		if err := s.store.write(iconName(id), data); err != nil {
			plain(w, 503, "the data directory cannot be written")
			return
		}
		s.watch.state.mu.Lock()
		if a := s.watch.state.Board.app(id); a != nil {
			icons := maps.Clone(s.watch.state.Icons)
			icons[id] = a.Icon
			s.watch.state.Icons = icons
		}
		s.watch.state.mu.Unlock()
		s.watch.dirty.Store(true)
		s.watch.show()
		reply(w, map[string]any{})
		return
	}
	var b phoneBoard
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<20)).Decode(&b); err != nil {
		plain(w, 400, "not what the page has")
		return
	}
	for _, a := range b.Apps {
		if !anApp.MatchString(a.ID) {
			plain(w, 400, "not an app")
			return
		}
	}
	missing := []string{}
	s.watch.state.mu.Lock()
	had := s.watch.state.Board
	s.watch.state.Board = &b
	for _, a := range b.Apps {
		if a.Icon != 0 && s.watch.state.Icons[a.ID] != a.Icon {
			missing = append(missing, a.ID)
		}
	}
	s.watch.state.mu.Unlock()
	s.watch.dirty.Store(true)
	s.watch.show()
	if v, err := s.store.Settings(); err == nil {
		s.notify.phones(had, &b, page+"/apps", v.Silent, time.Now())
	}
	for _, a := range b.Apps { // a version that is new here has some of main's changes
		if was := had.app(a.ID); a.Newest != nil && (was == nil || was.Newest == nil || was.Newest.Version != a.Newest.Version) {
			s.watch.poke(a.Repo + keyAbout)
		}
	}
	reply(w, map[string]any{"icons": missing})
}

func reply(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(v)
}

func (b *phoneBoard) app(id string) *boardApp {
	if b == nil {
		return nil
	}
	for i := range b.Apps {
		if b.Apps[i].ID == id {
			return &b.Apps[i]
		}
	}
	return nil
}

var pageOf = regexp.MustCompile(`(?ms)^\[iphone\]\s*$(.*?)(?:^\[|\z)`)
var getOf = regexp.MustCompile(`(?m)^get\s*=\s*"(https://[^"/]+|http://localhost:\d+)"`)

// appsPage reads in standard.toml where the owner's apps are installed from.
func (w *Watcher) appsPage(ctx context.Context, name string) {
	if name == "" || name != w.whose() {
		return
	}
	var file struct {
		Content string `json:"content"`
	}
	if err := w.gh.Get(ctx, "repos/"+name+"/contents/standard.toml", &file); err != nil {
		return // (what was read before still holds)
	}
	text, _ := base64.StdEncoding.DecodeString(strings.ReplaceAll(file.Content, "\n", ""))
	page := ""
	if m := pageOf.FindSubmatch(text); m != nil {
		if g := getOf.FindSubmatch(m[1]); g != nil {
			page = string(g[1])
		}
	}
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	w.state.AppsPage = page
}

// appChanges is how many commits of the default branch changed the app and are in no version of it.
func (w *Watcher) appChanges(ctx context.Context, name, branch string) {
	w.state.mu.RLock()
	version := ""
	if w.state.Board != nil {
		for _, a := range w.state.Board.Apps {
			if a.Repo == name && a.Newest != nil {
				version = a.Newest.Version
			}
		}
	}
	w.state.mu.RUnlock()
	if version == "" {
		return
	}
	var since struct {
		Commits []struct {
			SHA string `json:"sha"`
		} `json:"commits"`
	}
	var of []struct {
		SHA string `json:"sha"`
	}
	if w.gh.Get(ctx, "repos/"+name+"/compare/iphone-v"+version+"..."+branch, &since) != nil {
		return
	}
	if len(since.Commits) > 0 && w.gh.Get(ctx, "repos/"+name+"/commits?path=ios&per_page=100&sha="+branch, &of) != nil {
		return
	}
	n := 0
	for _, c := range since.Commits {
		if slices.ContainsFunc(of, func(x struct {
			SHA string `json:"sha"`
		}) bool {
			return x.SHA == c.SHA
		}) {
			n++
		}
	}
	w.state.mu.Lock()
	defer w.state.mu.Unlock()
	changes := maps.Clone(w.state.AppChanges)
	changes[name] = n
	w.state.AppChanges = changes
}

// ---- Pages -------------------------------------------------------------------------------------------

func (s *Server) phoneList(http.ResponseWriter, *http.Request) (Phones, error) {
	return s.phones(), nil
}

func (s *Server) phoneIcon(w http.ResponseWriter, r *http.Request) {
	if !s.signedIn(r) {
		fail(w, errSignedOut)
		return
	}
	id := r.PathValue("id")
	if !anApp.MatchString(id) {
		fail(w, errNotThere)
		return
	}
	data, err := s.store.read(iconName(id))
	if err != nil {
		fail(w, errNotThere)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("Cache-Control", "private, max-age=604800")
	_, _ = w.Write(data)
}

const picturesBranch = "standards/pictures-iphone-"

// pullPhone is what a pull request makes of the app: whether it can be tried, and what looks different.
func (s *Server) pullPhone(_ http.ResponseWriter, r *http.Request) (PullPhone, error) {
	repo, err := s.known(repoOf(r))
	if err != nil {
		return PullPhone{}, err
	}
	all := s.phones()
	out := PullPhone{State: "none", App: all.of(repo.Name)}
	number := r.PathValue("number")
	s.watch.state.mu.RLock()
	if out.App != nil {
		a := s.watch.state.Board.app(out.App.ID)
		for _, p := range a.Previews {
			if itoa(int64(p.Pull)) != number {
				continue
			}
			out.Page, out.Size, out.Making, out.Trouble, out.State = out.App.Page+"/"+number, p.Size, p.Making.said(), p.Making.trouble(), "try"
			switch {
			case out.Making != nil:
				out.State = out.Making.State
			case p.Ready:
				out.State = "ready"
				for _, h := range a.Here {
					if h.Pull == p.Pull {
						out.State = "installed"
					}
				}
			}
		}
	}
	s.watch.state.mu.RUnlock()
	out.Pictures, err = s.pictures(r.Context(), repo.Name, number)
	return out, err
}

// pictures reads what the pipeline left on a branch of its own (ci/standards_ci/looks.py).
func (s *Server) pictures(ctx context.Context, repo, number string) (*Pictures, error) {
	var ref struct {
		Object struct {
			SHA string `json:"sha"`
		} `json:"object"`
	}
	if err := s.gh.Get(ctx, "repos/"+repo+"/git/ref/heads/"+picturesBranch+number, &ref); missing(err) {
		return nil, nil
	} else if err != nil {
		return nil, err
	}
	data, err := s.gh.Raw(ctx, "repos/"+repo+"/contents/pictures.json?ref="+ref.Object.SHA, 1<<20)
	if missing(err) {
		return nil, nil
	} else if err != nil {
		return nil, err
	}
	var said struct {
		Head  string `json:"head"`
		Steps []struct {
			ID    string `json:"id"`
			Name  string `json:"name"`
			Day   string `json:"day"`
			Night string `json:"night"`
		} `json:"steps"`
		Gone []string `json:"gone"`
	}
	if err := json.Unmarshal(data, &said); err != nil {
		return nil, errors.New("what is known of the app's pictures cannot be read")
	}
	out := &Pictures{Commit: said.Head, Steps: []Picture{}, Gone: []string{}}
	under := "/api/v1/pictures/" + repo + "/" + ref.Object.SHA + "/"
	for _, x := range said.Steps {
		one := Picture{Name: x.Name}
		for _, l := range []struct {
			light, state string
			into         **Shot
		}{{"day", x.Day, &one.Day}, {"night", x.Night, &one.Night}} {
			if l.state == "" {
				continue
			}
			out.Taken++
			if l.state == "same" {
				continue
			}
			out.Changed++
			name := x.ID + "-" + l.light + ".png"
			shot := &Shot{Now: under + name}
			if l.state == "changed" {
				shot.Before = under + "before/" + name
			}
			*l.into = shot
		}
		if one.Day != nil || one.Night != nil {
			out.Steps = append(out.Steps, one)
		}
	}
	for _, g := range said.Gone {
		step := strings.TrimSuffix(strings.TrimSuffix(strings.TrimSuffix(g, ".png"), "-day"), "-night")
		if !slices.Contains(out.Gone, step) {
			out.Gone = append(out.Gone, step)
		}
	}
	return out, nil
}

// ---- What can be pressed ------------------------------------------------------------------------------

// PhoneDo comes with what is done to an app.
type PhoneDo struct {
	Pull    int    `json:"pull,omitempty"`                   // to try
	Version string `json:"version,omitempty"`                // to go back to or to withdraw
	Kind    string `json:"kind,omitempty" one:"minor,patch"` // of a release
	On      bool   `json:"on,omitempty"`                     // whether its pushes come
}

var phoneActions = []string{"back", "pushes", "release", "try", "withdraw"}

var appVersion = regexp.MustCompile(`^\d+\.\d+\.\d+$`)

func (s *Server) phoneDo(_ http.ResponseWriter, r *http.Request) (*PhoneApp, error) {
	all := s.phones()
	at := slices.IndexFunc(all.Apps, func(a PhoneApp) bool { return a.ID == r.PathValue("id") })
	if at < 0 {
		return nil, errNotThere
	}
	var in PhoneDo
	if r.ContentLength != 0 {
		if err := read(r, &in); err != nil {
			return nil, err
		}
	}
	app, what := all.Apps[at], r.PathValue("action")
	err := s.phoneAction(r.Context(), app, what, in)
	target := strings.TrimSpace(app.Name + " " + in.Version + in.Kind)
	if in.Pull > 0 {
		target = pullKey(app.Repo, in.Pull)
	}
	if !errors.Is(err, errNotThere) {
		s.done(r, map[string]string{"pushes": map[bool]string{true: "pushes on", false: "pushes off"}[in.On]}[what]+map[bool]string{true: "", false: what}[what == "pushes"], target, err)
	}
	if err != nil {
		return nil, refused(err)
	}
	return s.phones().of(app.Repo), nil
}

func (s *Server) phoneAction(ctx context.Context, app PhoneApp, what string, in PhoneDo) error {
	s.watch.state.mu.RLock()
	number := s.watch.state.Board.app(app.ID).Number
	s.watch.state.mu.RUnlock()
	// Runs of a public repository can be read by everybody: an app is named by its number.
	want := func(words string, pull int, version string) error {
		if err := s.dispatch(ctx, s.watch.whose(), "iphone.yml", "main", map[string]string{"wanted": words}); err != nil {
			return err
		}
		s.watch.phoneWaits(app.ID, pull, version)
		return nil
	}
	switch what {
	case "try":
		if in.Pull < 1 {
			return errors.New("it does not say which pull request")
		}
		return want(fmt.Sprintf("try %d %d", number, in.Pull), in.Pull, "")
	case "back":
		if !slices.ContainsFunc(app.Earlier, func(v AppVersion) bool { return v.Version == in.Version }) {
			return errors.New("that version is not kept any more")
		}
		return want(fmt.Sprintf("back %d %s", number, in.Version), 0, in.Version)
	case "withdraw":
		if app.Newest == nil || app.Newest.Version != in.Version || !appVersion.MatchString(in.Version) {
			return errors.New("that is not the newest version any more")
		}
		if len(app.Earlier) == 0 {
			return errors.New("there is no version before it that its page could offer")
		}
		return s.dispatch(ctx, s.watch.whose(), "iphone.yml", "main", map[string]string{"wanted": fmt.Sprintf("gone %d %s", number, in.Version)})
	case "release":
		if in.Kind != "minor" && in.Kind != "patch" {
			return errors.New("a release of an app is a minor or a patch")
		}
		repo, err := s.known(app.Repo)
		if err != nil {
			return err
		}
		if app.Newest != nil && app.Changes == 0 {
			return errors.New("everything that was merged is in " + app.Newest.Version)
		}
		for _, run := range s.watch.runsOf(app.Repo) {
			if run.Mode == "main" && run.Ended.IsZero() && run.State != "cancelled" {
				return errors.New(repo.Default + " is being tested now: once that has passed, the version comes by itself")
			}
		}
		err = s.dispatch(ctx, app.Repo, "ci.yml", repo.Default, map[string]string{"mode": "main", "release": in.Kind})
		if err == nil {
			s.watch.soon(app.Repo+keyRuns, time.Second, 2*time.Second, 4*time.Second, 8*time.Second, 15*time.Second)
		}
		return err
	case "pushes":
		err := s.store.Change(func(v *Settings) error {
			v.Silent = slices.DeleteFunc(v.Silent, func(x string) bool { return x == app.ID })
			if !in.On {
				v.Silent = append(v.Silent, app.ID)
			}
			return nil
		})
		s.hub.tell("iphone")
		return err
	}
	return errNotThere
}

// phoneWaits shows at once what was pressed, until the page says how it goes on.
func (w *Watcher) phoneWaits(id string, pull int, version string) {
	w.state.mu.Lock()
	b := *w.state.Board
	b.Apps = slices.Clone(b.Apps)
	for i := range b.Apps {
		if a := &b.Apps[i]; a.ID == id {
			waits := &boardMaking{Version: version, Of: 26, Word: "waiting", At: time.Now().UnixMilli()}
			if pull == 0 {
				a.Making = waits
			}
			a.Previews = slices.Clone(a.Previews)
			for j := range a.Previews {
				if a.Previews[j].Pull == pull {
					a.Previews[j].Making = waits
				}
			}
		}
	}
	w.state.Board = &b
	w.state.mu.Unlock()
	w.dirty.Store(true)
	w.show()
}

// ---- What waits for the owner -------------------------------------------------------------------------

const appleAccount = "https://developer.apple.com/account"

func day(s string) time.Time {
	t, _ := time.Parse(time.DateOnly, s)
	return t
}

// left is how many days there are until the end of that day, or 0.
func left(ends string, now time.Time) int {
	return max(0, int(day(ends).Sub(now.UTC().Truncate(24*time.Hour)).Hours()/24))
}

func spokenDay(s string, now time.Time) string {
	t := day(s)
	if t.Year() == now.Year() || t.Sub(now) < 200*24*time.Hour {
		return t.Format("2 January")
	}
	return t.Format("2 January 2006")
}

// phoneNeeds are the apps that wait for the owner: what Apple wants, what can be installed.
func phoneNeeds(all Phones, now time.Time) []Need {
	out := []Need{}
	apple := func(t *Trouble, repo string) {
		for i := range out {
			if out[i].Kind == "apple" && out[i].Title == t.Title {
				out[i].Repo = "" // more than one app's
				return
			}
		}
		out = append(out, Need{Kind: "apple", Repo: repo, Title: t.Title, Text: t.Text, Link: "/", URL: cmp.Or(t.Link, all.Page), At: t.Since})
	}
	if all.Trouble != nil {
		apple(all.Trouble, "")
	}
	for _, a := range all.Apps {
		if a.Trouble != nil && !a.Trouble.Again {
			apple(a.Trouble, a.Repo)
		}
		if a.Newest == nil {
			continue
		}
		need := Need{Kind: "app", Repo: a.Repo, Title: a.Name + " " + a.Newest.Version + " is ready", Link: "/repos/" + a.Repo, URL: a.Page, At: a.Newest.Released}
		if len(a.Installed) == 0 && len(all.Phones) > 0 && now.Sub(a.Newest.Released) < 7*24*time.Hour {
			need.Text = "It is on no iPhone yet."
			out = append(out, need)
			continue
		}
		for _, h := range a.Installed {
			if h.Newer && h.Version != a.Newest.Version {
				need.Text = "You have " + h.Version + "."
				if len(all.Phones) > 1 {
					need.Text = h.Name + " has " + h.Version + "."
				}
				out = append(out, need)
				break
			}
			if n := left(h.Ends, now); h.Newer && h.Ends != "" && n <= 30 {
				need.Kind, need.Title, need.Text, need.Days = "renew", a.Name+" opens until "+spokenDay(h.Ends, now), "Signed again. Install it once.", &n
				out = append(out, need)
				break
			}
		}
	}
	return out
}

// Signing is a version or a preview that is being signed now.
type Signing struct {
	App  string  `json:"app"`
	Name string  `json:"name"` // with its version or its pull request
	Repo string  `json:"repo"`
	Link string  `json:"link"`
	It   *Making `json:"making"`
}

func (st *State) signing() []Signing {
	out := []Signing{}
	if st.Board == nil {
		return out
	}
	for _, a := range st.Board.Apps {
		if m := a.Making.said(); m != nil && !a.Ended {
			out = append(out, Signing{a.ID, strings.TrimSpace(a.Name + " " + m.Version), a.Repo, "/repos/" + a.Repo, m})
		}
		for _, p := range a.Previews {
			if m := p.Making.said(); m != nil {
				out = append(out, Signing{a.ID, fmt.Sprintf("%s #%d", a.Name, p.Pull), a.Repo, fmt.Sprintf("/pulls/%s/%d", a.Repo, p.Pull), m})
			}
		}
	}
	return out
}

// ---- Pushes -------------------------------------------------------------------------------------------

var daysLeft = []int{1, 3, 7, 14, 30}

// phones says what is new in what the page has. Each thing is said once, however often it is told.
func (n *Notifier) phones(had, now *phoneBoard, page string, silent []string, at time.Time) {
	names := map[string]string{}
	for _, p := range now.Phones {
		names[p.ID] = p.Name
	}
	if had != nil {
		for _, p := range now.Phones {
			for _, was := range had.Phones {
				if was.ID == p.ID && was.State != "ready" && p.State == "ready" {
					called := "iPhone"
					if len(now.Phones) > 1 {
						called = p.Name
					}
					n.say("phone "+p.ID, Notice{Kind: "iphone", What: "phone", Mood: "good", Title: "Your " + called + " is added",
						Text: signedFor(len(now.Apps)), Link: "/", Go: &Go{"Install", page}, Thing: "phone " + p.ID})
				}
			}
		}
	}
	trouble := func(t *phoneTrouble, title, still, repo, link string) {
		if t == nil || t.Again && t.Tries < 3 {
			return
		}
		x := Notice{Kind: "iphone", What: "trouble", Mood: "bad", Title: title, Text: strings.TrimSpace(t.Title + ". " + t.Text + still), Link: link, Repo: repo, Thing: "signing " + repo}
		key := "trouble " + repo + title
		if s := t.said(); s.Link != "" {
			x.Go, key = &Go{"Open Apple", s.Link}, "trouble "+t.Title // one push for all the apps it holds up
		}
		n.say(key+at.UTC().Format(" 2006-01"), x)
	}
	trouble(now.Apple.Trouble, "Nothing can be signed", "", "", "/")
	for i := range now.Apps {
		a, was := &now.Apps[i], had.app(now.Apps[i].ID)
		if a.Ended || slices.Contains(silent, a.ID) {
			continue
		}
		link := "/repos/" + a.Repo
		if v := a.Newest; v != nil && at.Sub(time.UnixMilli(v.At)) < news && (was == nil || was.Newest == nil || was.Newest.Version != v.Version) {
			said := []string{}
			for _, x := range v.Notes {
				said = append(said, x.Text)
			}
			n.say("app "+a.ID+" "+v.Version, Notice{Kind: "iphone", What: "app", Mood: "good", Title: a.Name + " " + v.Version + " is ready", Text: andMore(said),
				Link: link, Repo: a.Repo, Go: &Go{"Install", page + "/" + a.ID}, Thing: "app " + a.ID})
		}
		still := ""
		if a.Newest != nil {
			still = " " + a.Newest.Version + " goes on working."
		}
		if a.Making != nil {
			trouble(a.Making.Trouble, strings.TrimSpace(a.Name+" "+a.Making.Version)+" couldn’t be signed", still, a.Repo, link)
		}
		for _, p := range a.Previews {
			if p.Making != nil {
				trouble(p.Making.Trouble, fmt.Sprintf("%s #%d couldn’t be signed", a.Name, p.Pull), "", a.Repo, fmt.Sprintf("/pulls/%s/%d", a.Repo, p.Pull))
			}
		}
		for _, h := range a.Here {
			if h.Pull != 0 || h.Ends == "" || names[h.Phone] == "" {
				continue
			}
			for _, d := range daysLeft {
				if left(h.Ends, at) > d {
					continue
				}
				text := "It is signed again by itself, and says here when you can install it."
				if a.Newest != nil && a.Newest.Build > h.Build {
					text = "A new signature is ready. Installing it takes a minute."
				}
				n.say(fmt.Sprintf("ends %s %s %s %d", a.ID, h.Phone, h.Ends, d), Notice{Kind: "iphone", What: "ends", Mood: "caution", Title: a.Name + " opens until " + spokenDay(h.Ends, at), Text: text,
					Link: link, Repo: a.Repo, Go: &Go{"Install", page + "/" + a.ID}, Thing: "app " + a.ID})
				break
			}
		}
	}
	if m := now.Apple.Membership; m != "" && day(m).After(at) {
		for _, d := range []int{7, 30} {
			if left(m, at) <= d {
				n.say(fmt.Sprintf("membership %s %d", m, d), Notice{Kind: "iphone", What: "membership", Mood: "caution", Title: "Apple’s membership ends on " + spokenDay(m, at),
					Text: "If it does not renew by itself, renew it there. Without it the apps stop opening.", Link: "/", Go: &Go{"Open Apple", appleAccount}, Thing: "membership"})
				break
			}
		}
	}
}

func signedFor(apps int) string {
	switch apps {
	case 0:
		return "There is no app to install yet."
	case 1:
		return "Your app is signed for it."
	case 2:
		return "Both apps are signed for it."
	}
	return fmt.Sprintf("All %d apps are signed for it.", apps)
}

// andMore is the first of what is new, and how much more there is.
func andMore(all []string) string {
	switch len(all) {
	case 0:
		return "It can be installed."
	case 1:
		return strings.TrimSuffix(all[0], ".") + "."
	}
	return fmt.Sprintf("%s, and %d more.", strings.TrimSuffix(all[0], "."), len(all)-1)
}

// phonesAgain looks every hour at what only time changes: how many days are left.
func (s *Server) phonesAgain(ctx context.Context) {
	for {
		s.watch.state.mu.RLock()
		b, page := s.watch.state.Board, s.watch.state.AppsPage
		s.watch.state.mu.RUnlock()
		if v, err := s.store.Settings(); err != nil {
			slog.Error("the settings cannot be read", "error", err)
		} else if b != nil && page != "" {
			s.notify.phones(b, b, page+"/apps", v.Silent, time.Now())
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Hour):
		}
	}
}
