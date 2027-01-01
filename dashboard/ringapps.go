package main

import (
	"bytes"
	"cmp"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"net/url"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"crypto/sha256"
)

// An iPhone app of the dashboard that is closed. For the dashboard it is one more Web Push subscription, at the relay of
// the dashboard it was installed from: this one (relay.go), or somebody else's who shared it. So it is told what a browser
// is told (push.go), by the same rules, sealed for the phone; and what goes on stands on its lock screen. An app is known
// by its API token: what it registered goes with that.

const (
	placesFile   = "app-phones.json"
	placesAll    = 200
	sayMost      = 2600             // bytes before they are sealed (relay.go: sealedMost)
	appPatience  = 15 * time.Second // for one request, all of it
	appsAtOnce   = 32               // pushes on their way
	testEvery    = 5 * time.Second
	testLasts    = 20 * time.Second
	activityCalm = 15 * time.Second // between two pushes that say only how far it is: iOS gives an app a share of them
)

// aRelay is what an address of one looks like. It comes from whoever holds an API token, and no other is called.
var aRelay = regexp.MustCompile(`^https://((?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z][A-Za-z0-9-]*)/hooks/apps/push/[A-Za-z0-9_-]{43}$`)

// AppPlace is where an iPhone app is reached.
type AppPlace struct {
	Endpoint string    `json:"endpoint"`
	Kind     string    `json:"kind"`
	Keys     PushKeys  `json:"keys,omitzero"`
	Wants    *[]string `json:"wants,omitempty"`
	About    string    `json:"about,omitempty"` // which activity it is
	App      string    `json:"app"`             // the API token it came with
	Made     time.Time `json:"made"`

	name string // what that is called
}

func (p AppPlace) wants(what string) bool { return p.Wants == nil || slices.Contains(*p.Wants, what) }

// appPlaces are those of a kind whose API token still counts. They have a file of their own: the program before this one
// writes access.json as it knows it while both run for a moment.
func (s *Store) appPlaces(kind string) []AppPlace {
	s.mu.Lock()
	defer s.mu.Unlock()
	var all []AppPlace
	a, err := s.access()
	if err := errors.Join(err, s.load(placesFile, &all)); err != nil {
		slog.Error("which iPhone apps ring cannot be read", "error", err)
		return nil
	}
	out := []AppPlace{}
	for _, p := range all {
		at := slices.IndexFunc(a.Tokens, func(t Token) bool { return t.ID == p.App })
		if p.Kind == kind && at >= 0 {
			p.name = a.Tokens[at].Name
			out = append(out, p)
		}
	}
	return out
}

// hasApp says whether an app still takes what goes to its address: its token may have been stopped since, or it wants none
// any more. What cannot be read is not said to be over.
func (s *Store) hasApp(to AppPlace) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	var all []AppPlace
	a, err := s.access()
	if err := errors.Join(err, s.load(placesFile, &all)); err != nil {
		return true
	}
	return slices.ContainsFunc(a.Tokens, func(t Token) bool { return t.ID == to.App }) &&
		slices.ContainsFunc(all, func(p AppPlace) bool { return p.Endpoint == to.Endpoint && p.App == to.App })
}

// changeApps applies one change, and forgets what is over: activities by their age, and all of a token that was stopped.
func (s *Store) changeApps(change func([]AppPlace) ([]AppPlace, error)) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var all []AppPlace
	a, err := s.access()
	if err := errors.Join(err, s.load(placesFile, &all)); err != nil {
		return err
	}
	was := len(all)
	all = slices.DeleteFunc(all, func(p AppPlace) bool {
		return p.Kind == "activity" && time.Since(p.Made) > activityOver || !slices.ContainsFunc(a.Tokens, func(t Token) bool { return t.ID == p.App })
	})
	next, err := change(all)
	if err != nil {
		return err
	}
	if len(next) == 0 && was == 0 {
		return nil
	}
	return s.save(placesFile, next)
}

// forgetStopped forgets what belongs to a token that was stopped.
func (s *Server) forgetStopped() {
	if err := s.store.changeApps(func(all []AppPlace) ([]AppPlace, error) { return all, nil }); err != nil {
		slog.Error("the iPhones of a token that was stopped are not forgotten", "error", err)
	}
}

func (s *Store) forgetApp(endpoint string) {
	err := s.changeApps(func(all []AppPlace) ([]AppPlace, error) {
		return slices.DeleteFunc(all, func(p AppPlace) bool { return p.Endpoint == endpoint }), nil
	})
	if err != nil {
		slog.Error("an iPhone app that rings no more could not be forgotten", "error", err)
	}
}

// ---- what an app asks for -------------------------------------------------------------------------

// AppIn is what an iPhone app registers. What else it sends is left out: it may be newer than this server.
type AppIn struct {
	Endpoint string    `json:"endpoint"`
	Kind     string    `json:"kind,omitempty" one:"device,activity,activity_start"`
	Keys     *PushKeys `json:"keys,omitempty"`
	Wants    *[]string `json:"wants,omitempty"`
	About    string    `json:"about,omitempty"`
}

// AppOut says which registration goes.
type AppOut struct {
	Endpoint string `json:"endpoint"`
}

var errAppOnly = say{403, "This is for an iPhone app, which comes with an API token. A browser has notifications of its own.", 0}

const notARelay = "`endpoint` is the address that the app's dashboard gave it."

func isRelay(endpoint string) bool { return len(endpoint) <= 300 && aRelay.MatchString(endpoint) }

func (in *AppIn) check() error {
	if in.Kind == "" {
		in.Kind = "device"
	}
	wants := 0
	if in.Wants != nil {
		wants = len(*in.Wants)
		if slices.ContainsFunc(*in.Wants, func(w string) bool { return len(w) > 60 }) {
			wants = 1000
		}
	}
	keys := in.Kind != "device"
	if !keys && in.Keys != nil {
		to := Subscription{Keys: *in.Keys}
		_, err := to.key()
		secret, bad := unbase64(in.Keys.Auth)
		keys = err == nil && bad == nil && len(secret) == 16
	}
	for _, c := range []struct {
		wrong bool
		says  string
	}{
		{!isRelay(in.Endpoint), notARelay},
		{relayOf[in.Kind] == 0, "`kind` is device, activity or activity_start."},
		{!keys, "`keys` are p256dh and auth, which the app made: what comes is sealed with them."},
		{wants > 50, "`wants` is a short list of words."},
		{(in.Kind == "activity") != (in.About != "") || len(in.About) > 300, "`about` says which activity it is, and comes with the kind activity alone."},
	} {
		if c.wrong {
			return say{400, c.says, 0}
		}
	}
	return nil
}

// ofApp is the token that asks; a browser, and an agent, is none.
func (s *Server) ofApp(r *http.Request) (*Token, error) {
	me, err := s.who(r)
	if err == nil && me.token == nil {
		err = errAppOnly
	}
	return me.token, err
}

func loose(r *http.Request, into any) error {
	if err := json.NewDecoder(r.Body).Decode(into); err != nil {
		return say{400, "The request's body cannot be read.", 0}
	}
	return nil
}

func (s *Server) appRing(_ http.ResponseWriter, r *http.Request) (Done, error) {
	app, err := s.ofApp(r)
	if err != nil {
		return Done{}, err
	}
	var in AppIn
	if err := loose(r, &in); err != nil {
		return Done{}, err
	}
	if err := in.check(); err != nil {
		return Done{}, err
	}
	is := AppPlace{Endpoint: in.Endpoint, Kind: in.Kind, Wants: in.Wants, About: in.About, App: app.ID, Made: time.Now().UTC()}
	if in.Kind == "device" {
		is.Keys = *in.Keys
	}
	had := false
	err = s.store.changeApps(func(all []AppPlace) ([]AppPlace, error) {
		all = slices.DeleteFunc(all, func(p AppPlace) bool {
			had = had || p.Endpoint == is.Endpoint && p.App == app.ID
			return p.Endpoint == is.Endpoint
		})
		mine := func(p AppPlace) bool { return p.App == app.ID && p.Kind == is.Kind }
		n := 0
		for _, p := range all {
			if mine(p) {
				n++
			}
		}
		for ; n >= relayOf[is.Kind]; n-- { // the oldest of its own goes
			i := slices.IndexFunc(all, mine)
			all = slices.Delete(all, i, i+1)
		}
		if len(all) >= placesAll {
			return nil, say{409, "The dashboard keeps 200 of these, and has them. Stop an API token that is not used any more.", 0}
		}
		return append(all, is), nil
	})
	if is.Kind == "device" && !had { // (it says so again at each launch)
		s.done(r, "turn notifications on", app.Name, err)
	}
	return Done{err == nil}, err
}

func (s *Server) appHush(_ http.ResponseWriter, r *http.Request) (Done, error) {
	app, err := s.ofApp(r)
	if err != nil {
		return Done{}, err
	}
	var in AppOut
	if err := loose(r, &in); err != nil {
		return Done{}, err
	}
	if !isRelay(in.Endpoint) {
		return Done{}, say{400, notARelay, 0}
	}
	kind := ""
	err = s.store.changeApps(func(all []AppPlace) ([]AppPlace, error) {
		return slices.DeleteFunc(all, func(p AppPlace) bool {
			if p.Endpoint != in.Endpoint || p.App != app.ID {
				return false
			}
			kind = p.Kind
			return true
		}), nil
	})
	if kind == "device" {
		s.done(r, "turn notifications off", app.Name, err)
	}
	return Done{err == nil}, err
}

// AppTested is what became of a test.
type AppTested struct {
	Sent    int     `json:"sent"`
	Failed  int     `json:"failed"`
	Removed int     `json:"removed"` // their dashboard did not know them any more: they ask it for another address
	Error   *string `json:"error"`   // why the last that failed did
}

// appTest sends the test to the iPhones of the app that asks, and answers when their relay has.
func (s *Server) appTest(_ http.ResponseWriter, r *http.Request) (AppTested, error) {
	app, err := s.ofApp(r)
	if err != nil {
		return AppTested{}, err
	}
	n := s.notify
	if !n.apps.mayTest(app.ID, time.Now()) {
		return AppTested{}, say{429, "A test went out a moment ago. Try again in a few seconds.", seconds(testEvery)}
	}
	ctx, done := context.WithTimeout(r.Context(), testLasts)
	defer done()
	out, x := AppTested{}, theTest
	x.Kind = "test"
	for _, p := range n.store.appPlaces("device") {
		if p.App != app.ID {
			continue
		}
		err := n.toApp(ctx, p, n.appAlert(x), 1, func() bool { return true })
		switch {
		case err == nil:
			out.Sent++
		case errors.Is(err, errPushGone):
			s.store.forgetApp(p.Endpoint)
			out.Removed++
		default:
			out.Failed++
			says := sentence(err.Error())
			out.Error = &says
		}
	}
	return out, nil
}

// ---- how it gets there ----------------------------------------------------------------------------

// Apps is what the notifier keeps of the iPhone apps.
type Apps struct {
	client *http.Client
	slots  chan struct{}

	tests sync.Mutex
	last  map[string]time.Time

	line  sync.Mutex
	lanes map[string]*pushLane // what is on its way to each address, and waits for that

	// What was sent last to each activity, the starts that are owed, and what went on at the last look (nil before the
	// first). `looks` is held for a look, `story` for what becomes of what it sent.
	looks sync.Mutex
	story sync.Mutex
	sent  map[string]*shown
	owed  map[string]*owedStart
	known map[string]bool
}

// shown is what was sent last to an activity, and what became of that.
type shown struct {
	event  string
	is     Activity
	at     time.Time
	n      int // counts what is sent: only the last one's answer says how it stands
	going  bool
	there  bool      // it arrived
	before time.Time // after one that did not: nothing is sent again before
}

// owedStart is a run that an app is to show, until it does or that is no news any more.
type owedStart struct {
	until, before time.Time
	going, there  bool
}

// AppSend is a push to one address. `about`: a newer one of the same takes its place while it waits.
type AppSend struct {
	to    AppPlace
	p     AppPush
	about string
	n     int         // which it is of all that went there: one that is tried again gives way to a newer one of the same
	over  bool        // another about the same gives way to it, and did not arrive yet: dropped, it would leave neither
	done  func(error) // what became of it; nil: nobody asks
}

// pushLane is what goes to one address: what waits there takes nothing from another.
type pushLane struct {
	waiting []AppSend
	running int
	going   []string // what those that run are about, between two tries too
	came    int
	newest  map[string]int // the number of the last one about each thing
}

const (
	appAtOnce     = 4  // requests to one address
	appWaits      = 50 // pushes that wait for one
	activityAgain = 30 * time.Second
	startLasts    = 10 * time.Minute // a start that did not arrive is no news after that
)

func newApps(address string) *Apps {
	return &Apps{slots: make(chan struct{}, appsAtOnce), last: map[string]time.Time{}, sent: map[string]*shown{}, owed: map[string]*owedStart{}, lanes: map[string]*pushLane{}, client: &http.Client{
		Timeout:       appPatience,
		Transport:     &http.Transport{DialContext: dials(address), TLSHandshakeTimeout: appPatience, MaxResponseHeaderBytes: 64 << 10, IdleConnTimeout: time.Minute, ForceAttemptHTTP2: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}
}

// dials connects to a relay, and looks at the very address it connects to: never this machine's own or a link's; one of a
// network at home only where the name is of the dashboard's own family (`ci.example.com` for `standards.example.com`), since
// names at home lead straight into the house.
func dials(address string) func(ctx context.Context, network, at string) (net.Conn, error) {
	own, _ := url.Parse(address)
	return func(ctx context.Context, network, at string) (net.Conn, error) {
		name, _, err := net.SplitHostPort(at)
		if err != nil {
			return nil, err
		}
		family := own != nil && parent(own.Hostname()) != "" && parent(own.Hostname()) == parent(name)
		d := net.Dialer{Timeout: 5 * time.Second, Control: func(_, to string, _ syscall.RawConn) error {
			ip, err := netip.ParseAddrPort(to)
			if err != nil || !mayCall(ip.Addr().Unmap(), family) {
				return errors.New("its name leads to an address that is not called")
			}
			return nil
		}}
		return d.DialContext(ctx, network, at)
	}
}

// parent is what a name belongs to: `example.com` for `ci.example.com`.
func parent(name string) string {
	_, of, _ := strings.Cut(strings.ToLower(name), ".")
	if !strings.Contains(of, ".") {
		return ""
	}
	return of
}

var shared = netip.MustParsePrefix("100.64.0.0/10") // what a provider shares among its customers, which Tailscale uses too

func mayCall(ip netip.Addr, family bool) bool {
	switch {
	case ip.IsLoopback(), ip.IsUnspecified(), ip.IsMulticast(), ip.IsLinkLocalUnicast(), ip.Is4() && (ip.As4()[0] == 0 || ip.As4()[0] >= 240):
		return false
	case ip.IsPrivate(), shared.Contains(ip):
		return family
	}
	return true
}

func (a *Apps) mayTest(app string, now time.Time) bool {
	a.tests.Lock()
	defer a.tests.Unlock()
	for k, at := range a.last {
		if now.Sub(at) >= testEvery {
			delete(a.last, k)
		}
	}
	if _, just := a.last[app]; just {
		return false
	}
	a.last[app] = now
	return true
}

// AppPush is one push, before it is sealed.
type AppPush struct {
	says  obj
	loud  bool
	topic string
	lasts time.Duration
}

// appAlert is a notice as an iPhone app gets it: what a browser gets, with what iOS wants to know besides.
func (n *Notifier) appAlert(x Notice) AppPush {
	p := pushed(x, n.waits())
	level, group, kind := "active", x.Repo, x.What
	if x.loud() {
		level = "time-sensitive"
	}
	if group == "" {
		group = x.Kind
	}
	if kind == "" {
		kind = x.Thing // (several in one: `collected`)
	}
	says := obj{"title": p.Title, "body": p.Text, "url": p.Link, "kind": x.Kind, "about": x.Thing, "thread": group, "category": kind, "level": level, "badge": p.Badge}
	if p.Silent {
		says["silent"] = true
	}
	for key, v := range map[string]string{"what": x.What, "mood": x.Mood, "repo": x.Repo, "commit": x.Commit} {
		if v != "" {
			says[key] = v
		}
	}
	if x.Pull > 0 {
		says["pull"] = x.Pull
	}
	if x.Run > 0 {
		says["run"] = x.Run
	}
	if x.Go != nil {
		says["go"] = x.Go
	}
	for text := []rune(p.Text); len(asJSON(says)) > sayMost && len(text) > 0; {
		text = text[:len(text)*3/4]
		says["body"] = string(text) + "…"
	}
	out := AppPush{says: says, loud: x.loud(), lasts: pushLasts}
	if x.Thing != "" {
		out.topic = pushTopic(x.Thing)
	}
	return out
}

// asJSON writes it as it is, without the \u003c of a page: each is a byte less for the text.
func asJSON(v any) []byte {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(v); err != nil {
		return nil // (it is made of words and numbers)
	}
	return bytes.TrimSpace(b.Bytes())
}

// pushTopic is what a notification is about, as a push service takes it: a newer one takes its place there, too.
func pushTopic(thing string) string {
	sum := sha256.Sum256([]byte(thing))
	return base64.RawURLEncoding.EncodeToString(sum[:18])
}

// toApp hands one to the relay of an app, and again where it stumbles or says nothing, as long as the app is registered.
// errPushGone: the address is no more. errOut: nobody wants it any more, or a newer one about the same is there (`newest`): what
// is late would stand over it.
func (n *Notifier) toApp(ctx context.Context, to AppPlace, p AppPush, tries int, newest func() bool) error {
	body, kind := asJSON(p.says), "application/json"
	if to.Kind == "device" {
		sealed, err := Subscription{Keys: to.Keys}.seal(body)
		if err != nil {
			return errors.New("it could not be sealed")
		}
		body, kind = sealed, "application/octet-stream"
	}
	until := time.Now().Add(p.lasts)
	last := errors.New("too many others are still on their way")
	pause := n.pause
	for try := range tries {
		if try > 0 {
			select {
			case <-ctx.Done():
				return last
			case <-time.After(pause):
			}
			if time.Now().After(until) {
				return last
			}
		}
		pause = n.pause << (2 * try)
		select { // (not while it waits to be tried again: others have the place then)
		case <-ctx.Done():
			return last
		case n.apps.slots <- struct{}{}:
		}
		if !newest() || !n.store.hasApp(to) {
			<-n.apps.slots
			return errOut
		}
		own, status, after, err := n.asks(ctx, to, p, body, kind, until)
		<-n.apps.slots
		switch {
		case err != nil:
			last = err
			continue
		case !own: // a proxy's, while the dashboard starts anew: nobody is gone, and nothing is final
			last = fmt.Errorf("something before the relay of the app answered %d", status)
			continue
		case status/100 == 2:
			return nil
		case status == http.StatusGone:
			return errPushGone
		}
		last = fmt.Errorf("the relay of the app answered %d", status)
		if status != http.StatusTooManyRequests && status != http.StatusInternalServerError && status != http.StatusServiceUnavailable && status != http.StatusGatewayTimeout {
			return last
		}
		pause = max(pause, min(after, 10*time.Minute))
	}
	return last
}

var errOut = errors.New("the app wants none any more")

// asks is one request, and whether the answer is the relay's own.
func (n *Notifier) asks(ctx context.Context, to AppPlace, p AppPush, body []byte, kind string, until time.Time) (own bool, status int, after time.Duration, err error) {
	proof, err := n.proof(to.Endpoint, time.Now())
	if err != nil {
		return false, 0, 0, err
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, to.Endpoint, bytes.NewReader(body))
	if err != nil {
		return false, 0, 0, errors.New("its address is none")
	}
	for k, v := range map[string]string{"Authorization": proof, "Content-Type": kind, "TTL": strconv.Itoa(max(0, int(time.Until(until).Seconds()))), "Urgency": map[bool]string{true: "high", false: "normal"}[p.loud]} {
		req.Header.Set(k, v)
	}
	if to.Kind == "device" {
		req.Header.Set("Content-Encoding", "aes128gcm")
	}
	if p.topic != "" {
		req.Header.Set("Topic", p.topic)
	}
	// The relay of this very dashboard is asked without the way out and in again, which some networks have not.
	var head http.Header
	if n.itself != nil && strings.HasPrefix(to.Endpoint, n.address+hooksOfTheApp+"/push/") {
		out := httptest.NewRecorder()
		n.itself.ServeHTTP(out, req)
		status, head = out.Code, out.Header()
	} else {
		res, err := n.apps.client.Do(req)
		if err != nil {
			return false, 0, 0, errors.New("the relay of the app cannot be reached") // (what Go says names the address)
		}
		_, _ = io.Copy(io.Discard, io.LimitReader(res.Body, 4<<10))
		_ = res.Body.Close()
		status, head = res.StatusCode, res.Header
	}
	wait, _ := strconv.Atoi(head.Get("Retry-After"))
	return head.Get(itsOwn) != "", status, time.Duration(max(0, wait)) * time.Second, nil
}

// behind sends one in the background: an iPhone that takes long holds up no other, and no browser. `ordered`: after what
// was sent there before.
func (n *Notifier) behind(x AppSend, ordered bool) {
	key, most := x.to.Endpoint, appAtOnce
	if ordered {
		key, most = key+" in order", 1
	}
	var left []AppSend
	n.apps.line.Lock()
	l := n.apps.lanes[key]
	if l == nil {
		l = &pushLane{newest: map[string]int{}}
		n.apps.lanes[key] = l
	}
	x.over = slices.Contains(l.going, x.about)
	l.waiting = slices.DeleteFunc(l.waiting, func(o AppSend) bool {
		if o.about != x.about {
			return false
		}
		x.over, left = true, append(left, o)
		return true
	})
	l.came++
	x.n, l.newest[x.about] = l.came, l.came
	l.waiting = append(l.waiting, x)
	// Where too many wait the oldest goes that no other gave way to. Where each has one that did, all stay: they are no more
	// than there may be and those that run.
	if i := slices.IndexFunc(l.waiting, func(o AppSend) bool { return !o.over }); len(l.waiting) > appWaits && i >= 0 {
		left = append(left, l.waiting[i])
		l.waiting = slices.Delete(l.waiting, i, i+1)
		slog.Warn("a push did not reach an iPhone app", "app", x.to.name, "error", "too many others wait")
	}
	if l.running < most {
		l.running++
		n.sends.Go(func() { n.runs(key, l) })
	}
	n.apps.line.Unlock()
	for _, o := range left {
		if o.done != nil {
			o.done(errOut)
		}
	}
}

// runs sends what waits for an address until nothing does.
func (n *Notifier) runs(key string, l *pushLane) {
	for {
		n.apps.line.Lock()
		if len(l.waiting) == 0 {
			if l.running--; l.running == 0 {
				delete(n.apps.lanes, key)
			}
			n.apps.line.Unlock()
			return
		}
		x := l.waiting[0]
		l.waiting = slices.Delete(l.waiting, 0, 1)
		l.going = append(l.going, x.about)
		n.apps.line.Unlock()
		ctx, done := context.WithTimeout(context.Background(), 10*time.Minute)
		err := n.toApp(ctx, x.to, x.p, pushTries, func() bool {
			n.apps.line.Lock()
			defer n.apps.line.Unlock()
			return l.newest[x.about] == x.n
		})
		done()
		n.apps.line.Lock()
		i := slices.Index(l.going, x.about)
		l.going = slices.Delete(l.going, i, i+1)
		n.apps.line.Unlock()
		if err != nil && !errors.Is(err, errOut) {
			slog.Warn("a push did not reach an iPhone app", "app", x.to.name, "error", err)
		}
		if errors.Is(err, errPushGone) {
			n.store.forgetApp(x.to.Endpoint)
		}
		if x.done != nil {
			x.done(err)
		}
	}
}

// ringApps gives what is told to every iPhone app, each what it wants of it: one thing, or several in one.
func (n *Notifier) ringApps(held []Notice) {
	for _, to := range n.store.appPlaces("device") {
		mine := slices.DeleteFunc(slices.Clone(held), func(x Notice) bool { return !to.wants(x.Kind) })
		if len(mine) > 0 {
			x := asOne(mine)
			n.behind(AppSend{to: to, p: n.appAlert(x), about: cmp.Or(x.Thing, x.Link)}, false)
		}
	}
}

// ---- what stands on the lock screen ---------------------------------------------------------------

// Activity is a run that goes on, as a lock screen shows it.
type Activity struct {
	about, url         string
	state, title, text string
	started            int64
	release            bool
}

func (a Activity) content(now time.Time) obj {
	return obj{"state": a.state, "title": a.title, "text": a.text, "done": nil, "started_at": a.started, "ends_at": nil, "version": now.UnixMilli()}
}

func (s *Server) activityOf(r Run) Activity {
	a := Activity{about: "run:" + runKey(r.Repo, r.ID), url: fmt.Sprintf("/runs/%s/%d", r.Repo, r.ID), state: r.State, title: short(r.Repo) + ": " + r.Branch, text: r.Title, release: r.Mode == "release"}
	if r.Pull > 0 {
		a.title = fmt.Sprintf("%s #%d", short(r.Repo), r.Pull)
	}
	if a.started = r.Started.Unix(); r.Started.IsZero() {
		a.started = r.Created.Unix()
	}
	passed, failed := 0, 0
	for _, t := range s.progress.of(runKey(r.Repo, r.ID)) {
		passed, failed = passed+t.Passed, failed+t.Failed
	}
	if passed+failed > 0 {
		a.text += fmt.Sprintf("\n%d passed", passed)
	}
	if failed > 0 {
		a.text += fmt.Sprintf(", %d failed", failed)
	}
	return a
}

// goesOn says that a run is not over, or is started again by itself.
func (r Run) goesOn() bool { return r.Ended.IsZero() || r.Again }

// lookActivities brings what stands on the lock screens in step with the runs. Nothing is read where no app registered.
func (s *Server) lookActivities(now time.Time) {
	n := s.notify
	n.apps.looks.Lock()
	defer n.apps.looks.Unlock()
	on, starters := s.store.appPlaces("activity"), s.store.appPlaces("activity_start")
	if len(on)+len(starters) == 0 {
		n.apps.story.Lock()
		clear(n.apps.sent)
		clear(n.apps.owed)
		n.apps.story.Unlock()
		n.apps.known = nil
		return
	}
	runs := map[string]Run{}
	s.watch.state.mu.RLock()
	for _, all := range s.watch.state.Runs {
		for _, r := range all {
			runs["run:"+runKey(r.Repo, r.ID)] = r
		}
	}
	s.watch.state.mu.RUnlock()

	there := map[string]bool{}
	for _, to := range on {
		there[to.Endpoint], there[to.App+to.About] = true, true
		s.showActivity(to, runs, now)
	}
	known, first := map[string]bool{}, n.apps.known == nil
	n.apps.story.Lock()
	for endpoint := range n.apps.sent {
		if !there[endpoint] {
			delete(n.apps.sent, endpoint)
		}
	}
	for about, r := range runs {
		if r.Mode != "release" || !r.goesOn() {
			continue
		}
		known[about] = true
		if first || n.apps.known[about] { // (what began before the first look is no news)
			continue
		}
		for _, to := range starters {
			if to.wants("run") {
				n.apps.owed[to.Endpoint+" "+about] = &owedStart{until: now.Add(startLasts)}
			}
		}
	}
	n.apps.story.Unlock()
	n.apps.known = known
	s.startActivities(starters, runs, there, now)
}

func (n *Notifier) sendActivity(to AppPlace, event string, a Activity, calm bool, now time.Time, done func(error)) {
	aps := obj{"timestamp": now.Unix(), "event": event, "content-state": a.content(now)}
	switch event {
	case "start":
		aps["attributes-type"] = "StandardsActivityAttributes"
		aps["attributes"] = obj{"what": "run", "about": a.about, "url": a.url}
		aps["alert"] = obj{"title": a.title, "body": a.text}
	case "end": // how it went can be read for a while; what nobody knows any more goes at once
		aps["dismissal-date"] = now.Unix()
		if a.state != "ended" {
			aps["dismissal-date"] = now.Add(5 * time.Minute).Unix()
		}
	}
	n.behind(AppSend{to: to, p: AppPush{says: obj{"aps": aps}, loud: !calm, lasts: 10 * time.Minute}, about: a.about, done: done}, true)
}

// showActivity sends an activity how its run stands, where that is not what it has. The registration goes once the end
// arrived: until then that is owed, or it would say for hours that it runs.
func (s *Server) showActivity(to AppPlace, runs map[string]Run, now time.Time) {
	n := s.notify
	r, known := runs[to.About]
	event, a := "update", Activity{about: to.About, state: "ended", title: "standards"}
	if known {
		a = s.activityOf(r)
	}
	if !known || !r.goesOn() {
		event = "end"
	}
	n.apps.story.Lock()
	was := n.apps.sent[to.Endpoint]
	if was == nil {
		was = &shown{}
		n.apps.sent[to.Endpoint] = was
	}
	same := was.event == event && was.is == a
	calm := was.event == event && was.is.state == a.state && was.is.title == a.title
	if same && (was.going || was.there) || !was.going && now.Before(was.before) || calm && !same && now.Sub(was.at) < activityCalm {
		n.apps.story.Unlock()
		return
	}
	was.event, was.is, was.at, was.going, was.there = event, a, now, true, false
	was.n++
	sent := was.n
	n.apps.story.Unlock()
	n.sendActivity(to, event, a, calm, now, func(err error) {
		if err == nil && event == "end" {
			s.store.forgetApp(to.Endpoint)
		}
		n.apps.story.Lock()
		defer n.apps.story.Unlock()
		if was.n == sent {
			was.going, was.there, was.before = false, err == nil, now.Add(activityAgain)
			if err == nil {
				was.before = time.Time{}
			}
		}
	})
}

// startActivities has the apps show what began, and again where that did not arrive.
func (s *Server) startActivities(starters []AppPlace, runs map[string]Run, there map[string]bool, now time.Time) {
	n := s.notify
	type start struct {
		to   AppPlace
		a    Activity
		owed *owedStart
	}
	var all []start
	n.apps.story.Lock()
	for key, owed := range n.apps.owed {
		endpoint, about, _ := strings.Cut(key, " ")
		r, known := runs[about]
		i := slices.IndexFunc(starters, func(p AppPlace) bool { return p.Endpoint == endpoint })
		switch {
		case i < 0 || !known || !r.goesOn() || owed.there || there[starters[i].App+about] || now.After(owed.until):
			delete(n.apps.owed, key)
		case !owed.going && !now.Before(owed.before):
			owed.going = true
			all = append(all, start{starters[i], s.activityOf(r), owed})
		}
	}
	n.apps.story.Unlock()
	for _, x := range all {
		n.sendActivity(x.to, "start", x.a, false, now, func(err error) {
			n.apps.story.Lock()
			defer n.apps.story.Unlock()
			x.owed.going, x.owed.there, x.owed.before = false, err == nil, now.Add(activityAgain)
		})
	}
}
