package main

import (
	"bytes"
	"context"
	"crypto/ecdh"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// closedApp is an app that standards signed, on an iPhone: what it asks its dashboard for, and what its notification service
// opens.
type closedApp struct {
	w                      *world
	id, key, device, model string
	version                string
	build                  int
	topic                  string
	phone                  *aPhone
}

// harborOn is the app that everything here is about, on the owner's own iPhone.
func (w *world) harborOn(device string) *closedApp {
	w.t.Helper()
	w.signsFor("harbor", "1.4.0", 10, "phone-1")
	return &closedApp{w: w, id: "harbor", key: "FAKE-key-of-harbor1.4.0-long", device: device, model: "iPhone19,2", version: "1.4.0", build: 10, topic: "com.example.harbor", phone: newPhone()}
}

func newPhone() *aPhone {
	secret := make([]byte, 16)
	_, _ = rand.Read(secret)
	return &aPhone{key: must(ecdh.P256().GenerateKey(rand.Reader)), secret: secret}
}

func (a *closedApp) keys() M {
	return M{"p256dh": base64.RawURLEncoding.EncodeToString(a.phone.key.PublicKey().Bytes()), "auth": base64.RawURLEncoding.EncodeToString(a.phone.secret)}
}

func (a *closedApp) joins(sender string, more M) (int, M) {
	a.w.t.Helper()
	in := M{"phone": a.device, "model": a.model, "build": a.build, "version": a.version, "kind": "device", "token": phoneA, "topic": a.topic, "sender": sender, "endpoint": nil}
	for k, v := range more {
		in[k] = v
	}
	res, said := a.w.plain("POST", "/hooks/apps/u/"+a.id+"/push", M{"Authorization": "Bearer " + a.key}, string(must(json.Marshal(in))))
	out := M{}
	_ = json.Unmarshal([]byte(said), &out)
	return res.StatusCode, out
}

func (a *closedApp) address(sender string, more M) string {
	a.w.t.Helper()
	code, out := a.joins(sender, more)
	at, _ := out["endpoint"].(string)
	if code != 200 || !isRelay(at) || !strings.HasPrefix(at, a.w.s.address) {
		a.w.t.Fatalf("%d %v", code, out)
	}
	return at
}

// opens is what the notification service makes of a push.
func (a *closedApp) opens(g atApple) (out M) {
	a.w.t.Helper()
	text, err := a.phone.open(must(unbase64(g.body.Sealed)))
	if err != nil {
		a.w.t.Fatalf("the phone cannot open it: %v", err)
	}
	_ = json.Unmarshal(text, &out)
	return out
}

// anotherServer is somebody else's, with a key of its own.
func anotherServer(t *testing.T) (*Notifier, string) {
	n := newNotifier(must(openStore(t.TempDir())), "https://harbor.example.net")
	return n, must(n.pushPublic())
}

// sends is what a server asks the relay, over its real address.
func (w *world) sends(n *Notifier, endpoint, body string, head M) (int, http.Header) {
	w.t.Helper()
	all := M{"Authorization": must(n.proof(endpoint, time.Now())), "Content-Encoding": "aes128gcm", "TTL": 60, "Urgency": "high"}
	for k, v := range head {
		all[k] = v
	}
	for k, v := range all {
		if v == nil {
			delete(all, k)
		}
	}
	res, _ := w.plain("POST", endpoint, all, body)
	return res.StatusCode, res.Header
}

func sealedFor(a *closedApp, text string) string {
	return string(must(Subscription{Keys: PushKeys{a.keys()["p256dh"].(string), a.keys()["auth"].(string)}}.seal([]byte(text))))
}

// From the app to its lock screen: another server than the dashboard, which has no key of Apple's and never sees one.
func TestAServerRingsAnAppThatIsClosed(t *testing.T) {
	w := signedIn(t)
	apple := withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	at := a.address(sender, nil)
	if code, _ := w.sends(server, at, sealedFor(a, `{"title":"Media is down","url":"/apps/media"}`), M{"Topic": "aaaa"}); code != 201 {
		t.Fatalf("it was answered %d", code)
	}
	g := apple.by(phoneA)[0]
	if said := a.opens(g); said["title"] != "Media is down" || said["url"] != "/apps/media" {
		t.Errorf("the phone reads %v", said)
	}
	if aps := g.body.Aps; aps.Alert.Title != "Harbor" || aps.Alert.Body != "Something new. Open the app to see it." || aps.Mutable != 1 || aps.Level != "time-sensitive" || aps.Sound == nil {
		t.Errorf("for whom cannot open it there is %+v", aps)
	}
	h := g.head
	if h.Get("Apns-Topic") != "com.example.harbor" || h.Get("Apns-Push-Type") != "alert" || h.Get("Apns-Priority") != "10" || h.Get("Apns-Collapse-Id") != "aaaa" {
		t.Errorf("Apple is told %v", h)
	}
	if until := must(json.Number(h.Get("Apns-Expiration")).Int64()) - time.Now().Unix(); until < 50 || until > 61 {
		t.Errorf("it is worth something for %d s", until)
	}
	// The longest that is taken fits into what Apple takes; a longer one is refused.
	if code, _ := w.sends(server, at, sealedFor(a, strings.Repeat("x", sayMost)), M{"Urgency": "low", "TTL": 0}); code != 201 {
		t.Errorf("%d for the longest", code)
	}
	long := apple.by(phoneA)[1]
	if long.size > 4096 || long.body.Aps.Level != "passive" || long.head.Get("Apns-Priority") != "5" || long.head.Get("Apns-Expiration") != "0" {
		t.Errorf("the longest came in %d bytes with %v", long.size, long.head)
	}

	// The app opens again with another token: its address stays, and the one before leads nowhere.
	if again := a.address(sender, M{"token": phoneB, "endpoint": at}); again != at {
		t.Error("its address changed")
	}
	w.sends(server, at, sealedFor(a, "{}"), nil)
	if len(apple.by(phoneB)) != 1 || len(apple.by(phoneA)) != 2 {
		t.Error("the new token was not taken")
	}
	// Apple says that it is gone: so does the relay, from then on without asking.
	apple.answers(phoneB, "410 Unregistered")
	for range 2 {
		if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 410 {
			t.Errorf("one that is gone was answered %d", code)
		}
	}
	if len(apple.by(phoneB)) != 2 {
		t.Error("Apple was asked for one it does not know")
	}
	// It gives an address back.
	at = a.address(sender, nil)
	w.plain("DELETE", "/hooks/apps/u/harbor/push", M{"Authorization": "Bearer " + a.key}, string(must(json.Marshal(M{"endpoint": at}))))
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 410 {
		t.Errorf("one that was given back was answered %d", code)
	}
	// It is all there after a restart, and nowhere is an address, or what was said.
	at = a.address(sender, nil)
	w.replaced()
	withApple(t, w.s.notify)
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 201 {
		t.Errorf("after a restart it was answered %d", code)
	}
	key := at[strings.LastIndex(at, "/")+1:]
	for _, name := range []string{relayFile, "audit.jsonl", appsFile} {
		if text, _ := w.s.store.read(name); strings.Contains(string(text), key) {
			t.Errorf("%s has an address", name)
		}
	}
}

func TestOnlyAnAppOfTheOwnersGetsAnAddress(t *testing.T) {
	w := signedIn(t)
	_, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	is := func(code int, why string, more M) {
		t.Helper()
		if got, out := a.joins(sender, more); got != code || out["why"] != why {
			t.Errorf("%v: %d %v, not %d %s", more, got, out, code, why)
		}
	}
	is(409, "off", nil) // (without a key of Apple's there is nothing to have)
	withApple(t, w.s.notify)
	for _, wrong := range []struct {
		why  string
		more M
	}{
		{"kind", M{"kind": "watch"}}, {"token", M{"token": "hello"}}, {"sender", M{"sender": ""}}, {"sender", M{"sender": base64.RawURLEncoding.EncodeToString(make([]byte, 65))}},
		{"phone", M{"phone": ""}}, {"topic", M{"topic": ""}}, {"topic", M{"topic": "com.example.lantern"}}, {"topic", M{"topic": "com.apple.mobilesafari"}},
	} {
		is(400, wrong.why, wrong.more)
	}
	is(409, "unknown", M{"phone": "vendor-2", "model": "iPhone14,1"}) // (none of that model is on the list)
	for _, key := range []string{"", "FAKE-another-key-than-that", "FAKE-key-of-lantern"} {
		b := *a
		b.key = key
		if code, _ := b.joins(sender, nil); code != 404 {
			t.Errorf("%q was answered %d", key, code)
		}
	}
}

func TestTheAddressesHaveAnEnd(t *testing.T) {
	w := signedIn(t)
	withApple(t, w.s.notify)
	_, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	token := func(n int) string {
		return strings.Repeat(string("0123456789abcdef"[n%16])+string("0123456789abcdef"[n/16]), 40)
	}
	count := func(kind string) (n int) {
		_ = w.s.relayed(func(r *relay) bool {
			for _, p := range r.all {
				if p.Kind == kind {
					n++
				}
			}
			return false
		})
		return n
	}
	for n := range 6 {
		a.address(sender, M{"token": token(n)})
	}
	a.address(sender, M{"token": token(5)}) // (the app forgot its address)
	for n := range 20 {
		a.address(sender, M{"kind": "activity", "token": token(n)})
	}
	if count("device") != 4 || count("activity") != 16 {
		t.Errorf("there are %d and %d", count("device"), count("activity"))
	}
	if code, _ := a.joins(sender, nil); code != 200 {
		t.Errorf("the 28th in a minute: %d", code)
	}
	for range 3 {
		a.joins(sender, nil)
	}
	if code, out := a.joins(sender, nil); code != 429 || out["why"] != "wait" {
		t.Errorf("too many in a minute: %d %v", code, out)
	}
	// What is over by its age goes; and all of them together have an end.
	w.s.tidyRelay(time.Now().Add(13 * time.Hour))
	if count("activity") != 0 || count("device") == 0 {
		t.Error("the activities of yesterday are still there")
	}
	_ = w.s.relayed(func(r *relay) bool {
		r.sent = map[string][]time.Time{}
		for len(r.all) < relayAll {
			r.all = append(r.all, relayPlace{Print: random(8), Kind: "device", App: "other", Seen: time.Now()})
		}
		return true
	})
	if code, _ := a.joins(sender, M{"kind": "activity"}); code != 429 {
		t.Errorf("one more than there may be: %d", code)
	}
	w.s.tidyRelay(time.Now().Add(61 * 24 * time.Hour))
	if count("device") != 0 {
		t.Error("what nobody opened for two months is still there")
	}
}

// Whoever finds an address can do nothing with it, and whoever has it can do little.
func TestTheRelayTakesNothingButWhatItIsFor(t *testing.T) {
	w := signedIn(t)
	apple := withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	other, _ := anotherServer(t)
	a := w.harborOn("vendor-1")
	at := a.address(sender, nil)
	text := sealedFor(a, "{}")
	mark := must(server.proof(at, time.Now()))
	jwt, _, _ := strings.Cut(strings.TrimPrefix(mark, "vapid t="), ",")
	for name, c := range map[string]struct {
		by   *Notifier
		at   string
		body string
		head M
		code int
	}{
		"nobody":                  {server, at, text, M{"Authorization": nil}, 401},
		"another server":          {other, at, text, nil, 403},
		"another's key":           {server, at, text, M{"Authorization": "vapid t=" + jwt + ", k=" + must(other.pushPublic())}, 403},
		"signed by another":       {server, at, text, M{"Authorization": must(other.proof(at, time.Now()))[:20] + "x, k=" + sender}, 401},
		"for another service":     {server, at, text, M{"Authorization": must(server.proof("https://web.push.apple.com/x", time.Now()))}, 401},
		"signed long ago":         {server, at, text, M{"Authorization": must(server.proof(at, time.Now().Add(-13*time.Hour)))}, 401},
		"good for days":           {server, at, text, M{"Authorization": must(server.proof(at, time.Now().Add(48*time.Hour)))}, 401},
		"an address nobody has":   {server, w.s.address + "/hooks/apps/push/" + random(32), text, nil, 410},
		"without a time":          {server, at, text, M{"TTL": nil}, 400},
		"an importance of no use": {server, at, text, M{"Urgency": "very high"}, 400},
		"a topic too long":        {server, at, text, M{"Topic": strings.Repeat("a", 33)}, 400},
		"not sealed":              {server, at, `{"title":"x"}`, M{"Content-Encoding": nil, "Content-Type": "application/json"}, 415},
		"too short":               {server, at, "x", nil, 400},
		"too long":                {server, at, strings.Repeat("x", sealedMost+1), nil, 413},
		"far too long":            {server, at, strings.Repeat("x", 1<<20), nil, 413},
	} {
		if code, _ := w.sends(c.by, c.at, c.body, c.head); code != c.code {
			t.Errorf("%s: %d, not %d", name, code, c.code)
		}
	}
	if n := len(apple.by(phoneA)); n != 0 {
		t.Errorf("%d of them reached Apple", n)
	}
	// 30 in a minute, and then the sender is told for how long to wait.
	last, head := 0, http.Header{}
	for n := 0; n < 40 && last != 429; n++ {
		last, head = w.sends(server, at, text, nil)
	}
	if n := len(apple.by(phoneA)); last != 429 || head.Get("Retry-After") == "" || n > 30 {
		t.Errorf("the last was answered %d, after %d", last, n)
	}
}

// What Apple does is said to the sender, who then knows whether to ask again; nothing is queued here.
func TestTheRelaySaysHowItWent(t *testing.T) {
	said := &strings.Builder{}
	var mu sync.Mutex
	was := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(locked{&mu, said}, nil)))
	defer slog.SetDefault(was)
	w := signedIn(t)
	apple := withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	at := a.address(sender, nil)
	for answers, code := range map[string]int{"500 x,500 x": 503, "hangs,hangs": 503, "403 InvalidProviderToken": 502, "500 x": 201} {
		apple.answers(phoneA, strings.Split(answers, ",")...)
		got, head := w.sends(server, at, sealedFor(a, `{"title":"FAKE-words"}`), nil)
		if got != code || (code == 503) != (head.Get("Retry-After") != "") {
			t.Errorf("%s: %d %v", answers, got, head)
		}
	}
	// Those that hang take the places there are, and no more: the next one is told so at once.
	w.s.notify.apple.client.Timeout = 3 * time.Second
	_ = w.s.relayed(func(r *relay) bool { r.sent = map[string][]time.Time{}; return false })
	hang := make([]string, 2*relayAtOnce)
	for i := range hang {
		hang[i] = "hangs"
	}
	apple.answers(phoneA, hang...)
	was2 := len(apple.by(phoneA))
	var all sync.WaitGroup
	for range relayAtOnce {
		all.Go(func() { w.sends(server, at, sealedFor(a, "{}"), nil) })
	}
	w.eventually("all places are taken", func() bool { return len(apple.by(phoneA)) == was2+relayAtOnce })
	began := time.Now()
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 503 || time.Since(began) > time.Second {
		t.Errorf("one too many: %d after %s", code, time.Since(began))
	}
	all.Wait()
	w.s.notify.apple.takes(nil)
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 503 {
		t.Errorf("without a key: %d", code)
	}
	mu.Lock()
	defer mu.Unlock()
	if text := said.String(); !strings.Contains(text, "InvalidProviderToken") || strings.Contains(text, "FAKE-words") || strings.Contains(text, phoneA) || strings.Contains(text, at[len(at)-20:]) {
		t.Errorf("the log says %s", text)
	}
}

type locked struct {
	mu *sync.Mutex
	to io.Writer
}

func (l locked) Write(p []byte) (int, error) { l.mu.Lock(); defer l.mu.Unlock(); return l.to.Write(p) }

// Somebody the app is shared with has a server of their own; the address ends with the sharing.
func TestAnAppThatIsSharedNoMoreIsReachedNoMore(t *testing.T) {
	w := signedIn(t)
	apple := withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	p := w.shared("Sam", "harbor")
	sam := w.guest(p.Link)
	sam.adds(samsPhone, "iPhone18,3")
	w.signsFor("harbor", "1.4.0", 10, "phone-1", w.phoneOf("Sam"))
	w.told(M{"phones": []M{{"id": w.phoneOf("Sam"), "state": "ready"}}})
	sam.takes("harbor")
	a := &closedApp{w: w, id: "harbor", key: "FAKE-key-of-harbor1.4.0-long", device: "sams-device", model: "iPhone18,3", version: "1.4.0", build: 10, topic: "com.example.harbor", phone: newPhone()}
	at := a.address(sender, nil)
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 201 {
		t.Fatalf("Sam's server was answered %d", code)
	}
	w.must(200, "DELETE", "people/"+p.ID, nil, "")
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 410 || len(apple.by(phoneA)) != 1 {
		t.Errorf("after the sharing ended it was answered %d", code)
	}
	if code, out := a.joins(sender, nil); code != 403 && code != 409 {
		t.Errorf("and gets another one: %d %v", code, out)
	}
}

// What stands on a lock screen cannot be sealed. It is looked at, and goes on as it came.
func TestAnActivityGoesThroughTheRelay(t *testing.T) {
	w := signedIn(t)
	apple := withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	starts := a.address(sender, M{"kind": "activity_start"})
	at := a.address(sender, M{"kind": "activity", "token": phoneC})
	plain := M{"Content-Encoding": nil, "Content-Type": "application/json", "Urgency": "normal"}
	for _, c := range []struct {
		at, body string
		code     int
	}{
		{starts, `{"aps":{"event":"start","attributes-type":"HarborActivityAttributes"}}`, 201}, {starts, `{"aps":{"event":"update"}}`, 400}, {at, `{"aps":{"event":"start"}}`, 400},
		{at, `{"aps":{"event":"update"},"more":1}`, 400}, {at, `{"aps":{"event":"watch"}}`, 400}, {at, `{}`, 400}, {at, `no`, 400},
		{at, `{"aps":{"event":"update","content-state":{"title":"` + strings.Repeat("x", 4096) + `"}}}`, 413},
		{at, `{"aps":{"event":"update","content-state":{"done":0.5}}}`, 201}, {at, `{"aps":{"event":"end"}}`, 201}, {at, `{"aps":{"event":"update"}}`, 410},
	} {
		if code, _ := w.sends(server, c.at, c.body, plain); code != c.code {
			t.Errorf("%.80s: %d, not %d", c.body, code, c.code)
		}
	}
	got := apple.by(phoneC)
	if len(got) != 2 || string(got[0].body.Aps.ContentIs) != `{"done":0.5}` || got[0].head.Get("Apns-Topic") != "com.example.harbor.push-type.liveactivity" || got[0].head.Get("Apns-Push-Type") != "liveactivity" || got[0].head.Get("Apns-Priority") != "5" {
		t.Errorf("Apple got %+v", got)
	}
}

// The key comes from the one place with Apple's keys, and from nobody else.
func TestTheKeyComesFromTheSigner(t *testing.T) {
	w := signedIn(t)
	key := M{"id": "ABC123DEFG", "team": "TEAM123456", "key": p8(must(ecdsa.GenerateKey(elliptic.P256(), rand.Reader)))}
	in := string(must(json.Marshal(key)))
	w.brings("push-key", w.appWord(nil), nil, []byte(in), 403)
	w.brings("push-key", w.signer(), nil, []byte(`{"id":"ABC123DEFG","team":"TEAM123456","key":"no"}`), 409)
	has := func(id string) {
		t.Helper()
		if said := w.brings("work", w.signer(), nil, nil, 200); !strings.Contains(said, `"push":"`+id+`"`) || strings.Contains(said, "PRIVATE") {
			t.Errorf("not %q in %.200s", id, said)
		}
	}
	has("")
	w.brings("push-key", w.signer(), nil, []byte(in), 200)
	has("ABC123DEFG")
	w.replaced()
	has("ABC123DEFG")
	w.brings("push-key", w.signer(), nil, []byte(`{}`), 200)
	has("")
	// One of the server's own settings is not changed from there.
	t.Setenv("APPLE_PUSH_KEY", key["key"].(string))
	t.Setenv("APPLE_PUSH_KEY_ID", "ABC123DEFG")
	t.Setenv("APPLE_TEAM_ID", "TEAM123456")
	w.replaced()
	has("own")
	w.brings("push-key", w.signer(), nil, []byte(`{}`), 409)
	has("own")
}

// ---- the dashboard's own app ----------------------------------------------------------------------

func (a *closedApp) registers(app *app, kind string, token string, more M) string {
	a.w.t.Helper()
	at := a.address(must(a.w.s.notify.pushPublic()), M{"kind": kind, "token": token})
	in := M{"kind": kind, "endpoint": at}
	if kind == "device" {
		in["keys"] = a.keys()
	}
	for k, v := range more {
		in[k] = v
	}
	app.gets(200, "POST", "push/app", in, "true")
	return at
}

func TestAnIPhoneAppRegistersAndGoesWithItsToken(t *testing.T) {
	w := signedIn(t)
	withApple(t, w.s.notify)
	a, b, phone := w.letIn(), w.letIn(), w.harborOn("vendor-1")
	a.gets(200, "GET", "instance", nil, `"push_key":"`+must(w.s.notify.pushPublic())+`"`)
	at := phone.registers(a, "device", phoneA, M{"wants": []string{"needs"}, "colour": 7})
	phone.registers(a, "activity", phoneB, M{"about": "run:alex/atlas/1"})
	got := w.s.store.appPlaces("device")
	if len(got) != 1 || !got[0].wants("needs") || got[0].wants("ci") || len(w.s.store.appPlaces("activity")) != 1 {
		t.Errorf("there is %+v", got)
	}
	one := func(more M) M {
		in := M{"endpoint": at, "keys": phone.keys()}
		for k, v := range more {
			in[k] = v
		}
		return in
	}
	key := "/hooks/apps/push/" + random(32)
	for _, wrong := range []M{
		{"endpoint": "https://web.push.apple.com/x"}, {"endpoint": "http://ci.example.com" + key}, {"endpoint": "https://ci.example.com:8443" + key}, {"endpoint": "https://me@ci.example.com" + key},
		{"endpoint": "https://127.0.0.1" + key}, {"endpoint": "https://2130706433" + key}, {"endpoint": "https://localhost" + key}, {"endpoint": "https://ci.example.com" + key + "/x"}, {"endpoint": "https://ci.example.com/x" + key},
		{"keys": nil}, {"keys": M{"p256dh": "x", "auth": "x"}}, {"kind": "watch"}, {"wants": "needs"}, {"wants": make([]string, 51)}, {"about": "run:x"}, {"kind": "activity"},
	} {
		a.gets(400, "POST", "push/app", one(wrong), "bad_request")
	}
	w.must(403, "POST", "push/app", one(nil), "app_only")
	w.must(403, "DELETE", "push/app", M{"endpoint": at}, "app_only")
	w.must(403, "POST", "push/app/test", nil, "app_only")
	w.another().must(401, "POST", "push/app", one(nil), "signed_out")

	b.gets(200, "DELETE", "push/app", M{"endpoint": at}, "true")
	if len(w.s.store.appPlaces("device")) != 1 {
		t.Error("another app took it away")
	}
	// The oldest of its own go, and nothing of another's.
	b.gets(200, "POST", "push/app", M{"endpoint": "https://ci.example.com/hooks/apps/push/" + random(32), "keys": phone.keys()}, "true")
	for range 6 {
		a.gets(200, "POST", "push/app", M{"endpoint": "https://ci.example.com/hooks/apps/push/" + random(32), "keys": phone.keys()}, "true")
	}
	if got = w.s.store.appPlaces("device"); len(got) != 5 {
		t.Errorf("there are %d", len(got))
	}
	w.must(200, "DELETE", "tokens/"+a.id, nil, "")
	if text := string(must(w.s.store.read(placesFile))); strings.Contains(text, a.id) || !strings.Contains(text, b.id) {
		t.Errorf("after the token was stopped there is %s", text)
	}
	if log := string(must(w.s.store.read("audit.jsonl"))); strings.Contains(log, "hooks/apps/push") || !strings.Contains(log, "turn notifications on") {
		t.Errorf("the log says %s", log)
	}
}

// What rings a browser rings an iPhone: the same words, by the same rules, of what it wants.
func TestAnIPhoneAppIsToldWhatABrowserIsTold(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	apple := withApple(t, n)
	n.waits = func() int { return 3 }
	a, phone := w.letIn(), w.harborOn("vendor-1")
	phone.registers(a, "device", phoneA, nil)
	phone.registers(a, "device", phoneB, M{"wants": []string{"ci"}})
	rules(t, w.s.store, func(v *Notify) { v.Rules = map[string]string{"needs": "instant", "ci": "batched", "system": "off"} })

	red := Run{Repo: "alex/lantern", ID: 7, State: "failed", Title: strings.Repeat("<long> & ", 900), URL: "https://github.com/x"}
	n.main(red, "passed") // (no browser rings: the iPhone alone is reason enough)
	n.sends.Wait()
	if len(apple.by(phoneA)) != 1 || len(apple.by(phoneB)) != 0 {
		t.Fatalf("a red main came %d and %d times", len(apple.by(phoneA)), len(apple.by(phoneB)))
	}
	g := apple.by(phoneA)[0]
	says := phone.opens(g)
	body, _ := says["body"].(string)
	delete(says, "body")
	if text := string(must(json.Marshal(says))); text != `{"about":"main alex/lantern","badge":3,"category":"main","kind":"needs","level":"time-sensitive","mood":"bad","repo":"alex/lantern","run":7,"thread":"alex/lantern","title":"❌ lantern: main is red","url":"/runs/alex/lantern/7","what":"main"}` || !strings.HasSuffix(body, "…") || g.size > 4096 || g.size < 2500 {
		t.Errorf("it says %s in %d bytes", text, g.size)
	}
	if g.body.Aps.Level != "time-sensitive" || g.head.Get("Apns-Expiration") < itoa(time.Now().Add(11*time.Hour).Unix()) {
		t.Errorf("Apple is told %v", g.head)
	}
	n.main(Run{Repo: "alex/lantern", ID: 8, State: "passed", Title: "x"}, "failed")
	n.sends.Wait()
	green := apple.by(phoneA)[1]
	if says := phone.opens(green); says["silent"] != true || says["level"] != "active" || green.body.Aps.Level != "active" || green.head.Get("Apns-Collapse-Id") != g.head.Get("Apns-Collapse-Id") {
		t.Errorf("good news is %+v with %v", says, green.head)
	}

	// Collected ones come as one, of what each wants; what is off does not come.
	n.run(Run{Repo: "alex/atlas", ID: 2, Mode: "nightly", State: "failed"})
	n.run(Run{Repo: "alex/atlas", ID: 3, Mode: "pr", Pull: 7, State: "failed"})
	n.run(Run{Repo: "alex/atlas", ID: 4, Mode: "pr", Pull: 9, State: "standards"})
	n.flush(time.Now().Add(time.Hour))
	n.sends.Wait()
	all := apple.by(phoneB)
	if len(all) != 1 {
		t.Fatalf("collected came %d times", len(all))
	}
	if says := phone.opens(all[0]); says["title"] != "❌ 2 things from CI" || says["url"] != "/" || says["about"] != "collected" || says["category"] != "collected" || says["thread"] != "ci" {
		t.Errorf("collected came %+v", says)
	}
	// The test is the web's, whatever it wants, and not twice at once.
	a.gets(200, "POST", "push/app/test", nil, `{"sent":2,"failed":0,"removed":0,"error":null}`)
	last := apple.by(phoneB)
	if says := phone.opens(last[len(last)-1]); says["kind"] != "test" || says["title"] != "✅ "+theTest.Title {
		t.Errorf("the test is %+v", says)
	}
	if status, head, text := a.send("POST", "push/app/test", nil, "", nil); status != 429 || head.Get("Retry-After") != "5" || !strings.Contains(text, `"wait"`) {
		t.Errorf("a second at once: %d %s", status, text)
	}
	// One that is gone is forgotten here, too.
	apple.answers(phoneB, "410 Unregistered")
	n.run(Run{Repo: "alex/atlas", ID: 5, Mode: "nightly", State: "failed"})
	n.flush(time.Now().Add(2 * time.Hour))
	n.sends.Wait()
	if got := w.s.store.appPlaces("device"); len(got) != 1 {
		t.Errorf("there are still %d", len(got))
	}

	// Its token is stopped: nothing comes any more, whatever a program from before wrote meanwhile.
	kept := must(w.s.store.read(placesFile))
	w.must(200, "DELETE", "tokens/"+a.id, nil, "")
	if err := w.s.store.write(placesFile, kept); err != nil {
		t.Fatal(err)
	}
	was := len(apple.by(phoneA))
	n.main(Run{Repo: "alex/lantern", ID: 9, State: "failed"}, "passed")
	n.sends.Wait()
	if len(apple.by(phoneA)) != was {
		t.Error("an app whose token was stopped rang")
	}
}

// somebodysRelay stands in for the dashboard of somebody who shared the app: over the network, at a name of its own.
func somebodysRelay(t *testing.T, n *Notifier, answers http.HandlerFunc) {
	t.Helper()
	server := httptest.NewTLSServer(answers)
	t.Cleanup(server.Close)
	way := n.apps.client.Transport.(*http.Transport)
	way.TLSClientConfig = server.Client().Transport.(*http.Transport).TLSClientConfig.Clone()
	way.TLSClientConfig.ServerName = "example.com"
	way.DialContext = func(ctx context.Context, network, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, network, server.Listener.Addr().String())
	}
	t.Cleanup(way.CloseIdleConnections)
}

// One relay that hangs or drips holds up no other, no browser, and nobody for longer than its time.
func TestARelayThatHangsHoldsUpNoOther(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	apple := withApple(t, n)
	n.apps.client.Timeout = 700 * time.Millisecond
	asked := make(chan string, 100)
	somebodysRelay(t, n, func(w http.ResponseWriter, r *http.Request) {
		asked <- r.Header.Get("TTL")
		for r.Context().Err() == nil { // a header now and then, and never an answer
			w.Header().Set("X-Drip", "x")
			w.WriteHeader(http.StatusEarlyHints)
			time.Sleep(50 * time.Millisecond)
		}
	})
	a, phone := w.letIn(), w.harborOn("vendor-1")
	a.gets(200, "POST", "push/app", M{"endpoint": "https://their.example.org/hooks/apps/push/" + random(32), "keys": phone.keys()}, "true")
	phone.registers(a, "device", phoneA, nil)
	began := time.Now()
	n.main(Run{Repo: "alex/lantern", ID: 1, State: "failed"}, "passed")
	if took := time.Since(began); took > 200*time.Millisecond {
		t.Errorf("whoever caused it waited %s", took)
	}
	w.eventually("the other one rings", func() bool { return len(apple.by(phoneA)) == 1 })
	if took := time.Since(began); took > 600*time.Millisecond {
		t.Errorf("the other one waited %s", took)
	}
	n.sends.Wait()
	if len(asked) != pushTries || time.Since(began) > 10*time.Second {
		t.Errorf("it was asked %d times in %s", len(asked), time.Since(began))
	}
}

// behindAProxy is somebody's relay that answers what it is told to, as itself or as the proxy before it.
func behindAProxy(t *testing.T, n *Notifier) (asked *atomic.Int32, answers chan string) {
	n.pause = 10 * time.Millisecond
	asked, answers = new(atomic.Int32), make(chan string, 20)
	somebodysRelay(t, n, func(w http.ResponseWriter, r *http.Request) {
		asked.Add(1)
		_, _ = io.Copy(io.Discard, r.Body) // (a server notices that somebody left only once it read what they sent)
		code := "201 own"
		select {
		case code = <-answers:
		default:
		}
		if code == "hangs" {
			<-r.Context().Done()
			return
		}
		status, own, _ := strings.Cut(code, " ")
		if own != "" {
			w.Header().Set(itsOwn, "1")
		}
		w.WriteHeader(must(strconv.Atoi(status)))
	})
	return asked, answers
}

const theirRelay = "https://their.example.org/hooks/apps/push/"

// What a proxy says while a dashboard starts anew is not the relay's: nobody is forgotten, and nothing is final.
func TestAProxyForgetsNobody(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	asked, answers := behindAProxy(t, n)
	a, phone := w.letIn(), w.harborOn("vendor-1")
	register := func() {
		a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "keys": phone.keys()}, "true")
	}
	register()
	for i, c := range []struct {
		says         string
		asked, stays int
	}{{"404,410,502", 4, 1}, {"200", 2, 1}, {"502 own", 1, 1}, {"404 own", 1, 1}, {"503 own", 2, 1}, {"410 own", 1, 0}} {
		asked.Store(0)
		for _, says := range strings.Split(c.says, ",") {
			answers <- says
		}
		n.main(Run{Repo: "alex/lantern", ID: int64(i + 1), State: "failed"}, "passed")
		n.sends.Wait()
		if got, left := int(asked.Load()), len(w.s.store.appPlaces("device")); got != c.asked || left != c.stays {
			t.Errorf("%s: it was asked %d times, and %d are left", c.says, got, left)
		}
	}
}

// One that hangs has a few places at once, and another rings for everything. Nobody is asked again for an app that is out.
func TestAnAddressThatHangsTakesNoPlaceOfAnother(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	apple := withApple(t, n)
	n.apps.client.Timeout = 2 * time.Second
	_ = w.s.relayed(func(r *relay) bool { return false })
	asked, answers := behindAProxy(t, n)
	a, phone := w.letIn(), w.harborOn("vendor-1")
	a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "keys": phone.keys()}, "true")
	phone.registers(a, "device", phoneA, nil)
	for range 20 {
		answers <- "hangs"
	}
	for i := range 25 {
		n.main(Run{Repo: "alex/r" + itoa(int64(i)), ID: int64(i + 1), State: "failed"}, "passed")
		w.eventually("the other one rings", func() bool { return len(apple.by(phoneA)) == i+1 })
	}
	if got := asked.Load(); got != appAtOnce {
		t.Errorf("%d are on their way to the one that hangs", got)
	}
	w.must(200, "DELETE", "tokens/"+a.id, nil, "")
	n.sends.Wait()
	if got := asked.Load(); got != appAtOnce {
		t.Errorf("it was asked %d times after its token was stopped", got-appAtOnce)
	}
}

// "main is red" that stumbles does not come after "main is green".
func TestWhatIsLateGivesWayToWhatIsNewer(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	asked, answers := behindAProxy(t, n)
	n.pause = 300 * time.Millisecond
	a, phone := w.letIn(), w.harborOn("vendor-1")
	a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "keys": phone.keys()}, "true")
	answers <- "503 own"
	n.main(Run{Repo: "alex/lantern", ID: 1, State: "failed"}, "passed")
	w.eventually("the first one stumbles", func() bool { return asked.Load() == 1 })
	n.main(Run{Repo: "alex/lantern", ID: 2, State: "passed"}, "failed")
	n.sends.Wait()
	if got := asked.Load(); got != 2 {
		t.Errorf("it was asked %d times", got)
	}
}

// Where too many wait, none goes that another gave way to: neither would arrive.
func TestWhatTookAnothersPlaceIsNotDropped(t *testing.T) {
	for name, often := range map[string]int{"each of the others comes once": 1, "each comes twice": 2} {
		t.Run(name, func(t *testing.T) {
			w := signedIn(t)
			n := w.s.notify
			n.pause = time.Second
			var asked atomic.Int32
			var lock sync.Mutex
			arrived := map[string]int{}
			somebodysRelay(t, n, func(w http.ResponseWriter, r *http.Request) {
				_, _ = io.Copy(io.Discard, r.Body)
				w.Header().Set(itsOwn, "1")
				if asked.Add(1) <= appAtOnce {
					w.WriteHeader(503)
					return
				}
				lock.Lock()
				arrived[r.Header.Get("Topic")]++
				lock.Unlock()
				w.WriteHeader(201)
			})
			a, phone := w.letIn(), w.harborOn("vendor-1")
			a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "keys": phone.keys()}, "true")
			to := w.s.store.appPlaces("device")[0]
			send := func(about, says string) {
				n.behind(AppSend{to: to, about: about, p: AppPush{says: obj{"title": "x"}, topic: about + "-" + says, lasts: time.Minute}}, false)
			}
			for i := range appAtOnce {
				send("late"+itoa(int64(i)), "old")
			}
			w.eventually("they stumble", func() bool { return asked.Load() == appAtOnce })
			send("late0", "new")
			for i := range appWaits {
				for range often {
					send("other"+itoa(int64(i)), "new")
				}
			}
			n.sends.Wait()
			if arrived["late0-new"] != 1 || arrived["late0-old"] != 0 {
				t.Errorf("of the first thing came %d new and %d old", arrived["late0-new"], arrived["late0-old"])
			}
			if got := len(arrived); got != appAtOnce-1+appWaits {
				t.Errorf("%d things arrived: one is dropped, and no more", got)
			}
			if often == 2 && arrived["other0-new"] != 1 {
				t.Error("one that took another's place while both waited was dropped")
			}
		})
	}
}

// A preview, and another maker's app, call the same iPhone something else. And what does not arrive takes no place.
func TestAnAddressOutlivesAPreviewAndWhatDoesNotArrive(t *testing.T) {
	w := signedIn(t)
	withApple(t, w.s.notify)
	server, sender := anotherServer(t)
	a := w.harborOn("vendor-1")
	at := a.address(sender, nil)
	again := func(what string) {
		t.Helper()
		if code, head := w.sends(server, at, sealedFor(a, "{}"), nil); code != 201 || head.Get(itsOwn) == "" {
			t.Errorf("%s: %d %v", what, code, head)
		}
	}
	if err := w.s.shelves(func(h *shelf) error { h.names("vendor-of-a-preview", "phone-1"); return nil }); err != nil {
		t.Fatal(err)
	}
	again("a preview was opened")
	if err := w.s.shelves(func(h *shelf) error { h.names("vendor-1", "phone-1"); return nil }); err != nil {
		t.Fatal(err)
	}
	again("the app was opened after it")

	host := strings.TrimPrefix(w.web.URL, "http://")
	_, path, _ := strings.Cut(strings.TrimPrefix(at, "https://"), "/")
	for range relayAtOnce {
		c := must(net.Dial("tcp", host))
		t.Cleanup(func() { _ = c.Close() })
		_, _ = fmt.Fprintf(c, "POST /%s HTTP/1.1\r\nHost: x\r\nAuthorization: %s\r\nContent-Encoding: aes128gcm\r\nTTL: 60\r\nContent-Length: 200\r\n\r\nx", path, must(server.proof(at, time.Now())))
	}
	time.Sleep(200 * time.Millisecond)
	again("sixteen began and say no more")

	// The dashboard before this one writes the same file, while both run.
	mine := must(w.s.store.read(relayFile))
	if err := w.s.store.write(relayFile, []byte("[]")); err != nil {
		t.Fatal(err)
	}
	if code, _ := w.sends(server, at, sealedFor(a, "{}"), nil); code != 410 {
		t.Errorf("what the other one forgot was answered %d", code)
	}
	if err := w.s.store.write(relayFile, mine); err != nil {
		t.Fatal(err)
	}
	again("what the other one wrote")
}

// What did not arrive on a lock screen is owed: a start while it is news, and the end until it is told.
func TestWhatAnActivityWasNotToldIsOwed(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	_, answers := behindAProxy(t, n)
	var mu sync.Mutex
	var got []string
	a := w.letIn()
	n.apps.client.Transport = spy{n.apps.client.Transport, func(event string) { mu.Lock(); defer mu.Unlock(); got = append(got, event) }}
	came := func() string { mu.Lock(); defer mu.Unlock(); out := strings.Join(got, " "); got = nil; return out }
	run := Run{Repo: "alex/harbor", ID: 901, Mode: "release", State: "running", Title: "Release", Started: time.Now()}
	puts := func() {
		w.s.watch.state.mu.Lock()
		defer w.s.watch.state.mu.Unlock()
		w.s.watch.state.Runs[run.Repo] = []Run{run}
	}
	now := time.Now()
	look := func(later time.Duration) { now = now.Add(later); w.s.lookActivities(now); n.sends.Wait() }
	never := func() {
		for range pushTries {
			answers <- "503 own"
		}
	}
	a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "kind": "activity_start"}, "true")
	look(0)
	never()
	puts()
	look(time.Second)
	look(time.Second)
	if is := came(); is != "start start start start" {
		t.Errorf("at first came %s", is)
	}
	look(31 * time.Second)
	look(31 * time.Second)
	if is := came(); is != "start" {
		t.Errorf("then came %q", is)
	}
	a.gets(200, "POST", "push/app", M{"endpoint": theirRelay + random(32), "kind": "activity", "about": "run:alex/harbor/901"}, "true")
	look(time.Second)
	run.State, run.Ended = "passed", now
	puts()
	never()
	look(time.Second)
	if is := came(); is != "update end end end end" || len(w.s.store.appPlaces("activity")) != 1 {
		t.Errorf("at the end came %s", is)
	}
	look(31 * time.Second)
	look(31 * time.Second)
	if is := came(); is != "end" || len(w.s.store.appPlaces("activity")) != 0 {
		t.Errorf("and then %q", is)
	}
}

// spy tells what goes to an activity.
type spy struct {
	to  http.RoundTripper
	say func(event string)
}

func (s spy) RoundTrip(r *http.Request) (*http.Response, error) {
	body := must(io.ReadAll(r.Body))
	r.Body = io.NopCloser(bytes.NewReader(body))
	var said struct {
		APS struct {
			Event string `json:"event"`
		} `json:"aps"`
	}
	_ = json.Unmarshal(body, &said)
	s.say(said.APS.Event)
	return s.to.RoundTrip(r)
}

// The address comes from a token's holder: it leads to nothing of this machine, and is not followed anywhere.
func TestARelayIsNoWayIn(t *testing.T) {
	for at, may := range map[string][2]bool{ // for a stranger's name, and for one of the family
		"203.0.113.9": {true, true}, "2001:db8::1": {true, true}, "192.168.1.10": {false, true}, "10.0.0.1": {false, true}, "100.100.1.2": {false, true}, "fd00::1": {false, true},
		"127.0.0.1": {}, "::1": {}, "0.0.0.0": {}, "169.254.169.254": {}, "fe80::1": {}, "224.0.0.1": {}, "255.255.255.255": {}, "::": {},
	} {
		ip := netip.MustParseAddr(at)
		if got := [2]bool{mayCall(ip, false), mayCall(ip, true)}; got != may {
			t.Errorf("%s: %v", at, got)
		}
	}
	for name, is := range map[string]string{"ci.example.com": "example.com", "CI.Example.com": "example.com", "example.com": "", "localhost": "", "": ""} {
		if parent(name) != is {
			t.Errorf("%s belongs to %q", name, parent(name))
		}
	}
	// The very address is looked at when it is connected to, whatever the name said before.
	listener := must(net.Listen("tcp", "127.0.0.1:0"))
	defer listener.Close()
	_, port, _ := net.SplitHostPort(listener.Addr().String())
	for _, name := range []string{"localhost", "127.0.0.1"} {
		if c, err := dials("https://ci.example.com")(t.Context(), "tcp", net.JoinHostPort(name, port)); err == nil {
			_ = c.Close()
			t.Errorf("%s was connected to", name)
		}
	}
	// It sends us on: that is no answer, and nobody goes there.
	w := signedIn(t)
	n := w.s.notify
	asked := 0
	somebodysRelay(t, n, func(w http.ResponseWriter, r *http.Request) {
		asked++
		http.Redirect(w, r, "https://their.example.org/admin", http.StatusTemporaryRedirect)
	})
	a, phone := w.letIn(), w.harborOn("vendor-1")
	a.gets(200, "POST", "push/app", M{"endpoint": "https://their.example.org/hooks/apps/push/" + random(32), "keys": phone.keys()}, "true")
	a.gets(200, "POST", "push/app/test", nil, `{"sent":0,"failed":1,"removed":0,"error":"Something before the relay of the app answered 307."}`)
	if asked != 1 {
		t.Errorf("it was asked %d times", asked)
	}
}

// A run stands on the lock screen from where the app or the dashboard put it there until it is over.
func TestARunStandsOnTheLockScreen(t *testing.T) {
	w := signedIn(t)
	n := w.s.notify
	apple := withApple(t, n)
	a, phone := w.letIn(), w.harborOn("vendor-1")
	puts := func(r Run) {
		w.s.watch.state.mu.Lock()
		defer w.s.watch.state.mu.Unlock()
		all := slices.DeleteFunc(slices.Clone(w.s.watch.state.Runs[r.Repo]), func(x Run) bool { return x.ID == r.ID })
		w.s.watch.state.Runs[r.Repo] = append([]Run{r}, all...)
	}
	now := time.Now()
	look := func() { now = now.Add(5 * time.Second); w.s.lookActivities(now); n.sends.Wait() }
	pull := Run{Repo: "alex/harbor", ID: 901, Pull: 41, Mode: "pr", State: "running", Title: "Retries wait longer", Started: now}
	puts(pull)
	puts(Run{Repo: "alex/harbor", ID: 902, Mode: "release", State: "running", Branch: "main", Title: "Release", Started: now})
	phone.registers(a, "activity_start", phoneA, M{"wants": []string{"run"}})
	phone.registers(a, "activity_start", phoneC, M{"wants": []string{}})
	phone.registers(a, "activity", phoneB, M{"about": "run:alex/harbor/901"})
	look()
	type state struct {
		State, Title, Text string
		Started            int64 `json:"started_at"`
		Version            int64
	}
	is := func(g atApple) (s state) {
		if err := json.Unmarshal(g.body.Aps.ContentIs, &s); err != nil {
			t.Error(err)
		}
		return s
	}
	first := apple.by(phoneB)
	if len(first) != 1 || first[0].body.Aps.Event != "update" || len(apple.by(phoneA)) != 0 { // (the release was there before the first look)
		t.Fatalf("at first came %+v", first)
	}
	if s := is(first[0]); s.State != "running" || s.Title != "harbor #41" || s.Text != "Retries wait longer" || s.Started != pull.Started.Unix() {
		t.Errorf("it shows %+v", s)
	}
	if h := first[0].head; h.Get("Apns-Push-Type") != "liveactivity" || h.Get("Apns-Priority") != "10" {
		t.Errorf("Apple is told %v", h)
	}

	// Tests end: that is said calmly. A release begins: it is started, where the app lets it.
	w.s.progress.take("alex/harbor/901", letter{Job: "unit", Tests: []json.RawMessage{[]byte(`["a","passed",1]`), []byte(`["b","failed",1]`)}}, now)
	puts(Run{Repo: "alex/harbor", ID: 903, Mode: "release", State: "queued", Branch: "main", Title: "Release 1.4", Created: now})
	look()
	if len(apple.by(phoneB)) != 1 {
		t.Error("what is only further on came at once")
	}
	start := apple.by(phoneA)
	if len(start) != 1 || start[0].body.Aps.Event != "start" || start[0].body.Aps.Type != "StandardsActivityAttributes" || string(start[0].body.Aps.Attributes) != `{"about":"run:alex/harbor/903","url":"/runs/alex/harbor/903","what":"run"}` || start[0].body.Aps.Alert.Title != "harbor: main" {
		t.Fatalf("a release began with %+v", start)
	}
	look()
	look()
	then := apple.by(phoneB)
	if len(then) != 2 || is(then[1]).Text != "Retries wait longer\n1 passed, 1 failed" || is(then[1]).Version <= is(then[0]).Version || then[1].head.Get("Apns-Priority") != "5" {
		t.Errorf("and then %d, the last %+v", len(then), is(then[len(then)-1]))
	}

	// It is over: the end says how, can be read for a while, and the activity is forgotten.
	pull.State, pull.Ended = "failed", now
	puts(pull)
	look()
	look()
	then = apple.by(phoneB)
	if last := then[len(then)-1]; len(then) != 3 || last.body.Aps.Event != "end" || is(last).State != "failed" || last.body.Aps.Dismissal-last.body.Aps.Timestamp != 300 {
		t.Errorf("at the end %d came, the last %+v", len(then), last.body.Aps)
	}
	if len(w.s.store.appPlaces("activity")) != 0 || len(apple.by(phoneA)) != 1 || len(apple.by(phoneC)) != 0 {
		t.Error("the activity is still there, or something else was started")
	}
}
