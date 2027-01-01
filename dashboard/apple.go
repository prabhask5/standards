package main

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Apple's push service, with the owner's own key: the one thing that rings an iPhone app that is closed. Nothing here
// knows what is said. What an app's own server has to say comes through the relay (relay.go).

const (
	appleAt    = "https://api.push.apple.com" // for a preview of an app too
	proofLasts = 40 * time.Minute             // Apple takes none older than an hour, and wants no new one within 20 minutes
	appleMost  = 4096                         // bytes of a push
	appleFile  = "apple-key.json"
)

var tenSigns = regexp.MustCompile(`^[A-Z0-9]{10}$`)

// AppleKey is the owner's key for pushes, from their Apple developer account.
type AppleKey struct {
	ID, Team string
	key      *ecdsa.PrivateKey
}

// readAppleKey reads what a .p8 file holds, also where its lines came through a setting as one.
func readAppleKey(id, team, text string) (*AppleKey, error) {
	if !tenSigns.MatchString(id) || !tenSigns.MatchString(team) {
		return nil, errors.New("APPLE_PUSH_KEY_ID and APPLE_TEAM_ID are ten capital letters and digits each, as Apple shows them")
	}
	errNone := errors.New("APPLE_PUSH_KEY is no key of Apple's for pushes: it is the text of the file AuthKey_….p8")
	text = strings.NewReplacer(`\n`, "\n", "-----BEGIN PRIVATE KEY-----", "", "-----END PRIVATE KEY-----", "").Replace(text)
	raw, err := base64.StdEncoding.DecodeString(strings.Join(strings.Fields(text), ""))
	if err != nil {
		return nil, errNone
	}
	any, err := x509.ParsePKCS8PrivateKey(raw)
	if err != nil {
		return nil, errNone
	}
	key, is := any.(*ecdsa.PrivateKey)
	if !is || key.Curve != elliptic.P256() {
		return nil, errNone
	}
	return &AppleKey{ID: id, Team: team, key: key}, nil
}

// appleKeyGiven is the key of this server's settings, or nil.
func appleKeyGiven() *AppleKey {
	id, team, text := os.Getenv("APPLE_PUSH_KEY_ID"), os.Getenv("APPLE_TEAM_ID"), os.Getenv("APPLE_PUSH_KEY")
	if id == "" && team == "" && text == "" {
		return nil
	}
	key, err := readAppleKey(id, team, text)
	if err != nil {
		slog.Error("the key of this server's settings is none: no iPhone app rings by it", "error", err)
	}
	return key
}

// Apple is Apple's push service, as this server reaches it.
type Apple struct {
	client *http.Client
	pause  time.Duration // before it is asked a second time

	mu    sync.Mutex
	is    *AppleKey // nil: nothing is sent
	own   bool      // it is one of this server's settings, and `standards setup iphone` does not change it
	proof string

	refused   string // the ID of the last one that came and was none
	refusedAt time.Time

	made time.Time
}

// key is the one there is now, or nil.
func (a *Apple) key() *AppleKey {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.is
}

// called is the key's ID, for the one place with Apple's keys: it brings another where that differs, but where this server's
// settings have one (`own`).
func (a *Apple) called() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	switch {
	case a.own:
		return "own"
	case a.is == nil:
		return ""
	}
	return a.is.ID
}

func (a *Apple) refuses(id string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.refused, a.refusedAt = id, time.Now()
}

func (a *Apple) refusal() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	if time.Since(a.refusedAt) > 24*time.Hour { // (it may have been given again, by the same name)
		return ""
	}
	return a.refused
}

// takes has another take its place, or none.
func (a *Apple) takes(key *AppleKey) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.is, a.proof = key, ""
}

func newApple(key *AppleKey) *Apple {
	only := new(http.Protocols)
	only.SetHTTP2(true) // it speaks nothing else
	return &Apple{is: key, own: key != nil, pause: 2 * time.Second,
		client: &http.Client{Timeout: 6 * time.Second, Transport: &http.Transport{Proxy: http.ProxyFromEnvironment, Protocols: only, IdleConnTimeout: time.Minute}}}
}

// proves is what tells Apple who sends: a token signed with the key (ES256), the same one for 40 minutes.
func (a *Apple) proves(now time.Time) (string, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.is == nil {
		return "", errNoKey
	}
	if a.proof != "" && now.Sub(a.made) < proofLasts {
		return a.proof, nil
	}
	enc := base64.RawURLEncoding.EncodeToString
	head, _ := json.Marshal(map[string]any{"alg": "ES256", "kid": a.is.ID})
	claims, _ := json.Marshal(map[string]any{"iss": a.is.Team, "iat": now.Unix()})
	text := enc(head) + "." + enc(claims)
	sum := sha256.Sum256([]byte(text))
	r, s, err := ecdsa.Sign(rand.Reader, a.is.key, sum[:])
	if err != nil {
		return "", err
	}
	a.proof, a.made = text+"."+enc(append(r.FillBytes(make([]byte, 32)), s.FillBytes(make([]byte, 32))...)), now
	return a.proof, nil
}

// tooOld forgets a token that Apple does not take any more.
func (a *Apple) tooOld(proof string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.proof == proof {
		a.proof = ""
	}
}

// AppleKept is the key as `standards setup iphone` had it brought here, in a file of its own.
type AppleKept struct {
	ID   string `json:"id"`
	Team string `json:"team"`
	Key  string `json:"key"`
}

// theAppleKey is that of this server's settings, else the one that was brought.
func theAppleKey(store *Store) *Apple {
	if own := appleKeyGiven(); own != nil {
		return newApple(own)
	}
	a := newApple(nil)
	var kept AppleKept
	if err := store.load(appleFile, &kept); err != nil {
		slog.Error("the key of Apple's cannot be read: no iPhone app rings", "error", err)
	} else if kept.Key != "" {
		key, err := readAppleKey(kept.ID, kept.Team, kept.Key)
		if err != nil {
			slog.Error("the key of Apple's is none: no iPhone app rings", "error", err)
		}
		a.takes(key)
	}
	return a
}

// appleKeyComes takes the key that the one place with Apple's keys brings, or takes it away.
func (s *Server) appleKeyComes(in AppleKept) error {
	a := s.notify.apple
	if a.own {
		return errors.New("this dashboard has a key among its own settings")
	}
	a.refuses("")
	if in.Key == "" {
		a.takes(nil)
		return s.store.save(appleFile, AppleKept{})
	}
	key, err := readAppleKey(in.ID, in.Team, in.Key)
	if err != nil {
		a.refuses(in.ID) // (the signing need not come with it every hour)
		return err
	}
	if err := s.store.save(appleFile, in); err != nil {
		return err
	}
	a.takes(key)
	return nil
}

// ---- what is sent ---------------------------------------------------------------------------------

// ApplePush is one push as Apple is given it.
type ApplePush struct {
	token    string // what iOS gave the app: an iPhone, or an activity
	topic    string // the app's bundle id
	body     []byte
	activity bool // it stands on the lock screen, and is no notification
	now      bool // it is worth waking a phone that saves its battery
	collapse string
	expires  time.Time // zero: now or never
}

var (
	errNoKey     = errors.New("there is no key of Apple's")
	errAppleDown = errors.New("Apple's push service cannot be reached") // (what Go says names the iPhone)
)

// errApple is what it answered.
type errApple struct {
	status int
	reason string
}

func (e errApple) Error() string { return fmt.Sprintf("Apple answered %d (%s)", e.status, e.reason) }

// again says that it may take it a moment later.
func (e errApple) again() bool { return e.status >= 500 || e.status == http.StatusTooManyRequests }

// push hands one to Apple, and once more where it stumbles or says nothing. errPushGone: it knows that iPhone no more, or
// not with this app.
func (a *Apple) push(ctx context.Context, p ApplePush) error {
	topic, kind, priority, expires := p.topic, "alert", "5", "0"
	if p.activity {
		topic, kind = topic+".push-type.liveactivity", "liveactivity"
	}
	if p.now {
		priority = "10"
	}
	if !p.expires.IsZero() {
		expires = itoa(p.expires.Unix())
	}
	var last error
	anew := false
	for try := 0; try < 2; try++ {
		if try > 0 {
			select {
			case <-ctx.Done():
				return last
			case <-time.After(a.pause):
			}
		}
		proof, err := a.proves(time.Now())
		if err != nil {
			return err
		}
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, appleAt+"/3/device/"+p.token, bytes.NewReader(p.body))
		if err != nil {
			return errors.New("the push could not be written")
		}
		for k, v := range map[string]string{"Authorization": "bearer " + proof, "Apns-Topic": topic, "Apns-Push-Type": kind, "Apns-Priority": priority,
			"Apns-Expiration": expires, "Content-Type": "application/json"} {
			req.Header.Set(k, v)
		}
		if p.collapse != "" {
			req.Header.Set("Apns-Collapse-Id", p.collapse)
		}
		res, err := a.client.Do(req)
		if err != nil {
			last = errAppleDown
			continue
		}
		var said struct {
			Reason string `json:"reason"`
		}
		_ = json.NewDecoder(io.LimitReader(res.Body, 4<<10)).Decode(&said) // (nothing is said where it was taken)
		_ = res.Body.Close()
		switch {
		case res.StatusCode == 200:
			return nil
		case res.StatusCode == http.StatusGone || said.Reason == "BadDeviceToken" || said.Reason == "DeviceTokenNotForTopic":
			return errPushGone
		case said.Reason == "ExpiredProviderToken" && !anew: // the clock of one of the two is off: once more with a new one
			anew = true
			a.tooOld(proof)
			try--
			continue
		}
		is := errApple{res.StatusCode, said.Reason}
		if last = is; !is.again() {
			return is
		}
	}
	return last
}
