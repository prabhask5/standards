package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io/fs"
	"log/slog"
	"math/big"
	"net/http"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The relay: how the server of an iPhone app rings it while it is closed (ARCHITECTURE.md § iPhone apps, Notifications).
// iOS gives Web Push to no native app, and Apple takes a push from nobody but whoever has the key of the app's maker. That
// key is here, and in no server of an app. An installed app gets an address here, which is a Web Push endpoint like a
// browser's: it gives that to its own server, and that one seals what it says for the phone and signs it (RFC 8291, 8292).
// The relay sees who sends and how long it is, and hands it on.
//
//	/hooks/apps/u/<app>/push     an app asks for its address, as it asks for updates (shelf.go), or gives it back
//	/hooks/apps/push/<address>   its server sends

const (
	relayFile     = "relay.json"
	relayAll      = 2000                // addresses there may be
	relayUnused   = 60 * 24 * time.Hour // since the app last opened
	sealedMost    = 2800                // bytes: as base64 in Apple's 4,096, with what stands around them
	sealedLeast   = 16 + 4 + 1 + 65 + 1 + 16
	relayAtOnce   = 16
	relayPatience = 13 * time.Second // for Apple; the sender gives up after 15
	activityOver  = 12 * time.Hour   // iOS ends an activity after 8 hours, and takes it off 4 later
)

// itsOwn is on every answer of the relay. Without it an answer is of something in between, as a proxy's 404 or 502 while the
// dashboard starts anew, and whoever sends tries again.
const itsOwn = "X-Push-Relay"

// relayOf is what one app on one iPhone may have of a kind, the oldest going first.
var relayOf = map[string]int{"device": 4, "activity_start": 4, "activity": 16}

// relayPlace is an address, and where it leads.
type relayPlace struct {
	Print  string    `json:"print"` // of the address, which is kept nowhere
	App    string    `json:"app"`
	Pull   int       `json:"pull,omitempty"` // the preview of this pull request
	Phone  string    `json:"phone"`          // the iPhone, as the shelf knows it
	Device string    `json:"device"`         // the app on it, as iOS calls it
	Kind   string    `json:"kind"`
	Token  string    `json:"token"` // what iOS gave
	Topic  string    `json:"topic"`
	Sender string    `json:"sender"` // the public key of the one server that may use it
	Seen   time.Time `json:"seen"`   // when the app said so last
}

// relay holds the addresses. Its lock is never held while the shelf's is taken.
type relay struct {
	mu     sync.Mutex
	loaded bool
	from   fs.FileInfo // of the file they were read from: the dashboard before this one writes it, too, while both run
	all    []relayPlace
	sent   map[string][]time.Time // by address, and by who asks for one
	slots  chan struct{}
}

func (s *Server) relayed(change func(*relay) bool) error {
	r := &s.relay
	r.mu.Lock()
	defer r.mu.Unlock()
	now, _ := s.store.about(relayFile)
	if !r.loaded || !sameFile(now, r.from) {
		var all []relayPlace
		if err := s.store.load(relayFile, &all); err != nil {
			return err
		}
		if r.all, r.from = all, now; !r.loaded {
			r.loaded, r.sent, r.slots = true, map[string][]time.Time{}, make(chan struct{}, relayAtOnce)
		}
	}
	if !change(r) {
		return nil
	}
	err := s.store.save(relayFile, r.all)
	r.from, _ = s.store.about(relayFile)
	return err
}

func sameFile(a, b fs.FileInfo) bool {
	if a == nil || b == nil {
		return a == b
	}
	return a.Size() == b.Size() && a.ModTime().Equal(b.ModTime())
}

// tooOften says for how long there have been too many, or counts one more.
func (r *relay) tooOften(who string, now time.Time, minute, hour int) time.Duration {
	at := slices.DeleteFunc(r.sent[who], func(t time.Time) bool { return now.Sub(t) >= time.Hour })
	defer func() {
		if len(at) == 0 {
			delete(r.sent, who)
		} else {
			r.sent[who] = at
		}
	}()
	if len(at) >= hour {
		return time.Hour - now.Sub(at[len(at)-hour])
	}
	if n := len(at) - minute; n >= 0 && now.Sub(at[n]) < time.Minute {
		return time.Minute - now.Sub(at[n])
	}
	at = append(at, now)
	return 0
}

func (r *relay) forgets(print string) bool {
	was := len(r.all)
	r.all = slices.DeleteFunc(r.all, func(p relayPlace) bool { return p.Print == print })
	delete(r.sent, print)
	return len(r.all) != was
}

// old forgets what is over by its age.
func (r *relay) old(now time.Time) bool {
	was := len(r.all)
	r.all = slices.DeleteFunc(r.all, func(p relayPlace) bool {
		age := now.Sub(p.Seen)
		return age > relayUnused || p.Kind == "activity" && age > activityOver
	})
	for who, at := range r.sent {
		if now.Sub(at[len(at)-1]) > time.Hour {
			delete(r.sent, who)
		}
	}
	return len(r.all) != was
}

func (s *Server) tidyRelay(now time.Time) {
	if err := s.relayed(func(r *relay) bool { return r.old(now) }); err != nil {
		slog.Error("the addresses of iPhone apps cannot be tidied", "error", err)
	}
}

// ---- An app asks for its address ------------------------------------------------------------------

type relayAsks struct {
	Phone    string  `json:"phone"`
	Model    string  `json:"model"`
	Build    int     `json:"build"`
	Version  string  `json:"version"`
	Kind     string  `json:"kind"`
	Token    string  `json:"token"`
	Topic    string  `json:"topic"`
	Sender   string  `json:"sender"`
	Endpoint *string `json:"endpoint"`
}

var (
	appleToken = regexp.MustCompile(`^[0-9a-f]{64,400}$`)
	aRelayKey  = regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`)
)

// relayKey is the last part of an address of this relay, or "".
func (s *Server) relayKey(endpoint string) string {
	key, ours := strings.CutPrefix(endpoint, s.address+hooksOfTheApp+"/push/")
	if !ours || !aRelayKey.MatchString(key) {
		return ""
	}
	return key
}

// refusesApp answers a program: a word, and nothing to show.
func refusesApp(w http.ResponseWriter, status int, why string, more some) {
	out := some{"why": why}
	for k, v := range more {
		out[k] = v
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	reply(w, out)
}

// relayAsker is the app that asks, by the key that was signed into it.
func (s *Server) relayAsker(w http.ResponseWriter, r *http.Request) (k shelfKey, in relayAsks, ok bool) {
	key := bearer(r)
	s.shelf.mu.Lock()
	k, known := s.shelf.is.Keys[fingerprint(key)]
	s.shelf.mu.Unlock()
	if len(key) < 20 || !known || k.App != r.PathValue("app") {
		plain(w, 404, "not found")
		return k, in, false
	}
	if body, err := inTime(w, r, 8<<10); err != nil || json.Unmarshal(body, &in) != nil {
		refusesApp(w, 400, "body", nil)
		return k, in, false
	}
	return k, in, true
}

func (s *Server) relayJoin(w http.ResponseWriter, r *http.Request) {
	k, in, ok := s.relayAsker(w, r)
	if !ok {
		return
	}
	if in.Kind == "" {
		in.Kind = "device"
	}
	in.Token = strings.ToLower(in.Token)
	had := ""
	if in.Endpoint != nil && in.Kind != "activity" {
		had = s.relayKey(*in.Endpoint) // (one of another dashboard, or none at all: it gets a new one)
	}
	for what, wrong := range map[string]bool{
		"kind": relayOf[in.Kind] == 0, "token": !appleToken.MatchString(in.Token), "sender": pushSigner(in.Sender) == nil,
		"phone": in.Phone == "" || len(in.Phone) > 60 || len(in.Model) > 40, "topic": in.Topic == "",
	} {
		if wrong {
			refusesApp(w, 400, what, nil)
			return
		}
	}
	if s.notify.apple.key() == nil {
		refusesApp(w, 409, "off", nil)
		return
	}
	// Which iPhone it is, is known as for updates: nobody else's gets an address.
	phone, page, shared, named := "", "", false, false
	err := s.shelves(func(h *shelf) error {
		a := h.app(k.App)
		if a == nil {
			return errNotThere
		}
		phone, _ = h.which(in.Phone, in.Model, k, in.Build, network(cameFrom(r)))
		if h.phone(phone) == nil {
			page = s.address + "/get/mine?d=" + s.asksWhose(in.Phone, in.Model, k.App)
			return nil
		}
		shared = h.shares(k.App, phone) && (k.Pull == 0 || !h.phone(phone).Guest)
		if k.Pull > 0 {
			p := a.preview(k.Pull)
			named = p != nil && p.Bundle == in.Topic
		} else {
			named = slices.ContainsFunc(a.Versions, func(v *shelfVersion) bool { return v.Bundle == in.Topic })
		}
		return nil
	})
	switch {
	case err != nil:
		plain(w, 404, "not found")
		return
	case phone == "":
		refusesApp(w, 409, "unknown", some{"page": page})
		return
	case !shared:
		refusesApp(w, 403, "closed", nil)
		return
	case !named:
		refusesApp(w, 400, "topic", nil)
		return
	}
	now, key, wait, full := time.Now(), had, time.Duration(0), false
	err = s.relayed(func(rl *relay) bool {
		if wait = rl.tooOften("asks "+in.Phone, now, 30, 200); wait > 0 {
			return false
		}
		rl.old(now)
		is := relayPlace{App: k.App, Pull: k.Pull, Phone: phone, Device: in.Phone, Kind: in.Kind, Token: in.Token, Topic: in.Topic, Sender: in.Sender, Seen: now.UTC()}
		mine := func(p relayPlace) bool {
			return p.App == is.App && p.Pull == is.Pull && p.Device == is.Device && p.Kind == is.Kind
		}
		at := slices.IndexFunc(rl.all, func(p relayPlace) bool { return had != "" && p.Print == fingerprint(had) && mine(p) })
		if at < 0 { // (one that is asked for with an address nobody knows any more gets another)
			key = random(32)
		}
		is.Print = fingerprint(key)
		// What iOS gave leads to one address: the app was there before, and forgot it.
		rl.all = slices.DeleteFunc(rl.all, func(p relayPlace) bool { return p.Print == is.Print || mine(p) && p.Token == is.Token })
		n := 0
		for _, p := range rl.all {
			if mine(p) {
				n++
			}
		}
		for ; n >= relayOf[is.Kind]; n-- {
			i := slices.IndexFunc(rl.all, mine)
			rl.all = slices.Delete(rl.all, i, i+1)
		}
		if full = len(rl.all) >= relayAll; !full {
			rl.all = append(rl.all, is)
		}
		return true
	})
	switch {
	case wait > 0 || full:
		w.Header().Set("Retry-After", strconv.Itoa(max(60, seconds(wait))))
		refusesApp(w, 429, "wait", nil)
	case err != nil:
		slog.Error("the address of an iPhone app was not kept", "error", err)
		refusesApp(w, 503, "wait", nil)
	default:
		w.Header().Set("Cache-Control", "no-store")
		reply(w, some{"endpoint": s.address + hooksOfTheApp + "/push/" + key})
	}
}

func (s *Server) relayLeave(w http.ResponseWriter, r *http.Request) {
	k, in, ok := s.relayAsker(w, r)
	if !ok {
		return
	}
	if in.Endpoint != nil {
		if key := s.relayKey(*in.Endpoint); key != "" {
			_ = s.relayed(func(rl *relay) bool {
				return slices.ContainsFunc(rl.all, func(p relayPlace) bool { return p.Print == fingerprint(key) && p.App == k.App }) && rl.forgets(fingerprint(key))
			})
		}
	}
	reply(w, some{})
}

// ---- Its server sends -----------------------------------------------------------------------------

// pushSigner is a server's public key, as a browser is given it.
func pushSigner(text string) *ecdsa.PublicKey {
	raw, err := unbase64(text)
	if err != nil {
		return nil
	}
	key, err := ecdsa.ParseUncompressedPublicKey(elliptic.P256(), raw)
	if err != nil {
		return nil
	}
	return key
}

// signedFor looks at who sends (RFC 8292): 401 where that is not shown, 403 where it is another than the app named.
func (s *Server) signedFor(said, sender string, now time.Time) int {
	rest, is := strings.CutPrefix(said, "vapid ")
	if !is || len(said) > 2000 {
		return 401
	}
	var token, key string
	for part := range strings.SplitSeq(rest, ",") {
		name, value, _ := strings.Cut(strings.TrimSpace(part), "=")
		switch name {
		case "t":
			token = value
		case "k":
			key = strings.TrimRight(value, "=")
		}
	}
	parts := strings.Split(token, ".")
	if len(parts) != 3 || key == "" {
		return 401
	}
	if key != strings.TrimRight(sender, "=") {
		return 403
	}
	var head struct {
		Alg string `json:"alg"`
	}
	var claims struct {
		Aud string  `json:"aud"`
		Exp float64 `json:"exp"`
	}
	for i, into := range []any{&head, &claims} {
		raw, err := unbase64(parts[i])
		if err != nil || json.Unmarshal(raw, into) != nil {
			return 401
		}
	}
	left := time.Unix(int64(claims.Exp), 0).Sub(now)
	if head.Alg != "ES256" || claims.Aud != s.address || left < -time.Minute || left > 25*time.Hour {
		return 401
	}
	mark, err := unbase64(parts[2])
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	public := pushSigner(sender)
	if err != nil || len(mark) != 64 || public == nil || !ecdsa.Verify(public, sum[:], new(big.Int).SetBytes(mark[:32]), new(big.Int).SetBytes(mark[32:])) {
		return 401
	}
	return 0
}

// relayTakes hands on what a server says to its app, and answers when Apple has. Nothing of it is kept, and nothing waits.
func (s *Server) relayTakes(w http.ResponseWriter, r *http.Request) {
	w.Header().Set(itsOwn, "1")
	now, print := time.Now(), fingerprint(r.PathValue("key"))
	var to relayPlace
	found, wait := false, time.Duration(0)
	look := func(rl *relay) bool {
		i := slices.IndexFunc(rl.all, func(p relayPlace) bool { return p.Print == print })
		if found = i >= 0; found {
			to = rl.all[i]
		}
		return false
	}
	if err := s.relayed(look); err != nil {
		s.later(w, time.Minute)
		return
	}
	if !found {
		plain(w, 410, "this address is no more")
		return
	}
	if no := s.signedFor(r.Header.Get("Authorization"), to.Sender, now); no != 0 {
		plain(w, no, "not signed by the server this address was made for")
		return
	}
	name, may := s.relayMay(to)
	if !may {
		_ = s.relayed(func(rl *relay) bool { return rl.forgets(print) })
		plain(w, 410, "this address is no more")
		return
	}
	if s.notify.apple.key() == nil {
		s.later(w, time.Hour)
		return
	}
	_ = s.relayed(func(rl *relay) bool { wait = rl.tooOften(print, now, 30, 600); return false })
	if wait > 0 {
		w.Header().Set("Retry-After", strconv.Itoa(max(1, seconds(wait))))
		plain(w, 429, "too many")
		return
	}
	body, err := inTime(w, r, appleMost)
	if errors.As(err, new(*http.MaxBytesError)) {
		plain(w, 413, "too long")
		return
	}
	if err != nil {
		plain(w, 400, "it did not arrive")
		return
	}
	push, status, why := to.push(name, r.Header, body, now)
	if status != 0 {
		plain(w, status, why)
		return
	}
	select { // (once it is there: what does not arrive takes no place)
	case s.relay.slots <- struct{}{}:
		defer func() { <-s.relay.slots }()
	default:
		s.later(w, 5*time.Second)
		return
	}
	ctx, done := context.WithTimeout(r.Context(), relayPatience)
	defer done()
	err = s.notify.apple.push(ctx, push)
	is := errApple{}
	switch {
	case err == nil:
		if push.activity && ends(body) {
			_ = s.relayed(func(rl *relay) bool { return rl.forgets(print) })
		}
		w.WriteHeader(201)
	case errors.Is(err, errPushGone):
		_ = s.relayed(func(rl *relay) bool { return rl.forgets(print) })
		plain(w, 410, "this address is no more")
	case errors.As(err, &is) && !is.again():
		slog.Error("Apple refuses what is sent to an iPhone app", "app", to.App, "kind", to.Kind, "error", err)
		plain(w, 502, "Apple refused it")
	default:
		slog.Warn("a push did not reach an iPhone app", "app", to.App, "kind", to.Kind, "error", err)
		s.later(w, 30*time.Second)
	}
}

func (s *Server) later(w http.ResponseWriter, after time.Duration) {
	w.Header().Set("Retry-After", strconv.Itoa(seconds(after)))
	plain(w, 503, "not now")
}

// relayMay looks whether the app is still that iPhone's, each time: the owner's own, or shared with whoever has it. `name` is
// what the app is called.
func (s *Server) relayMay(to relayPlace) (name string, may bool) {
	s.shelf.mu.Lock()
	defer s.shelf.mu.Unlock()
	h := &s.shelf.is
	a, p := h.app(to.App), h.phone(to.Phone)
	// (what an app calls its iPhone is another for each app's maker, and for a preview: that the shelf knows it by another
	// one now says nothing. That it knows another iPhone by this one does)
	other, known := h.Devices[to.Device]
	if a == nil || p == nil || known && other != to.Phone || !h.shares(to.App, to.Phone) || to.Pull > 0 && p.Guest {
		return "", false
	}
	if name = a.Name; to.Pull > 0 {
		name += " #" + strconv.Itoa(to.Pull)
	}
	return name, true
}

// push is what Apple is given of it. What is sealed goes on as it came, beside words for the case that the app cannot
// open it.
func (p relayPlace) push(name string, head http.Header, body []byte, now time.Time) (out ApplePush, status int, why string) {
	lasts, err := strconv.Atoi(head.Get("Ttl"))
	if err != nil || lasts < 0 {
		return out, 400, "TTL says for how many seconds it is worth something"
	}
	out = ApplePush{token: p.Token, topic: p.Topic, body: body, activity: p.Kind != "device", now: true}
	if lasts > 0 {
		out.expires = now.Add(time.Duration(min(lasts, 28*24*3600)) * time.Second)
	}
	level := "active"
	switch head.Get("Urgency") {
	case "high":
		level = "time-sensitive"
	case "low", "very-low":
		level, out.now = "passive", false
	case "", "normal":
		out.now = !out.activity // (of an activity it is only how far it is: nothing to wake a phone for)
	default:
		return out, 400, "Urgency is very-low, low, normal or high"
	}
	if out.activity {
		if !strings.HasPrefix(head.Get("Content-Type"), "application/json") {
			return out, 415, "an activity takes application/json"
		}
		var said map[string]json.RawMessage
		var aps struct {
			Event string `json:"event"`
		}
		if json.Unmarshal(body, &said) != nil || len(said) != 1 || json.Unmarshal(said["aps"], &aps) != nil || !slices.Contains([]string{"start", "update", "end"}, aps.Event) || (aps.Event == "start") != (p.Kind == "activity_start") {
			return out, 400, `it is {"aps": {"event": …}}: start for activity_start, update or end for activity`
		}
		return out, 0, ""
	}
	if head.Get("Content-Encoding") != "aes128gcm" {
		return out, 415, "a notification is sealed: aes128gcm"
	}
	if len(body) > sealedMost {
		return out, 413, "too long"
	}
	if len(body) < sealedLeast {
		return out, 400, "too short to be sealed"
	}
	if topic := head.Get("Topic"); topic != "" {
		if len(topic) > 32 {
			return out, 400, "Topic has 32 signs at the most"
		}
		out.collapse = topic
	}
	out.body = asJSON(obj{"aps": obj{"alert": obj{"title": name, "body": "Something new. Open the app to see it."}, "sound": "default", "mutable-content": 1, "interruption-level": level},
		"sealed": base64.RawURLEncoding.EncodeToString(body)})
	return out, 0, ""
}

func ends(body []byte) bool {
	var said struct {
		APS struct {
			Event string `json:"event"`
		} `json:"aps"`
	}
	return json.Unmarshal(body, &said) == nil && said.APS.Event == "end"
}
