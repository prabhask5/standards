package main

import (
	"bytes"
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/ecdh"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/hkdf"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"slices"
	"strings"
	"time"
)

// Web Push: a browser gives an address at its maker's service and a key. What is sent there is encrypted to that key
// (RFC 8291) and signed with one of the dashboard's own (RFC 8292), so nobody on the way reads it.

const (
	pushTries = 4
	pushLasts = 12 * time.Hour // how long a push service keeps it for a phone that is off
)

// pushServices are where a browser's address may be: no other is called, whatever a page hands in.
// (jmt17 is what a Chrome that is not released yet is given.)
var pushServices = []string{"push.apple.com", "fcm.googleapis.com", "jmt17.google.com", "updates.push.services.mozilla.com", "notify.windows.com"}

var errPushGone = errors.New("the address is gone")

// Subscription is what a browser gives for its notifications.
type Subscription struct {
	Endpoint string   `json:"endpoint"`
	Expires  *float64 `json:"expirationTime,omitempty"`
	Keys     PushKeys `json:"keys"`
}

type PushKeys struct {
	P256dh string `json:"p256dh"`
	Auth   string `json:"auth"`
}

func (s Subscription) check() error {
	u, err := url.Parse(s.Endpoint)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Port() != "" || len(s.Endpoint) > 2000 {
		return errors.New("it is no push address")
	}
	if !slices.ContainsFunc(pushServices, func(name string) bool { return u.Hostname() == name || strings.HasSuffix(u.Hostname(), "."+name) }) {
		return errors.New("it is at none of the push services that are known")
	}
	if _, err := s.key(); err != nil {
		return errors.New("its key is none")
	}
	if secret, err := unbase64(s.Keys.Auth); err != nil || len(secret) != 16 {
		return errors.New("its secret is none")
	}
	return nil
}

func unbase64(s string) ([]byte, error) {
	return base64.RawURLEncoding.DecodeString(strings.TrimRight(s, "="))
}

func (s Subscription) key() (*ecdh.PublicKey, error) {
	raw, err := unbase64(s.Keys.P256dh)
	if err != nil {
		return nil, err
	}
	return ecdh.P256().NewPublicKey(raw)
}

// seal encrypts text to a subscription as one aes128gcm record (RFC 8188 and 8291).
func (s Subscription) seal(text []byte) ([]byte, error) {
	ours, err := ecdh.P256().GenerateKey(rand.Reader)
	if err != nil {
		return nil, err
	}
	salt := make([]byte, 16)
	_, _ = rand.Read(salt)
	return s.sealWith(text, ours, salt)
}

func (s Subscription) sealWith(text []byte, ours *ecdh.PrivateKey, salt []byte) ([]byte, error) {
	theirs, err := s.key()
	if err != nil {
		return nil, err
	}
	secret, err := unbase64(s.Keys.Auth)
	if err != nil {
		return nil, err
	}
	shared, err := ours.ECDH(theirs)
	if err != nil {
		return nil, err
	}
	point := ours.PublicKey().Bytes()
	ikm, err := hkdf.Key(sha256.New, shared, secret, "WebPush: info\x00"+string(theirs.Bytes())+string(point), 32)
	if err != nil {
		return nil, err
	}
	key, err := hkdf.Key(sha256.New, ikm, salt, "Content-Encoding: aes128gcm\x00", 16)
	if err != nil {
		return nil, err
	}
	nonce, err := hkdf.Key(sha256.New, ikm, salt, "Content-Encoding: nonce\x00", 12)
	if err != nil {
		return nil, err
	}
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	out := binary.BigEndian.AppendUint32(slices.Clone(salt), 4096)
	out = append(append(out, byte(len(point))), point...)
	return gcm.Seal(out, nonce, append(slices.Clone(text), 2), nil), nil // (2: the last record, with nothing to fill it up)
}

// pushKey is the dashboard's own, made once. A browser's address belongs to it: with another, every device would have to
// be switched on again.
func (n *Notifier) pushKey() (*ecdsa.PrivateKey, error) {
	n.keys.Lock()
	defer n.keys.Unlock()
	if n.key != nil {
		return n.key, nil
	}
	var kept struct {
		Key []byte `json:"key"`
	}
	if err := n.store.load("push.json", &kept); err != nil {
		return nil, err
	}
	if len(kept.Key) == 0 {
		made, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
		if err != nil {
			return nil, err
		}
		if kept.Key, err = made.Bytes(); err != nil {
			return nil, err
		}
		if err := n.store.save("push.json", kept); err != nil {
			return nil, err
		}
	}
	key, err := ecdsa.ParseRawPrivateKey(elliptic.P256(), kept.Key)
	if err != nil {
		return nil, fmt.Errorf("push.json: %w", err)
	}
	n.key = key
	return key, nil
}

// pushPublic is what a browser is given of it.
func (n *Notifier) pushPublic() (string, error) {
	key, err := n.pushKey()
	if err != nil {
		return "", err
	}
	raw, err := key.PublicKey.Bytes()
	return base64.RawURLEncoding.EncodeToString(raw), err
}

// proof tells a push service who sends (RFC 8292).
func (n *Notifier) proof(endpoint string, now time.Time) (string, error) {
	key, err := n.pushKey()
	if err != nil {
		return "", err
	}
	u, err := url.Parse(endpoint)
	if err != nil {
		return "", err
	}
	contact := n.address
	if !strings.HasPrefix(contact, "https://") { // (Apple takes no other)
		contact = "https://github.com/" + n.whose()
	}
	enc := base64.RawURLEncoding.EncodeToString
	claims, _ := json.Marshal(map[string]any{"aud": u.Scheme + "://" + u.Host, "exp": now.Add(12 * time.Hour).Unix(), "sub": contact})
	text := enc([]byte(`{"typ":"JWT","alg":"ES256"}`)) + "." + enc(claims)
	sum := sha256.Sum256([]byte(text))
	r, s, err := ecdsa.Sign(rand.Reader, key, sum[:])
	if err != nil {
		return "", err
	}
	public, err := n.pushPublic()
	return "vapid t=" + text + "." + enc(append(r.FillBytes(make([]byte, 32)), s.FillBytes(make([]byte, 32))...)) + ", k=" + public, err
}

// Pushed is what the page's worker is sent, and shows (web/sw/worker.ts).
type Pushed struct {
	Title  string `json:"title"`
	Text   string `json:"text"`
	Link   string `json:"link"`          // what a tap opens: a page of the dashboard
	Go     *Go    `json:"go,omitempty"`  // or, where something is done elsewhere, that
	URL    string `json:"url,omitempty"` // the same on GitHub
	Tag    string `json:"tag,omitempty"` // a later one about the same thing takes its place
	Silent bool   `json:"silent,omitempty"`
	Badge  int    `json:"badge"` // how many things need the owner now
}

func pushed(x Notice, waits int) Pushed {
	return Pushed{Title: strings.TrimSpace(signs[x.Mood] + " " + x.Title), Text: x.Text, Link: x.Link, Go: x.Go, URL: x.URL, Tag: x.Thing, Silent: x.Mood == "good", Badge: waits}
}

// deliver hands one notification to a browser's push service. errPushGone says that the address is no more.
func (n *Notifier) deliver(ctx context.Context, to Subscription, x Notice) error {
	return n.hand(ctx, to, pushed(x, n.waits()), x.loud())
}

// hand is the same for whatever is said.
func (n *Notifier) hand(ctx context.Context, to Subscription, p Pushed, loud bool) error {
	text, err := json.Marshal(p)
	if len(text) > 3000 { // (a service takes 4,096 bytes, sealed)
		p.Text = string([]rune(p.Text)[:400]) + "…"
		text, err = json.Marshal(p)
	}
	if err != nil {
		return err
	}
	var last error
	for try := range pushTries {
		if try > 0 {
			select {
			case <-ctx.Done():
				return errors.Join(last, ctx.Err())
			case <-time.After(n.pause << (2 * (try - 1))):
			}
		}
		body, err := to.seal(text)
		if err != nil {
			return err
		}
		proof, err := n.proof(to.Endpoint, time.Now())
		if err != nil {
			return err
		}
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, to.Endpoint, bytes.NewReader(body))
		if err != nil {
			return err
		}
		for k, v := range map[string]string{"Authorization": proof, "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": fmt.Sprint(int(pushLasts.Seconds())),
			"Urgency": map[bool]string{true: "high", false: "normal"}[loud]} {
			req.Header.Set(k, v)
		}
		if p.Tag != "" { // one that has not reached the phone yet is not needed any more, either
			req.Header.Set("Topic", pushTopic(p.Tag))
		}
		res, err := n.client.Do(req)
		if err != nil {
			last = errors.New("the push service cannot be reached") // (what Go says names the address)
			continue
		}
		_, _ = io.Copy(io.Discard, io.LimitReader(res.Body, 4<<10))
		_ = res.Body.Close()
		switch {
		case res.StatusCode/100 == 2:
			return nil
		case res.StatusCode == http.StatusNotFound || res.StatusCode == http.StatusGone:
			return errPushGone
		}
		last = fmt.Errorf("the push service answered %d", res.StatusCode)
		if res.StatusCode/100 == 4 && res.StatusCode != http.StatusTooManyRequests {
			return last
		}
	}
	return last
}

// theTest is what a device gets to show that it rings.
var theTest = Notice{Kind: "system", Mood: "good", Title: "standards reaches this device", Text: "This is how good news looks.\n⚠️ is for what standards or GitHub could not finish.\n❌ is for what failed.", Link: "/settings/notifications", Thing: "test"}

// send gives a notification to every device that rings; several of them as one.
func (n *Notifier) send(held ...Notice) {
	n.ringApps(held)
	x := asOne(held)
	a, err := n.store.Access()
	if err != nil {
		slog.Error("a notification was not sent", "title", x.Title, "error", err)
		return
	}
	for _, b := range a.Browsers {
		if b.Push == nil || time.Now().After(b.Until) {
			continue
		}
		n.sends.Add(1)
		go func() {
			defer n.sends.Done()
			ctx, done := context.WithTimeout(context.Background(), 10*time.Minute)
			defer done()
			n.settle(b, n.deliver(ctx, *b.Push, x), x.Title)
		}()
	}
}

// settle puts down what became of one: a device whose address is gone rings no more, and Settings says why.
func (n *Notifier) settle(b Browser, err error, title string) {
	if err == nil {
		return
	}
	slog.Warn("a notification did not reach a device", "device", b.Name, "title", title, "error", err)
	if !errors.Is(err, errPushGone) {
		return
	}
	err = n.store.ChangeAccess(func(a *Access) error {
		for i := range a.Browsers {
			if at := &a.Browsers[i]; at.ID == b.ID && at.Push != nil && at.Push.Endpoint == b.Push.Endpoint {
				at.Push, at.PushGone = nil, true
			}
		}
		return nil
	})
	if err != nil {
		slog.Error("a device that takes no notifications any more could not be put down", "error", err)
	}
	if n.hub != nil {
		n.hub.tell("devices")
	}
}

// rings says whether any device takes notifications.
func (n *Notifier) rings() bool {
	if len(n.store.appPlaces("device")) > 0 {
		return true
	}
	a, err := n.store.Access()
	return err == nil && slices.ContainsFunc(a.Browsers, func(b Browser) bool { return b.Push != nil && time.Now().Before(b.Until) })
}

// ---- what the page asks for -----------------------------------------------------------------------

// Ringing is which devices notifications come to. Their addresses are nobody's to know.
type Ringing struct {
	Key     string       `json:"key"`     // what a browser makes its address with
	On      bool         `json:"on"`      // whoever asks rings
	Gone    bool         `json:"gone"`    // it did, until its push service said that the address is no more
	Devices []RingDevice `json:"devices"` // the others that ring
}

type RingDevice struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

func (s *Server) ringing(_ http.ResponseWriter, r *http.Request) (Ringing, error) {
	key, err := s.notify.pushPublic()
	if err != nil {
		return Ringing{}, err
	}
	me, err := s.who(r)
	if err != nil {
		return Ringing{}, err
	}
	a, err := s.store.Access()
	out := Ringing{Key: key, Devices: []RingDevice{}}
	for _, b := range a.Browsers {
		switch {
		case me.browser != nil && b.ID == me.browser.ID:
			out.On, out.Gone = b.Push != nil, b.PushGone
		case b.Push != nil && time.Now().Before(b.Until):
			out.Devices = append(out.Devices, RingDevice{b.ID, b.Name})
		}
	}
	return out, err
}

func (s *Server) ring(w http.ResponseWriter, r *http.Request) (Ringing, error) {
	var in Subscription
	if err := read(r, &in); err != nil {
		return Ringing{}, err
	}
	if err := in.check(); err != nil {
		return Ringing{}, say{400, "This browser gave no address that notifications can go to: " + err.Error() + ".", 0}
	}
	me, err := s.who(r)
	if err != nil {
		return Ringing{}, err
	}
	was := false
	err = s.store.ChangeAccess(func(a *Access) error {
		for i := range a.Browsers {
			switch b := &a.Browsers[i]; {
			case b.ID == me.browser.ID:
				was = b.Push != nil
				b.Push, b.PushGone = &in, false
			case b.Push != nil && b.Push.Endpoint == in.Endpoint:
				b.Push = nil // the same browser, from before it signed in again
			}
		}
		return nil
	})
	if !was {
		s.done(r, "turn notifications on", me.browser.Name, err)
	}
	if err != nil {
		return Ringing{}, err
	}
	s.hub.tell("devices")
	return s.ringing(w, r)
}

func (s *Server) hushDevice(w http.ResponseWriter, r *http.Request) (Ringing, error) {
	id, name := r.PathValue("id"), ""
	if me, err := s.who(r); err == nil && id == "this" {
		id = me.browser.ID
	}
	err := s.store.ChangeAccess(func(a *Access) error {
		for i := range a.Browsers {
			if b := &a.Browsers[i]; b.ID == id {
				name, b.Push, b.PushGone = b.Name, nil, false
			}
		}
		return nil
	})
	if err == nil && name == "" {
		err = errNotThere
	}
	if err != nil {
		return Ringing{}, err
	}
	s.done(r, "turn notifications off", name, nil)
	s.hub.tell("devices")
	return s.ringing(w, r)
}

// testPush sends one to whoever asks, and answers only when its push service has.
func (s *Server) testPush(_ http.ResponseWriter, r *http.Request) (Done, error) {
	me, err := s.who(r)
	if err != nil {
		return Done{}, err
	}
	if me.browser.Push == nil {
		return Done{}, say{409, "Notifications are off on this device.", 0}
	}
	ctx, done := context.WithTimeout(r.Context(), 25*time.Second)
	defer done()
	err = s.notify.deliver(ctx, *me.browser.Push, theTest)
	s.notify.settle(*me.browser, err, "the test")
	switch {
	case errors.Is(err, errPushGone):
		return Done{}, say{409, "The push service no longer knows this device. Turn notifications off and on again.", 0}
	case err != nil:
		return Done{}, say{502, "It was not sent: " + err.Error() + ".", 0}
	}
	return Done{true}, nil
}
