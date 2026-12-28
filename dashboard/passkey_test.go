package main

import (
	"crypto"
	"crypto/ecdsa"
	"crypto/ed25519"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"math/big"
	"slices"
	"strings"
	"testing"
	"time"
)

// A passkey as a phone makes and uses it, with a key in memory.

func (w *world) question() (q PasskeyAsk) {
	w.t.Helper()
	w.ask("POST", "passkeys/ask", nil, &q)
	return q
}

// adds is a browser that makes a passkey with a device, and signs answers a question with it.
func (w *world) adds(d *holder) (int, string) {
	w.t.Helper()
	q := w.question()
	return w.ask("POST", "passkeys", map[string]any{"challenge": q.Challenge, "made": d.Create(inBase64(q.Challenge))}, nil)
}

func (w *world) signs(d *holder) (int, string) {
	w.t.Helper()
	q := w.question()
	return w.ask("POST", "session/passkey", map[string]any{"challenge": q.Challenge, "used": d.Use(inBase64(q.Challenge))}, nil)
}

const place = "https://ci.example.com"

func TestAPasskeyOpensItBesideThePasscode(t *testing.T) {
	for _, kind := range []string{ES256, EdDSA, RS256} {
		w := signedIn(t)
		if w.session().Passkey {
			t.Error("one is offered before there is any")
		}
		w.c.Transport = agent(iphoneAgent)
		d := newHolder(kind, "ci.example.com", place)
		d.Count = 1
		if status, text := w.adds(d); status != 200 || !strings.Contains(text, `"name":"iPhone"`) || !strings.Contains(text, `"seen":null`) {
			t.Fatalf("%s: %d %s", kind, status, text)
		}
		if status, text := w.adds(d); status != 409 {
			t.Errorf("the same one twice: %d %s", status, text)
		}
		if q := w.question(); len(q.Known) != 1 || q.Host != "ci.example.com" {
			t.Errorf("%+v", q)
		}
		b := w.another()
		if now := b.session(); !now.Passkey || now.SignedIn {
			t.Errorf("%+v", now)
		}
		if q := b.question(); len(q.Known) != 0 {
			t.Error("a stranger is told which passkeys there are")
		}
		// Somebody guesses passcodes meanwhile: it does not hold the passkey up.
		for range freeTries + 2 {
			b.ask("POST", "session", PasscodeIn{"000000"}, nil)
		}
		if status, text := b.signs(d); status != 200 || !strings.Contains(text, `"signed_in":true`) {
			t.Fatalf("%s: %d %s", kind, status, text)
		}
		b.must(200, "GET", "home", nil, "needs")

		copied := *d
		copied.Count -= 2 // a copy that was used less often
		if status, _ := w.another().signs(&copied); status != 401 {
			t.Errorf("%s: a copy of it opens too: %d", kind, status)
		}
		id := w.access().Passkeys[0].ID
		w.must(200, "DELETE", "passkeys/"+id, nil, "[]")
		w.must(404, "DELETE", "passkeys/"+id, nil, "not_there")
		if status, _ := w.another().signs(d); status != 401 {
			t.Errorf("%s: one that was removed opens still: %d", kind, status)
		}
	}
}

func TestWhatIsNoPasskeyOfThisPlaceOpensNothing(t *testing.T) {
	w := signedIn(t)
	d := newHolder(ES256, "ci.example.com", place)
	if status, text := w.adds(d); status != 200 {
		t.Fatal(status, text)
	}
	for name, change := range map[string]func(*holder){
		"another page":       func(d *holder) { d.Origin = "https://evil.example.com" },
		"another address":    func(d *holder) { d.Party = "evil.example.com" },
		"nobody was checked": func(d *holder) { d.Unchecked = true },
		"another credential": func(d *holder) { d.ID = noise(20) },
		"another one's key":  func(d *holder) { d.key = newHolder(ES256, "x", "x").key },
	} {
		bad := *d
		change(&bad)
		if status, text := w.another().signs(&bad); status != 401 || strings.Contains(text, "signed_in\":true") {
			t.Errorf("%s: %d %s", name, status, text)
		}
	}
	if status, text := w.another().adds(newHolder(ES256, "ci.example.com", place)); status != 401 {
		t.Errorf("a stranger adds one: %d %s", status, text)
	}
	for _, bad := range []*holder{newHolder(ES256, "evil.example.com", place), newHolder(ES256, "ci.example.com", "https://evil.example.com")} {
		if status, _ := w.adds(bad); status != 422 {
			t.Errorf("one for another place was taken: %d", status)
		}
	}
	// A question is answered once, and soon.
	b := w.another()
	q := b.question()
	answer := map[string]any{"challenge": q.Challenge, "used": d.Use(inBase64(q.Challenge))}
	b.must(200, "POST", "session/passkey", answer, "true")
	b.must(409, "POST", "session/passkey", answer, "too long")
	q = b.question()
	w.s.asked.all[string(q.Challenge)] = time.Now().Add(-time.Second)
	b.must(409, "POST", "session/passkey", map[string]any{"challenge": q.Challenge, "used": d.Use(inBase64(q.Challenge))}, "too long")
	// One of an address the dashboard had before is not offered here.
	_ = w.s.store.ChangeAccess(func(a *Access) error { a.Passkeys[0].Host = "old.example.com"; return nil })
	if b.session().Passkey {
		t.Error("a passkey of another address is offered")
	}
}

func FuzzAPasskeysAnswer(f *testing.F) {
	f.Add([]byte{0xa1, 0x63, 'f', 'm', 't', 0x64, 'n', 'o', 'n', 'e'})
	f.Fuzz(func(_ *testing.T, data []byte) {
		_, _, _ = cborValue(data, 0)
		_, _ = coseKey(data)
		_, _ = party{ID: "x", Origins: []string{"x"}}.create(NewKey{Client: slices.Clone(data), Attestation: data}, []byte("x"))
	})
}

// holder holds one passkey.
type holder struct {
	ID     []byte
	Count  uint32 // goes up with each use; 0 stays 0, as for a synced passkey
	Origin string
	Party  string
	// Unchecked leaves out that the person was checked.
	Unchecked bool

	key  crypto.Signer
	cose []byte
}

// Kinds of key.
const (
	ES256 = "es256"
	EdDSA = "eddsa"
	RS256 = "rs256"
)

// newHolder makes a device with a passkey of kind for party, used on the page origin.
func newHolder(kind, party, origin string) *holder {
	d := &holder{Party: party, Origin: origin, ID: noise(20)}
	switch kind {
	case ES256:
		key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
		fine(err)
		point, err := key.PublicKey.Bytes()
		fine(err)
		d.key = key
		d.cose = cbor(pairs{{1, 2}, {3, -7}, {-1, 1}, {-2, point[1:33]}, {-3, point[33:]}})
	case EdDSA:
		public, key, err := ed25519.GenerateKey(rand.Reader)
		fine(err)
		d.key = key
		d.cose = cbor(pairs{{1, 1}, {3, -8}, {-1, 6}, {-2, []byte(public)}})
	default:
		key, err := rsa.GenerateKey(rand.Reader, 2048)
		fine(err)
		d.key = key
		d.cose = cbor(pairs{{1, 3}, {3, -257}, {-1, key.N.Bytes()}, {-2, big.NewInt(int64(key.E)).Bytes()}})
	}
	return d
}

// Create answers a request for a new passkey, as the app sends it.
func (d *holder) Create(challenge string) map[string]any {
	id := binary.BigEndian.AppendUint16(make([]byte, 16), uint16(len(d.ID)))
	data := append(append(append(d.data(1<<6), id...), d.ID...), d.cose...)
	object := cbor(pairs{{"fmt", "none"}, {"attStmt", pairs{}}, {"authData", data}})
	return map[string]any{"client": inBase64(d.client("webauthn.create", challenge)), "attestation": inBase64(object)}
}

// Use answers a request to sign in, as the app sends it.
func (d *holder) Use(challenge string) map[string]any {
	if d.Count > 0 {
		d.Count++
	}
	data, client := d.data(0), d.client("webauthn.get", challenge)
	hash := sha256.Sum256(client)
	signed := append(append([]byte{}, data...), hash[:]...)
	var signature []byte
	var err error
	if key, ok := d.key.(ed25519.PrivateKey); ok {
		signature = ed25519.Sign(key, signed)
	} else {
		digest := sha256.Sum256(signed)
		signature, err = d.key.Sign(rand.Reader, digest[:], crypto.SHA256)
		fine(err)
	}
	return map[string]any{"id": inBase64(d.ID), "client": inBase64(client), "data": inBase64(data), "signature": inBase64(signature)}
}

func (d *holder) client(kind, challenge string) []byte {
	data, err := json.Marshal(map[string]any{"type": kind, "challenge": challenge, "origin": d.Origin, "crossOrigin": false})
	fine(err)
	return data
}

func (d *holder) data(more byte) []byte {
	party := sha256.Sum256([]byte(d.Party))
	flags := byte(1|1<<2) | more
	if d.Unchecked {
		flags &^= 1 << 2
	}
	return binary.BigEndian.AppendUint32(append(party[:], flags), d.Count)
}

func inBase64(b []byte) string { return base64.RawURLEncoding.EncodeToString(b) }

func noise(n int) []byte {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return b
}

func fine(err error) {
	if err != nil {
		panic(err)
	}
}

type pairs [][2]any

func cbor(v any) []byte {
	head := func(kind byte, n int) []byte {
		switch {
		case n < 24:
			return []byte{kind<<5 | byte(n)}
		case n < 256:
			return []byte{kind<<5 | 24, byte(n)}
		}
		return binary.BigEndian.AppendUint16([]byte{kind<<5 | 25}, uint16(n))
	}
	switch v := v.(type) {
	case int:
		if v < 0 {
			return head(1, -1-v)
		}
		return head(0, v)
	case []byte:
		return append(head(2, len(v)), v...)
	case string:
		return append(head(3, len(v)), v...)
	case pairs:
		out := head(5, len(v))
		for _, p := range v {
			out = append(append(out, cbor(p[0])...), cbor(p[1])...)
		}
		return out
	}
	panic("the test writes no such CBOR")
}
