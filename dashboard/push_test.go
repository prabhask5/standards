package main

import (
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
	"fmt"
	"io"
	"math/big"
	"net/http"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// phonesOf stands in for the browser makers' push services: it opens what it is sent as a browser does, and looks at
// who says that he sends it.
type phonesOf struct {
	t       testing.TB
	mu      sync.Mutex
	devices map[string]*aPhone
	answers []int // what it answers next, then 201
	asked   int
}

type aPhone struct {
	key    *ecdh.PrivateKey
	secret []byte
	server string // the key it was made with
	got    []Pushed
	head   http.Header
}

const enc64 = "https://web.push.apple.com/"

// phone is a browser's address, made with the dashboard's key.
func (p *phonesOf) phone(name, server string) Subscription {
	key := must(ecdh.P256().GenerateKey(rand.Reader))
	secret := make([]byte, 16)
	_, _ = rand.Read(secret)
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.devices == nil {
		p.devices = map[string]*aPhone{}
	}
	p.devices[enc64+name] = &aPhone{key: key, secret: secret, server: server}
	enc := base64.RawURLEncoding.EncodeToString
	return Subscription{Endpoint: enc64 + name, Keys: PushKeys{enc(key.PublicKey().Bytes()), enc(secret)}}
}

func (p *phonesOf) RoundTrip(r *http.Request) (*http.Response, error) {
	body, _ := io.ReadAll(r.Body)
	p.mu.Lock()
	defer p.mu.Unlock()
	p.asked++
	answer := func(code int) (*http.Response, error) {
		return &http.Response{StatusCode: code, Header: http.Header{}, Body: io.NopCloser(strings.NewReader("")), Request: r}, nil
	}
	if len(p.answers) > 0 {
		code := p.answers[0]
		p.answers = p.answers[1:]
		if code != 201 {
			return answer(code)
		}
	}
	d := p.devices[r.URL.String()]
	if d == nil {
		p.t.Errorf("something was sent to %s", r.URL)
		return answer(410)
	}
	if err := d.proves(r); err != nil {
		p.t.Errorf("who sends is not shown: %v", err)
		return answer(403)
	}
	text, err := d.open(body)
	if err != nil {
		p.t.Errorf("a phone cannot open it: %v", err)
		return answer(400)
	}
	var x Pushed
	if err := json.Unmarshal(text, &x); err != nil {
		p.t.Error(err)
	}
	d.got, d.head = append(d.got, x), r.Header
	return answer(201)
}

func (d *aPhone) proves(r *http.Request) error {
	said, ok := strings.CutPrefix(r.Header.Get("Authorization"), "vapid t=")
	jwt, public, _ := strings.Cut(said, ", k=")
	if !ok || public != d.server {
		return fmt.Errorf("another key than its address was made with")
	}
	parts := strings.Split(jwt, ".")
	raw, sig := must(unbase64(public)), must(unbase64(parts[2]))
	key := must(ecdsa.ParseUncompressedPublicKey(elliptic.P256(), raw))
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if !ecdsa.Verify(key, sum[:], new(big.Int).SetBytes(sig[:32]), new(big.Int).SetBytes(sig[32:])) {
		return fmt.Errorf("the signature is wrong")
	}
	var claims struct {
		Aud, Sub string
		Exp      int64
	}
	if err := json.Unmarshal(must(unbase64(parts[1])), &claims); err != nil {
		return err
	}
	if left := time.Until(time.Unix(claims.Exp, 0)); claims.Aud != "https://"+r.URL.Host || !strings.HasPrefix(claims.Sub, "https://") || left <= 0 || left > 24*time.Hour {
		return fmt.Errorf("it says %+v", claims)
	}
	return nil
}

func (d *aPhone) open(body []byte) ([]byte, error) {
	salt, size, n := body[:16], binary.BigEndian.Uint32(body[16:20]), int(body[20])
	theirs, sealed := body[21:21+n], body[21+n:]
	if len(sealed) > int(size) || len(body) > 4096 {
		return nil, fmt.Errorf("%d bytes are too many", len(body))
	}
	shared := must(d.key.ECDH(must(ecdh.P256().NewPublicKey(theirs))))
	ikm := must(hkdf.Key(sha256.New, shared, d.secret, "WebPush: info\x00"+string(d.key.PublicKey().Bytes())+string(theirs), 32))
	gcm := must(cipher.NewGCM(must(aes.NewCipher(must(hkdf.Key(sha256.New, ikm, salt, "Content-Encoding: aes128gcm\x00", 16))))))
	out, err := gcm.Open(nil, must(hkdf.Key(sha256.New, ikm, salt, "Content-Encoding: nonce\x00", 12)), sealed, nil)
	if err != nil {
		return nil, err
	}
	return out[:len(out)-1], nil
}

func (p *phonesOf) got(name string) []Pushed {
	p.mu.Lock()
	defer p.mu.Unlock()
	return slices.Clone(p.devices[enc64+name].got)
}

func (p *phonesOf) titles(name string) (out []string) {
	for _, x := range p.got(name) {
		out = append(out, x.Title)
	}
	return out
}

// ringer is a notifier whose one device rings, and the service it sends through.
func ringer(t *testing.T, store *Store) (*Notifier, *phonesOf) {
	t.Helper()
	n, p := newNotifier(store, "https://ci.example.com"), &phonesOf{t: t}
	n.client.Transport, n.pause = p, time.Millisecond
	s := p.phone("iphone", must(n.pushPublic()))
	if err := store.ChangeAccess(func(a *Access) error {
		a.Browsers = append(a.Browsers, Browser{ID: "one", Name: "Home Screen on iPhone", Until: time.Now().Add(time.Hour), Push: &s})
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	return n, p
}

func rules(t *testing.T, store *Store, change func(*Notify)) {
	t.Helper()
	if err := store.Change(func(v *Settings) error { change(&v.Notify); return nil }); err != nil {
		t.Fatal(err)
	}
}

// RFC 8291, section 5: the same keys and salt give the same bytes.
func TestWhatIsSentIsSealedAsTheStandardHasIt(t *testing.T) {
	s := Subscription{Keys: PushKeys{P256dh: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", Auth: "BTBZMqHH6r4Tts7J_aSIgg"}} // gitleaks:allow (the example of RFC 8291)
	ours := must(ecdh.P256().NewPrivateKey(must(unbase64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))))                                                               // gitleaks:allow (the example of RFC 8291)
	got := must(s.sealWith([]byte("When I grow up, I want to be a watermelon"), ours, must(unbase64("DGv6ra1nlYgDCS1FRnbzlw"))))
	want := "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
	if s := base64.RawURLEncoding.EncodeToString(got); s != want {
		t.Errorf("it is\n%s, not\n%s", s, want)
	}
}

func TestOnlyThePushServicesOfBrowserMakersAreCalled(t *testing.T) {
	p := &phonesOf{t: t}
	good := p.phone("x", "")
	for _, at := range []string{enc64 + "x", "https://fcm.googleapis.com/fcm/send/x", "https://jmt17.google.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x", "https://db5p.notify.windows.com/w/?token=x"} {
		s := good
		s.Endpoint = at
		if err := s.check(); err != nil {
			t.Errorf("%s: %v", at, err)
		}
	}
	for _, at := range []string{"", "http://web.push.apple.com/x", "https://push.apple.com.evil.example.com/x", "https://evilpush.apple.com/x", "https://example.com/", "https://web.push.apple.com:8443/x", "https://me@web.push.apple.com/x", "https://127.0.0.1/x", "https://web.push.apple.com/" + strings.Repeat("x", 2000)} {
		s := good
		s.Endpoint = at
		if s.check() == nil {
			t.Errorf("%.60s was taken", at)
		}
	}
	for _, k := range []PushKeys{{}, {P256dh: good.Keys.P256dh}, {Auth: good.Keys.Auth}, {P256dh: good.Keys.Auth, Auth: good.Keys.Auth}} {
		if (Subscription{Endpoint: enc64 + "x", Keys: k}).check() == nil {
			t.Errorf("%+v was taken", k)
		}
	}
}

func TestAServiceThatRefusesIsAskedAgainAndAnAddressThatIsGoneIsForgotten(t *testing.T) {
	x := Notice{Kind: "needs", Mood: "bad", Title: "atlas: main is red", Text: "x", Link: "/runs/alex/atlas/7", Thing: "main alex/atlas"}
	for name, c := range map[string]struct {
		answers  []int
		asked    int
		came, on bool
	}{
		"taken":            {nil, 1, true, true},
		"busy at first":    {[]int{429, 500, 503}, 4, true, true},
		"busy all along":   {[]int{500, 500, 500, 500}, 4, false, true},
		"gone":             {[]int{410}, 1, false, false},
		"not there":        {[]int{404}, 1, false, false},
		"refused for good": {[]int{403}, 1, false, true},
	} {
		t.Run(name, func(t *testing.T) {
			store := must(openStore(t.TempDir()))
			n, p := ringer(t, store)
			p.answers = c.answers
			n.send(x)
			n.sends.Wait()
			b := must(store.Access()).Browsers[0]
			if got := len(p.got("iphone")) == 1; p.asked != c.asked || got != c.came || (b.Push != nil) != c.on || b.PushGone == c.on {
				t.Errorf("asked %d times, came %v, and then it is %+v", p.asked, got, b)
			}
		})
	}
}

func TestAPhoneIsToldWhatItNeeds(t *testing.T) {
	store := must(openStore(t.TempDir()))
	n, p := ringer(t, store)
	n.waits = func() int { return 3 }
	n.send(Notice{Kind: "needs", Mood: "bad", Title: "atlas: main is red", Text: strings.Repeat("✗ unit: a test with a long name\n", 300), Link: "/runs/alex/atlas/7", URL: "https://github.com/x", Thing: "main alex/atlas"})
	n.sends.Wait()
	h := p.devices[enc64+"iphone"].head
	first := h.Get("Topic")
	if h.Get("TTL") != "43200" || h.Get("Urgency") != "high" || len(first) != 24 {
		t.Errorf("the service is told %v", h)
	}
	n.send(Notice{Kind: "needs", Mood: "good", Title: "atlas: main is green again", Text: "x", Link: "/runs/alex/atlas/8", Thing: "main alex/atlas"})
	n.sends.Wait()
	h = p.devices[enc64+"iphone"].head
	if h.Get("Urgency") != "normal" || h.Get("Topic") != first {
		t.Errorf("and then %v", h)
	}
	got := p.got("iphone")
	if red, green := got[0], got[1]; red.Title != "❌ atlas: main is red" || red.Silent || red.Badge != 3 || !strings.HasSuffix(red.Text, "…") || red.Tag != green.Tag || !green.Silent {
		t.Errorf("the phone has %+v", got)
	}
}

func TestADeviceRingsUntilItIsTurnedOffOrSignedOut(t *testing.T) {
	w := signedIn(t)
	p := &phonesOf{t: t}
	w.s.notify.client.Transport, w.s.notify.pause = p, time.Millisecond
	other := w.another()
	other.must(200, "POST", "session", PasscodeIn{"482615"}, "true")
	stranger := w.another()
	stranger.must(401, "GET", "push", nil, "signed_out")
	stranger.must(401, "PUT", "push", p.phone("nobody", ""), "signed_out")

	stands := func(who *world, on, gone bool, others int) Ringing {
		t.Helper()
		var r Ringing
		_, text := who.ask("GET", "push", nil, &r)
		if r.On != on || r.Gone != gone || len(r.Devices) != others {
			t.Errorf("it stands at %s", text)
		}
		if strings.Contains(text, "push.apple.com") || strings.Contains(text, "auth") {
			t.Errorf("an address is told: %s", text)
		}
		return r
	}
	key := stands(w, false, false, 0).Key
	w.must(409, "POST", "push/test", nil, "are off on this device")
	w.must(400, "PUT", "push", Subscription{Endpoint: "https://example.com/"}, "none of the push services")
	w.must(200, "PUT", "push", p.phone("mac", key), `"on":true`)
	other.must(200, "PUT", "push", p.phone("iphone", key), `"on":true`)
	stands(w, true, false, 1)
	if text := must(w.s.store.read("audit.jsonl")); strings.Contains(string(text), "push.apple.com") {
		t.Error("the log has an address")
	}

	w.must(200, "POST", "push/test", nil, "true")
	if a, b := p.titles("mac"), p.titles("iphone"); len(a) != 1 || a[0] != "✅ standards reaches this device" || len(b) != 0 {
		t.Errorf("the test came to %q and %q", a, b)
	}
	p.answers = []int{503, 503, 503, 503}
	w.must(502, "POST", "push/test", nil, "It was not sent: the push service answered 503.")

	// The browser changed its address by itself.
	w.must(200, "PUT", "push", p.phone("mac2", key), `"on":true`)
	red := func(id int64) {
		w.s.notify.main(Run{Repo: "alex/lantern", ID: id, State: "failed"}, "passed")
		w.s.notify.sends.Wait()
	}
	red(1)
	if len(p.titles("mac")) != 1 || len(p.titles("mac2")) != 1 || len(p.titles("iphone")) != 1 {
		t.Errorf("a red main came to %q, %q and %q", p.titles("mac"), p.titles("mac2"), p.titles("iphone"))
	}

	// The service no longer knows it.
	p.answers = []int{410}
	w.must(409, "POST", "push/test", nil, "no longer knows this device")
	stands(w, false, true, 1)
	w.must(200, "PUT", "push", p.phone("mac3", key), `"gone":false`)

	// Turned off from the other one, then signed out: neither rings.
	id := stands(other, true, false, 1).Devices[0].ID
	other.must(200, "DELETE", "push/"+id, nil, `"devices":[]`)
	other.must(404, "DELETE", "push/nothing", nil, "not_there")
	other.must(200, "DELETE", "session", nil, "true")
	red(2)
	if len(p.titles("mac3")) != 0 || len(p.titles("iphone")) != 1 {
		t.Error("a device that was turned off, or is signed out, rang")
	}

	// The same browser signs in again, with the address it has.
	again := p.phone("same", key)
	w.must(200, "PUT", "push", again, `"on":true`)
	other.must(200, "POST", "session", PasscodeIn{"482615"}, "true")
	other.must(200, "PUT", "push", again, `"devices":[]`)
	red(3)
	if got := p.titles("same"); !slices.Equal(got, []string{"⚠️ New sign-in", "❌ lantern: main is red"}) { // (it signed in while its address was still the other one's)
		t.Errorf("it rang with %q", got)
	}
	w.must(200, "DELETE", "push/this", nil, `"on":false`)
}

func TestTheKeyIsMadeOnceAndIsNobodysToRead(t *testing.T) {
	store := must(openStore(t.TempDir()))
	a, b := must(newNotifier(store, "").pushPublic()), must(newNotifier(store, "").pushPublic())
	if a != b || len(must(unbase64(a))) != 65 {
		t.Errorf("%s and %s", a, b)
	}
}

func TestSettingsFromTheTopicsTimeAreReadAndLoseItsAddress(t *testing.T) {
	dir := t.TempDir()
	store := must(openStore(dir))
	if err := store.write("settings.json", []byte(`{"notify":{"url":"https://push.example.com/topic","token":"FAKE-token","rules":{"needs":"batched","ci":"off","system":"instant"},"quiet":true,"from":"23:00","to":"07:00","zone":"America/New_York","minutes":20},"auto_patch":true}`)); err != nil {
		t.Fatal(err)
	}
	s := must(newServer(dir, "https://ci.example.com", "http://127.0.0.1:1", "", ""))
	v := must(s.store.Settings())
	if n := v.Notify; n.Rules["needs"] != "batched" || n.Rules["ci"] != "off" || !n.Quiet || n.From != "23:00" || n.Zone != "America/New_York" || n.Minute != 20 || !v.AutoPatch {
		t.Errorf("of the settings is left %+v", n)
	}
	if text := string(must(s.store.read("settings.json"))); strings.Contains(text, "FAKE-token") || strings.Contains(text, "push.example.com") {
		t.Errorf("what is not used any more is still there: %s", text)
	}
}

func TestQuietHoursAndCollectedOnes(t *testing.T) {
	store := must(openStore(t.TempDir()))
	n, p := ringer(t, store)
	now := time.Now().UTC()
	rules(t, store, func(v *Notify) {
		v.Rules = map[string]string{"needs": "instant", "ci": "batched", "system": "off", "iphone": "instant"}
		v.Quiet, v.Zone, v.From, v.To = true, "UTC", now.Add(-time.Hour).Format("15:04"), now.Add(time.Hour).Format("15:04")
	})
	n.main(Run{Repo: "alex/atlas", ID: 1, State: "failed"}, "passed")
	n.run(Run{Repo: "alex/atlas", ID: 2, Mode: "nightly", State: "failed"})
	n.run(Run{Repo: "alex/atlas", ID: 3, Mode: "pr", Pull: 7, State: "standards"})
	n.flush(now.Add(30 * time.Minute))
	n.sends.Wait()
	if got := p.titles("iphone"); len(got) != 0 {
		t.Fatalf("it rang at night: %q", got)
	}
	// (the dashboard is deployed anew at night)
	later, _ := newNotifier(store, ""), 0
	later.client.Transport = p
	later.flush(now.Add(2 * time.Hour))
	later.sends.Wait()
	got := p.got("iphone")
	if len(got) != 1 || got[0].Title != "❌ 2 things from CI" || got[0].Text != "❌ atlas: main is red\n❌ atlas: the night failed" || got[0].Link != "/" {
		t.Errorf("in the morning came %+v", got)
	}
}

func TestTheReconcilerIsToldOfOnceWhenItBreaksAndOnceWhenItWorks(t *testing.T) {
	w := signedIn(t)
	w.s.watch.standard = "alex/standards"
	last := func() []Notice {
		out := []Notice{}
		for _, x := range w.s.store.notices() {
			if x.What == "reconciler" {
				out = append(out, x)
			}
		}
		return out
	}
	id := int64(70000)
	ran := func(conclusion, event, who string) {
		id++
		w.fake.Reconciled("alex/standards", id, conclusion, event, who, "harbor: ruleset", "403 Resource not accessible\nmore of it")
		w.s.watch.lookAtReconciler(context.Background())
		w.s.watch.lookAtReconciler(context.Background())
	}
	ran("success", "schedule", "User")
	ran("failure", "workflow_dispatch", "User") // somebody started it, and sees it
	if got := last(); len(got) != 0 {
		t.Fatalf("told of nothing: %+v", got)
	}
	ran("failure", "schedule", "User")
	ran("failure", "workflow_dispatch", "Bot")
	got := last()
	if len(got) != 1 || got[0].Title != "The reconciler failed" || got[0].Kind != "system" || got[0].Text != "At harbor: ruleset: 403 Resource not accessible" || got[0].Go == nil || !strings.HasSuffix(got[0].Go.URL, "/runs/70003") {
		t.Fatalf("broken, it says %+v", got)
	}
	ran("success", "schedule", "User")
	ran("success", "schedule", "User")
	if got = last(); len(got) != 2 || got[1].Title != "The reconciler works again" || got[1].Mood != "good" || got[1].Thing != got[0].Thing {
		t.Errorf("mended, it says %+v", got)
	}
	ran("failure", "schedule", "User")
	if len(last()) != 3 {
		t.Error("it broke once more, and nobody is told")
	}
}

func TestGitHubThatCannotBeReadIsToldOfOnce(t *testing.T) {
	w := signedIn(t)
	now := time.Now()
	w.s.started = now.Add(-time.Hour)
	at := func(ago time.Duration) {
		w.s.watch.state.mu.Lock()
		w.s.watch.state.Synced = now.Add(-ago)
		w.s.watch.state.mu.Unlock()
		w.s.unread(now)
		w.s.unread(now)
	}
	said := func() (out []string) {
		for _, x := range w.s.store.notices() {
			if x.What == "github" {
				out = append(out, x.Mood+" "+x.Title)
			}
		}
		return out
	}
	at(5 * time.Minute)
	at(20 * time.Minute)
	at(0)
	if got := said(); !slices.Equal(got, []string{"caution GitHub cannot be read", "good GitHub is read again"}) {
		t.Errorf("it says %q", got)
	}
}
