package main

import (
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

// Access is who may come in: the browsers that signed in, the tokens and the passkeys, and how often somebody guessed.
// It has a file of its own (access.json), because the program before this one writes settings.json as it knows it
// while both run for a moment during a deployment, and would leave out what it does not know.
type Access struct {
	Digits   int       `json:"digits,omitempty"` // how many the passcode has, once that was seen
	Choose   bool      `json:"choose,omitempty"` // what lets the owner in is no code of 6 to 12 digits: another is due
	Browsers []Browser `json:"browsers,omitempty"`
	Tokens   []Token   `json:"tokens,omitempty"`
	Passkeys []Passkey `json:"passkeys,omitempty"`
	Wrong    int       `json:"wrong,omitempty"` // tries in a row, everybody's together
	Until    time.Time `json:"until,omitzero"`  // nobody is let in with the passcode before this
	Reset    bool      `json:"reset,omitempty"` // RESET_PASSCODE was obeyed, and is still set
}

// Browser is one that signed in. It is kept without its cookie's word.
type Browser struct {
	ID    string    `json:"id"`
	Name  string    `json:"name"`
	Print string    `json:"print"` // sha256 of the cookie's word
	Made  time.Time `json:"made"`
	Seen  time.Time `json:"seen"` // to the minute
	Until time.Time `json:"until"`
	// Push is where its notifications go, for as long as it is signed in (push.go).
	Push     *Subscription `json:"push,omitempty"`
	PushGone bool          `json:"push_gone,omitempty"` // its push service said that the address is no more
}

// Token lets a program in, an iPhone app or a script. It does not run out.
type Token struct {
	ID    string    `json:"id"`
	Name  string    `json:"name"`
	Begin string    `json:"begin"` // what the list shows of it
	Print string    `json:"print"`
	Made  time.Time `json:"made"`
	Seen  time.Time `json:"seen,omitzero"`
}

// Passkey is one that was made for this dashboard.
type Passkey struct {
	ID   string     `json:"id"`
	Name string     `json:"name"`
	Host string     `json:"host"` // the address it is for: it works at no other
	Key  credential `json:"key"`
	Made time.Time  `json:"made"`
	Seen time.Time  `json:"seen,omitzero"`
}

func (s *Store) Access() (Access, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.access()
}

func (s *Store) access() (a Access, err error) {
	err = s.load("access.json", &a)
	return a, err
}

// ChangeAccess applies one change and keeps it.
func (s *Store) ChangeAccess(change func(*Access) error) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	a, err := s.access()
	if err != nil {
		return err
	}
	if err := change(&a); err != nil {
		return err
	}
	return s.save("access.json", a)
}

const (
	freeTries = 5 // wrong passcodes before waiting begins
	seenEvery = time.Minute
)

// Guard slows down whoever guesses. One count for everyone: there is one owner, so an address says
// nothing, and a guesser with many of them is held as well. A session, a token and a passkey are not affected. It is
// kept on the disk: a restart forgets nothing.
type Guard struct {
	one   sync.Mutex // tries are looked at one after another: many at once are no more than five
	store *Store
	now   func() time.Time
}

func (g *Guard) wait() time.Duration {
	a, err := g.store.Access()
	if err != nil {
		return time.Minute
	}
	return max(0, a.Until.Sub(g.now()))
}

func (g *Guard) failed() {
	g.keep(func(a *Access) error {
		a.Wrong++
		if over := a.Wrong - freeTries; over >= 0 {
			a.Until = g.now().Add(min(time.Hour, 30*time.Second<<min(over, 7))).UTC()
		}
		return nil
	})
}

func (g *Guard) passed() {
	g.keep(func(a *Access) error { a.Wrong, a.Until = 0, time.Time{}; return nil })
}

func (g *Guard) keep(change func(*Access) error) {
	if err := g.store.ChangeAccess(change); err != nil {
		slog.Error("the count of wrong passcodes could not be kept", "error", err)
	}
}

// begin lets a browser in and gives it its cookie.
func (s *Server) begin(w http.ResponseWriter, r *http.Request) (Browser, error) {
	word, now := random(32), time.Now().UTC()
	b := Browser{ID: random(6), Name: browserOf(r.UserAgent()), Print: fingerprint(word), Made: now, Seen: now, Until: now.Add(sessionLife)}
	err := s.store.ChangeAccess(func(a *Access) error {
		a.Browsers = append(slices.DeleteFunc(a.Browsers, func(b Browser) bool { return now.After(b.Until) }), b)
		return nil
	})
	if err != nil {
		return Browser{}, err
	}
	s.hub.tell("devices")
	http.SetCookie(w, &http.Cookie{Name: cookieName, Value: word, Path: "/", Expires: b.Until, HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: secure(r)})
	return b, nil
}

// end takes a browser's cookie away.
func (s *Server) forgetCookie(w http.ResponseWriter, r *http.Request) {
	http.SetCookie(w, &http.Cookie{Name: cookieName, Path: "/", MaxAge: -1, HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: secure(r)})
}

var systems = []struct{ sign, name string }{{"iPhone", "iPhone"}, {"iPad", "iPad"}, {"Android", "Android"}, {"Macintosh", "Mac"}, {"Windows", "Windows"}, {"CrOS", "Chromebook"}, {"Linux", "Linux"}}
var browsers = []struct{ sign, name string }{{"Edg", "Edge"}, {"OPR/", "Opera"}, {"Firefox/", "Firefox"}, {"FxiOS/", "Firefox"}, {"CriOS/", "Chrome"}, {"Chrome/", "Chrome"}, {"Safari/", "Safari"}}

func machineOfAgent(agent string) string {
	for _, x := range systems {
		if strings.Contains(agent, x.sign) {
			return x.name
		}
	}
	return ""
}

// browserOf is what a browser is called in the list: "Safari on iPhone".
func browserOf(agent string) string {
	name, on := "", machineOfAgent(agent)
	for _, x := range browsers {
		if strings.Contains(agent, x.sign) {
			name = x.name
			break
		}
	}
	// (from the Home Screen of an iPhone it does not say that it is Safari)
	if name == "" && strings.Contains(agent, "AppleWebKit/") && (on == "iPhone" || on == "iPad") {
		name = "Home Screen"
	}
	switch {
	case name == "" && on == "":
		return "A browser"
	case name == "":
		return "A browser on " + on
	case on == "":
		return name
	}
	return name + " on " + on
}

// who is what a request comes from: a browser, a token or an agent (agents.go), or none of them.
type who struct {
	browser *Browser
	token   *Token
	agent   *Agent
}

func (w who) in() bool { return w.browser != nil || w.token != nil || w.agent != nil }

// whoIs is where a request that this program puts to itself has who it is for (mcp.go). Nothing from outside gets there.
type whoIs struct{}

func (s *Server) who(r *http.Request) (who, error) {
	if w, is := r.Context().Value(whoIs{}).(who); is {
		return w, nil
	}
	word, cookie := token(r)
	if word == "" {
		return who{}, nil
	}
	a, err := s.store.Access()
	if err != nil {
		return who{}, err
	}
	mark, now := fingerprint(word), time.Now().UTC()
	if !cookie {
		i := slices.IndexFunc(a.Tokens, func(t Token) bool { return t.Print == mark })
		if i < 0 {
			return who{}, nil
		}
		t := a.Tokens[i]
		if now.Sub(t.Seen) > seenEvery {
			s.seen(func(a *Access) {
				for i := range a.Tokens {
					if a.Tokens[i].Print == mark {
						a.Tokens[i].Seen = now
					}
				}
			}, "tokens")
		}
		return who{token: &t}, nil
	}
	i := slices.IndexFunc(a.Browsers, func(b Browser) bool { return b.Print == mark && now.Before(b.Until) })
	if i < 0 {
		return s.whoBefore(r, mark, now)
	}
	b := a.Browsers[i]
	if now.Sub(b.Seen) > seenEvery {
		s.seen(func(a *Access) {
			for i := range a.Browsers {
				if a.Browsers[i].Print == mark {
					a.Browsers[i].Seen, a.Browsers[i].Name = now, browserOf(r.UserAgent())
				}
			}
		}, "devices")
	}
	return who{browser: &b}, nil
}

func (s *Server) seen(change func(*Access), name string) {
	if err := s.store.ChangeAccess(func(a *Access) error { change(a); return nil }); err == nil {
		s.hub.tell(name)
	}
}

// whoBefore is a browser that signed in with a dashboard from before access.json: it stays signed in, and is written
// down as the others are from then on.
func (s *Server) whoBefore(r *http.Request, mark string, now time.Time) (who, error) {
	v, err := s.store.Settings()
	if err != nil {
		return who{}, err
	}
	until, err := time.Parse(time.RFC3339, v.Sessions[mark])
	if err != nil || now.After(until) {
		return who{}, nil
	}
	b := Browser{ID: random(6), Name: browserOf(r.UserAgent()), Print: mark, Made: until.Add(-sessionLife), Seen: now, Until: until}
	err = s.store.ChangeAccess(func(a *Access) error {
		if !slices.ContainsFunc(a.Browsers, func(b Browser) bool { return b.Print == mark }) {
			a.Browsers = append(a.Browsers, b)
		}
		return nil
	})
	if err != nil {
		return who{}, err
	}
	return who{browser: &b}, s.store.Change(func(v *Settings) error { delete(v.Sessions, mark); return nil })
}

func (s *Server) signedIn(r *http.Request) bool { return s.notIn(r) == nil }

// notIn says why whoever asks may not: they are not signed in, or that cannot be looked up now. The second is no 401: an app
// forgets a token that is refused.
func (s *Server) notIn(r *http.Request) error {
	w, err := s.who(r)
	switch {
	case err != nil:
		slog.Error("who asks cannot be looked up", "error", err)
		return errUntold
	case !w.in():
		return errSignedOut
	}
	return nil
}

var errUntold = say{503, "The dashboard cannot look up who you are right now. Try again in a moment.", 5}

// first says in the log how to set a passcode, until there is one. With RESET_PASSCODE the one there is goes, once: a
// setting that is left there does nothing at the next start.
func (s *Server) first() error {
	a, err := s.store.Access()
	if err != nil {
		return err
	}
	asked := os.Getenv("RESET_PASSCODE") != "" && os.Getenv("RESET_PASSCODE") != "0"
	if asked != a.Reset {
		if err := s.store.ChangeAccess(func(a *Access) error {
			a.Reset = asked
			if asked {
				a.Wrong, a.Until, a.Digits, a.Choose = 0, time.Time{}, 0, false
			}
			return nil
		}); err != nil {
			return err
		}
	}
	return s.store.Change(func(v *Settings) error {
		if asked && !a.Reset && v.Passcode != "" {
			v.Passcode = ""
			slog.Info("the passcode is taken away, as RESET_PASSCODE says: everything else stays")
		}
		if v.Passcode != "" {
			return nil
		}
		if given := os.Getenv("SETUP_KEY"); given != "" { // `standards setup dashboard` wrote it, and gave its owner a link with it
			v.SetupKey = given
			return nil
		}
		if v.SetupKey == "" {
			v.SetupKey = random(9)
		}
		slog.Info("no passcode is set yet: open the dashboard and give it this key", "key", v.SetupKey)
		return nil
	})
}

// ---- the passcode ---------------------------------------------------------------------------------

// Session is what the page asks first.
type Session struct {
	Passcode bool `json:"passcode"`  // there is one
	Digits   int  `json:"digits"`    // how many it has: the last one sends it. 0 while that is not known
	SignedIn bool `json:"signed_in"` // whoever asks
	Choose   bool `json:"choose"`    // the owner is in, and is to choose a passcode now
	GitHub   bool `json:"github"`    // it is connected
	Passkey  bool `json:"passkey"`   // one opens it at this address
	Wait     int  `json:"wait"`      // seconds until a passcode is taken again
}

// Done is the answer where there is nothing to show.
type Done struct {
	OK bool `json:"ok"`
}

func (s *Server) session(_ http.ResponseWriter, r *http.Request) (Session, error) {
	v, err := s.store.Settings()
	a, err2 := s.store.Access()
	if err := errors.Join(err, err2); err != nil {
		return Session{}, err
	}
	in := s.signedIn(r)
	return Session{Passcode: v.Passcode != "", Digits: a.Digits, SignedIn: in, Choose: in && (v.Passcode == "" || a.Choose), GitHub: v.App != nil || s.gh.token != "",
		Passkey: slices.ContainsFunc(a.Passkeys, func(p Passkey) bool { return p.Host == s.party().ID }), Wait: seconds(s.guard.wait())}, nil
}

// PasscodeIn is a passcode that is tried.
type PasscodeIn struct {
	Passcode string `json:"passcode"`
}

// tooMany is the answer while nobody's passcode is looked at.
func (s *Server) tooMany() error {
	if left := s.guard.wait(); left > 0 {
		return say{429, "Too many wrong tries. Try again in " + spoken(left) + ".", seconds(left)}
	}
	return nil
}

// right looks at a passcode, and counts one that is wrong.
func (s *Server) right(code string) error {
	_, _, err := s.look(code, func() error { return nil })
	return err
}

// look is the same, and says whether it was looked at: while everybody waits, it is not. `still` says whether whoever sent it
// may still ask, right before and right after: a try takes its time, and waits for those before it. The passcode there is is
// read when its turn has come, too: the one before it opens nothing any more.
// `held` is that one, as it is kept: what is done by it may hold on to that.
func (s *Server) look(code string, still func() error) (held string, looked bool, err error) {
	before, err := s.store.Settings()
	if err != nil {
		return "", false, err
	}
	s.guard.one.Lock()
	defer s.guard.one.Unlock()
	if err := still(); err != nil {
		return "", false, err
	}
	v, err := s.store.Settings()
	if err != nil {
		return "", false, err
	}
	if v.Passcode == "" {
		return "", false, errNoPasscode
	}
	if err := s.tooMany(); err != nil {
		return "", false, err
	}
	is := checkPasscode(v.Passcode, code)
	if err := still(); err != nil {
		return "", true, err
	}
	if !is && before.Passcode != v.Passcode && before.Passcode != "" && checkPasscode(before.Passcode, code) {
		return "", true, errWrong // (it was the right one when it was sent, and another was chosen while it waited: no wrong try)
	}
	if !is {
		s.guard.failed()
		if err := s.tooMany(); err != nil {
			return "", true, err
		}
		return "", true, errWrong
	}
	s.guard.passed()
	return v.Passcode, true, nil
}

func (s *Server) signIn(w http.ResponseWriter, r *http.Request) (Session, error) {
	var in PasscodeIn
	if err := read(r, &in); err != nil {
		return Session{}, err
	}
	if err := s.tooMany(); err != nil {
		return Session{}, err
	}
	v, err := s.store.Settings()
	if err != nil {
		return Session{}, err
	}
	if v.Passcode == "" {
		return Session{}, say{409, "No passcode is set yet.", 0}
	}
	if err := s.right(in.Passcode); err != nil {
		return Session{}, err
	}
	s.learn(in.Passcode)
	return s.enter(w, r)
}

// checkOnly looks at a passcode for whoever is in already.
func (s *Server) checkOnly(_ http.ResponseWriter, r *http.Request) (Done, error) {
	switch me, err := s.who(r); {
	case err != nil:
		return Done{}, err
	case me.token != nil: // it was looked at, as the token's proof
		return Done{true}, nil
	case me.browser == nil:
		return Done{}, errSignedOut
	}
	var in PasscodeIn
	if err := read(r, &in); err != nil {
		return Done{}, err
	}
	if err := s.tooMany(); err != nil {
		return Done{}, err
	}
	if err := s.right(in.Passcode); err != nil {
		return Done{}, err
	}
	s.learn(in.Passcode)
	return Done{true}, nil
}

// learn remembers how long the passcode is, which one from before did not say, and whether it is one of today's.
func (s *Server) learn(code string) {
	s.guard.keep(func(a *Access) error {
		a.Digits, a.Choose = len(code), false
		if !passcode.MatchString(code) {
			a.Digits, a.Choose = 0, true
		}
		return nil
	})
}

// enter lets the browser in and answers as it is from then on. The owner is told of one that was not in already.
func (s *Server) enter(w http.ResponseWriter, r *http.Request) (Session, error) {
	was, _ := s.who(r) // (before it gets another cookie)
	b, err := s.begin(w, r)
	if err != nil {
		return Session{}, err
	}
	if was.browser == nil {
		s.notify.signedIn(b)
	}
	return s.entered(w, r)
}

// entered is the answer to a browser that was let in a moment ago.
func (s *Server) entered(w http.ResponseWriter, r *http.Request) (Session, error) {
	now, err := s.session(w, r)
	a, err2 := s.store.Access()
	now.SignedIn, now.Choose = true, !now.Passcode || a.Choose
	return now, errors.Join(err, err2)
}

func spoken(d time.Duration) string {
	if d >= 90*time.Second {
		return fmt.Sprintf("%d minutes", int(d.Round(time.Minute).Minutes()))
	}
	return fmt.Sprintf("%d seconds", seconds(d))
}

func seconds(d time.Duration) int { return int((d + time.Second - 1) / time.Second) }

var passcode = regexp.MustCompile(`^\d{6,12}$`)

// KeyIn is the setup key.
type KeyIn struct {
	Key string `json:"key"`
}

// checkKey says whether the setup key is the one in the log, before a passcode is chosen.
func (s *Server) checkKey(_ http.ResponseWriter, r *http.Request) (Done, error) {
	var in KeyIn
	if err := read(r, &in); err != nil {
		return Done{}, err
	}
	if err := s.tooMany(); err != nil {
		return Done{}, err
	}
	v, err := s.store.Settings()
	if err != nil {
		return Done{}, err
	}
	if v.Passcode != "" {
		return Done{}, errHasPasscode
	}
	if in.Key != v.SetupKey {
		s.guard.failed()
		return Done{}, errKey
	}
	return Done{true}, nil
}

var (
	errWrong       = say{401, "Not that one.", 0}
	errKey         = say{401, "That is not the key in the server's log.", 0}
	errHasPasscode = say{409, "A passcode is set already.", 0}
)

// Choice is a new passcode, with what shows that whoever chooses it may.
type Choice struct {
	Passcode string `json:"passcode"`
	Now      string `json:"now,omitempty"` // the one there is
	Key      string `json:"key,omitempty"` // the setup key, where there is none and nobody is signed in
}

// choose sets the passcode: the first of all with the key in the server's log, which shows that it is whoever runs the
// server and not the first stranger to find the page; another one with the one there is. A browser that is signed in
// where there is none needs neither.
func (s *Server) choose(w http.ResponseWriter, r *http.Request) (Session, error) {
	var in Choice
	if err := read(r, &in); err != nil {
		return Session{}, err
	}
	if err := s.tooMany(); err != nil {
		return Session{}, err
	}
	if !passcode.MatchString(in.Passcode) {
		return Session{}, say{400, "A passcode has 6 to 12 digits.", 0}
	}
	v, err := s.store.Settings()
	if err != nil {
		return Session{}, err
	}
	who, err := s.who(r)
	if err != nil {
		return Session{}, err
	}
	a, err := s.store.Access()
	if err != nil {
		return Session{}, err
	}
	had, late := v.Passcode, error(errHasPasscode) // two at once: the first one counts
	switch {
	case who.token != nil: // it proved that it may, with the one there is (proof.go)
		had, _ = r.Context().Value(provenWith{}).(string)
		late = errNotThatOne // (what it proved that with is the wrong one by now)
	case v.Passcode != "" && who.browser == nil:
		return Session{}, errHasPasscode
	case v.Passcode != "" && a.Choose: // it was asked for a moment ago, when it let the owner in this once
	case v.Passcode != "":
		if had, _, err = s.look(in.Now, func() error { return s.notIn(r) }); err != nil {
			return Session{}, err
		}
		late = errWrong
	case who.browser == nil && in.Key != v.SetupKey:
		s.guard.failed()
		return Session{}, errKey
	}
	hash, err := hashPasscode(in.Passcode)
	if err != nil {
		return Session{}, err
	}
	err = s.store.Change(func(v *Settings) error {
		// The hash took its time: whoever asks may have been shut out, and another have been first.
		a, err := s.store.access()
		if err != nil {
			return err
		}
		if who.token != nil && !slices.ContainsFunc(a.Tokens, func(t Token) bool { return t.ID == who.token.ID }) ||
			who.browser != nil && !slices.ContainsFunc(a.Browsers, func(b Browser) bool { return b.ID == who.browser.ID }) {
			return errSignedOut
		}
		if v.Passcode != had {
			return late
		}
		v.Passcode, v.SetupKey = hash, ""
		return nil
	})
	s.done(r, "set the passcode", "the dashboard", err)
	if err != nil {
		return Session{}, err
	}
	s.learn(in.Passcode)
	switch {
	case who.browser != nil || who.token != nil:
		return s.session(w, r)
	case !slices.ContainsFunc(a.Browsers, func(b Browser) bool { return time.Now().Before(b.Until) }): // the first of all: there is nobody to tell
		if _, err := s.begin(w, r); err != nil {
			return Session{}, err
		}
		return s.entered(w, r)
	}
	return s.enter(w, r)
}

func (s *Server) signOut(w http.ResponseWriter, r *http.Request) (Done, error) {
	if me, err := s.who(r); err != nil {
		return Done{}, err
	} else if me.token != nil { // an app is signed in by its token
		_, err := s.stop(me.token.ID)
		s.did(me, r, "stop a token", me.token.Name, err)
		s.hub.tell("tokens")
		return Done{err == nil}, err
	}
	word, _ := token(r)
	s.forgetCookie(w, r)
	return Done{true}, s.out(func(b Browser) bool { return b.Print == fingerprint(word) })
}

// out signs browsers out, and ends their streams.
func (s *Server) out(which func(Browser) bool) error {
	err := s.store.ChangeAccess(func(a *Access) error {
		a.Browsers = slices.DeleteFunc(a.Browsers, which)
		return nil
	})
	s.hub.check()
	s.hub.tell("devices")
	return err
}

// ---- the browsers that are signed in --------------------------------------------------------------

// DeviceLine is one of them as Settings lists it.
type DeviceLine struct {
	ID   string    `json:"id"`
	Name string    `json:"name"`
	Seen time.Time `json:"seen"`
	This bool      `json:"this"` // whoever asks
}

func (s *Server) devices(_ http.ResponseWriter, r *http.Request) ([]DeviceLine, error) {
	a, err := s.store.Access()
	me, _ := s.who(r)
	out := []DeviceLine{}
	for _, b := range a.Browsers {
		if time.Now().Before(b.Until) {
			out = append(out, DeviceLine{b.ID, b.Name, b.Seen, me.browser != nil && me.browser.ID == b.ID})
		}
	}
	slices.SortStableFunc(out, func(a, b DeviceLine) int {
		if a.This != b.This {
			return map[bool]int{true: -1, false: 1}[a.This]
		}
		return b.Seen.Compare(a.Seen)
	})
	return out, err
}

func (s *Server) removeDevice(w http.ResponseWriter, r *http.Request) ([]DeviceLine, error) {
	name := ""
	err := s.out(func(b Browser) bool {
		if b.ID == r.PathValue("id") {
			name = b.Name
		}
		return b.ID == r.PathValue("id")
	})
	if err == nil && name == "" {
		err = errNotThere
	}
	if name != "" {
		s.done(r, "sign out", name, err)
	}
	if err != nil {
		return nil, err
	}
	return s.devices(w, r)
}

// removeDevices signs everybody out, whoever asks too.
func (s *Server) removeDevices(w http.ResponseWriter, r *http.Request) (Done, error) {
	err := errors.Join(s.out(func(Browser) bool { return true }), s.store.Change(func(v *Settings) error { v.Sessions = nil; return nil }))
	s.done(r, "sign out everywhere", "every device", err)
	if _, cookie := token(r); cookie {
		s.forgetCookie(w, r)
	}
	return Done{err == nil}, err
}

// ---- tokens ---------------------------------------------------------------------------------------

const tokenBegins = "st_"

// TokenIn is what a new token is for.
type TokenIn struct {
	Name string `json:"name"`
}

// TokenLine is a token as the list shows it.
type TokenLine struct {
	ID    string     `json:"id"`
	Name  string     `json:"name"`
	Begin string     `json:"begin"`
	Made  time.Time  `json:"made"`
	Seen  *time.Time `json:"seen"` // nothing where it was never used
	This  bool       `json:"this"` // whoever asks
}

// TokenMade has the token itself, said this once.
type TokenMade struct {
	TokenLine
	Token   string `json:"token"`
	Address string `json:"address"` // to type beside it
}

func (t Token) line() TokenLine {
	out := TokenLine{t.ID, t.Name, t.Begin, t.Made, nil, false}
	if !t.Seen.IsZero() {
		out.Seen = &t.Seen
	}
	return out
}

func called(name string) string {
	name = strings.Join(strings.Fields(name), " ")
	if r := []rune(name); len(r) > 60 {
		name = string(r[:60])
	}
	return name
}

func (s *Server) tokens(_ http.ResponseWriter, r *http.Request) ([]TokenLine, error) {
	a, err := s.store.Access()
	me, _ := s.who(r)
	out := []TokenLine{}
	for _, t := range slices.Backward(a.Tokens) {
		line := t.line()
		line.This = me.token != nil && me.token.ID == t.ID
		out = append(out, line)
	}
	return out, err
}

func (s *Server) makeToken(_ http.ResponseWriter, r *http.Request) (TokenMade, error) {
	var in TokenIn
	if err := read(r, &in); err != nil {
		return TokenMade{}, err
	}
	name := called(in.Name)
	if name == "" {
		return TokenMade{}, say{400, "Say what it is for.", 0}
	}
	word := tokenBegins + random(32)
	t := Token{ID: random(6), Name: name, Begin: word[:len(tokenBegins)+4], Print: fingerprint(word), Made: time.Now().UTC()}
	err := s.store.ChangeAccess(func(a *Access) error { a.Tokens = append(a.Tokens, t); return nil })
	s.done(r, "make a token", name, err)
	if err != nil {
		return TokenMade{}, err
	}
	s.hub.tell("tokens")
	return TokenMade{t.line(), word, s.address}, nil
}

func (s *Server) stopToken(w http.ResponseWriter, r *http.Request) ([]TokenLine, error) {
	me, err := s.who(r) // (it may be the very one that is stopped)
	if err != nil {
		return nil, err
	}
	name, err := s.stop(r.PathValue("id"))
	if err != nil {
		return nil, err
	}
	s.did(me, r, "stop a token", name, nil)
	s.hub.tell("tokens")
	return s.tokens(w, r)
}
